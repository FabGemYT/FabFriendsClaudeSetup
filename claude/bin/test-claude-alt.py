#!/usr/bin/env python3
"""Tests for claude-alt.py. No account, no money: a fake Runpod API, a fake Hugging Face API
and a fake llama.cpp server all run on 127.0.0.1. The end-to-end cases run the REAL `claude`
binary against the fakes, so they prove what Claude Code actually sends.

Run:  py -3 ~/.claude/bin/test-claude-alt.py      (about a minute; prints PASS/FAIL per case)
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "claude-alt.py"

GPU_A6000 = {"id": "NVIDIA RTX A6000", "name": "RTX A6000", "manufacturer": "NVIDIA", "memory": 48,
             "secure": True, "community": True, "price": {"secure": 0.69, "community": 0.33}, "availability": "HIGH"}
GPU_A40 = {"id": "NVIDIA A40", "name": "A40", "manufacturer": "NVIDIA", "memory": 48,
           "secure": True, "community": True, "price": {"secure": 0.59, "community": 0.35}, "availability": "MEDIUM"}
GPU_4090 = {"id": "NVIDIA GeForce RTX 4090", "name": "RTX 4090", "manufacturer": "NVIDIA", "memory": 24,
            "secure": True, "community": True, "price": {"secure": 0.89, "community": 0.34}, "availability": "HIGH"}
GPU_H100 = {"id": "NVIDIA H100 80GB HBM3", "name": "H100 SXM", "manufacturer": "NVIDIA", "memory": 80,
            "secure": True, "community": True, "price": {"secure": 4.39, "community": 2.69}, "availability": "HIGH"}
GPU_MI300 = {"id": "AMD Instinct MI300X", "name": "MI300X", "manufacturer": "AMD", "memory": 192,
             "secure": True, "community": False, "price": {"secure": 0.10}, "availability": "HIGH"}
GPU_GONE = {"id": "NVIDIA L40S", "name": "L40S", "manufacturer": "NVIDIA", "memory": 48,
            "secure": True, "community": True, "price": {"secure": 1.09, "community": 0.10}, "availability": "NONE"}


class Fake:
    """Shared state of the fake Runpod + Hugging Face + llama.cpp server."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.gpus = [GPU_A6000, GPU_A40, GPU_4090]
        self.pods = {}
        self.created = []
        self.renewals = 0
        self.fail_creates = 0
        self.die_first = 0
        self.health_ok_after = 2
        self.health_calls = 0
        self.messages = []
        self.refused = []       # what the strict model server refused, and why
        self.window_chars = 520_000   # about 130k tokens: a request over this is "too big"
        self.script = []        # scripted tool calls for /v1/messages, consumed in order
        self.hf_files = [{"path": "Model-Q4_K_M.gguf", "size": 40_000_000_000},
                         {"path": "Model-Q6_K-00001-of-00002.gguf", "size": 30_000_000_000},
                         {"path": "Model-Q6_K-00002-of-00002.gguf", "size": 25_000_000_000},
                         {"path": "mmproj-Model-F16.gguf", "size": 1_000_000_000}]


FAKE = Fake()


def schema_refusal(schema, path="#"):
    """What llama.cpp's grammar converter refuses (common/json-schema.cpp), in the places it reads:
    a false sub-schema, and an empty enum. Returns (path, reason) or None."""
    if schema is False:
        return path, "false schema is not supported"
    if not isinstance(schema, dict):
        return None
    if "enum" in schema and not schema["enum"]:
        return path, "enum must be a non-empty array"
    subs = [(f"{path}/properties/{k}", v) for k, v in (schema.get("properties") or {}).items()]
    key = "items" if "items" in schema else ("prefixItems" if "prefixItems" in schema else None)
    if key:
        v = schema[key]
        subs += [(f"{path}/{key}/{i}", s) for i, s in enumerate(v)] if isinstance(v, list) else [(f"{path}/{key}", v)]
    for k in ("anyOf", "oneOf", "allOf"):
        subs += [(f"{path}/{k}/{i}", s) for i, s in enumerate(schema.get(k) or [])]
    for p, s in subs:
        found = schema_refusal(s, p)
        if found:
            return found
    return None


def strict_refusal(body):
    """A strict server's answer to fields only Anthropic's servers understand: (status, message)."""
    if "context_management" in body:
        return 400, "context_management: Extra inputs are not permitted"
    for i, t in enumerate(body.get("tools") or []):
        if "defer_loading" in t or "strict" in t:
            return 400, f"tools.{i}.defer_loading: Extra inputs are not permitted"
        found = schema_refusal(t.get("input_schema"))
        if found:
            return 500, f"JSON schema error at {found[0]}: {found[1]}"
    if "tool_reference" in json.dumps(body.get("messages") or []):
        return 400, "messages: unknown content block type tool_reference"
    if len(json.dumps(body)) > FAKE.window_chars:
        return 400, "the request exceeds the available context size, try increasing it"
    return None


def text_of(content):
    if isinstance(content, str):
        return content
    out = []
    for x in content or []:
        if isinstance(x, dict) and x.get("type") == "text":
            out.append(x.get("text", ""))
        elif isinstance(x, dict) and x.get("type") == "tool_result":
            out.append("[tool_result] " + text_of(x.get("content")))
    return " ".join(out)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj=None):
        data = json.dumps(obj).encode() if obj is not None else b""
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("content-length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    # ---- Runpod v2 + Hugging Face + proxy health
    def do_GET(self):
        p = self.path
        with FAKE.lock:
            if p.startswith("/v2/catalog/gpus"):
                return self._send(200, {"gpus": FAKE.gpus})
            if p == "/v2/pods":
                return self._send(200, {"pods": list(FAKE.pods.values())})
            m = re.match(r"^/v2/pods/([^/?]+)$", p)
            if m:
                pod = FAKE.pods.get(m.group(1))
                return self._send(200, pod) if pod else self._send(404, {"error": "not found"})
            if p.startswith("/hf/models/"):
                return self._send(200, FAKE.hf_files)
            if p.startswith("/proxy/") and (self.headers.get("user-agent") or "").startswith("Python-urllib"):
                return self._send(403, {"error": "error code: 1010"})   # Runpod's Cloudflare does this
            m = re.match(r"^/proxy/([^/]+)-\d+/health$", p)
            if m and (FAKE.pods.get(m.group(1)) or {}).get("status") == "EXITED":
                return self._send(502, {"error": "no listener"})
            if re.match(r"^/proxy/[^/]+/health$", p):
                FAKE.health_calls += 1
                if FAKE.health_calls > FAKE.health_ok_after:
                    return self._send(200, {"status": "ok"})
                return self._send(503, {"error": {"message": "Loading model"}})
            m = re.match(r"^/proxy/pod(\d+)-\d+/lora-adapters$", p)
            if m:   # llama.cpp lists the adapters it loaded: here, one when the pod was given LORA_URL
                env = FAKE.created[int(m.group(1)) - 1].get("env") or {}
                return self._send(200, [{"id": 0, "path": "/tmp/repair-lora.gguf", "scale": 1.0}] if env.get("LORA_URL") else [])
        return self._send(404, {"error": "no route"})

    def do_PATCH(self):
        m = re.match(r"^/v2/pods/([^/?]+)$", self.path)
        body = self._body()
        with FAKE.lock:
            pod = FAKE.pods.get(m.group(1)) if m else None
            if not pod:
                return self._send(404, {"error": "not found"})
            pod["stopAt"] = body.get("stopAt")
            FAKE.renewals += 1
            return self._send(200, pod)

    def do_DELETE(self):
        m = re.match(r"^/v2/pods/([^/?]+)$", self.path)
        with FAKE.lock:
            if m and m.group(1) in FAKE.pods:
                del FAKE.pods[m.group(1)]
                return self._send(204)
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        body = self._body()
        p = self.path
        if p == "/v2/pods":
            with FAKE.lock:
                if FAKE.fail_creates > 0:
                    FAKE.fail_creates -= 1
                    return self._send(409, {"error": "There are no instances currently available"})
                pid = f"pod{len(FAKE.created) + 1}"
                gpu = next((g for g in FAKE.gpus if g["id"] == body["gpu"]["id"]), {})
                cost = (gpu.get("price") or {}).get(body.get("cloud", "SECURE").lower(), 0)
                status = "RUNNING"
                if FAKE.die_first > 0:
                    FAKE.die_first -= 1
                    status = "EXITED"
                pod = {"id": pid, "name": body["name"], "status": status, "cost": cost, "stopAt": body.get("stopAt")}
                FAKE.pods[pid] = pod
                FAKE.created.append(body)
                return self._send(201, pod)
        if re.match(r"^/proxy/[^/]+/v1/messages/count_tokens", p):
            return self._send(200, {"input_tokens": 1000})
        if re.match(r"^/proxy/[^/]+/v1/messages", p):
            return self._messages(body)
        return self._send(404, {"error": "no route"})

    def _messages(self, body):
        # Behave like llama.cpp running a Qwen 3.x chat template: a system message anywhere but
        # first is refused (that template raises "System message must be at the beginning.").
        if any(isinstance(m, dict) and m.get("role") == "system" for m in body.get("messages") or []):
            with FAKE.lock:
                FAKE.messages.append({"auth": self.headers.get("authorization"), "model": body.get("model"),
                                      "tools": [], "deferred": [], "system": "", "refused_system_role": True})
            return self._send(500, {"error": {"code": 500, "type": "server_error",
                                              "message": "System message must be at the beginning."}})
        # ...and like a strict open server: Anthropic-only fields, schemas llama.cpp cannot
        # compile, and a request bigger than the window are refused. Claude Code quietly retries
        # some of these without tool search, so every refusal is recorded for the tests to see.
        refusal = strict_refusal(body)
        if refusal:
            with FAKE.lock:
                FAKE.refused.append(refusal[1])
            return self._send(refusal[0], {"error": {"code": refusal[0], "type": "invalid_request_error",
                                                     "message": refusal[1]}})
        system = body.get("system")
        sys_text = system if isinstance(system, str) else " ".join(
            b.get("text", "") for b in (system or []) if isinstance(b, dict))
        msgs = body.get("messages") or []
        if os.environ.get("CLAUDE_ALT_TEST_DUMP") and len(FAKE.messages) < 4:
            with open(os.environ["CLAUDE_ALT_TEST_DUMP"], "a", encoding="utf-8") as f:
                f.write(json.dumps([{"role": m.get("role"), "blocks": [(b.get("type"), (b.get("text") or str(b.get("content")) or json.dumps(b.get("input")))[:200]) if isinstance(b, dict) else ("str", str(b)[:200]) for b in (m.get("content") if isinstance(m.get("content"), list) else [{"type": "text", "text": m.get("content")}])]} for m in msgs]) + "\n")
        results = [b for m in msgs if m.get("role") == "user" and isinstance(m.get("content"), list)
                   for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
        with FAKE.lock:
            FAKE.messages.append({"auth": self.headers.get("authorization"), "xkey": self.headers.get("x-api-key"),
                                  "model": body.get("model"), "tools": [t.get("name") for t in body.get("tools") or []],
                                  "deferred": [t.get("name") for t in body.get("tools") or [] if t.get("defer_loading")],
                                  "system": sys_text, "results": len(results),
                                  "result_text": " ".join(text_of(b.get("content")) for b in results),
                                  "effort": (body.get("output_config") or {}).get("effort"),
                                  "last": text_of((msgs[-1] if msgs else {}).get("content"))[:160]})
            # Only the main conversation (it offers tools) follows the script; Claude Code's side
            # requests (titles, summaries) carry no tools and always get plain text.
            scripted = bool(body.get("tools")) and len(results) < len(FAKE.script)
            step = FAKE.script[len(results)] if scripted else None
        everything = sys_text + " " + " ".join(text_of(m.get("content")) for m in msgs)
        cwd = re.search(r"Primary working directory:\s*(\S[^\n]*)", everything)
        block, stop = {"type": "text", "text": "pong"}, "end_turn"
        if step is not None:
            name, inp = step
            inp = json.loads(json.dumps(inp).replace("<CWD>", (cwd.group(1).strip() if cwd else ".").replace("\\", "/")))
            block, stop = {"type": "tool_use", "id": f"toolu_{len(results)}", "name": name, "input": inp}, "tool_use"
        usage = {"input_tokens": 100, "output_tokens": 5, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        if not body.get("stream"):
            return self._send(200, {"id": "msg_fake", "type": "message", "role": "assistant", "model": body.get("model"),
                                    "content": [block], "stop_reason": stop, "stop_sequence": None, "usage": usage})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()

        def ev(name, data):
            self.wfile.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())

        ev("message_start", {"type": "message_start", "message": {"id": "msg_fake", "type": "message", "role": "assistant",
           "model": body.get("model"), "content": [], "stop_reason": None, "stop_sequence": None,
           "usage": {**usage, "output_tokens": 1}}})
        if block["type"] == "tool_use":
            ev("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {
               "type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}})
            ev("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {
               "type": "input_json_delta", "partial_json": json.dumps(block["input"])}})
        else:
            ev("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
            ev("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": block["text"]}})
        ev("content_block_stop", {"type": "content_block_stop", "index": 0})
        ev("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 5}})
        ev("message_stop", {"type": "message_stop"})
        self.wfile.flush()


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
PORT_ = SERVER.server_address[1]
threading.Thread(target=SERVER.serve_forever, daemon=True).start()

TMP = Path(tempfile.mkdtemp(prefix="claude-alt-test-"))
(TMP / ".claude").mkdir()
(TMP / ".claude" / ".env.local").write_text("RUNPOD_API_KEY=fake-runpod-key\n", encoding="utf-8")
SETTINGS_TEXT = '{\n  "permissions": {"defaultMode": "auto"},\n  "model": "claude-opus-5-5[1m]",\n  "effortLevel": "xhigh"\n}\n'
(TMP / ".claude" / "settings.json").write_text(SETTINGS_TEXT, encoding="utf-8")

ENV = dict(os.environ)
ENV.update({
    "CLAUDE_ALT_HOME": str(TMP),
    "CLAUDE_ALT_RUNPOD_API": f"http://127.0.0.1:{PORT_}/v2",
    "CLAUDE_ALT_HF_API": f"http://127.0.0.1:{PORT_}/hf",
    "CLAUDE_ALT_PROXY_URL": f"http://127.0.0.1:{PORT_}/proxy/{{pod}}-{{port}}",
    "CLAUDE_ALT_RENEW_SEC": "1", "CLAUDE_ALT_POLL_SEC": "0.2", "CLAUDE_ALT_READY_TIMEOUT": "30",
    "PYTHONIOENCODING": "utf-8",
})
os.environ.update({k: v for k, v in ENV.items() if k.startswith("CLAUDE_ALT_")})
spec = importlib.util.spec_from_file_location("claude_alt", SCRIPT)
CA = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CA)


def run_alt(*args, cwd=None, timeout=180, extra_env=None):
    env = dict(ENV)
    env.update(extra_env or {})
    try:
        return subprocess.run([sys.executable, str(SCRIPT), *args], env=env, cwd=cwd or TMP,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as e:
        tail = lambda b: (b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or ""))[-1500:]  # noqa: E731
        raise AssertionError(f"timed out after {timeout}s; stdout: {tail(e.stdout)} | stderr: {tail(e.stderr)} | "
                             f"model requests: {len(FAKE.messages)}; first: "
                             + " || ".join(f"[tools {len(m['tools'])} res {m.get('results')} sys {m['system'][:70]!r} last {m.get('last')!r}]"
                                           for m in FAKE.messages[:4] + FAKE.messages[-3:])) from None


RESULTS = []


def case(fn):
    FAKE.reset()
    shutil.rmtree(TMP / ".claude" / "state", ignore_errors=True)
    (TMP / ".claude" / "settings.json").write_text(SETTINGS_TEXT, encoding="utf-8")
    try:
        fn()
        RESULTS.append((fn.__name__, True, ""))
        print(f"PASS {fn.__name__}", flush=True)
    except Exception as e:  # noqa: BLE001
        RESULTS.append((fn.__name__, False, f"{e}"))
        print(f"FAIL {fn.__name__}: {e}", flush=True)
        traceback.print_exc()


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


# --------------------------------------------------------------------------- unit cases

def test_bare_command_and_shortcuts_open_a_session():
    n = CA.normalize_args
    check(n([]) == ["server"], "bare claude-alt opens a session, like claude")
    check(n(["qwen4"]) == ["server", "qwen4"] and n(["hf:a/b:Q4_K_M"]) == ["server", "hf:a/b:Q4_K_M"], "model shortcut")
    check(n(["--no-phone"]) == ["server", "--no-phone"], "options alone mean a session too")
    for keep in (["models"], ["server-status"], ["server-stop"], ["ask", "server", "x"], ["delegate", "server", "x"],
                 ["server", "qwen38"], ["-h"], ["--help"]):
        check(n(keep) == keep, f"commands pass through unchanged: {keep}")


def test_bot_token_file_gets_plain_line_endings():
    f = TMP / "tg.env"
    f.write_bytes(b"TELEGRAM_BOT_TOKEN=123:abc\r\n")
    check(CA.plain_line_endings(f) and f.read_bytes() == b"TELEGRAM_BOT_TOKEN=123:abc\n", "the \\r is stripped")
    check(not CA.plain_line_endings(f), "a clean file is left alone")
    check(not CA.plain_line_endings(TMP / "missing.env"), "a missing file is not an error")
    line = f.read_text(encoding="utf-8").split("\n")[0]
    check(re.match(r"^(\w+)=(.*)$", line) and "\r" not in line, "the plugin's own pattern now reads the token")


def test_pinned_file_beats_an_ambiguous_quant():
    body = CA.pod_body("qwen4", CA.SERVER_MODELS["qwen4"], {"id": "NVIDIA A40", "cloud": "SECURE", "price": 0.59}, "k")
    c = body["cmd"]
    check(c[:4] == ["-hf", "AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF", "-hff",
                    "Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00001-of-00002.gguf"], f"repo then exact file: {c[:4]}")
    check(CA.SERVER_MODELS["qwen4"]["min_vram"] == 48, "Qwen 4 Q4_K_M (38.6 GB) needs a 48 GB card")


def test_gpu_choice_cheapest_fitting_nvidia_in_stock():
    FAKE.gpus = [GPU_H100, GPU_A40, GPU_A6000, GPU_4090, GPU_MI300, GPU_GONE]
    ok, everything = CA.pick_gpus(CA.Runpod("k"), 32, 1.50)
    names = [(g["name"], g["cloud"]) for g in ok]
    check(names[0] == ("RTX A6000", "COMMUNITY"), f"cheapest fitting first: {names}")
    check(("RTX 4090", "COMMUNITY") not in names, "a 24 GB card must not take a 32 GB model")
    check(all(n != "MI300X" for n, _ in names), "AMD cards cannot run the CUDA image")
    check(all(n != "L40S" for n, _ in names), "an out-of-stock card is skipped")
    check(all(n != "H100 SXM" for n, _ in names) and any(g["name"] == "H100 SXM" for g in everything),
          "an H100 over the price limit is left out of the affordable list but known")


def test_a_card_that_just_failed_goes_last():
    FAKE.gpus = [GPU_A6000, GPU_A40]
    CA.record_failed_gpu({"id": "NVIDIA RTX A6000", "cloud": "COMMUNITY"})
    ok, _ = CA.pick_gpus(CA.Runpod("k"), 32, 1.50)
    check(ok[0]["name"] == "A40" and ok[1]["name"] == "RTX A6000" and ok[1]["cloud"] == "COMMUNITY"
          or ok[0]["name"] == "A40", f"the failed card type is tried after the others: {[(g['name'], g['cloud']) for g in ok]}")
    check([g for g in ok if g["name"] == "RTX A6000" and g["cloud"] == "COMMUNITY"], "but it is still available")


def test_pod_body_is_locked_leased_and_correct():
    body = CA.pod_body("qwen38", CA.SERVER_MODELS["qwen38"],
                       {"id": "NVIDIA RTX A6000", "cloud": "COMMUNITY", "price": 0.33}, "secret-key")
    check(body["image"] == "ghcr.io/ggml-org/llama.cpp:server-cuda", "official llama.cpp CUDA image")
    check(body["env"] == {"LLAMA_API_KEY": "secret-key"}, "the server is locked with the session key")
    args = " ".join(body["cmd"])
    for needle in ("-hf JonathanColetti/Qwen3.8-27B-Uncensored-GGUF:Q6_K", "--alias qwen38", "-c 131072",
                   "--cache-type-k q8_0", "--spec-type draft-mtp", "--jinja"):
        check(needle in args, f"server args carry {needle!r}: {args}")
    check(body["ports"] == ["8080/http"] and body["gpu"]["minCudaVersion"] == "12.8", "port and CUDA floor")
    check("--no-mmproj" in body["cmd"], "the vision add-on is not loaded")
    check(body["restarts"] == {"policy": "NEVER"}, "a crash stops the container instead of looping it")
    check(body["name"].startswith("claude-alt-") and body["stopAt"].endswith("Z"), "name prefix and a stop time")
    check("entrypoint" not in body and "--cache-type-v q8_0" in args, "other models keep the image's own start and q8 values")
    q4 = CA.pod_body("qwen4", CA.SERVER_MODELS["qwen4"], {"id": "NVIDIA RTX A6000", "cloud": "COMMUNITY", "price": 0.33}, "k")
    a4 = " ".join(q4["cmd"])
    for needle in ("-c 1048576", "--cache-type-k q8_0", "--cache-type-v q4_0",
                   "--temp 1.0 --top-p 0.95 --top-k 20 --min-p 0", "--jinja", "--no-mmproj"):
        check(needle in a4, f"Qwen 4: 1M memory, q8 keys and q4 values, Qwen's thinking sampling: {needle!r} in {a4}")
    check(q4["entrypoint"] == ["/bin/sh", "-c", CA.LORA_START, "sh"] and q4["env"]["LORA_URL"].endswith(
          "/Qwen4-35B-A3B-Uncensored-Repair-LoRA.gguf") and q4["env"]["LLAMA_API_KEY"] == "k",
          "Qwen 4 starts through a shell that fetches the repair add-on, still locked with the key")
    check('exec /app/llama-server $L "$@"' in CA.LORA_START and "curl -fsSL" in CA.LORA_START
          and "starting without it" in CA.LORA_START, "the same server and arguments, with or without the add-on")


def test_lane_args_carry_every_safeguard():
    drive = CA.lane_args("qwen38", "x", "y", "drive")
    overlay = json.loads(drive[drive.index("--settings") + 1])
    check(overlay["env"]["ENABLE_TOOL_SEARCH"] == "true", "tool search on (the relay answers it; \"auto\" defers nothing)")
    check("Read(**/.env*)" in overlay["permissions"]["deny"], "secret files are unreadable")
    check(drive[drive.index("--permission-mode") + 1] == "acceptEdits", "driven: edits without a prompt, not auto")
    check(drive[drive.index("--fallback-model") + 1] == "qwen38", "fallback stays on the route")
    check("--permission-prompts" not in drive, "a driven session can still ask the person")
    check("--channels" not in drive and "enabledPlugins" not in overlay, "no phone unless asked")
    phone = CA.lane_args("qwen38", "x", "y", "drive", phone=True)
    ov = json.loads(phone[phone.index("--settings") + 1])
    check(ov["enabledPlugins"] == {"telegram@claude-plugins-official": True}
          and phone[phone.index("--channels") + 1] == "plugin:telegram@claude-plugins-official",
          "phone mode switches the Telegram plugin on for this session only")
    check("select:mcp__plugin_telegram_telegram__reply" in phone[phone.index("--append-system-prompt") + 1]
          and "Telegram" not in drive[drive.index("--append-system-prompt") + 1],
          "a phone session is told how to load the deferred reply tool; others are not")
    check(ov["permissions"]["allow"] == ["mcp__plugin_telegram_telegram__*"] and "allow" not in overlay["permissions"]
          and ov["permissions"]["deny"] == overlay["permissions"]["deny"],
          "a phone session may answer on Telegram without a prompt; nothing else is newly allowed")
    ask_phone = CA.lane_args("qwen38", "x", "y", "ask", phone=True)
    check("--channels" not in ask_phone, "headless uses never hold the bot")
    ask = CA.lane_args("qwen38", "x", "y", "ask")
    check(ask[ask.index("--tools") + 1] == "Read,Grep,Glob,WebFetch" and "--strict-mcp-config" in ask,
          "ask is read-only and loads no MCP servers")
    check(ask[ask.index("--permission-prompts") + 1] == "none", "ask never waits for a person")
    dele = CA.lane_args("qwen38", "x", "y", "delegate")
    check(json.loads(dele[dele.index("--settings") + 1])["worktree"]["baseRef"] == "head", "delegate branches from HEAD")
    for name, a in (("drive", drive), ("phone", phone), ("ask", ask), ("delegate", dele)):
        ov_ = json.loads(a[a.index("--settings") + 1])
        check(a[a.index("--effort") + 1] == "xhigh", f"{name}: xhigh thinking, the owner's choice")
        check(ov_["disableAutoMode"] == "disable", f"{name}: auto mode cannot be picked")
        note = a[a.index("--append-system-prompt") + 1]
        check("easy to read and navigate" in note and "not length" in note, f"{name}: layout guidance")
        check(not re.search(r"\b(brief|concise|shorter|short answer|keep it short)\b", note, re.I),
              f"{name}: nothing asks for shorter answers: {note}")
    check(ask[ask.index("--permission-mode") + 1] == "manual" and dele[dele.index("--permission-mode") + 1] == "manual",
          "headless uses keep Manual (with prompts none, only the allow list runs)")
    pn = phone[phone.index("--append-system-prompt") + 1]
    check("Telegram shows plain text" in pn and "same content and depth" in pn, "Telegram replies: plain-text layout, same depth")
    check(all(x in pn for x in ("1️⃣", "UPPERCASE", "═", "•", "✅", "⚠️", "numbered list")),
          "Telegram layout like the owner's 12 Dec favourite: emoji title, keycap sections, ═ lines, bullets, markers, questions last")
    os.environ["CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"] = "1"
    try:
        env = CA.lane_env("http://u", "tok", "qwen38", 131072, "server")
    finally:
        del os.environ["CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"]
    check(env["ANTHROPIC_AUTH_TOKEN"] == "tok" and "ANTHROPIC_API_KEY" not in env, "only the route's token")
    check(all(env[k] == "qwen38" for k in ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL",
              "ANTHROPIC_DEFAULT_HAIKU_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL")), "every model slot is the route's model")
    check("CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS" not in env,
          "the switch that forces tool search off is never passed on, even when inherited")
    check(env["CLAUDE_STREAM_IDLE_TIMEOUT_MS"] == "900000" and env["CLAUDE_BYTE_STREAM_IDLE_TIMEOUT_MS"] == "300000",
          "a long re-read (pings only, about 9 minutes near 1M) is not cut off; a dead line still is after 5")
    check(CA.lane_env("http://u", "t", "qwen4", CA.SERVER_MODELS["qwen4"]["ctx"], "server")["CLAUDE_CODE_MAX_CONTEXT_TOKENS"]
          == "1048576", "Claude Code is told the window is 1M")


def test_tool_search_is_answered_by_the_relay():
    """The shape measured from Claude Code 2.1.346 in an online store after ToolSearch loaded two tools."""
    schema = {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}
    body = {"model": "qwen4", "context_management": {"edits": [{"type": "clear_thinking_20251015", "keep": "all"}]},
            "tools": [{"name": "Bash", "description": "run", "input_schema": schema},
                      {"name": "ToolSearch", "description": "search", "input_schema": schema, "strict": True},
                      {"name": "DeferredToolPlaceholder", "description": "never call", "defer_loading": True,
                       "input_schema": {"type": "object", "properties": {}}},
                      {"name": "WebFetch", "description": "Fetches a URL — fast", "input_schema": schema,
                       "defer_loading": True},
                      {"name": "mcp__higgsfield__balance", "description": "credits", "defer_loading": True,
                       "input_schema": {"type": "object", "properties": {}}},
                      {"name": "NotebookEdit", "description": "not loaded yet", "defer_loading": True, "input_schema": schema},
                      {"type": "web_search_20250305", "name": "web_search"}],
            "messages": [{"role": "user", "content": "load two tools"},
                         {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "ToolSearch",
                                                            "input": {"query": "select:WebFetch,mcp__higgsfield__balance"}}]},
                         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": [
                             {"type": "tool_reference", "tool_name": "WebFetch"},
                             {"type": "tool_reference", "tool_name": "mcp__higgsfield__balance"},
                             {"type": "tool_reference", "tool_name": "mcp__gone__tool"}]}]},
                         {"role": "system", "content": "a reminder after the result"}]}
    out = CA.adapt_request(body)
    names = [t["name"] for t in out["tools"]]
    check(names == ["Bash", "ToolSearch", "WebFetch", "mcp__higgsfield__balance"],
          f"loaded tools go up, the placeholder, unloaded tools and server tools do not: {names}")
    check(strict_refusal(out) is None, f"nothing a strict server refuses: {strict_refusal(out)}")
    result = out["messages"][2]["content"][0]
    check(result["type"] == "tool_result" and len(result["content"]) == 1, f"one text block per result: {result}")
    text = result["content"][0]["text"]
    check(text.startswith("<functions>\n<function>") and text.endswith("\n</functions>"),
          f"the <functions> block ToolSearch promises: {text[:120]}")
    first = json.loads(text.split("<function>")[1].split("</function>")[0])
    check(first == {"description": "Fetches a URL — fast", "name": "WebFetch", "parameters": schema},
          f"each line is the tool's full definition: {first}")
    check("mcp__gone__tool cannot be used" in text, "a tool the request does not carry is named, not invented")
    check("<system-reminder>" in out["messages"][2]["content"][1]["text"], "system messages are still folded")
    check(body["tools"][3].get("defer_loading") is True and "context_management" in body,
          "the original request is not modified")
    check(CA.adapt_request(out) == out, "adapting twice changes nothing")
    gone = CA.adapt_request(body, dropped={"WebFetch"})
    check("WebFetch" not in [t["name"] for t in gone["tools"]] and "WebFetch cannot be used"
          in gone["messages"][2]["content"][0]["content"][0]["text"], "a tool the server refused stays out")


def test_schemas_llama_cpp_refuses_are_rewritten():
    num = {"type": "number"}
    higgs = {"type": "object", "properties": {"transform": {"type": "object", "properties": {
        "position": {"type": "array", "default": [0, 0, 0], "prefixItems": [num, num, num], "items": False}}}}}
    fixed = CA.sanitize_schema(higgs)
    pos = fixed["properties"]["transform"]["properties"]["position"]
    check("items" not in pos and pos["prefixItems"] == [num, num, num] and pos["default"] == [0, 0, 0],
          f"Higgsfield's fixed-length list keeps its meaning: {pos}")
    check(schema_refusal(higgs) == ("#/properties/transform/properties/position/items", "false schema is not supported")
          and schema_refusal(fixed) is None, "the owner's exact error before, none after")
    check(CA.sanitize_schema({"type": "array", "items": False}) == {"type": "array", "maxItems": 0},
          "items false alone: an empty list")
    obj = CA.sanitize_schema({"type": "object", "properties": {"a": num, "secret": False, "items": False},
                              "required": ["a", "secret"]})
    check(obj == {"type": "object", "properties": {"a": num}, "required": ["a"]}, f"a false property is removed: {obj}")
    alt = CA.sanitize_schema({"anyOf": [False, num, {"type": "array", "items": False}]})
    check(alt == {"anyOf": [num, {"type": "array", "maxItems": 0}]}, f"anyOf members: {alt}")
    tup = CA.sanitize_schema({"type": "array", "items": [num, False, num]})
    check(tup == {"type": "array", "items": [num]}, f"a false tuple entry ends the tuple: {tup}")
    keep = {"type": "object", "properties": {"flag": {"type": "boolean", "enum": [False, True], "default": False,
            "const": False}}, "additionalProperties": False}
    check(CA.sanitize_schema(keep) == keep, "enum, default, const and additionalProperties false are untouched")
    defs = CA.sanitize_schema({"$defs": {"P": {"type": "array", "items": False}}, "properties": {"p": {"$ref": "#/$defs/P"}}})
    check(defs["$defs"]["P"] == {"type": "array", "maxItems": 0}, "definitions behind a $ref are fixed too")


def test_a_tool_the_server_still_refuses_is_left_out():
    """Anything else llama.cpp refuses: the relay leaves that one tool out and sends again; other
    errors are passed on untouched, once."""
    relay = CA.Relay(f"http://127.0.0.1:{PORT_}/proxy/pod1")
    try:
        def post(body):
            req = urllib.request.Request(relay.url + "/v1/messages", data=json.dumps(body).encode(), method="POST",
                                         headers={"content-type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        odd = {"name": "mcp__x__odd", "description": "d", "input_schema": {"type": "object", "properties": {
            "mode": {"type": "string", "enum": []}}}}
        fine = {"name": "Read", "description": "d", "input_schema": {"type": "object", "properties": {"p": {"type": "string"}}}}
        status, out = post({"model": "m", "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}], "tools": [fine, odd]})
        check(status == 200 and out["content"][0]["text"] == "pong", f"answered after leaving the tool out: {status} {out}")
        check(FAKE.refused == ["JSON schema error at #/properties/mode: enum must be a non-empty array"],
              f"refused once, then accepted: {FAKE.refused}")
        check(relay.dropped == {"mcp__x__odd"} and FAKE.messages[-1]["tools"] == ["Read"], "only that tool is gone")
        status, _ = post({"model": "m", "max_tokens": 10, "messages": [{"role": "user", "content": "again"}], "tools": [fine, odd]})
        check(status == 200 and len(FAKE.refused) == 1, "later requests leave it out without asking again")
        FAKE.window_chars = 300
        status, out = post({"model": "m", "max_tokens": 10, "messages": [{"role": "user", "content": "x" * 400}], "tools": [fine]})
        check(status == 400 and "exceeds the available context size" in out["error"]["message"] and len(FAKE.refused) == 2,
              f"any other error reaches Claude Code unchanged, sent once: {status} {out}")
        logged = (TMP / ".claude" / "state" / "claude-alt" / "log.jsonl").read_text(encoding="utf-8")
        check('"tool_dropped"' in logged and "mcp__x__odd" in logged, "the dropped tool is logged")
    finally:
        relay.close()


def test_saved_model_is_put_back():
    s = TMP / ".claude" / "settings.json"
    s.write_text(SETTINGS_TEXT.replace("claude-opus-5-5[1m]", "qwen38"), encoding="utf-8")
    check(CA.restore_saved_model("claude-opus-5-5[1m]"), "a changed model is restored")
    check(json.loads(s.read_text(encoding="utf-8"))["model"] == "claude-opus-5-5[1m]", "value back")
    check(s.read_text(encoding="utf-8") == SETTINGS_TEXT, "the rest of the file is byte-identical")
    check(not CA.restore_saved_model("claude-opus-5-5[1m]"), "nothing to do when unchanged")


def test_any_hugging_face_model_is_sized_from_its_files():
    spec_, alias = CA.model_spec("hf:someone/Model-GGUF:Q6_K")
    check(spec_["min_vram"] == 80, f"55 GB of split Q6_K files + margin needs an 80 GB card, got {spec_['min_vram']}")
    check(alias.startswith("someone-model-gguf"), f"alias from the repo: {alias}")
    try:
        CA.model_spec("no-such-model")
        raise AssertionError("an unknown name must stop")
    except SystemExit:
        pass


def test_system_messages_are_folded_into_user_turns():
    body = {"system": "top", "messages": [
        {"role": "system", "content": "env before any user"},
        {"role": "user", "content": "do it"},
        {"role": "system", "content": [{"type": "text", "text": "env after the prompt"}]},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}]},
        {"role": "system", "content": "between assistant and its result"},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]},
        {"role": "system", "content": "reminder at the end"},
    ]}
    out = CA.fold_system_messages(body)
    msgs = out["messages"]
    check(all(m["role"] != "system" for m in msgs), "no system role left in messages")
    check([m["role"] for m in msgs] == ["user", "assistant", "user"], f"alternation kept: {[m['role'] for m in msgs]}")
    first = [b.get("text") for b in msgs[0]["content"]]
    check(first[0].startswith("<system-reminder>") and "env before any user" in first[0] and first[1] == "do it"
          and "env after the prompt" in first[2], f"first user turn: {first}")
    last = msgs[2]["content"]
    check(last[0]["type"] == "tool_result", "a tool result stays first in its message")
    check("between assistant" in last[1]["text"] and "reminder at the end" in last[2]["text"], f"last turn: {last}")
    check(out["system"] == "top" and CA.fold_system_messages({"messages": [{"role": "user", "content": "x"}]}) ==
          {"messages": [{"role": "user", "content": "x"}]}, "untouched when there is nothing to fold")


# --------------------------------------------------------------------------- end-to-end cases (real claude)

def test_ask_end_to_end_starts_leases_answers_and_deletes():
    r = run_alt("ask", "server", "say pong")
    out = r.stdout + r.stderr
    check(r.returncode == 0, f"exit {r.returncode}: {out[-1500:]}")
    check("pong" in r.stdout, f"the answer is printed: {out[-800:]}")
    check(len(FAKE.created) == 1 and FAKE.created[0]["gpu"]["id"] == "NVIDIA RTX A6000", "one pod, cheapest fitting card")
    check(FAKE.pods == {}, f"the pod is deleted at the end: {FAKE.pods}")
    check(FAKE.renewals >= 1, f"the stop time was pushed forward while working ({FAKE.renewals})")
    key = FAKE.created[0]["env"]["LLAMA_API_KEY"]
    check(FAKE.messages and all(m["auth"] == f"Bearer {key}" for m in FAKE.messages),
          "every model request carries the server key and nothing else (never the Claude login)")
    check(all(m["model"] == CA.DEFAULT_SERVER_MODEL for m in FAKE.messages), "every request names the route's model")
    check(CA.DEFAULT_SERVER_MODEL == "qwen4" and FAKE.created[0]["cmd"][2:4] == ["-hff",
          "Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00001-of-00002.gguf"], "bare launch runs Qwen 4, its exact file")
    check(all(not m["deferred"] for m in FAKE.messages), "no deferred tools reach the server")
    check(FAKE.refused == [], f"the strict server refused nothing: {FAKE.refused}")
    check("repair add-on: on." in out, f"the launcher reports the repair add-on: {out[-600:]}")
    main_ = [m for m in FAKE.messages if m["tools"]]
    check(main_ and all(m["effort"] == "xhigh" for m in main_), f"the model is asked for xhigh: {[m['effort'] for m in main_]}")
    check(not any(m.get("refused_system_role") for m in FAKE.messages),
          "no request reached the server with a mid-conversation system message (the relay folds them)")
    main = [m for m in FAKE.messages if m["tools"]]
    check(main and all(set(m["tools"]) <= {"Read", "Grep", "Glob", "WebFetch"} for m in main),
          f"ask offers read-only tools only: {main[0]['tools'] if main else None}")
    check(not list((TMP / ".claude" / "state" / "claude-alt" / "servers").glob("*.json")), "no state left behind")


def test_full_market_falls_back_to_the_next_card():
    FAKE.fail_creates = 1
    r = run_alt("ask", "server", "say pong")
    check(r.returncode == 0, f"exit {r.returncode}: {(r.stdout + r.stderr)[-800:]}")
    check(FAKE.created[0]["gpu"]["id"] == "NVIDIA A40", f"second choice used: {FAKE.created}")
    check(FAKE.pods == {}, "and deleted")


def test_a_machine_that_dies_while_starting_is_replaced():
    FAKE.die_first = 1
    r = run_alt("ask", "server", "say pong")
    out = r.stdout + r.stderr
    check(r.returncode == 0 and "pong" in r.stdout, f"the second machine answers: {out[-900:]}")
    check(len(FAKE.created) == 2, f"two machines were rented: {len(FAKE.created)}")
    check("failed while starting" in r.stdout, "the user is told why a second machine was rented")
    check(FAKE.pods == {}, f"both are deleted: {FAKE.pods}")


def test_price_limit_starts_nothing():
    FAKE.gpus = [GPU_H100]
    r = run_alt("ask", "server", "say pong")
    check(r.returncode != 0 and "--max-price" in (r.stdout + r.stderr), f"refuses with the price: {r.stdout + r.stderr}")
    check(FAKE.created == [], "no pod was created")


def test_server_that_never_loads_is_deleted():
    FAKE.health_ok_after = 10**9
    r = run_alt("ask", "server", "say pong", extra_env={"CLAUDE_ALT_READY_TIMEOUT": "2"})
    check(r.returncode != 0 and "did not become ready" in (r.stdout + r.stderr), f"gives up: {r.stdout + r.stderr}")
    check(len(FAKE.created) == 1 and FAKE.pods == {}, f"the pod is deleted: {FAKE.pods}")


def test_leftover_from_a_dead_launcher_is_deleted_and_status_and_stop_work():
    FAKE.pods["podOld"] = {"id": "podOld", "name": "claude-alt-qwen38-old", "status": "EXITED", "cost": 0.33, "stopAt": None}
    st = run_alt("server-status")
    check("claude-alt-qwen38-old" in st.stdout, f"status lists it: {st.stdout}")
    r = run_alt("ask", "server", "say pong")
    check(r.returncode == 0 and "leftover" in r.stdout, f"cleaned at the next start: {r.stdout[-600:]}")
    check("podOld" not in FAKE.pods, "the leftover is gone")
    FAKE.pods["podX"] = {"id": "podX", "name": "claude-alt-x", "status": "RUNNING", "cost": 0.33}
    FAKE.pods["other"] = {"id": "other", "name": "someone-elses-pod", "status": "RUNNING", "cost": 1.0}
    sp = run_alt("server-stop")
    check("podX" not in FAKE.pods and "other" in FAKE.pods, f"server-stop deletes only claude-alt pods: {sp.stdout}")


def test_delegate_end_to_end_commits_on_a_worktree_branch():
    repo = TMP / "repo"
    shutil.rmtree(repo, ignore_errors=True)
    repo.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True)  # noqa: E731
    g("init", "-q", "-b", "main")
    g("config", "user.email", "test@example.com")
    g("config", "user.name", "test")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    (repo / ".gitignore").write_text(".claude/\n", encoding="utf-8")
    g("add", "-A")
    g("commit", "-q", "-m", "init")
    FAKE.script = [("ToolSearch", {"query": "select:CronList"}),
                   ("Write", {"file_path": "<CWD>/alt-note.txt", "content": "written by the other model\n"}),
                   ("Bash", {"command": "git add alt-note.txt && git commit -m \"alt: add note\"",
                             "description": "commit the note"})]
    r = run_alt("delegate", "server", "add a note file and commit it", cwd=repo, timeout=90)
    out = r.stdout + r.stderr
    check("BRANCH worktree-alt-server-" in r.stdout, f"reports the branch: {out[-1500:]}")
    branch = re.search(r"BRANCH (\S+)", r.stdout).group(1)
    log = g("log", "--oneline", f"main..{branch}").stdout
    check("alt: add note" in log, f"the commit is on the worktree branch: {log!r} / {out[-1200:]}")
    check(not (repo / "alt-note.txt").exists(), "the main checkout is untouched")
    check(g("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main", "still on main")
    check(FAKE.pods == {}, "the server is deleted")
    check(FAKE.refused == [], f"the strict server refused nothing (no deferred field, no reference): {FAKE.refused}")
    first = next((m for m in FAKE.messages if m["tools"]), {"tools": []})
    check("ToolSearch" in first["tools"] and "CronList" not in first["tools"],
          f"tool search is on: a deferred tool is not sent before it is loaded: {first['tools']}")
    loaded = [m for m in FAKE.messages if "CronList" in m["tools"]]
    check(loaded and "<functions>" in loaded[0]["result_text"] and '"name": "CronList"' in loaded[0]["result_text"],
          "after ToolSearch the tool is sent, and its result reads as the tool's definition")


if __name__ == "__main__":
    only = sys.argv[1:]
    for fn in (test_bare_command_and_shortcuts_open_a_session, test_bot_token_file_gets_plain_line_endings,
               test_pinned_file_beats_an_ambiguous_quant,
               test_gpu_choice_cheapest_fitting_nvidia_in_stock, test_a_card_that_just_failed_goes_last,
               test_pod_body_is_locked_leased_and_correct,
               test_lane_args_carry_every_safeguard, test_tool_search_is_answered_by_the_relay,
               test_schemas_llama_cpp_refuses_are_rewritten, test_a_tool_the_server_still_refuses_is_left_out,
               test_saved_model_is_put_back,
               test_any_hugging_face_model_is_sized_from_its_files, test_system_messages_are_folded_into_user_turns,
               test_ask_end_to_end_starts_leases_answers_and_deletes, test_full_market_falls_back_to_the_next_card,
               test_a_machine_that_dies_while_starting_is_replaced, test_price_limit_starts_nothing, test_server_that_never_loads_is_deleted,
               test_leftover_from_a_dead_launcher_is_deleted_and_status_and_stop_work,
               test_delegate_end_to_end_commits_on_a_worktree_branch):
        if not only or any(o in fn.__name__ for o in only):
            case(fn)
    SERVER.shutdown()
    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed" + (f"; FAILED: {', '.join(failed)}" if failed else ""))
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(1 if failed else 0)
