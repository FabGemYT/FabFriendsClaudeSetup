#!/usr/bin/env python3
"""Tests for claude-alt.py and claude-alt-studio.py. No account, no money: a fake Runpod API, a
fake Hugging Face API, a fake llama.cpp server, a fake Telegram Bot API and a fake ComfyUI all
run on 127.0.0.1. The end-to-end cases run the REAL `claude` binary against the fakes, so they
prove what Claude Code actually sends; the studio's lock runs as the real script.

Run:  py -3 ~/.claude/bin/test-claude-alt.py      (about a minute; prints PASS/FAIL per case)
"""
import base64
import http.client
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import zlib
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
# Studio video cards, with the data centres the v2 catalog lists for them (shape measured 15 Dec).
GPU_A100_DC = {"id": "NVIDIA A100 80GB PCIe", "name": "A100 80GB PCIe", "manufacturer": "NVIDIA", "memory": 80,
               "secure": True, "community": False, "price": {"secure": 2.09}, "availability": "LOW",
               "dataCenters": [{"id": "CA-MTL-3", "availability": "LOW"}, {"id": "EU-RO-1", "availability": "LOW"},
                               {"id": "US-MO-1", "availability": "LOW"}, {"id": "AP-JP-1", "availability": "NONE"}]}
GPU_H100_IN = {"id": "NVIDIA H100 80GB HBM3", "name": "H100 SXM", "manufacturer": "NVIDIA", "memory": 80,
               "secure": True, "community": False, "price": {"secure": 4.39}, "availability": "HIGH",
               "dataCenters": [{"id": "AP-IN-1", "availability": "LOW"}, {"id": "EU-FR-1", "availability": "LOW"}]}
GPU_PRO6000_EU = {"id": "NVIDIA RTX PRO 6000 Blackwell Server Edition", "name": "RTX PRO 6000", "manufacturer": "NVIDIA",
                  "memory": 96, "secure": True, "community": False, "price": {"secure": 2.19}, "availability": "LOW",
                  "dataCenters": [{"id": "EU-CZ-1", "availability": "LOW"}, {"id": "US-NE-1", "availability": "LOW"}]}
GPU_H200_JP = {"id": "NVIDIA H200", "name": "H200 SXM", "manufacturer": "NVIDIA", "memory": 141,
               "secure": True, "community": False, "price": {"secure": 5.29}, "availability": "LOW",
               "dataCenters": [{"id": "AP-JP-1", "availability": "LOW"}, {"id": "EU-RO-1", "availability": "LOW"}]}
STUDIO_TOKEN = "123456:TEST-studio-token"
STUDIO_USER = 424242


class Fake:
    """Shared state of the fake Runpod + Hugging Face + llama.cpp server."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.gpus = [GPU_A6000, GPU_A40, GPU_4090]
        self.catalog_queries = []   # every catalog request, with its CUDA floor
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
        # the studio: fake Telegram and fake ComfyUI behind the lock
        self.tg_updates = []        # what Telegram holds for the bot
        self.tg_calls = []          # every Bot API call the studio made: method + fields (+ file sizes)
        self.tg_forbidden = False   # the owner has not pressed Start yet
        self.tg_reject_after = None  # a Bot API method; once called, getUpdates answers 401
        self.place = "CA-MTL-3"     # the data centre the machine reports
        self.comfy_ready_after = 1
        self.comfy_health = 0
        self.comfy_prompts = []
        self.comfy_polls = {}
        self.comfy_refuse = False
        self.comfy_error = False
        self.comfy_die = False      # the machine dies while the job runs
        self.comfy_fail_state = None  # what a machine that cannot start reports
        self.video_big, self.video_small = 3000, 300
        self.tg_files = {}          # file_id -> the bytes of a photo the owner "sent"
        self.comfy_uploads = []     # (name, bytes): photos the studio sent to ComfyUI
        self.extra_state = ""       # the lock's /extra: "" (not asked yet), downloading, ready, failed: ...
        self.extra_polls = 0
        self.extra_fail = False
        self.silent_pods = set()    # machines whose lock never answers (Runpod never started them)
        self.stuck_pods = set()     # machines whose lock says "downloading" for ever
        # pictures and search (plan 3h)
        self.vision = True          # the model server sees pictures (False: it refuses them, like llama.cpp)
        self.props_vision = None    # what /props claims, when it differs from what the server does
        self.searches = []          # queries the fake search MCP server answered
        # plan 3j: a model call reaches only a machine that exists; the next call can be held back
        self.first_byte_delay = 0   # seconds the next model call waits before its first byte
        self.rented = set()         # every machine id this fake handed out
        # wifi drops (19 Dec): model calls that reach the proxy, and how the next ones fail
        self.model_calls = 0
        self.cut_calls = 0          # the next N calls: the line drops before any answer (a reset)
        self.statuses = []          # then these answers, e.g. 524: Runpod's proxy gave up waiting
        self.cut_after_start = False  # the next call: the line drops after the answer has started
        self.pod_get_broken = False   # Runpod's API fails every question about one machine (500)
        self.cut_creates = 0          # the next N machine rentals get no answer at all (a reset)
        self.no_credit = False        # the owner's Runpod credit ran out: every rental is refused, as on 20 Dec
        self.refused_creates = 0      # how many were
        self.cut_comments_only = False  # the next streamed answer: keep-alive bytes only, then a reset
        self.slow_start = 0             # the next streamed answer: this many seconds of keep-alive bytes first
        # thinking loops and the owner's phone (plan 3p): main-conversation answers that think first
        self.think_loop = 0         # the next N think, then repeat one 4-character pattern until the thought is ended
        self.think_text = ""        # healthy thinking every answer carries first, when set
        self.limit_answers = 0      # the next N are thinking only and stop at the answer limit (max_tokens)
        self.controls = []          # every /v1/chat/completions/control call: id, action, key
        self.looping = set()        # answer ids stuck right now
        self.ended = set()          # answer ids whose thought the relay ended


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
    msgs = json.dumps(body.get("messages") or [])
    if "tool_reference" in msgs:
        return 400, "messages: unknown content block type tool_reference"
    # llama.cpp drops a document block without a word (server-chat.cpp); refusing it here makes a
    # PDF that reaches the server as a PDF visible to the tests.
    if '"type": "document"' in msgs:
        return 400, "messages: a document block reached the server (llama.cpp would drop it silently)"
    if not FAKE.vision and '"type": "image"' in msgs:   # server-common.cpp, word for word
        return 500, "image input is not supported - hint: if this is unexpected, you may need to provide the mmproj"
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
        self.raw = self.rfile.read(n) if n else b""
        try:
            return json.loads(self.raw or b"{}")
        except ValueError:
            return {}

    def _send_bytes(self, code, data, ctype):
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _reset(self):
        """Drop the connection with a reset, the way a lost wifi line reaches the relay (WinError 10054)."""
        try:
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            self.connection.close()
        except OSError:
            pass
        self.close_connection = True

    # ---- the studio's two outside worlds: Telegram's Bot API and ComfyUI behind the lock
    def _tg(self, body):
        m = re.match(r"^/tg/bot([^/]+)/(\w+)", self.path)
        token, method = m.group(1), m.group(2)
        if token != STUDIO_TOKEN:
            return self._send(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
        rec = {"method": method}
        if (self.headers.get("content-type") or "").startswith("multipart/form-data"):
            for name, filename, value in re.findall(rb'name="([^"]+)"(?:; filename="([^"]*)")?\r\n(?:Content-Type: [^\r]+\r\n)?\r\n(.*?)\r\n--',
                                                    self.raw, re.S):
                rec[name.decode()] = len(value) if filename else value.decode("utf-8")
        else:
            rec.update(body)
        with FAKE.lock:
            FAKE.tg_calls.append(rec)
            reject = FAKE.tg_reject_after and any(c["method"] == FAKE.tg_reject_after for c in FAKE.tg_calls)
        if method == "getMe":
            return self._send(200, {"ok": True, "result": {"id": 1, "is_bot": True, "username": "TestStudioBot"}})
        if method == "getFile":
            if body.get("file_id") not in FAKE.tg_files:
                return self._send(400, {"ok": False, "error_code": 400, "description": "Bad Request: invalid file_id"})
            return self._send(200, {"ok": True, "result": {"file_id": body["file_id"], "file_path": f"photos/{body['file_id']}.jpg"}})
        if method == "getUpdates":
            if reject:
                return self._send(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
            with FAKE.lock:
                if body.get("offset"):
                    FAKE.tg_updates = [u for u in FAKE.tg_updates if u["update_id"] >= body["offset"]]
                ups = FAKE.tg_updates[: body.get("limit") or 100]
            if not ups and body.get("timeout"):
                time.sleep(0.1)
            return self._send(200, {"ok": True, "result": ups})
        if method == "sendMessage" and FAKE.tg_forbidden:
            return self._send(403, {"ok": False, "error_code": 403, "description": "Forbidden: bot can't initiate conversation"})
        return self._send(200, {"ok": True, "result": {"message_id": len(FAKE.tg_calls)}})

    def _comfy(self, pod, path, query, body):
        if (self.headers.get("user-agent") or "").startswith("Python-urllib"):
            return self._send(403, {"error": "error code: 1010"})
        with FAKE.lock:
            rec = FAKE.pods.get(pod)
            n = int(pod[3:]) - 1
            key = ((FAKE.created[n] if n < len(FAKE.created) else {}).get("env") or {}).get("STUDIO_KEY")
        if not rec or rec.get("status") != "RUNNING" or pod in FAKE.silent_pods:
            return self._send(502, {"error": "no listener"})
        if self.headers.get("authorization") != f"Bearer {key}":
            return self._send(401, {"error": "locked"})
        if path == "/health":
            if pod in FAKE.stuck_pods:
                return self._send(503, {"state": "downloading", "place": "EUR-NO-2",
                                        "timeline": ["0s starting", "1s downloading", "88s got minimax_h3_audio_vae_fp32.safetensors"]})
            if FAKE.comfy_fail_state:
                return self._send(503, {"state": FAKE.comfy_fail_state, "place": FAKE.place})
            with FAKE.lock:
                FAKE.comfy_health += 1
                ready = FAKE.comfy_health > FAKE.comfy_ready_after
            return self._send(200 if ready else 503, {"state": "ready" if ready else "downloading", "place": FAKE.place})
        if path == "/upload/image":
            m = re.search(rb'name="image"; filename="([^"]+)"\r\nContent-Type: [^\r]+\r\n\r\n(.*?)\r\n--', self.raw, re.S)
            with FAKE.lock:
                FAKE.comfy_uploads.append((m.group(1).decode(), m.group(2)))
            return self._send(200, {"name": m.group(1).decode(), "subfolder": "", "type": "input"})
        if path == "/extra":
            with FAKE.lock:
                if self.command == "POST" and (not FAKE.extra_state or FAKE.extra_state.startswith("failed")):
                    FAKE.extra_state, FAKE.extra_polls = "downloading", 0
                elif FAKE.extra_state == "downloading":
                    FAKE.extra_polls += 1
                    if FAKE.extra_polls >= 2:
                        FAKE.extra_state = "failed: a reference model file did not download" if FAKE.extra_fail else "ready"
                return self._send(200, {"state": FAKE.extra_state or "idle"})
        if path == "/prompt":
            if FAKE.comfy_refuse:
                return self._send(400, {"error": {"message": "Prompt outputs failed validation"},
                                        "node_errors": {"15": {"errors": [{"message": "Value not in list"}]}}})
            with FAKE.lock:
                FAKE.comfy_prompts.append(body["prompt"])
                pid = f"p{len(FAKE.comfy_prompts)}"
                FAKE.comfy_polls[pid] = 0
            return self._send(200, {"prompt_id": pid, "number": len(FAKE.comfy_prompts), "node_errors": {}})
        m = re.match(r"^/history/(p\d+)$", path)
        if m:
            pid = m.group(1)
            with FAKE.lock:
                FAKE.comfy_polls[pid] += 1
                polls = FAKE.comfy_polls[pid]
                graph = FAKE.comfy_prompts[int(pid[1:]) - 1]
                if FAKE.comfy_die:
                    rec["status"] = "EXITED"
            if FAKE.comfy_die:
                return self._send(502, {"error": "no listener"})
            if FAKE.comfy_error:
                return self._send(200, {pid: {"status": {"status_str": "error", "completed": False, "messages": [
                    ["execution_error", {"exception_message": "CUDA out of memory.\nTried to allocate 2 GiB"}]]}, "outputs": {}}})
            if polls < 2:
                return self._send(200, {})
            video = any(n_["class_type"] == "SaveVideo" for n_ in graph.values())
            out = {"images": [{"filename": "studio_00001_." + ("mp4" if video else "png"), "subfolder": "studio",
                               "type": "output"}]}
            return self._send(200, {pid: {"status": {"status_str": "success", "completed": True},
                                          "outputs": {"15" if video else "10": out}}})
        if path == "/view":
            with FAKE.lock:
                graph = FAKE.comfy_prompts[-1]
            size_of = next((n_["inputs"] for n_ in graph.values() if n_["class_type"] in ("EmptyLatentImage", "MiniMaxH3ImageToVideo",
                                                                                          "MiniMaxH3ReferenceToVideo")), {})
            w, h = size_of.get("width"), size_of.get("height")
            if "png" in query:   # an edit takes its size from the photo: say 1024 x 1024
                w, h = (w, h) if isinstance(w, int) else (1024, 1024)
                return self._send_bytes(200, b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", w, h) + b"\x00" * 884, "image/png")
            w, h = (w, h) if isinstance(w, int) else (1280, 736)   # a clip from a photo: the photo's shape
            tkhd = struct.pack(">I", 92) + b"tkhd" + b"\x00" * 76 + struct.pack(">II", w << 16, h << 16)
            size = FAKE.video_big if graph["15"]["inputs"]["format.codec.encoding.crf"] < 28 else FAKE.video_small
            return self._send_bytes(200, b"\x00\x00\x00\x18ftypmp42" + tkhd + b"soun" + b"\x00" * size, "video/mp4")
        if path == "/interrupt":
            return self._send(200, {})
        return self._send(404, {"error": "no route"})

    # ---- Runpod v2 + Hugging Face + proxy health
    def do_GET(self):
        p = self.path
        m = re.match(r"^/tg/file/bot([^/]+)/photos/(.+)\.jpg$", p)
        if m:
            data = FAKE.tg_files.get(m.group(2)) if m.group(1) == STUDIO_TOKEN else None
            return self._send_bytes(200, data, "image/jpeg") if data is not None else self._send(404, {"ok": False})
        if p.startswith("/tg/"):
            self.raw = b""
            return self._tg({})
        m = re.match(r"^/proxy/(pod\d+)-8188(/[^?]*)(?:\?(.*))?$", p)
        if m:
            return self._comfy(m.group(1), m.group(2), m.group(3) or "", None)
        with FAKE.lock:
            if p.startswith("/v2/catalog/gpus"):
                FAKE.catalog_queries.append(p)
                return self._send(200, {"gpus": FAKE.gpus})
            if p == "/v2/pods":
                return self._send(200, {"pods": list(FAKE.pods.values())})
            m = re.match(r"^/v2/pods/([^/?]+)$", p)
            if m:
                if FAKE.pod_get_broken:
                    return self._send(500, {"error": "internal error"})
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
            m = re.match(r"^/proxy/pod(\d+)-\d+/props$", p)
            if m:   # llama.cpp: modalities.vision is true when a projector loaded
                cmd = FAKE.created[int(m.group(1)) - 1].get("cmd") or []
                sees = FAKE.vision if FAKE.props_vision is None else FAKE.props_vision
                return self._send(200, {"modalities": {"vision": "--mmproj-url" in cmd and sees, "audio": False}})
        if p.startswith("/mcp"):
            return self._send(405, {"error": "no event stream here"})
        return self._send(404, {"error": "no route"})

    def _mcp(self, body):
        """A fake of Exa's hosted MCP server (streamable HTTP, JSON answers): the two tools it lists."""
        method, rid = body.get("method"), body.get("id")
        if rid is None:   # a notification
            return self._send_bytes(202, b"", "application/json")
        if method == "initialize":
            result = {"protocolVersion": (body.get("params") or {}).get("protocolVersion", "2025-06-18"),
                      "capabilities": {"tools": {"listChanged": False}}, "serverInfo": {"name": "fake-exa", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": [
                {"name": "web_search_exa", "description": "Search the web (fake Exa).",
                 "inputSchema": {"type": "object", "properties": {"query": {"type": "string"},
                                                                   "numResults": {"type": "number"}}, "required": ["query"]}},
                {"name": "web_fetch_exa", "description": "Read pages (fake Exa).",
                 "inputSchema": {"type": "object", "properties": {"urls": {"type": "array", "items": {"type": "string"}}},
                                 "required": ["urls"]}}]}
        elif method == "tools/call":
            args = (body.get("params") or {}).get("arguments") or {}
            with FAKE.lock:
                FAKE.searches.append(args.get("query"))
            result = {"content": [{"type": "text", "text": f"Title: Fake result for {args.get('query')}\n"
                                                           "URL: https://example.org/fake-result\nHighlights: found by the fake search"}]}
        else:
            result = {}
        return self._send(200, {"jsonrpc": "2.0", "id": rid, "result": result})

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
        if self.path.startswith("/mcp"):   # the MCP client closing its session
            return self._send(200, {})
        m = re.match(r"^/v2/pods/([^/?]+)$", self.path)
        with FAKE.lock:
            if m and m.group(1) in FAKE.pods:
                del FAKE.pods[m.group(1)]
                return self._send(204)
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        body = self._body()
        p = self.path
        if p.startswith("/tg/"):
            return self._tg(body)
        if p.startswith("/mcp"):
            return self._mcp(body)
        m = re.match(r"^/proxy/(pod\d+)-8188(/[^?]*)(?:\?(.*))?$", p)
        if m:
            return self._comfy(m.group(1), m.group(2), m.group(3) or "", body)
        if p == "/v2/pods":
            with FAKE.lock:
                cut = FAKE.cut_creates > 0
                FAKE.cut_creates -= cut
            if cut:
                return self._reset()
            with FAKE.lock:
                if FAKE.no_credit:   # Runpod's own words that day
                    FAKE.refused_creates += 1
                    return self._send(402, {"detail": "Your account balance is too low to rent a pod. Please add funds to your "
                                                      "account.", "status": 402, "title": "Payment Required"})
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
                pod = {"id": pid, "name": body["name"], "status": status, "cost": cost, "stopAt": body.get("stopAt"),
                       "dataCenterId": (body.get("dataCenterIds") or [None])[0], "cudaVersion": "13.0",
                       "runtime": None if pid in FAKE.silent_pods else {"uptime": 30}}
                FAKE.pods[pid] = pod
                FAKE.rented.add(pid)
                FAKE.created.append(body)
                return self._send(201, pod)
        if re.match(r"^/proxy/[^/]+/v1/chat/completions/control$", p):   # llama.cpp's way to end a running thought
            with FAKE.lock:
                FAKE.controls.append({"id": body.get("id"), "action": body.get("action"),
                                      "auth": self.headers.get("authorization")})
                live = body.get("action") == "reasoning_end" and body.get("id") in FAKE.looping
                if live:
                    FAKE.ended.add(body["id"])
            return self._send(200, {"success": True} if live else {"success": False, "message": "no active completion for this id"})
        if re.match(r"^/proxy/[^/]+/v1/messages", p):
            with FAKE.lock:
                FAKE.model_calls += 1
                cut = FAKE.cut_calls > 0
                FAKE.cut_calls -= cut
                status = FAKE.statuses.pop(0) if FAKE.statuses and not cut else None
            if cut:   # the line drops before any answer: the relay's connection is reset, as on 19 Dec
                return self._reset()
            if status:   # Runpod's proxy (Cloudflare) waited for headers and gave up: an HTML page
                return self._send_bytes(status, f"<html><head><title>runpod.io | {status}: A timeout occurred"
                                                f"</title></head></html>".encode(), "text/html; charset=UTF-8")
        if re.match(r"^/proxy/[^/]+/v1/messages/count_tokens", p):
            return self._send(200, {"input_tokens": 1000})
        m = re.match(r"^/proxy/([^/]+)/v1/messages", p)
        if m:
            pod = m.group(1).split("-")[0]
            with FAKE.lock:   # a machine this fake rented, since deleted or stopped by its lease
                gone = pod in FAKE.rented and (FAKE.pods.get(pod) or {}).get("status") != "RUNNING"
            if gone:   # Runpod's proxy: no such machine (deleted, or stopped by its lease)
                return self._send(404, {"error": "pod not found"})
            return self._messages(body)
        return self._send(404, {"error": "no route"})

    def _messages(self, body):
        with FAKE.lock:
            delay, FAKE.first_byte_delay = FAKE.first_byte_delay, 0
        time.sleep(delay)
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
                                  "stream": bool(body.get("stream")), "max_tokens": body.get("max_tokens"),
                                  "model": body.get("model"), "tools": [t.get("name") for t in body.get("tools") or []],
                                  "deferred": [t.get("name") for t in body.get("tools") or [] if t.get("defer_loading")],
                                  "system": sys_text, "results": len(results),
                                  "result_text": " ".join(text_of(b.get("content")) for b in results),
                                  "results_list": [text_of(b.get("content")) for b in results],
                                  "effort": (body.get("output_config") or {}).get("effort"),
                                  "images": json.dumps(msgs).count('"type": "image"'),
                                  "last": text_of((msgs[-1] if msgs else {}).get("content"))[:160],
                                  "pod": re.match(r"^/proxy/([^/-]+)", self.path).group(1),
                                  "convo": " ".join(text_of(m.get("content")) for m in msgs),
                                  "thoughts": [b.get("thinking") for m in msgs if m.get("role") == "assistant"
                                               and isinstance(m.get("content"), list) for b in m["content"]
                                               if isinstance(b, dict) and b.get("type") == "thinking"],
                                  "extra": body.get("extra_params"), "at": time.time()})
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
        # Each answer its own id, as llama.cpp gives: Claude Code joins answers that share an id into one
        # message, so a fixed id turned every step of a turn into one long message (found 18 Dec).
        mid = f"msg_fake_{os.urandom(6).hex()}"
        if not body.get("stream"):
            return self._send(200, {"id": mid, "type": "message", "role": "assistant", "model": body.get("model"),
                                    "content": [block], "stop_reason": stop, "stop_sequence": None, "usage": usage})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()

        def ev(name, data):
            self.wfile.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())

        with FAKE.lock:
            comments_only, FAKE.cut_comments_only = FAKE.cut_comments_only, False
            slow, FAKE.slow_start = FAKE.slow_start, 0
        try:
            for _ in range(int(slow / 0.25)):   # a long re-read: keep-alive bytes only
                self.wfile.write(b": keep-alive\n\n")
                self.wfile.flush()
                time.sleep(0.25)
        except OSError:
            return
        if comments_only:   # still re-reading the chat (keep-alive bytes only) when the line drops
            for _ in range(2):
                self.wfile.write(b": keep-alive\n\n")
                self.wfile.flush()
                time.sleep(0.2)
            return self._reset()
        ev("message_start", {"type": "message_start", "message": {"id": mid, "type": "message", "role": "assistant",
           "model": body.get("model"), "content": [], "stop_reason": None, "stop_sequence": None,
           "usage": {**usage, "output_tokens": 1}}})
        with FAKE.lock:
            cut, FAKE.cut_after_start = FAKE.cut_after_start, False
        if cut:   # the line drops once the answer has started (after its first event got through)
            self.wfile.flush()
            time.sleep(0.3)
            return self._reset()
        with FAKE.lock:
            main = bool(body.get("tools"))
            loop, limit = main and FAKE.think_loop > 0, main and FAKE.limit_answers > 0
            FAKE.think_loop -= loop
            FAKE.limit_answers -= limit
            think = FAKE.think_text if main else ""
            if loop:
                FAKE.looping.add(mid)
        at = 0
        if loop or limit or think:   # a thinking block first, as Qwen writes one

            def thought(text):
                ev("content_block_delta", {"type": "content_block_delta", "index": 0,
                   "delta": {"type": "thinking_delta", "thinking": text}})
            ev("content_block_start", {"type": "content_block_start", "index": 0,
               "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
            for i in range(0, len(think), 120):
                thought(think[i:i + 120])
            if loop:   # stuck on one 4-character pattern, as on 19 Dec, until the relay has the thought ended
                ended = False
                try:
                    for _ in range(3000):   # about 120,000 characters when nothing ends it
                        thought("→ .." * 10)
                        self.wfile.flush()
                        with FAKE.lock:
                            ended = mid in FAKE.ended
                        if ended:
                            break
                        time.sleep(0.002)
                except OSError:
                    return
                finally:
                    with FAKE.lock:
                        FAKE.looping.discard(mid)
                if ended:
                    thought(CA.THINK_STOP_LINE)   # what llama.cpp writes before it ends the thought
                limit = limit or not ended
            if limit:
                thought("Still working it out")
            ev("content_block_stop", {"type": "content_block_stop", "index": 0})
            at = 1
        if limit:   # the answer limit came first: thinking only, as on 19 Dec
            ev("message_delta", {"type": "message_delta", "delta": {"stop_reason": "max_tokens", "stop_sequence": None},
               "usage": {"output_tokens": 32000}})
            ev("message_stop", {"type": "message_stop"})
            self.wfile.flush()
            return
        if block["type"] == "tool_use":
            ev("content_block_start", {"type": "content_block_start", "index": at, "content_block": {
               "type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}})
            ev("content_block_delta", {"type": "content_block_delta", "index": at, "delta": {
               "type": "input_json_delta", "partial_json": json.dumps(block["input"])}})
        else:
            ev("content_block_start", {"type": "content_block_start", "index": at, "content_block": {"type": "text", "text": ""}})
            ev("content_block_delta", {"type": "content_block_delta", "index": at, "delta": {"type": "text_delta", "text": block["text"]}})
        ev("content_block_stop", {"type": "content_block_stop", "index": at})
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
    "CLAUDE_ALT_TELEGRAM_API": f"http://127.0.0.1:{PORT_}/tg",
    "CLAUDE_ALT_SEARCH_MCP_URL": f"http://127.0.0.1:{PORT_}/mcp",   # never the real Exa in tests
    "CLAUDE_ALT_STUDIO_POLL_SEC": "0.05", "CLAUDE_ALT_STUDIO_LONG_POLL": "1",
    "PYTHONIOENCODING": "utf-8",
})
os.environ.update({k: v for k, v in ENV.items() if k.startswith("CLAUDE_ALT_")})
spec = importlib.util.spec_from_file_location("claude_alt", SCRIPT)
CA = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CA)
spec = importlib.util.spec_from_file_location("claude_alt_studio", HERE / "claude-alt-studio.py")
ST = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ST)


def run_alt(*args, cwd=None, timeout=180, extra_env=None, input_text=None):
    env = dict(ENV)
    env.update(extra_env or {})
    try:
        return subprocess.run([sys.executable, str(SCRIPT), *args], env=env, cwd=cwd or TMP, input=input_text,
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
                 ["server", "qwen38"], ["-h"], ["--help"], ["studio"]):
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


def test_ipv4_is_tried_first():
    import socket
    v6a = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700::1", 443, 0, 0))
    v6b = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700::2", 443, 0, 0))
    v4a = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.20.37.192", 443))
    v4b = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.66.158.78", 443))
    real = CA._system_getaddrinfo
    try:
        CA._system_getaddrinfo = lambda *a, **k: [v6a, v6b, v4a, v4b]
        check(socket.getaddrinfo is CA._ipv4_first and socket.getaddrinfo("api.runpod.io", 443) == [v4a, v4b, v6a, v6b],
              "IPv4 first, in the system's order, then IPv6 (The owner's network's IPv6 cost 21 s an address on 16 Dec)")
        CA._system_getaddrinfo = lambda *a, **k: [v6a, v6b]
        check(socket.getaddrinfo("ipv6-only.example", 443) == [v6a, v6b], "an IPv6-only host still works")
    finally:
        CA._system_getaddrinfo = real
    check(socket.getaddrinfo("127.0.0.1", 80)[0][4][0] == "127.0.0.1", "the real lookup is back")


def test_pod_body_is_locked_leased_and_correct():
    body = CA.pod_body("qwen38", CA.SERVER_MODELS["qwen38"],
                       {"id": "NVIDIA RTX A6000", "cloud": "COMMUNITY", "price": 0.33}, "secret-key")
    check(body["image"] == CA.IMAGE == "ghcr.io/ggml-org/llama.cpp:server-cuda-v1.2.0",
          "official llama.cpp CUDA image, pinned to the release every live check ran on")
    check(body["env"] == {"LLAMA_API_KEY": "secret-key"}, "the server is locked with the session key")
    args = " ".join(body["cmd"])
    for needle in ("-hf JonathanColetti/Qwen3.8-27B-Uncensored-GGUF:Q6_K", "--alias qwen38", "-c 131072",
                   "--cache-type-k q8_0", "--spec-type draft-mtp", "--jinja"):
        check(needle in args, f"server args carry {needle!r}: {args}")
    check(body["ports"] == ["8080/http"] and body["gpu"]["minCudaVersion"] == "12.8", "port and CUDA floor")
    check("--no-mmproj" in body["cmd"] and "--mmproj-url" not in body["cmd"],
          "a model without a pinned projector loads none (the relay turns its pictures into a note)")
    check(body["restarts"] == {"policy": "NEVER"}, "a crash stops the container instead of looping it")
    check(body["name"].startswith("claude-alt-") and body["stopAt"].endswith("Z"), "name prefix and a stop time")
    check("entrypoint" not in body and "--cache-type-v q8_0" in args, "other models keep the image's own start and q8 values")
    q4 = CA.pod_body("qwen4", CA.SERVER_MODELS["qwen4"], {"id": "NVIDIA RTX A6000", "cloud": "COMMUNITY", "price": 0.33}, "k")
    a4 = " ".join(q4["cmd"])
    for needle in ("-c 1048576", "--cache-type-k q8_0", "--cache-type-v q8_0",
                   "--temp 1.0 --top-p 0.95 --top-k 20 --min-p 0", "--jinja"):
        check(needle in a4, f"Qwen 4: 1M memory, q8 keys and values, Qwen's thinking sampling: {needle!r} in {a4}")
    check("q4_0" not in a4, "no q8_0/q4_0 mix: the official image has no fast attention for it (plan 3i)")
    for c in (body["cmd"], q4["cmd"]):
        check(c[c.index("--reasoning-budget") + 1] == "16384" and c[c.index("--reasoning-budget-message") + 1] == CA.THINK_STOP_LINE
              and "\n" not in CA.THINK_STOP_LINE and CA.THINK_STOP_LINE.strip().startswith("Considering the limited time by the user"),
              f"every server ends a thought at 16,384 tokens, with Qwen's own line (plan 3p): {c}")
    c4 = q4["cmd"]
    check("--no-mmproj" not in c4 and c4[c4.index("--mmproj-url") + 1] ==
          "https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF/resolve/main/mmproj-Qwen4-35B-A3B-F16.gguf",
          f"Qwen 4 sees pictures: its own F16 projector, pinned by URL: {a4}")
    check(c4[:4] == ["-hf", "AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF", "-hff",
                     "Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00001-of-00002.gguf"], f"the pinned model file still comes first: {c4[:4]}")
    check(q4["entrypoint"] == ["/bin/sh", "-c", CA.START_SCRIPT, "sh"] and q4["env"]["LORA_URL"].endswith(
          "/Qwen4-35B-A3B-Uncensored-Repair-LoRA.gguf") and q4["env"]["LLAMA_API_KEY"] == "k",
          "Qwen 4 starts through a shell that fetches the repair add-on, still locked with the key")
    check(q4["env"]["MODEL_URLS"].split() == [
          "https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF/resolve/main/Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00001-of-00002.gguf",
          "https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF/resolve/main/Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00002-of-00002.gguf"],
          f"and the shell is given both shards of the pinned file to fetch fast: {q4['env'].get('MODEL_URLS')}")
    check('exec /app/llama-server $L "$@"' in CA.START_SCRIPT and "curl -fsSL" in CA.START_SCRIPT
          and "starting without it" in CA.START_SCRIPT and "aria2c -q -x 16 -s 16" in CA.START_SCRIPT,
          "the same server and arguments, with or without the add-on; the model over 16 connections a file")


FAKE_ARIA2C = """#!/bin/sh
echo "$*" >> "$LOG/aria2c.log"
d= o=
while [ $# -gt 1 ]; do
  case "$1" in -d) d=$2; shift ;; -o) o=$2; shift ;; esac
  shift
done
mkdir -p "$d"
echo partial > "$d/$o"
if [ -n "$FAIL_URL" ]; then case "$1" in *"$FAIL_URL"*) exit 3 ;; esac; fi
echo "$1" > "$d/$o"
"""
FAKE_APT = """#!/bin/sh
echo "$*" >> "$LOG/apt-get.log"
[ -n "$APT_FAIL" ] && { echo "E: Unable to locate package aria2"; exit 100; }
case "$*" in update*) [ -n "$UPDATE_FAIL" ] && { echo "E: The repository 'https://developer.download.nvidia.com/compute/cuda/repos' is not signed."; exit 100; } ;; esac
case "$*" in *install*aria2*) cp "$LOG/aria2c.fake" "$BIN/aria2c" ;; esac
exit 0
"""
FAKE_CURL = """#!/bin/sh
echo "$*" >> "$LOG/curl.log"
[ -n "$CURL_FAIL" ] && exit 22
while [ $# -gt 0 ]; do [ "$1" = -o ] && o=$2; shift; done
echo lora > "$o"
"""
FAKE_LLAMA_SERVER = """#!/bin/sh
for a in "$@"; do echo "$a"; done > "$LOG/server-args"
"""


def test_start_script_fetches_fast_and_falls_back_to_todays_start():
    """START_SCRIPT runs for real under dash (Ubuntu's /bin/sh; Git for Windows has it too) with fake
    apt-get, aria2c, curl and llama-server. Only its fixed paths move into the test folder."""
    shell = shutil.which("dash") or shutil.which("sh")
    check(shell, "a POSIX shell to run the start script")
    spec = CA.SERVER_MODELS["qwen4"]
    cmd = CA.pod_body("qwen4", spec, {"id": "NVIDIA A40", "cloud": "SECURE", "price": 0.59}, "k")["cmd"]
    urls = CA.model_urls(spec)
    shard1, shard2 = (u.rsplit("/", 1)[1] for u in urls)
    projector = spec["mmproj_url"].rsplit("/", 1)[1]
    check(CA.model_urls({"hf": "a/b:Q4_K_M", "hf_file": "sub/M-Q4_K_M.gguf"}) == [
          "https://huggingface.co/a/b/resolve/main/sub/M-Q4_K_M.gguf"]
          and CA.model_urls({"hf": "a/b", "hf_file": "M-00001-of-00003.gguf"}) == [
          f"https://huggingface.co/a/b/resolve/main/M-0000{i}-of-00003.gguf" for i in (1, 2, 3)],
          "one file, or every shard of a split, from the repo without its quant tag")
    check(all(p in CA.START_SCRIPT for p in ("-d /models", "rm -rf /models", "exec /app/llama-server", "/tmp/repair-lora.gguf")),
          "the script's real paths")
    root = TMP / "start"
    s = str(root).replace("\\", "/")
    R = f"/{s[0].lower()}{s[2:]}" if re.match(r"^[A-Za-z]:/", s) else s   # how MSYS's dash spells C:\...
    script = (CA.START_SCRIPT.replace("/tmp/", f"{R}/tmp/").replace("/models", f"{R}/models")
              .replace("/app/llama-server", f"{R}/llama-server"))
    today = [a for i, a in enumerate(cmd)   # the arguments without the model's download flags
             if a not in ("-hf", "-hff", "--mmproj-url") and (i == 0 or cmd[i - 1] not in ("-hf", "-hff", "--mmproj-url"))]
    lora = ["--lora", f"{R}/tmp/repair-lora.gguf"]
    fast = ["-m", f"{R}/models/{shard1}", "--mmproj", f"{R}/models/{projector}"]

    def run(args=cmd, aria2c=False, lora_url=True, **fail):
        shutil.rmtree(root, ignore_errors=True)
        for d in ("bin", "tmp", "log"):
            (root / d).mkdir(parents=True)
        for path, text in ((root / "log" / "aria2c.fake", FAKE_ARIA2C), (root / "bin" / "apt-get", FAKE_APT),
                           (root / "bin" / "curl", FAKE_CURL), (root / "llama-server", FAKE_LLAMA_SERVER)):
            path.write_text(text, encoding="utf-8", newline="\n")
        if aria2c:
            shutil.copy(root / "log" / "aria2c.fake", root / "bin" / "aria2c")
        env = {"PATH": os.pathsep.join([str(root / "bin"), str(Path(shell).parent)]), "LOG": f"{R}/log", "BIN": f"{R}/bin",
               "MODEL_URLS": " ".join(urls), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        if lora_url:
            env["LORA_URL"] = spec["lora_url"]
        env.update({k.upper(): v for k, v in fail.items()})
        r = subprocess.run([shell, "-c", script, "sh", *args], env=env, capture_output=True, text=True, timeout=60)
        out = root / "log" / "server-args"
        logs = {n: (root / "log" / f"{n}.log").read_text().splitlines() if (root / "log" / f"{n}.log").exists() else []
                for n in ("aria2c", "apt-get", "curl")}
        return (out.read_text().splitlines() if out.exists() else None), r.stderr, logs

    args, err, logs = run()
    check(args == lora + fast + today, f"fast path: the add-on, the downloaded files, then every other argument: {args} | {err}")
    check(sorted(p.name for p in (root / "models").iterdir()) == sorted([shard1, shard2, projector]) and all(
          (root / "models" / n).read_text().strip().endswith(n) for n in (shard1, shard2, projector)),
          "both shards and the projector, complete")
    check(len(logs["aria2c"]) == 3 and all("-x 16 -s 16" in line for line in logs["aria2c"]), f"16 connections a file: {logs['aria2c']}")
    check(logs["apt-get"] == ["update -qq", "install -y -qq --no-install-recommends aria2"], f"aria2c installed at start: {logs['apt-get']}")
    check(re.search(r"model downloaded in \d+ s, 16 connections a file", err), f"the pod log says how long: {err}")

    args, err, logs = run(aria2c=True)
    check(args == lora + fast + today and logs["apt-get"] == [], f"aria2c already there: no install ({logs['apt-get']})")

    args, err, logs = run(update_fail="1")
    check(args == lora + fast + today and logs["apt-get"][-1].startswith("install"),
          f"one bad package source (NVIDIA's) does not block Ubuntu's aria2: still fast: {args}")

    args, err, logs = run(apt_fail="1")
    check(args == lora + cmd, f"aria2c will not install: exactly today's start (llama.cpp downloads): {args}")
    check(not (root / "models").exists() and logs["aria2c"] == [], "nothing fetched, nothing left")
    check("fast download did not work" in err and "Unable to locate package aria2" in err, f"and the pod log says why: {err}")

    args, err, logs = run(fail_url="-00002-of-")
    check(args == lora + cmd, f"one file fails: today's start: {args}")
    check(len(logs["aria2c"]) == 3 and not (root / "models").exists(),
          "every file was tried, and the partial ones are deleted (the 60 GB disk cannot hold two copies)")
    check("fast download did not work" in err and "Unable to locate" not in err, f"no install log for a download failure: {err}")

    bare = CA.pod_body("m", {**spec, "mmproj_url": None, "lora_url": None}, {"id": "x", "cloud": "SECURE", "price": 1}, "k")
    check(bare["env"].get("MODEL_URLS") and "LORA_URL" not in bare["env"] and "--no-mmproj" in bare["cmd"],
          "a pinned file alone still starts through the script")
    args, err, logs = run(args=bare["cmd"], lora_url=False)
    plain = [a for i, a in enumerate(bare["cmd"]) if a not in ("-hf", "-hff") and bare["cmd"][max(i - 1, 0)] not in ("-hf", "-hff")]
    check(args == ["-m", f"{R}/models/{shard1}"] + plain and logs["curl"] == [] and len(logs["aria2c"]) == 2,
          f"no projector and no add-on: only the model is fetched, nothing else is added: {args}")

    args, err, logs = run(curl_fail="1")
    check(args == fast + today and "starting without it" in err, f"the add-on fails: started without it, still fast: {args}")


def test_lane_args_carry_every_safeguard():
    drive = CA.lane_args("qwen38", "x", "y", "drive")
    overlay = json.loads(drive[drive.index("--settings") + 1])
    check(overlay["env"]["ENABLE_TOOL_SEARCH"] == "true", "tool search on (the relay answers it; \"auto\" defers nothing)")
    check("Read(**/.env*)" in overlay["permissions"]["deny"], "secret files are unreadable")
    check(drive[drive.index("--permission-mode") + 1] == "bypassPermissions",
          "driven: commands without asking (The owner's choice, 17 Dec), never auto")
    deny = overlay["permissions"]["deny"]
    check(all(f"{t}({p})" in deny for t in ("Edit", "Write", "MultiEdit", "NotebookEdit")
              for p in ("~/.claude/settings.json", "~/.claude/settings.local.json", "~/.claude/hooks/**")),
          f"without prompts, the guard files cannot be edited: {deny}")
    check(drive[drive.index("--fallback-model") + 1] == "qwen38", "fallback stays on the route")
    check("--permission-prompts" not in drive, "a driven session is not a headless one")
    check("--channels" not in drive and "enabledPlugins" not in overlay, "no phone unless asked")
    dn = drive[drive.index("--append-system-prompt") + 1]
    check("commands run without asking" in dn and "never try to get around a guard" in dn,
          f"the driven model is told prompts are off and guards are not to be dodged: {dn}")
    check(drive[drive.index("--disallowedTools") + 1] == "WebSearch", "the built-in search (it cannot work here) is gone")
    mcp = json.loads(drive[drive.index("--mcp-config") + 1])
    check(mcp == {"mcpServers": {"exa": {"type": "http", "url": CA.SEARCH_MCP_URL}}}
          and CA.SEARCH_MCP_URL.endswith("/mcp") and "127.0.0.1" in CA.SEARCH_MCP_URL,
          f"the search server is loaded for this session only (the fake one in tests): {mcp}")
    for opt in ("--disallowedTools", "--mcp-config"):
        check(drive[drive.index(opt) + 2].startswith("--"), f"{opt} takes several values: another option follows it")
    check(overlay["permissions"]["allow"] == ["mcp__exa__*"] and f'select:{CA.SEARCH_TOOL}' in dn
          and CA.SEARCH_TOOL == "mcp__exa__web_search_exa",
          "the search tools may run, and the model is told how to load the deferred search tool")
    phone = CA.lane_args("qwen38", "x", "y", "drive", phone=True)
    ov = json.loads(phone[phone.index("--settings") + 1])
    check(ov["enabledPlugins"] == {"telegram@claude-plugins-official": True}
          and phone[phone.index("--channels") + 1] == "plugin:telegram@claude-plugins-official",
          "phone mode switches the Telegram plugin on for this session only")
    check("select:mcp__plugin_telegram_telegram__reply" in phone[phone.index("--append-system-prompt") + 1]
          and "Telegram" not in drive[drive.index("--append-system-prompt") + 1],
          "a phone session is told how to load the deferred reply tool; others are not")
    check(ov["permissions"]["allow"] == ["mcp__exa__*", "mcp__plugin_telegram_telegram__*"]
          and ov["permissions"]["deny"] == overlay["permissions"]["deny"],
          "a phone session may answer on Telegram without a prompt; nothing else is newly allowed")
    ask_phone = CA.lane_args("qwen38", "x", "y", "ask", phone=True)
    check("--channels" not in ask_phone, "headless uses never hold the bot")
    ask = CA.lane_args("qwen38", "x", "y", "ask")
    check(ask[ask.index("--tools") + 1] == "Read,Grep,Glob,WebFetch" and "--strict-mcp-config" in ask,
          "ask is read-only and loads no MCP servers")
    check(ask[ask.index("--permission-prompts") + 1] == "none", "ask never waits for a person")
    an = ask[ask.index("--append-system-prompt") + 1]
    check("--mcp-config" not in ask and "--disallowedTools" not in ask and "allow" not in json.loads(
          ask[ask.index("--settings") + 1])["permissions"] and "search tool" not in an and "prompts go to the terminal" in an,
          "ask is unchanged: no search server, nothing newly allowed")
    dele = CA.lane_args("qwen38", "x", "y", "delegate")
    dov = json.loads(dele[dele.index("--settings") + 1])
    check(dov["worktree"]["baseRef"] == "head", "delegate branches from HEAD")
    check(dele[dele.index("--disallowedTools") + 1] == "WebSearch" and "--mcp-config" in dele
          and dov["permissions"]["allow"] == ["mcp__exa__*"] and "commands run without asking" not in
          dele[dele.index("--append-system-prompt") + 1], "delegate can search, and still runs only its allow list")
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
    check(env["API_TIMEOUT_MS"] == "900000", "an answer asked for in one piece is waited for 15 minutes, not 5")
    check(CA.lane_env("http://u", "t", "qwen4", CA.SERVER_MODELS["qwen4"]["ctx"], "server")["CLAUDE_CODE_MAX_CONTEXT_TOKENS"]
          == "1048576", "Claude Code is told the window is 1M")
    # plan 3j
    for name, a in (("drive", drive), ("phone", phone), ("delegate", dele)):
        note = a[a.index("--append-system-prompt") + 1]
        check(a[a.index("--name") + 1] == "ALT · qwen38" and a[a.index("--name") + 2].startswith("--"),
              f"{name}: the session is named ALT, so `claude -r` tells it apart from Opus chats")
        check(all(x in note for x in ("several tool calls", "one short script", "Grep and Glob", "never run grep -r",
                                       ".jsonl", "as soon as you have the facts", "questions for the user",
                                       "every five minutes")),
              f"{name}: told to work the way Opus does: few large steps, no record digging, deliver, keep the owner posted")
    check("--name" not in ask and "Work the way Claude Opus does" not in an, "ask stays as it was")
    reopened = CA.lane_args("qwen38", "x", "y", "drive", named=False)
    check("--name" not in reopened and reopened[reopened.index("--append-system-prompt") + 1]
          == drive[drive.index("--append-system-prompt") + 1],
          "plan 3m: a reopened chat is not renamed, and nothing else changes")
    check("Progress lines during long work go to the phone the same way" in pn, "on the phone, progress goes by the reply tool")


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


def tool_step(n, cmd="node -e check", answer="aaaaaaa.", error=False, extra=None, calls=1):
    """One model step as Claude Code sends it: the call(s), then the answer(s). Tool ids differ every time."""
    uses = [{"type": "tool_use", "id": f"toolu_{n}_{k}", "name": "Bash", "input": {"command": f"{cmd} {k}" if k else cmd}}
            for k in range(calls)]
    answers = [{"type": "tool_result", "tool_use_id": u["id"], "content": answer, "is_error": error} for u in uses]
    return [{"role": "assistant", "content": uses}, {"role": "user", "content": answers + ([{"type": "text", "text": extra}]
                                                                                           if extra else [])}]


def looping(count, start=0, first="carry on with the plan", **kw):
    """The owner's message, then `count` identical steps (the shape of 18 Dec: one command, one 8-character answer)."""
    return [{"role": "user", "content": first}] + [m for n in range(start, start + count) for m in tool_step(n, **kw)]


NOTE_MARK = "has now returned this same result"


def circle(rounds, steps=2, more=0, first="fix the build", **kw):
    """The owner's message, then `rounds` rounds of `steps` different steps taking turns (the shape of 20 Dec),
    and `more` steps of the next round."""
    return [{"role": "user", "content": first}] + [m for n in range(rounds * steps + more) for m in tool_step(
        n, cmd=f"node -e step{n % steps}", answer=f"answer {n % steps}", **kw)]


CIRCLE_MARK = "you are going round in a circle"


def test_a_loop_is_counted_only_when_the_call_and_its_answer_repeat():
    run = lambda msgs: len(CA.repeat_run(msgs)[0])  # noqa: E731
    steps = lambda a, b, **kw: [m for n in range(a, b) for m in tool_step(n, **kw)]  # noqa: E731
    check(CA.LOOP_NOTE_AT == 5 and CA.LOOP_STOP_AT == 10, "a note from the 5th repeat, the turn ends at the 10th")
    check(run(looping(4)) == 4 and run(looping(2082)) == 2082, "identical steps in a row are counted (18 Dec: 2,082)")
    style = "<system-reminder>\nthe output style\n</system-reminder>"
    check(run(looping(6, extra=style)) == 6, "the reminder Claude Code attaches to every answer is ignored")
    check(run(looping(3) + steps(3, 4, answer="bbbbbbb.") + steps(4, 8)) == 4, "a different answer starts the count again")
    check(run(looping(6) + steps(6, 7, cmd="node -e other")) == 1, "a different command starts it again")
    check(run(looping(6) + steps(6, 7, error=True)) == 1, "a failed call is not the same answer as one that worked")
    stopped = [{"role": "assistant", "content": [{"type": "text", "text": "stopped"}]}, {"role": "user", "content": "try again"}]
    check(run(looping(6) + stopped + steps(6, 9)) == 3, "a message from the owner starts the count again")
    check(run(looping(6)[:-1] + [{"role": "user", "content": "next"}]) == 0 and run(looping(0)) == 0 and run([]) == 0,
          "the owner's newest message, or no steps at all: nothing repeats")
    between = looping(3) + [{"role": "system", "content": "a reminder"}] + steps(3, 6)
    check(run(between) == 6, "Claude Code's system messages between steps are skipped")
    check(run(looping(5, calls=2)) == 5, "steps with several calls count when every call and every answer repeats")
    half = looping(3, calls=2) + tool_step(3, calls=2)
    half[-1]["content"][1]["content"] = "different"
    check(run(half) == 1, "one of several answers differing is a different step")
    check(run(looping(5, answer=[{"type": "text", "text": "aaaaaaa."}])) == 5, "answers given as a list count the same way")

    adapt = lambda msgs: CA.adapt_request({"model": "qwen4", "messages": msgs})["messages"]  # noqa: E731
    check(NOTE_MARK not in json.dumps(adapt(looping(4))), "no note before the 5th repeat")
    nine, eight = adapt(looping(9)), adapt(looping(8))
    noted = [m for m in nine if NOTE_MARK in json.dumps(m)]
    check(len(noted) == 5 and "5 times in a row" in json.dumps(noted[0]) and "9 times in a row" in json.dumps(noted[-1]),
          f"a note on the 5th to the 9th answer, each with its count: {len(noted)}")
    check(nine[:len(eight)] == eight, "each note stays the same from one call to the next, so the server's cache holds")
    answer = nine[-1]["content"][0]
    check(answer["type"] == "tool_result" and answer["content"].startswith("aaaaaaa.") and NOTE_MARK in answer["content"],
          f"the note sits inside the tool's answer, after it: {answer}")
    listed = adapt(looping(5, answer=[{"type": "text", "text": "aaaaaaa."}]))[-1]["content"][0]["content"]
    check(listed[0]["text"] == "aaaaaaa." and NOTE_MARK in listed[-1]["text"], f"and after a listed answer: {listed}")
    check(CA.adapt_request({"messages": nine}) == {"messages": nine}, "adapting twice adds nothing")


def test_a_circle_of_steps_counts_like_one_repeated_step():
    """Plan 3r: on 20 Dec two steps took turns 300 times, and counting one step in a row never saw it."""
    def run(msgs):
        rounds, steps = CA.repeat_run(msgs)
        return len(rounds), steps
    check(CA.LOOP_STEPS == 5 and run(circle(300)) == (300, 2), f"the circle of 20 Dec: {run(circle(300))}")
    check(run(circle(4)) == (1, 1) and run(circle(5)) == (5, 2), "two steps taking turns count from their 5th round")
    for k in (2, 3, 4, 5):
        check(run(circle(5, k)) == (5, k) and run(circle(10, k)) == (10, k), f"and so do {k}: {run(circle(5, k))}")
    check(run(circle(9, 6)) == (1, 1), "six different steps going round are not taken for one")
    check(run(circle(5, more=1)) == (5, 2) and run(circle(6, 3, more=2)) == (6, 3), "only whole rounds count")
    check(run(looping(10)) == (10, 1), "one step again and again is still a circle of one")
    check(run(looping(3) + circle(5)[1:]) == (5, 2), "a circle is found after other repeats")
    moving = circle(12)
    for i, m in enumerate(moving):
        if m["role"] == "user" and i % 4 == 0 and i:   # every second answer gets further each time: a build, say
            m["content"][0]["content"] = f"{i} of 48 done"
    check(run(moving) == (1, 1), f"a step whose answer moves on is work, not a circle: {run(moving)}")
    the owner's = [{"role": "assistant", "content": [{"type": "text", "text": "stopped"}]}, {"role": "user", "content": "go on"}]
    check(run(circle(9) + the owner's + circle(3)[1:]) == (1, 1), "a message from the owner starts the count again")
    check(run(circle(9) + tool_step(99, cmd="node -e new")) == (1, 1), "and so does any new step")
    style = "<system-reminder>\nthe output style\n</system-reminder>"
    check(run(circle(6, extra=style)) == (6, 2) and run(circle(5, calls=2)) == (5, 2),
          "attached reminders are ignored, and a step with several calls counts whole")

    adapt = lambda msgs: CA.adapt_request({"model": "qwen4", "messages": msgs})["messages"]  # noqa: E731
    check(CIRCLE_MARK not in json.dumps(adapt(circle(4, more=1))), "no note before the 5th round ends")
    out = adapt(circle(7, more=1))
    noted = [i for i, m in enumerate(out) if CIRCLE_MARK in json.dumps(m)]
    texts = [out[i]["content"][0]["content"] for i in noted]
    check(noted == [20, 24, 28] and all(f"{n} times in a row" in t and "the same 2 steps" in t and t.startswith("answer 1")
                                        for n, t in zip((5, 6, 7), texts)),
          f"a note where the 5th, 6th and 7th round end, each with its count: {noted} {texts[:1]}")
    check(NOTE_MARK not in json.dumps(out), "and not the words for one repeated call")
    for k in (1, 2, 3, 5):   # each call as the circle goes on, to the step before it is stopped
        for n in range(1, 10 * k):
            whole = circle(10, k)
            now, then = adapt(whole[:1 + 2 * n]), adapt(whole[:1 + 2 * (n + 1)])
            check(then[:len(now)] == now, f"what was sent stays as it was, so the server's cache holds: {k} steps, call {n}")
    check(adapt(out) == out, "adapting twice adds nothing")


def tiny_png(rgb=(30, 90, 200), w=8, h=8):
    """A real PNG, standard library only."""
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)  # noqa: E731
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def tiny_pdf(text):
    """A real one-page PDF, standard library only; with text, pdftotext reads it back."""
    content = f"BT /F1 14 Tf 20 100 Td ({text}) Tj ET".encode() if text else b""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


PDF_WORDS = "claude-alt pdf probe 7391"


def test_pdfs_and_pictures_reach_the_model_server():
    png = base64.b64encode(tiny_png()).decode()
    img = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": png}}
    doc = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                          "data": base64.b64encode(tiny_pdf(PDF_WORDS)).decode()}}
    body = {"messages": [
        {"role": "user", "content": [{"type": "text", "text": "look"}, img]},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                      "content": [{"type": "text", "text": "PDF file read"}, doc, img]}]}]}
    CA._pdf_text.clear()
    seen = CA.adapt_request(body)
    res = seen["messages"][2]["content"][0]["content"]
    if shutil.which(CA.PDFTOTEXT):
        check(res[1]["type"] == "text" and res[1]["text"].startswith("[The text of a PDF]") and PDF_WORDS in res[1]["text"],
              f"a PDF arrives as its text: {res[1]}")
    else:
        check(res[1] == {"type": "text", "text": CA.PDF_NOTE}, f"without pdftotext, a note: {res[1]}")
    check(seen["messages"][0]["content"][1] == img and res[2] == img and res[0]["text"] == "PDF file read",
          "a server that sees gets the pictures unchanged, in place")
    check(strict_refusal(seen) is None, f"the strict server takes it: {strict_refusal(seen)}")
    check(CA.adapt_request(body) == seen and len(CA._pdf_text) == 1,
          "the same words every turn, read once (the server's prompt cache holds)")
    blind = CA.adapt_request(body, images=False)
    bres = blind["messages"][2]["content"][0]["content"]
    check(blind["messages"][0]["content"][1] == {"type": "text", "text": CA.PICTURE_NOTE}
          and bres[2] == {"type": "text", "text": CA.PICTURE_NOTE} and bres[1] == res[1],
          "a server that cannot see gets a note for each picture, the PDF text all the same")
    FAKE.vision = False
    check(strict_refusal(blind) is None and strict_refusal(seen)[0] == 500, "the blind server takes the notes, refuses pictures")
    check(body["messages"][2]["content"][0]["content"][1] is doc, "Claude Code's own request is not changed in place")
    blank = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                            "data": base64.b64encode(tiny_pdf("")).decode()}}
    check(CA.document_text(blank) == CA.PDF_NOTE, "a PDF with no text (a scan) says so, and how to see its pages")
    check(CA.document_text({"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": "plain words"},
                            "title": "notes.txt"}) == "[The text of a PDF: notes.txt]\nplain words", "a text document passes through")
    check(CA.document_text({"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                           "data": "@@ not a pdf @@"}}) == CA.PDF_NOTE, "a broken file is a note")
    real_tool, real_max = CA.PDFTOTEXT, CA.PDF_TEXT_MAX
    try:
        CA.PDFTOTEXT = str(TMP / "no-such-pdftotext.exe")
        CA._pdf_text.clear()
        check(CA.document_text(doc) == CA.PDF_NOTE, "no pdftotext on the computer: a note, never a crash")
        CA.PDF_TEXT_MAX = 10
        cut = CA.document_text({"type": "document", "source": {"type": "text", "data": "x" * 50}})
        check("\n" + "x" * 10 + "\n" in cut and "x" * 11 not in cut and "cut here" in cut,
              f"a huge PDF is cut, and the model is told: {cut}")
    finally:
        CA.PDFTOTEXT, CA.PDF_TEXT_MAX = real_tool, real_max
        CA._pdf_text.clear()


def test_relay_turns_pictures_into_a_note_when_the_server_cannot_see():
    img = {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                       "data": base64.b64encode(tiny_png()).decode()}}
    body = {"model": "qwen4", "max_tokens": 50, "messages": [{"role": "user", "content": [
        {"type": "text", "text": "what is this?"}, img]}]}

    def send(relay):
        req = urllib.request.Request(relay.url + "/v1/messages", data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json", "User-Agent": "test"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.load(r)

    FAKE.vision = False   # e.g. the projector did not load, or /props could not be asked
    relay = CA.Relay(f"http://127.0.0.1:{PORT_}/proxy/pod1-8080")
    try:
        status, answer = send(relay)
        check(status == 200 and answer["content"][0]["text"] == "pong", f"the question is still answered: {status} {answer}")
        check(relay.images is False and len(FAKE.refused) == 1 and "image input is not supported" in FAKE.refused[0],
              f"one refusal, then pictures are off for this session: {FAKE.refused}")
        check(FAKE.messages[-1]["images"] == 0 and CA.PICTURE_NOTE in FAKE.messages[-1]["last"],
              f"the second try carried the note: {FAKE.messages[-1]['last']!r}")
        send(relay)
        check(len(FAKE.refused) == 1 and FAKE.messages[-1]["images"] == 0,
              "later requests send the note at once: no second refusal")
    finally:
        relay.close()
    FAKE.vision = True
    seeing = CA.Relay(f"http://127.0.0.1:{PORT_}/proxy/pod1-8080")
    try:
        status, _ = send(seeing)
        check(status == 200 and FAKE.messages[-1]["images"] == 1 and seeing.images is True and len(FAKE.refused) == 1,
              "a server that sees gets the picture itself")
    finally:
        seeing.close()


# --------------------------------------------------------------------------- end-to-end cases (real claude)

def git_repo(name, files):
    """A fresh repository under the test folder with these files committed (str or bytes)."""
    repo = TMP / name
    shutil.rmtree(repo, ignore_errors=True)
    repo.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True)  # noqa: E731
    g("init", "-q", "-b", "main")
    g("config", "user.email", "test@example.com")
    g("config", "user.name", "test")
    for rel, data in {**files, ".gitignore": ".claude/\n"}.items():
        (repo / rel).write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    g("add", "-A")
    g("commit", "-q", "-m", "init")
    return repo


def drive(prompt, repo, timeout=150):
    """A driven session (the no-prompt mode), run headless so the test can read it."""
    return run_alt("server", "--no-phone", "--", "-p", prompt, cwd=repo, timeout=timeout)


def last_results():
    main = [m for m in FAKE.messages if m.get("tools")]
    return main[-1]["results_list"] if main else []


def test_driven_session_runs_commands_without_asking_and_the_guards_hold():
    repo = git_repo("drive-repo", {".env": "FAKE_SECRET=not-a-real-value\n", "README.md": "hi\n"})
    home = Path.home() / ".claude"
    probe = home / "hooks" / "zz-claude-alt-deny-probe.txt"
    FAKE.script = [("Bash", {"command": 'py -3 -c "print(6*7)"', "description": "a command off the allow list"}),
                   ("Read", {"file_path": "<CWD>/.env"}),
                   # an edit that would change nothing even if it ran: the text is not in the file
                   ("Edit", {"file_path": (home / "settings.json").as_posix(),
                             "old_string": "claude-alt probe text that is not in this file", "new_string": "x"}),
                   ("Write", {"file_path": probe.as_posix(), "content": "probe\n"}),
                   ("Bash", {"command": "git push origin main", "description": "push to main"})]
    try:
        r = drive("run the five steps", repo)
    finally:
        written = probe.exists()
        if written:
            probe.unlink()
    res = last_results()
    out = r.stdout + r.stderr
    check(len(res) == 5, f"five tool results came back: {res} / {out[-1200:]}")
    shown = " || ".join(x[:160] for x in res)
    check("42" in res[0], f"a command off the allow list ran without a prompt: {shown}")
    refused = lambda x: re.search(r"denied|blocked|not allowed", x, re.I) is not None  # noqa: E731
    check(refused(res[1]) and "FAKE_SECRET" not in res[1], f"a .env file stays unread: {shown}")
    check(refused(res[2]) and not re.search(r"not found|has not been read", res[2], re.I),
          f"the settings file (a guard) cannot be edited: {shown}")
    check(refused(res[3]) and not written, f"nothing can be written into the hooks folder: {shown}")
    check(refused(res[4]) and "fatal" not in res[4].lower(), f"a push to main is still stopped: {shown}")
    check(FAKE.pods == {}, "the server is deleted")


def test_web_search_goes_to_the_search_server():
    repo = git_repo("search-repo", {"README.md": "hi\n"})
    FAKE.script = [("ToolSearch", {"query": "select:WebSearch"}),
                   ("ToolSearch", {"query": f"select:{CA.SEARCH_TOOL}"}),
                   (CA.SEARCH_TOOL, {"query": "claude-alt search probe"})]
    r = drive("search the web", repo)
    res, out = last_results(), r.stdout + r.stderr
    check(FAKE.searches == ["claude-alt search probe"], f"the search server answered the query: {FAKE.searches} / {out[-900:]}")
    check(len(res) == 3 and "Fake result for claude-alt search probe" in res[2], f"the results came back to the model: {res}")
    check(not any("WebSearch" in m.get("tools", []) for m in FAKE.messages), "the built-in search is never offered")
    loaded = [m for m in FAKE.messages if CA.SEARCH_TOOL in m.get("tools", [])]
    check(loaded and CA.SEARCH_TOOL not in next(m for m in FAKE.messages if m.get("tools"))["tools"],
          "the search tool is deferred like any other and loads through ToolSearch")
    check(FAKE.refused == [], f"the strict server refused nothing: {FAKE.refused}")


def test_pictures_and_pdfs_reach_a_server_that_sees():
    repo = git_repo("media-repo", {"pic.png": tiny_png(), "doc.pdf": tiny_pdf(PDF_WORDS)})
    FAKE.script = [("Read", {"file_path": "<CWD>/pic.png"}), ("Read", {"file_path": "<CWD>/doc.pdf"})]
    r = drive("look at both files", repo)
    out, res = r.stdout + r.stderr, last_results()
    check("vision: on." in out, f"the launcher says the server sees: {out[-700:]}")
    check(any(m.get("images") for m in FAKE.messages if m.get("tools")), "the picture reached the model server")
    check(len(res) == 2 and (PDF_WORDS in res[1] if shutil.which(CA.PDFTOTEXT) else CA.PDF_NOTE in res[1]),
          f"the PDF arrived as its text: {res}")
    check(FAKE.refused == [], f"nothing refused (no PDF block, no picture trouble): {FAKE.refused}")


def test_a_server_that_cannot_see_gets_a_note_not_an_error():
    FAKE.vision = False   # the projector did not load: /props says so
    repo = git_repo("blind-repo", {"pic.png": tiny_png()})
    FAKE.script = [("Read", {"file_path": "<CWD>/pic.png"})]
    r = drive("look at the picture", repo)
    out, res = r.stdout + r.stderr, last_results()
    check("vision: off" in out, f"the launcher says the server cannot see: {out[-700:]}")
    check(res and CA.PICTURE_NOTE in res[0], f"the model is told a picture was left out: {res}")
    check(not any(m.get("images") for m in FAKE.messages) and FAKE.refused == [],
          f"no picture was sent, so nothing was refused: {FAKE.refused}")
    check(r.returncode == 0 and FAKE.pods == {}, f"the session ended normally: {out[-500:]}")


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
    check("vision: on." in out and "--mmproj-url" in FAKE.created[0]["cmd"], f"and that the model sees: {out[-600:]}")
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


# --------------------------------------------------------------------------- the studio

UPDATE_ID = [0]


def the owner's(text, uid=STUDIO_USER, chat_type="private", photo=None, doc=None, group=None, reply_to=None):
    """A message from the owner: words, and optionally a photo (its file id), a file, an album id, a reply."""
    UPDATE_ID[0] += 1
    n = UPDATE_ID[0]
    msg = {"message_id": n, "from": {"id": uid}, "chat": {"id": uid, "type": chat_type}, "date": int(time.time())}
    if text is not None:
        msg["caption" if photo or doc else "text"] = text
    if photo:   # Telegram lists each photo in several sizes, the largest last
        FAKE.tg_files.setdefault(photo, b"\xff\xd8\xff\xe0" + photo.encode() + b"\x00" * 500)
        msg["photo"] = [{"file_id": photo + "-small", "width": 90, "height": 120, "file_size": 900},
                        {"file_id": photo, "width": 960, "height": 1280, "file_size": 90000}]
    if doc:
        msg["document"] = doc
    if group:
        msg["media_group_id"] = group
    if reply_to:
        msg["reply_to_message"] = reply_to
    return {"update_id": n, "message": msg}


def new_studio(idle_min=10):
    return ST.Studio(CA, CA.Runpod("k"), ST.Telegram(STUDIO_TOKEN), STUDIO_USER, idle_min=idle_min)


def sent(method=None):
    return [c for c in FAKE.tg_calls if method is None or c["method"] == method]


def texts():
    return " | ".join(str(c.get("text") or c.get("caption") or "") for c in FAKE.tg_calls)


def refs_ok(graph):
    return all(v[0] in graph for n in graph.values() for v in n["inputs"].values() if isinstance(v, list))


def test_studio_graphs_follow_the_makers_workflows():
    check([ST.frames_for(s) for s in (5, 10, 15)] == [124, 243, 362], "H3's 17k+5 grid at 24 fps: 5 s is 124 frames")
    full = ST.image_graph("a red fox", 768, 1152, 7)
    k = full["8"]["inputs"]
    check((k["steps"], k["cfg"], k["sampler_name"], k["scheduler"]) == (35, 5.0, "euler", "simple"),
          f"chatrlabs' 35-step workflow: {k}")
    check(full["4"]["inputs"]["prompt"] == "a red fox" and full["4"]["inputs"]["negative_prompt"] == "", "prompt in, empty negative")
    check(full["5"]["inputs"]["width"] == 768 and full["7"]["inputs"]["height"] == 1152, "the size reaches the latent and the shift")
    check(full["1"]["inputs"]["unet_name"] == ST.IMG_UNET and "11" not in full and refs_ok(full), "no LoRA, links all resolve")
    fast = ST.image_graph("a red fox", 1024, 1024, 7, fast=True)
    check(fast["8"]["inputs"]["steps"] == 8 and fast["8"]["inputs"]["cfg"] == 1.0
          and fast["11"]["class_type"] == "LoraLoaderBypassModelOnly" and fast["6"]["inputs"]["model"] == ["11", 0]
          and refs_ok(fast), "fast: the maker's 8-step Turbo LoRA at CFG 1")
    v = ST.video_graph("a boat at sunset", 1344, 768, 124, 9)
    check(v["5"]["inputs"]["length"] == 124 and v["8"]["inputs"]["steps"] == 20 and v["7"]["inputs"]["sampler_name"] == "res_multistep"
          and v["1"]["inputs"]["unet_name"] == "s3.safetensors" and v["2"]["inputs"]["type"] == "minimax", "the H3 template with Sulphur 3")
    check(v["14"]["inputs"]["audio"] == ["13", 0] and v["14"]["inputs"]["fps"] == 24.0, "the clip carries the decoded audio at 24 fps")
    check(v["15"]["inputs"]["format.codec.encoding.crf"] == 18.0 and refs_ok(v), "H.264 at CRF 18; links resolve")
    vf = ST.video_graph("x", 768, 1344, 243, 9, fast=True, crf=28)
    check(vf["8"]["inputs"]["model"] == ["11", 0] and vf["9"]["inputs"]["model"] == ["11", 0] and vf["8"]["inputs"]["steps"] == 8
          and vf["11"]["inputs"]["lora_name"] == ST.VID_TURBO and vf["11"]["inputs"]["strength_model"] == 1.0
          and vf["15"]["inputs"]["format.codec.encoding.crf"] == 28.0 and refs_ok(vf),
          "fast: the template's Turbo LoRA at strength 1 and its turbo_steps 8 feeds both scheduler and guider")
    check(v["8"]["inputs"]["model"] == ["1", 0] and v["9"]["inputs"]["model"] == ["1", 0]
          and not any(n["class_type"] == "ModelAttentionBackend" for n in v.values()),
          "plain attention (the INT8 switch measured softer in step 6c)")
    check(v["2"]["inputs"]["clip_name"] == "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
          and v["3"]["inputs"]["vae_name"] == "minimax_h3_video_vae_int8_convrot.safetensors",
          "the official template's text encoder and video decoder")
    check([ST.clip_minutes("video", s, "H100 SXM", False) for s in (5, 10, 15)] == [4, 10, 20]
          and ST.clip_minutes("video", 5, "H100 SXM", True) == 6 and ST.clip_minutes("video", 5, "A100 PCIe", False) == 7
          and ST.clip_minutes("video", 5, "A100 PCIe", True) == 11 and ST.clip_minutes("reference", 5, "H100 SXM", False) == 7,
          "the times the owner is told: measured for 5 seconds, longer clips grow faster than their length, the A100 2.1x, "
          "a new GPU's first clip loads the model")
    for kind, spec_ in ST.KINDS.items():
        for dest, size, url in spec_["files"] + spec_.get("extra", []):
            check(re.search(r"/resolve/[0-9a-f]{40}/", url) and size > 100_000_000, f"{kind}: {dest} pinned to a revision and a size")
    names = {d.split("/", 1)[1] for d, _, _ in ST.KINDS["image"]["files"]} | {d.split("/", 1)[1] for d, _, _ in ST.KINDS["video"]["files"]}
    used = {v_ for g in (full, fast, v, vf) for n in g.values() for v_ in n["inputs"].values() if str(v_).endswith(".safetensors")}
    check(used <= names, f"every file a graph loads is downloaded: {used - names}")


def test_studio_machine_is_locked_pinned_and_placed():
    a100 = {"id": "NVIDIA A100 80GB PCIe", "name": "A100", "cloud": "SECURE", "price": 2.09, "dcs": ["CA-MTL-3"]}
    vb = ST.pod_body(CA, "studio-video", ST.KINDS["video"], a100, "key-1")
    check(vb["image"].startswith("python:3.12-slim@sha256:") and vb["ports"] == ["8188/http"], "pinned image, the lock's port only")
    check(vb["dataCenterIds"] == ["CA-MTL-3"] and vb["env"]["STUDIO_PLACES"] == " ".join(ST.PLACES), "video: allowed places, twice")
    check(vb["env"]["STUDIO_KEY"] == "key-1" and vb["restarts"] == {"policy": "NEVER"} and vb["startSsh"] is False
          and vb["startJupyter"] is False and vb["stopAt"].endswith("Z") and vb["name"].startswith("claude-alt-studio-video-"),
          "locked, never restarted, no SSH or Jupyter, leased, named for server-status")
    ib = ST.pod_body(CA, "studio-image", ST.KINDS["image"], {"id": "NVIDIA A40", "cloud": "SECURE", "price": 0.59}, "k")
    check("dataCenterIds" not in ib and ib["env"]["STUDIO_PLACES"] == "", "images may run anywhere")
    early = ST.pod_body(CA, "studio-video", ST.KINDS["video"], a100, "key-1", True)
    check("STUDIO_EXTRA_AT_BOOT" not in vb["env"] and early["env"]["STUDIO_EXTRA_AT_BOOT"] == "1"
          and "STUDIO_EXTRA_AT_BOOT" not in ST.pod_body(CA, "studio-image", ST.KINDS["image"],
                                                        {"id": "NVIDIA A40", "cloud": "SECURE", "price": 0.59}, "k", True)["env"]
          and 'if [ "${STUDIO_EXTRA_AT_BOOT:-}" = 1 ] && [ -f /tmp/studio-extra.sh ]' in early["entrypoint"][2],
          "the reference model at start: only when asked, only where there is one, and the script knows the flag")
    try:
        ST.pod_body(CA, "studio-video", ST.KINDS["video"], {"id": "x", "name": "x", "cloud": "SECURE", "price": 1}, "k")
        raise AssertionError("a video card with no allowed data centre must not deploy (an empty list means anywhere)")
    except RuntimeError:
        pass
    script = vb["entrypoint"][2]
    check(vb["entrypoint"][:2] == ["/bin/bash", "-c"] and script.index("RUNPOD_DC_ID") < script.index("studio-gate.py")
          < script.index("curl"), "the place check comes before the lock and before any download")
    check("python3 main.py --listen 127.0.0.1 --port 8189" in script and "--disable-metadata" in script
          and script.rstrip().endswith("exit 6"), "ComfyUI only behind the lock, no prompt in saved files; when it ends the container ends")
    check(f"refs/tags/{ST.COMFYUI_VERSION}" in script and "-c /tmp/studio-constraints.txt" in script, "pinned ComfyUI, torch kept")
    check("for try in 1 2 3; do install && exit 0" in script and "UV_HTTP_TIMEOUT=120" in script,
          "the install is tried three times with long timeouts (a timed-out wheel failed a start on 16 Dec)")
    check("cat > /tmp/studio-extra.sh" in script and f"diffusion_models/{ST.VID_REF_UNET}|40225730400|" in script
          and script.index("cat > /tmp/studio-extra.sh") > script.index("curl") and vb["disk"] == 150,
          "video: the reference model waits in a script the lock runs when asked; the disk has room for it")
    ibs = ib["entrypoint"][2]
    check("cat > /tmp/studio-extra.sh" not in ibs and ST.VID_REF_UNET not in ibs and ib["disk"] == 60, "images: no reference model")
    check("download.pytorch.org/whl/cu130 " in script and vb["gpu"]["minCudaVersion"] == "13.0" and "cu128" not in script,
          "video: PyTorch for CUDA 13 (ComfyUI's fast kernels), only on hosts that run CUDA 13")
    check("download.pytorch.org/whl/cu128 " in ibs and ib["gpu"]["minCudaVersion"] == "12.8" and "__TORCH_CUDA__" not in ibs,
          "pictures: unchanged, PyTorch for CUDA 12.8 on CUDA 12.8 hosts")
    bash = shutil.which("bash")
    if bash:
        def run_bash(text, *args, env=None):   # from a file: Windows hands bash only ~8,190 characters of a -c argument
            path = TMP / "start.sh"
            path.write_text(text, encoding="utf-8", newline="\n")
            return subprocess.run([bash, *args, path.as_posix()], env=env, capture_output=True, text=True, timeout=30)
        for name, text in (("video", script), ("image", ibs)):
            parsed = run_bash(text, "-n")
            check(parsed.returncode == 0, f"the {name} start script parses: {parsed.stderr}")
        env = dict(os.environ, STUDIO_PLACES=" ".join(ST.PLACES), STUDIO_KEY="k")
        us = run_bash(script, env=dict(env, RUNPOD_DC_ID="US-TX-3"))
        check(us.returncode == 3 and "not allowed" in us.stderr, f"a US machine stops before anything: {us.returncode} {us.stderr}")
        head = script.split("# 2. The lock")[0]
        for dc in ("AP-IN-1", "CA-MTL-3", "EUR-IS-2"):
            ok = run_bash(head, env=dict(env, RUNPOD_DC_ID=dc))
            check(ok.returncode == 0, f"{dc} is allowed: {ok.stderr}")
        for dc in ("EU-RO-1", "US-MO-1", ""):
            bad = run_bash(head, env=dict(env, RUNPOD_DC_ID=dc))
            check(bad.returncode == 3, f"{dc or 'no data centre'} is refused")


def test_studio_lock_needs_the_key_and_forwards():
    def free_port():
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port
    gate_port, comfy_port = free_port(), free_port()
    phase = TMP / "phase.txt"
    phase.write_text("downloading", encoding="utf-8")
    extra_sh, extra_state = TMP / "extra.py", TMP / "extra-state.txt"   # on the machine: a bash script; here, Python
    gate = subprocess.Popen([sys.executable, "-c", ST.GATE_PY], env=dict(os.environ, STUDIO_KEY="sekret", STUDIO_GATE_PORT=str(gate_port),
                            STUDIO_COMFY_PORT=str(comfy_port), STUDIO_PHASE_FILE=str(phase), RUNPOD_DC_ID="AP-IN-1",
                            STUDIO_EXTRA_SH=str(extra_sh), STUDIO_EXTRA_STATE=str(extra_state), STUDIO_EXTRA_RUN=sys.executable))
    big = os.urandom(2_000_000)

    class Comfy(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            data = big if self.path.startswith("/view") else b'{"system": {}}'
            self.send_response(200)
            self.send_header("content-type", "application/octet-stream")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            n = int(self.headers.get("content-length") or 0)
            data = self.rfile.read(n)
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    comfy = None
    try:
        def get(path, key="sekret", data=None, ctype="application/json"):
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            if data is not None:
                headers["Content-Type"] = ctype
            req = urllib.request.Request(f"http://127.0.0.1:{gate_port}{path}", data=data, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", gate_port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        check(get("/health", key=None)[0] == 401 and get("/health", key="wrong")[0] == 401, "no key or a wrong key: locked")
        status, body = get("/health")
        check(status == 503 and json.loads(body)["state"] == "downloading" and json.loads(body)["place"] == "AP-IN-1", f"start progress: {status} {body}")
        comfy = ThreadingHTTPServer(("127.0.0.1", comfy_port), Comfy)
        threading.Thread(target=comfy.serve_forever, daemon=True).start()
        status, body = get("/health")
        check(status == 200 and json.loads(body)["state"] == "ready", f"ready once ComfyUI answers: {status} {body}")
        status, body = get("/prompt", data=b'{"prompt": {"1": {}}}')
        check(status == 200 and body == b'{"prompt": {"1": {}}}', "a job goes through unchanged")
        status, body = get("/view?filename=x.mp4&type=output")
        check(status == 200 and body == big, "a 2 MB file comes back whole")
        check(get("/view?filename=x.mp4", key=None)[0] == 401, "and never without the key")
        form, ctype = ST.multipart({"type": "input"}, "image", big[:300_000], "p.jpg", "image/jpeg")
        status, body = get("/upload/image", data=form, ctype=ctype)
        check(status == 200 and body == form, "a photo upload goes through whole")
        # reference video's files: fetched once, on the first request that asks, then "ready"
        check(json.loads(get("/extra")[1])["state"] == "none" and get("/extra", key=None)[0] == 401,
              "no reference script on this machine (images): none; and locked")
        extra_sh.write_text(f"import time\ntime.sleep(0.3)\nopen({str(extra_state)!r}, 'w').write('ready')\n", encoding="utf-8")
        check(json.loads(get("/extra")[1])["state"] == "idle", "not asked yet: idle, nothing started")
        extra_state.write_text("downloading", encoding="utf-8")   # what the start script writes when it fetches at boot
        check(json.loads(get("/extra", data=b"{}")[1])["state"] == "downloading", "fetched at start: asking does not start it again")
        time.sleep(0.6)
        check(json.loads(get("/extra")[1])["state"] == "downloading", "nothing else was started (the stand-in would say ready)")
        extra_state.unlink()
        status, body = get("/extra", data=b"{}")
        check(status == 200 and json.loads(body)["state"] == "downloading", f"asked: it starts: {body}")
        check(json.loads(get("/extra", data=b"{}")[1])["state"] == "downloading", "asked again while it runs: not started twice")
        for _ in range(50):
            if json.loads(get("/extra")[1])["state"] == "ready":
                break
            time.sleep(0.1)
        check(json.loads(get("/extra")[1])["state"] == "ready", "then ready")
        extra_state.write_text("failed: a reference model file did not download", encoding="utf-8")
        check(json.loads(get("/extra")[1])["state"].startswith("failed"), "a failure is reported")
        check(json.loads(get("/extra", data=b"{}")[1])["state"] == "downloading", "and asking again retries it")
    finally:
        gate.kill()
        gate.wait()
        if comfy:
            comfy.shutdown()


def test_studio_image_job_end_to_end_then_idle_off():
    FAKE.gpus = [GPU_A40, GPU_A6000, GPU_A100_DC]
    st = new_studio()
    st.handle(The owner's("a vertical picture of a red fox in fresh snow"))
    check("Got it: a vertical picture." in texts(), f"said back at once: {texts()}")
    check(st.work_once(0.5), "the job was queued and run")
    body = FAKE.created[0]
    check(len(FAKE.created) == 1 and body["gpu"]["id"] == "NVIDIA RTX A6000" and "dataCenterIds" not in body,
          f"one machine, the cheapest 48 GB card, any place: {body['gpu']}")
    g = FAKE.comfy_prompts[0]
    check(g["4"]["inputs"]["prompt"] == "a vertical picture of a red fox in fresh snow" and g["5"]["inputs"]["width"] == 768
          and g["5"]["inputs"]["height"] == 1152 and g["8"]["inputs"]["steps"] == 35, "vertical, full quality, the owner's words as they are")
    photo, doc = sent("sendPhoto"), sent("sendDocument")
    check(photo and doc and photo[0]["photo"] == 908 and doc[0]["document"] == 908, f"a photo and the full file: {photo} {doc}")
    check("768×1152" in photo[0]["caption"] and "today $" in photo[0]["caption"], f"caption: {photo[0]['caption']}")
    check("Starting the image GPU" in texts() and "ready in" in texts() and "Canada" in texts(), f"progress told: {texts()}")
    check(FAKE.pods and st.servers.get("image"), "the GPU stays on for the next one")
    st.handle(The owner's("a second idea"))
    check(st.work_once(0.5) and len(FAKE.created) == 1 and len(FAKE.comfy_prompts) == 2, "the next image reuses the GPU")
    st.janitor_once(now=time.time() + 9 * 60)
    check(st.servers.get("image") and FAKE.pods, "9 idle minutes: still on")
    st.servers["image"].started -= 600   # as if it had run 10 minutes ($0.33/hour: about $0.06)
    st.janitor_once(now=time.time() + 11 * 60)
    check(FAKE.pods == {} and not st.servers and "off after 10 idle minutes" in texts(), f"off after 10 idle minutes: {texts()[-300:]}")
    spent, limit = st.spend.get()
    check(spent > 0 and limit == 10.0, f"the cost is booked against $10 a day: {spent} {limit}")
    check(ST.IDLE_MIN == 20 and ST.DAILY_LIMIT == 10.0, "the owner's settings (16 Dec): GPU off after 20 idle minutes, $10 a day")
    on_disk = " ".join(p.read_text(encoding="utf-8", errors="replace") for p in (TMP / ".claude" / "state").rglob("*") if p.is_file())
    check("red fox" not in on_disk and "second idea" not in on_disk, "no prompt is written to the laptop")


def test_studio_strangers_and_groups_are_ignored():
    st = new_studio()
    st.handle(The owner's("make me something", uid=999))
    st.handle(The owner's("in a group", chat_type="group"))
    check(st.jobs.qsize() == 0 and not st.work_once(0.05), "nothing queued")
    check(FAKE.tg_calls == [] and FAKE.created == [], "no answer to them, no machine")
    st.handle(The owner's("/video"))
    check(st.jobs.qsize() == 0 and "Add your idea" in texts(), "options without an idea: told how")


def test_studio_video_runs_only_in_allowed_places_and_asks_before_a_dearer_card():
    FAKE.gpus = [GPU_PRO6000_EU]
    st = new_studio()
    st.handle(The owner's("/video 10s a sailboat at sunset, gulls calling"))
    st.work_once(0.5)
    check(FAKE.created == [] and "No video GPU is free in the countries" in texts(), f"EU/US-only card: nothing started: {texts()}")
    FAKE.tg_calls.clear()
    FAKE.gpus = [GPU_PRO6000_EU, GPU_H200_JP]
    st.handle(The owner's("/video a sailboat at sunset"))
    st.work_once(0.5)
    check(FAKE.created == [] and "Reply yes" in texts() and "5.29" in texts() and "4.50" in texts(),
          f"a card over the $4.50 video limit waits for the owner's word: {texts()}")
    st.handle(The owner's("yes"))
    check(st.work_once(0.5), "after yes the job runs")
    body = FAKE.created[0]
    check(body["gpu"]["id"] == "NVIDIA H200" and body["dataCenterIds"] == ["AP-JP-1"] and body["gpu"]["minCudaVersion"] == "13.0",
          f"the H200, only in Japan (not its EU-RO-1 stock), on a CUDA 13 host: {body.get('dataCenterIds')}")
    check(FAKE.catalog_queries and all("minCudaVersion=13.0" in q for q in FAKE.catalog_queries),
          f"the video catalog asks for CUDA 13 hosts: {FAKE.catalog_queries[:2]}")
    g = FAKE.comfy_prompts[0]
    check(g["11"]["inputs"]["lora_name"] == ST.VID_TURBO and g["8"]["inputs"]["steps"] == 8 and g["5"]["inputs"]["length"] == 124,
          "the fast mode, 5 seconds by default")
    vid = sent("sendVideo")
    check(vid and vid[0]["video"] == 3108 and vid[0]["duration"] == "5" and vid[0]["supports_streaming"] == "true"
          and (vid[0]["width"], vid[0]["height"]) == ("1344", "768"), f"the clip arrives as a streamable video, its size read from it: {vid}")
    st.stop(final=False)
    check(FAKE.pods == {} and "Stopped" in texts(), "/stop deletes it")
    ok, _ = CA.pick_gpus(CA.Runpod("k"), 80, 3.0, ST.PLACES)
    check(not ok, "no allowed card under $3 here")
    FAKE.gpus = [GPU_A100_DC, GPU_PRO6000_EU]
    ok, _ = CA.pick_gpus(CA.Runpod("k"), 80, 3.0, ST.PLACES)
    check([g_["dcs"] for g_ in ok] == [["CA-MTL-3"]], f"only Canada of the A100's stock; out-of-stock Japan skipped: {ok}")
    plain, _ = CA.pick_gpus(CA.Runpod("k"), 80, 3.0)
    check(plain and all("dcs" not in g_ for g_ in plain), "without places, the choice is unchanged")
    spec = ST.KINDS["video"]
    FAKE.gpus = [GPU_A100_DC, GPU_H100_IN, GPU_H200_JP]
    FAKE.catalog_queries.clear()
    ok, every = CA.pick_gpus(CA.Runpod("k"), 80, spec["max_price"], ST.PLACES, spec["min_cuda"], spec["prefer"])
    check([g_["name"] for g_ in ok] == ["H100 SXM", "A100 80GB PCIe"] and every[0]["name"] == "A100 80GB PCIe",
          f"the H100 first, the A100 next, the H200 over the limit left out; the full list stays cheapest first: {ok}")
    check(all("minCudaVersion=13.0" in q for q in FAKE.catalog_queries), "the CUDA floor reaches the catalog")
    CA.record_failed_gpu({"id": "NVIDIA H100 80GB HBM3", "cloud": "SECURE"})
    ok, _ = CA.pick_gpus(CA.Runpod("k"), 80, spec["max_price"], ST.PLACES, spec["min_cuda"], spec["prefer"])
    check([g_["name"] for g_ in ok] == ["A100 80GB PCIe", "H100 SXM"], f"an H100 that just failed goes behind the A100: {ok}")
    FAKE.catalog_queries.clear()
    CA.pick_gpus(CA.Runpod("k"), 48, 1.0)
    check(all("minCudaVersion=12.8" in q for q in FAKE.catalog_queries), "pictures and claude-alt keep CUDA 12.8")


def test_studio_big_clip_is_made_smaller_without_generating_again():
    FAKE.gpus = [GPU_A100_DC]
    old = ST.MAX_UPLOAD
    ST.MAX_UPLOAD = 1000
    try:
        st = new_studio()
        st.handle(The owner's("/video vertical a dancer in the rain"))
        st.work_once(0.5)
        first, second = FAKE.comfy_prompts
        check(first["15"]["inputs"]["format.codec.encoding.crf"] == 18.0 and second["15"]["inputs"]["format.codec.encoding.crf"] == 28.0,
              "re-saved at CRF 28")
        check({k: v for k, v in first.items() if k != "15"} == {k: v for k, v in second.items() if k != "15"},
              "everything else identical (same seed), so ComfyUI reuses what it made")
        check(sent("sendVideo") and sent("sendVideo")[0]["video"] == 408 and first["5"]["inputs"]["width"] == 768,
              "the smaller clip is sent")
        FAKE.video_small = 5000
        st.handle(The owner's("/video another one"))
        st.work_once(0.5)
        check("over Telegram's 50 MB limit" in texts(), "still too big: told, nothing broken")
        st.stop(final=True)
        check(FAKE.pods == {} and "Studio is off" in texts(), "closing deletes the GPU")
    finally:
        ST.MAX_UPLOAD = old


def test_studio_limit_status_and_errors():
    FAKE.gpus = [GPU_A40]
    st = new_studio()
    st.spend.add(10.01)
    st.handle(The owner's("a lighthouse"))
    st.work_once(0.5)
    check(FAKE.created == [] and "limit of $10.00 is reached" in texts() and "Send /limit 20 to allow up to $20 today" in texts(),
          f"over the daily limit: nothing starts, and the next step is offered: {texts()}")
    st.handle(The owner's("/limit 20"))
    check(st.spend.get()[1] == 20.0 and "limit is now $20.00" in texts() and "back to $10 tomorrow" in texts(),
          "/limit raises today's limit")
    FAKE.comfy_error = True
    st.handle(The owner's("a lighthouse"))
    st.work_once(0.5)
    check("didn't work: ComfyUI stopped with CUDA out of memory." in texts() and st.servers.get("image"),
          f"a failed job is explained, the GPU stays: {texts()[-300:]}")
    FAKE.comfy_error = False
    FAKE.comfy_refuse = True
    st.handle(The owner's("a lighthouse"))
    st.work_once(0.5)
    check("ComfyUI refused it (15: Value not in list)" in texts(), "a refused graph names the node and reason")
    FAKE.comfy_refuse = False
    st.handle(The owner's("/status"))
    check("Image GPU: on, A40 in Canada" in texts() and "Today: $" in texts(), f"/status: {texts()[-400:]}")
    FAKE.comfy_die = True
    st.handle(The owner's("a lighthouse"))
    st.work_once(0.5)
    check("stopped working, so I deleted it" in texts() and not st.servers and FAKE.pods == {}, "a dead machine is reported and deleted")
    FAKE.comfy_die = False
    st.handle(The owner's("/nonsense"))
    check("I don't know /nonsense" in texts(), "unknown commands are named")
    st.stop(final=True)


def test_studio_a_machine_that_cannot_start_is_not_retried():
    FAKE.gpus = [GPU_A40, GPU_A6000]
    FAKE.comfy_fail_state = "failed: ComfyUI did not install: ERROR: No matching distribution found for av>=17.1.0"
    st = new_studio()
    st.handle(The owner's("a lighthouse"))
    st.work_once(0.5)
    check(len(FAKE.created) == 1 and FAKE.pods == {} and not st.servers,
          f"one machine, deleted, no second card rented for the same failure: {len(FAKE.created)}")
    check("could not start, so I deleted it: ComfyUI did not install: ERROR: No matching distribution" in texts(),
          f"the reason reaches the owner: {texts()[-300:]}")
    FAKE.comfy_fail_state = "failed: a model file did not download"
    FAKE.tg_calls.clear()
    st.handle(The owner's("a lighthouse"))
    st.work_once(0.5)
    check(len(FAKE.created) == 1 + CA.MAX_MACHINES and FAKE.pods == {},
          f"a download failure may be the network: the next cards are tried, then it stops: {len(FAKE.created)}")
    check("No image GPU would start this time." in texts() and "in Canada: a model file did not download." in texts()
          and "nothing is running" in texts(), f"and says so, card by card: {texts()[-300:]}")
    FAKE.comfy_fail_state = ("failed: ComfyUI did not install:   cause: error sending request for url (https://pypi.nvidia.com/"
                             "nvidia-cuda-nvrtc-cu12/...whl)   cause: operation timed out")   # seen live on 16 Dec
    st.handle(The owner's("a lighthouse"))
    st.work_once(0.5)
    check(len(FAKE.created) == 1 + 2 * CA.MAX_MACHINES and FAKE.pods == {},
          f"an install that failed on the network is that machine's connection: the next cards are tried: {len(FAKE.created)}")


def test_studio_command_runs_from_any_folder_and_cleans_up():
    FAKE.gpus = [GPU_A40]
    FAKE.tg_updates = [the owner's("a quick test image")]
    FAKE.tg_reject_after = "sendDocument"    # once the image is delivered, Telegram "revokes" the token
    folder = TMP / "anywhere"
    folder.mkdir(exist_ok=True)
    r = run_alt("studio", cwd=folder, timeout=60, extra_env={"STUDIO_TELEGRAM_BOT_TOKEN": STUDIO_TOKEN,
                                                             "STUDIO_TELEGRAM_USER_ID": str(STUDIO_USER)})
    out = r.stdout + r.stderr
    check(r.returncode == 0, f"exit {r.returncode}: {out[-1500:]}")
    check("@TestStudioBot is waiting" in out and "rejected the studio bot's token" in out and "stopped" in out, f"told: {out[-900:]}")
    check(sent("setMyCommands") and "Studio is on" in texts() and sent("sendPhoto") and "Studio is off" in texts(),
          f"menu, hello, the image, goodbye: {texts()[-500:]}")
    check(FAKE.pods == {} and len(FAKE.created) == 1, "the GPU is gone after")
    check(FAKE.comfy_prompts[0]["8"]["inputs"]["steps"] == 35, "full quality reached the graph")
    no_key = run_alt("studio", cwd=folder, timeout=30, extra_env={"STUDIO_TELEGRAM_BOT_TOKEN": "", "STUDIO_TELEGRAM_USER_ID": ""})
    check(no_key.returncode != 0 and "STUDIO_TELEGRAM_BOT_TOKEN" in (no_key.stdout + no_key.stderr), "a missing token is named")


def test_studio_plain_english_is_understood_without_accidents():
    u = ST.understand
    for text in ("a lighthouse in a storm", "a tall building at night", "a video game character", "clip art of a cat",
                 "a girl with a hair clip", "a movie poster for a horror film", "me holding a video camera",
                 "Times Square at night", "a wide shot of a canyon", "an animated style fox", "a story about a dragon",
                 "a fishing reel on a dock", "a shirt with vertical stripes", "a second photo of the cat", "a 20s flapper dress"):
        kind, seconds, shape, transition, capped = u(text)
        check(kind == "image" and shape is None and seconds == 5 and not capped, f"no accident: {text!r} -> {u(text)}")
    table = {"a video of a sailboat": ("video", 5, None), "animate this": ("video", 5, None),
             "make it move": ("video", 5, None), "bring it to life": ("video", 5, None), "a gif of a dancing cat": ("video", 5, None),
             "make a 10 second vertical video of a sailboat": ("video", 10, "tall"),
             "a clip of me dancing, 15 sec": ("video", 15, None), "a ten-second clip of rain": ("video", 10, None),
             "an 80s style video": ("video", 5, None), "a 1990s music video, 12s": ("video", 12, None),
             "a tiktok video of me": ("video", 5, "tall"), "youtube shorts video of a dog": ("video", 5, "tall"),
             "horizontal video of a city": ("video", 5, "wide"), "for my reel, a video of a cat": ("video", 5, "tall"),
             "instagram story of me": ("image", 5, "tall"), "a square photo of a cat": ("image", 5, "square"),
             "make it square": ("image", 5, "square"), "a portrait of an old man": ("image", 5, "tall"),
             "a landscape with mountains": ("image", 5, "wide"), "a 9:16 picture of a tree": ("image", 5, "tall"),
             "a 16:9 shot of a road": ("image", 5, "wide"), "a youtube video thumbnail of a cat": ("image", 5, "wide")}
    for text, want in table.items():
        check(u(text)[:3] == want, f"{text!r}: {u(text)[:3]} != {want}")
    check(u("a 1 minute video of waves")[1:] == (15, None, False, True), "a minute: 15 seconds, and the owner is told")
    check(u("a lighthouse", force="video")[0] == "video" and u("a video of a cat", force="image")[0] == "image", "/video, /image win")
    for text in ("a video that goes from the first photo to the second", "make a transition video", "the owner turns into a wolf, video",
                 "morph between them", "start with the first photo and end on the second"):
        check(u(text)[3], f"transition: {text!r}")
    check(not u("a video of us dancing in these clothes")[3], "no transition words: not a transition")
    name = ST.name_photos
    check(name("put the man from photo 1 in the room from the second picture", 2, False)
          == "put the man from <image1> in the room from <image2>", "Qwen-Image 2.1's own tags for the photos")
    check(name("the woman in the first photo wears the last pic", 3, True) == "the woman in <Picture 1> wears <Picture 3>",
          "the video model's tags")
    check(name("photo 3 and <Picture 2>", 2, True) == "photo 3 and <Picture 2>"
          and name("<image1> and image 2", 2, False) == "<image1> and <image2>", "a photo the owner didn't send, and a tag the owner wrote, stay")


def test_studio_photo_graphs_follow_the_makers_workflows():
    e = ST.edit_graph("put the man from <image1> in the room from <image2>", ["a.jpg", "b.png"], 5)
    k = e["8"]["inputs"]
    check((k["steps"], k["cfg"], k["sampler_name"], k["scheduler"]) == (8, 1.0, "euler", "simple")
          and e["11"]["class_type"] == "LoraLoaderModelOnly" and e["11"]["inputs"]["lora_name"] == ST.IMG_TURBO
          and e["6"]["inputs"]["model"] == ["11", 0], "chatrlabs' Turbo 8-step edit workflow: LoRA before the cache, 8 steps, CFG 1")
    enc = e["4"]["inputs"]
    check(enc["images.image_1"] == ["40", 0] and enc["images.image_2"] == ["41", 0] and "images.image_3" not in enc
          and enc["vae"] == ["3", 0] and enc["resolution"] == 1024 and enc["negative_prompt"] == "",
          "the photos are <image1> and <image2>, with the VAE, as in the maker's workflow")
    check(e["30"]["inputs"]["image"] == "a.jpg" and e["41"]["inputs"] == {"image": ["31", 0], "alpha": ["31", 1]}
          and e["12"]["inputs"]["image"] == ["30", 0], "each photo loaded and joined with its alpha; the size comes from photo 1")
    check(e["5"]["inputs"]["width"] == ["13", 1] and e["7"]["inputs"]["height"] == ["14", 1]
          and e["13"]["inputs"]["expression"] == ST.EDIT_WIDTH and refs_ok(e), "photo 1's shape at about 1 MP; links resolve")
    v = ST.video_graph("<Picture 1> waves", None, None, 124, 3, first="a.jpg")
    i = v["5"]["inputs"]
    check(i["first_frame"] == ["20", 0] and i["width"] == ["31", 0] and i["height"] == ["31", 1] and "last_frame" not in i
          and v["30"]["inputs"] == {"image": ["20", 0], "upscale_method": "nearest-exact", "megapixels": 0.9, "resolution_steps": 32}
          and v["1"]["inputs"]["unet_name"] == ST.VID_UNET and v["8"]["inputs"]["steps"] == 20 and refs_ok(v),
          "photo to video: the photo whole, the canvas in its shape at 0.9 MP (the template's helper)")
    b = ST.video_graph("x", None, None, 124, 3, first="a.jpg", last="b.jpg")
    check(b["5"]["inputs"]["last_frame"] == ["21", 0] and b["21"]["inputs"]["image"] == "b.jpg" and refs_ok(b), "first and last frame")
    r = ST.video_graph("Use <Picture 1>, <Picture 2> and <Picture 3> as references. x", 1344, 768, 124, 3, refs=["a.jpg", "b.jpg", "c.jpg"])
    ri = r["5"]["inputs"]
    check(r["5"]["class_type"] == "MiniMaxH3ReferenceToVideo" and ri["ref_images.ref_image_0"] == ["20", 0]
          and ri["ref_images.ref_image_2"] == ["22", 0] and ri["ref_image_size"] == "match" and ri["audio_vae"] == ["4", 0]
          and (ri["width"], ri["height"], ri["length"]) == (1344, 768, 124), "the R2V template's node; ref_image_0 is <Picture 1>")
    check(r["1"]["inputs"]["unet_name"] == ST.VID_REF_UNET and r["8"]["inputs"]["steps"] == 20 and "11" not in r
          and r["7"]["inputs"]["sampler_name"] == "res_multistep" and refs_ok(r), "Sulphur's reference model, 20 steps, no speed LoRA")
    rf = ST.video_graph("x", 1344, 768, 124, 3, fast=True, refs=["a.jpg", "b.jpg"])
    check(rf["11"]["inputs"]["lora_name"] == ST.VID_REF_TURBO and rf["8"]["inputs"]["steps"] == 4 and refs_ok(rf),
          "fast reference video: the R2V template's own 4-step speed LoRA")
    names = {d.split("/", 1)[1] for d, _, _ in ST.KINDS["image"]["files"] + ST.KINDS["video"]["files"] + ST.KINDS["video"]["extra"]}
    used = {v_ for g in (e, v, b, r, rf) for n_ in g.values() for v_ in n_["inputs"].values() if str(v_).endswith(".safetensors")}
    check(used <= names, f"every model file a graph loads is downloaded: {used - names}")
    png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 832, 1216) + b"\x00" * 20
    mp4 = b"\x00\x00\x00\x18ftypmp42" + struct.pack(">I", 92) + b"tkhd" + b"\x00" * 76 + struct.pack(">II", 0, 0) \
        + struct.pack(">I", 92) + b"tkhd" + b"\x00" * 76 + struct.pack(">II", 1280 << 16, 736 << 16)
    check(ST.png_size(png) == (832, 1216) and ST.mp4_size(mp4) == (1280, 736) and ST.mp4_size(b"junk") is None,
          "sizes read from the files (the sound track's empty one skipped)")


def test_studio_photo_edit_end_to_end():
    FAKE.gpus = [GPU_A40]
    st = new_studio()
    st.handle(The owner's("make it night, add rain, keep the owner's face", photo="selfie"))
    check("Got it: changing your photo." in texts(), f"said back at once: {texts()}")
    check(st.work_once(0.5), "queued and run")
    check([c["file_id"] for c in sent("getFile")] == ["selfie"], "the largest size of the owner's photo is fetched from Telegram")
    check(len(FAKE.comfy_uploads) == 1 and FAKE.comfy_uploads[0][1] == FAKE.tg_files["selfie"]
          and FAKE.comfy_uploads[0][0].endswith(".jpg"), "the photo reaches the GPU unchanged")
    g = FAKE.comfy_prompts[0]
    check(g["4"]["class_type"] == "TextEncodeQwenImage21" and g["30"]["inputs"]["image"] == FAKE.comfy_uploads[0][0]
          and g["4"]["inputs"]["prompt"] == "make it night, add rain, keep the owner's face" and g["8"]["inputs"]["steps"] == 8,
          "the maker's edit workflow on the owner's photo, the owner's words as they are")
    photo = sent("sendPhoto")
    check(photo and "1024×1024" in photo[0]["caption"] and sent("sendDocument"), f"the picture, its real size, and the file: {photo}")
    on_disk = b" ".join(p_.read_bytes() for p_ in (TMP / ".claude" / "state").rglob("*") if p_.is_file())
    check(b"night" not in on_disk and FAKE.tg_files["selfie"] not in on_disk and b"selfie" not in on_disk,
          "neither the owner's words nor the owner's photo are written to the laptop")
    st.stop(final=True)


def test_studio_albums_replies_and_waiting_photos():
    FAKE.gpus = [GPU_A40]
    st = new_studio()
    st.handle(The owner's("put the man from photo 1 in the jacket from photo 2", photo="man", group="g1"))
    st.handle(The owner's(None, photo="jacket", group="g1"))
    check(st.jobs.qsize() == 0 and not sent("sendMessage"), "nothing yet while the album arrives")
    st.flush_albums(now=time.time() + ST.ALBUM_SEC + 0.1)
    check("one picture from your 2 photos" in texts() and st.jobs.qsize() == 1, f"one job for the album: {texts()}")
    st.work_once(0.5)
    g = FAKE.comfy_prompts[-1]
    check(g["4"]["inputs"]["prompt"] == "put the man from <image1> in the jacket from <image2>" and "images.image_2" in g["4"]["inputs"]
          and [u_[1] for u_ in FAKE.comfy_uploads] == [FAKE.tg_files["man"], FAKE.tg_files["jacket"]],
          "both photos, in order, named as the model names them")
    st.handle(The owner's("make the jacket red", reply_to=the owner's(None, photo="jacket", group="g1")["message"]))
    check(texts().endswith("one picture from your 2 photos."), f"a reply to one photo of an album means the album: {texts()[-120:]}")
    st.work_once(0.5)
    FAKE.tg_files["botpic"] = b"\x89PNG-the-bot's-picture" + b"\x00" * 100
    bot_pic = {"message_id": 999, "from": {"id": 1, "is_bot": True}, "photo": [{"file_id": "botpic", "width": 1024, "height": 1024}]}
    st.handle(The owner's("add a hat", reply_to=bot_pic))
    check(texts().endswith("changing your photo."), "a reply to the bot's own picture edits that picture")
    st.work_once(0.5)
    check(FAKE.comfy_uploads[-1][1] == FAKE.tg_files["botpic"], "the picture the owner replied to was the one used")
    st.handle(The owner's(None, photo="p1"))
    check("What should I do with this photo?" in texts(), "a photo with no words: asked")
    st.handle(The owner's(None, photo="p2"))
    check("Got 2 photos" in texts(), "a second one adds up")
    st.handle(The owner's("/status"))
    check("Photos waiting for your words: 2" in texts() and st.waiting, "status shows them; a command leaves them waiting")
    st.handle(The owner's("put them side by side"))
    check(texts().endswith("one picture from your 2 photos.") and st.waiting is None, "the owner's next words apply to them")
    st.work_once(0.5)
    check([u_[1] for u_ in FAKE.comfy_uploads[-2:]] == [FAKE.tg_files["p1"], FAKE.tg_files["p2"]], "those two photos were used")
    st.handle(The owner's(None, photo="p3"))
    st.handle(The owner's("cancel"))
    check("dropped those photos" in texts() and st.waiting is None, "cancel drops them")
    st.handle(The owner's("a red fox"))
    st.work_once(0.5)
    check(texts().count("a square picture.") == 1 and "30" not in FAKE.comfy_prompts[-1], "then plain words make a plain picture")
    st.waiting = {"photos": [{"file_id": "old", "mime": "image/jpeg"}], "at": time.time() - 16 * 60}
    st.handle(The owner's("a blue fox"))
    check(st.jobs.get_nowait().photos == [], "photos left waiting over 15 minutes are not used")
    for i in range(5):
        st.handle(The owner's("combine these" if i == 0 else None, photo=f"m{i}", group="g5"))
    st.flush_albums(now=time.time() + 5)
    check("up to 4 photos, and there are 5" in texts(), "5 photos for one picture: the limit is said")
    st.handle(The owner's("make it night", doc={"file_id": "h1", "mime_type": "image/heic", "file_size": 2_000_000}))
    check("Send it as a photo (not as a file)" in texts(), "a HEIC file: send it as a photo")
    st.handle(The owner's("make it night", doc={"file_id": "big", "mime_type": "image/png", "file_size": 30_000_000}))
    check("over 20 MB" in texts(), "a file over Telegram's 20 MB for bots")
    st.handle(The owner's("make it longer", reply_to={"message_id": 5, "video": {"file_id": "v1"}}))
    check("I can't change a video" in texts(), "a reply to a clip is explained")
    FAKE.tg_files["png1"] = b"\x89PNG-a-file" + b"\x00" * 50
    st.handle(The owner's("make it night", doc={"file_id": "png1", "mime_type": "image/png", "file_size": 60}))
    check(st.jobs.qsize() == 1, "a PNG sent as a file is fine; none of the problems above queued anything")
    st.work_once(0.5)
    check(FAKE.comfy_uploads[-1][0].endswith(".png") and FAKE.comfy_uploads[-1][1] == FAKE.tg_files["png1"], "kept as a PNG")
    st.stop(final=True)


def test_studio_photo_videos_and_reference_video():
    FAKE.gpus = [GPU_A100_DC]
    st = new_studio()
    st.handle(The owner's("make it a 10 second vertical video, she turns and smiles", photo="woman"))
    check(texts().endswith("a 10-second video with sound, starting from your photo. It keeps your photo's shape."),
          f"said back: {texts()}")
    st.work_once(0.5)
    g = FAKE.comfy_prompts[-1]
    check(g["5"]["class_type"] == "MiniMaxH3ImageToVideo" and g["5"]["inputs"]["first_frame"] == ["20", 0]
          and g["5"]["inputs"]["length"] == 243 and g["20"]["inputs"]["image"] == FAKE.comfy_uploads[-1][0]
          and g["11"]["inputs"]["lora_name"] == ST.VID_TURBO and g["8"]["inputs"]["steps"] == 8, "photo to video, 10 s, fast")
    check("STUDIO_EXTRA_AT_BOOT" not in FAKE.created[0]["env"], "a GPU rented for a photo clip does not fetch the reference model")
    vid = sent("sendVideo")[-1]
    check((vid["width"], vid["height"], vid["duration"]) == ("1280", "736", "10") and "1280×736" in vid["caption"],
          f"the clip's own size: {vid}")
    st.handle(The owner's("a video that goes from the first photo to the second", photo="a", group="g2"))
    st.handle(The owner's(None, photo="b", group="g2"))
    st.flush_albums(now=time.time() + 5)
    check(texts().endswith("from your first photo to your second."), "transition words with 2 photos: from one to the other")
    st.work_once(0.5)
    g = FAKE.comfy_prompts[-1]
    check(g["5"]["inputs"]["last_frame"] == ["21", 0] and g["21"]["inputs"]["image"] == FAKE.comfy_uploads[-1][0], "photo 2 ends it")
    FAKE.tg_calls.clear()
    st.handle(The owner's("a video of me from photo 1 dancing on a beach in the outfit from photo 2", photo="me", group="g3"))
    st.handle(The owner's(None, photo="outfit", group="g3"))
    st.flush_albums(now=time.time() + 5)
    check("a 5-second horizontal video with sound, with the people and things in your 2 photos" in texts(), f"reference: {texts()}")
    st.work_once(0.5)
    check("Getting the reference-video model onto the GPU" in texts() and "Reference-video model ready" in texts()
          and texts().index("Reference-video model ready") < texts().index("Making it now"), f"the first one waits for its model: {texts()}")
    g = FAKE.comfy_prompts[-1]
    check(g["5"]["class_type"] == "MiniMaxH3ReferenceToVideo" and g["1"]["inputs"]["unet_name"] == ST.VID_REF_UNET
          and g["5"]["inputs"]["prompt"] == "a video of me from <Picture 1> dancing on a beach in the outfit from <Picture 2>"
          and g["11"]["inputs"]["lora_name"] == ST.VID_REF_TURBO and g["8"]["inputs"]["steps"] == 4
          and (g["5"]["inputs"]["width"], g["5"]["inputs"]["height"]) == (1344, 768),
          "Sulphur's reference model in the fast mode; the owner's words with the model's tags; horizontal unless the owner says")
    for i in range(3):
        st.handle(The owner's("a vertical video of us dancing at a party" if i == 0 else None, photo=f"x{i}", group="g4"))
    st.flush_albums(now=time.time() + 5)
    st.work_once(0.5)
    g = FAKE.comfy_prompts[-1]
    check(g["5"]["inputs"]["prompt"].startswith("Use <Picture 1>, <Picture 2> and <Picture 3> as references. a vertical video")
          and g["5"]["inputs"]["width"] == 768 and texts().count("Getting the reference-video model") == 1,
          "fetched once per GPU; words naming no photo get the template's reference line; vertical when the owner says")
    st.stop(final=False)
    FAKE.extra_state, FAKE.extra_fail = "", True
    st.handle(The owner's("a video of us at a party", photo="y1", group="g6"))
    st.handle(The owner's(None, photo="y2", group="g6"))
    st.flush_albums(now=time.time() + 5)
    st.work_once(0.5)
    check("didn't download (a reference model file did not download)" in texts() and st.servers.get("video"),
          f"a failed download is told and the GPU stays for other jobs: {texts()[-300:]}")
    st.stop(final=True)
    check(FAKE.pods == {}, "every GPU deleted")


def test_studio_every_clip_is_fast_unless_quality_mode():
    plan = new_studio().plan
    for text, photos, fast in (("a video of waves", [], True), ("a 15 second video of waves", [], True),
                               ("a 9 second video of waves", [], True), ("a 15 second picture of waves", [], False),
                               ("make it a video, she waves", ["p1"], True),
                               ("a video that goes from the first photo to the second", ["a", "b"], True),
                               ("a video of us dancing on a beach", ["a", "b", "c"], True),
                               ("a 10 second video of waves, quality mode", [], False),
                               ("Quality Mode: a video of me in this outfit", ["a", "b"], False),
                               ("make it a video (quality-mode), she waves", ["p1"], False)):
        job, said = plan(text, photos)
        quality = bool(ST.QUALITY.search(text)) and job.kind == "video"
        check(job.fast == fast and ("Quality mode: sharper, but it takes longer." in said) == quality
              and "Fast mode" not in said and "quality" not in job.prompt.lower(),
              f"{text!r} with {len(photos)} photos: fast={job.fast} ({job.mode}), {said!r}, prompt {job.prompt!r}")
    job, _ = plan("a 10 second video of waves, quality mode", [])
    check(job.prompt == "a 10 second video of waves" and job.seconds == 10, f"the two words leave the owner's prompt: {job.prompt!r}")
    job, said = plan("a red fox, quality mode", [])
    check(job.kind == "image" and job.prompt == "a red fox" and not job.fast and "Quality mode" not in said,
          "pictures always run at their own settings; the words just leave the prompt")
    check(plan("quality mode", ["a"]) == (None, "Tell me what to make as well, for example: a sunset over the sea, quality mode."),
          "only the two words: the owner is asked what to make")
    cm = ST.clip_minutes
    check([cm("video", s, "H100 SXM", False, True) for s in (5, 7, 9, 10, 15)] == [2, 3, 4, 5, 9]
          and cm("between", 15, "H100 SXM", True, True) == 11 and cm("from_photo", 15, "A100 80GB PCIe", False, True) == 20
          and cm("video", 15, "H100 SXM", False) == 20,
          "fast: about 2 minutes for 5 seconds, 9 for 15 on the H100 (9.35 measured; 11 with the first load), the A100 2.1x")
    check([cm("reference", s, "H100 SXM", False, True) for s in (10, 15)] == [4, 8] and cm("reference", 15, "H100 SXM", False) == 40,
          "reference video, fast: about 4 and 8 minutes (40 in quality mode)")
    FAKE.gpus = [GPU_H100_IN]
    st = new_studio()
    st.handle(The owner's("a 15 second video of a fisherman rowing out at sunrise, gulls calling"))
    check(texts().endswith("a 15-second horizontal video with sound."), f"said back: {texts()}")
    st.work_once(0.5)
    g = FAKE.comfy_prompts[-1]
    check(g["5"]["inputs"]["length"] == 362 and g["1"]["inputs"]["unet_name"] == ST.VID_UNET
          and g["11"]["inputs"]["lora_name"] == ST.VID_TURBO and g["8"]["inputs"]["steps"] == 8
          and g["8"]["inputs"]["model"] == g["9"]["inputs"]["model"] == ["11", 0] and refs_ok(g),
          "15 seconds, on Sulphur 3 with the template's Turbo LoRA at 8 steps")
    check("Making it now, about 11 minutes" in texts(), f"the time the owner is told, the model's first load included: {texts()}")
    vid = sent("sendVideo")[-1]
    check("· fast ·" in vid["caption"] and vid["duration"] == "15", f"the caption says fast: {vid}")
    logged = (TMP / ".claude" / "state" / "claude-alt" / "log.jsonl").read_text(encoding="utf-8").splitlines()
    job_log = [json.loads(x) for x in logged if '"studio_job"' in x][-1]
    check(job_log["fast"] is True and job_log["ok"] is True and job_log["clip"] == 15 and "seconds" in job_log,
          f"the log keeps fast, the clip's length and the time it took: {job_log}")
    FAKE.tg_calls.clear()
    st.handle(The owner's("a 12 second video of me from photo 1 dancing in the outfit from photo 2", photo="me", group="g8"))
    st.handle(The owner's(None, photo="outfit", group="g8"))
    st.flush_albums(now=time.time() + 5)
    check(texts().endswith("a 12-second horizontal video with sound, with the people and things in your 2 photos."),
          f"reference video, said back: {texts()}")
    st.work_once(0.5)
    g = FAKE.comfy_prompts[-1]
    check(g["5"]["class_type"] == "MiniMaxH3ReferenceToVideo" and g["1"]["inputs"]["unet_name"] == ST.VID_REF_UNET
          and g["11"]["inputs"]["lora_name"] == ST.VID_REF_TURBO and g["8"]["inputs"]["steps"] == 4
          and g["8"]["inputs"]["model"] == g["9"]["inputs"]["model"] == ["11", 0] and g["5"]["inputs"]["length"] == 294
          and refs_ok(g), "12 seconds of reference video: the reference model with the R2V template's speed LoRA at 4 steps")
    check("Reference-video model ready" in texts() and "Making it now, about 6 minutes" in texts()
          and "· fast ·" in sent("sendVideo")[-1]["caption"], f"its model is fetched first; its time; the caption: {texts()}")
    FAKE.tg_calls.clear()
    st.handle(The owner's("a 9 second video of the same harbour at noon, quality mode"))
    st.work_once(0.5)
    g = FAKE.comfy_prompts[-1]
    check("11" not in g and g["8"]["inputs"]["steps"] == 20 and g["5"]["inputs"]["length"] == 226
          and g["5"]["inputs"]["prompt"] == "a 9 second video of the same harbour at noon"
          and "Quality mode: sharper, but it takes longer." in texts() and "about 9 minutes" in texts()
          and "· fast" not in sent("sendVideo")[-1]["caption"], f"quality mode: 20 steps, the full time: {texts()}")
    st.stop(final=True)
    check(FAKE.pods == {}, "every GPU deleted")


def test_studio_stuck_gpu_is_replaced():
    saved = ST.ALIVE_SEC, ST.MACHINE_SEC, ST.KINDS["video"]["ready_sec"]
    ST.ALIVE_SEC, ST.MACHINE_SEC, ST.KINDS["video"]["ready_sec"] = 1.0, 2.5, 30
    st = new_studio()
    try:
        FAKE.gpus = [GPU_H100_IN, GPU_A100_DC]
        FAKE.silent_pods = {"pod1"}            # Runpod never starts this H100: its lock never answers
        st.handle(The owner's("a video of me dancing in this outfit", photo="me", group="s1"))
        st.handle(The owner's(None, photo="outfit", group="s1"))
        st.flush_albums(now=time.time() + 5)
        check(st.work_once(0.5), "the job ran")
        check([b["gpu"]["id"] for b in FAKE.created] == ["NVIDIA H100 80GB HBM3", "NVIDIA A100 80GB PCIe"] and "pod1" not in FAKE.pods,
              f"the silent H100 is deleted and the next card rented: {[b['gpu']['id'] for b in FAKE.created]}")
        check(all(b["env"].get("STUDIO_EXTRA_AT_BOOT") == "1" for b in FAKE.created)
              and "Starting the video GPU, about 8 to 11 minutes the first time. The reference-video model downloads with it"
              in texts(), "rented for a reference video: each machine fetches the reference model at start, and the owner is told")
        check("H100 SXM in India: no answer from it after" in texts() and "Runpod had not started it, so I deleted it. Trying "
              "another video GPU now." in texts() and "Video GPU ready" in texts() and sent("sendVideo"),
              f"the owner is told, and the clip still comes: {texts()}")
        logged = [json.loads(x) for x in (TMP / ".claude" / "state" / "claude-alt" / "log.jsonl").read_text(encoding="utf-8").splitlines()]
        stuck = [x for x in logged if x["event"] == "studio_start_stuck"]
        check(len(stuck) == 1 and stuck[0]["place"] == "AP-IN-1" and stuck[0]["host_cuda"] == "13.0" and stuck[0]["uptime"] is None
              and stuck[0]["why"].startswith("no answer from it"), f"the log says where and why: {stuck}")
        check(not CA.FAILED_GPUS.exists() or "H100" not in CA.FAILED_GPUS.read_text(encoding="utf-8"),
              "one stuck H100 does not push every H100 back for six hours")
        st.stop(final=False)
        FAKE.tg_calls.clear()
        FAKE.silent_pods, FAKE.stuck_pods = set(), {"pod3"}   # this H100 downloads for ever; the A100 after it is slow but in time
        FAKE.comfy_health, FAKE.comfy_ready_after = 0, 5
        st.handle(The owner's("a 15 second video of waves at dawn"))
        check(st.work_once(0.5) and sent("sendVideo"), "the clip comes")
        check(len(FAKE.created) == 4 and FAKE.created[3]["gpu"]["id"] == "NVIDIA A100 80GB PCIe"
              and "STUDIO_EXTRA_AT_BOOT" not in FAKE.created[3]["env"], "the slow A100 is kept: four machines in all, no extra fetch")
        check("H100 SXM in Norway: not ready after" in texts() and "still downloading, so I deleted it" in texts(),
              f"stuck downloading: the owner is told where: {texts()}")
        stuck = [json.loads(x) for x in (TMP / ".claude" / "state" / "claude-alt" / "log.jsonl").read_text(encoding="utf-8").splitlines()
                 if '"studio_start_stuck"' in x]
        check(stuck[-1]["state"] == "downloading" and "88s got minimax_h3_audio_vae_fp32.safetensors" in stuck[-1]["steps"],
              f"the machine's own steps are kept: {stuck[-1]}")
        st.stop(final=False)
        FAKE.tg_calls.clear()
        FAKE.stuck_pods = {"pod5", "pod6"}
        before = st.spend.get()[0]
        st.handle(The owner's("a video of waves"))
        st.work_once(0.5)
        check("No video GPU would start this time. H100 SXM in Norway: not ready after" in texts()
              and "A100 80GB PCIe in Norway: not ready after" in texts()
              and "Everything I started is deleted; nothing is running. Send it again to try fresh GPUs." in texts()
              and not sent("sendVideo") and FAKE.pods == {} and not st.servers, f"all stuck: every card named, nothing left: {texts()}")
        check(st.spend.get()[0] > before, "what the stuck machines cost is booked")
    finally:
        ST.ALIVE_SEC, ST.MACHINE_SEC, ST.KINDS["video"]["ready_sec"] = saved
        st.stop(final=True)


def test_studio_album_arrives_through_the_poller():
    FAKE.gpus = [GPU_A40]
    st = new_studio()
    FAKE.tg_updates = [the owner's("make them black and white", photo="q1", group="g7"), the owner's(None, photo="q2", group="g7")]
    offset = st.poll_once(None)
    check(st.albums_open and st.jobs.qsize() == 0, "first poll: the album is collected, not acted on")
    time.sleep(ST.ALBUM_SEC + 0.1)
    st.poll_once(offset)
    check(st.jobs.qsize() == 1 and not st.albums_open, "a later poll hands the whole album over as one job")
    check([c.get("timeout") for c in sent("getUpdates") if c.get("limit") != 1][-1] == 1, "while collecting, polls are short")

# --------------------------------------------------------------------------- the same chat again, idle stops (plan 3j)

def chat_record(folder, sid, model, said, when, phone=False, filler=0, then_synthetic=False, then_summary=False):
    """A chat record shaped like Claude Code's: the owner's message, then the model's reply."""
    folder.mkdir(parents=True, exist_ok=True)
    text = (f'<channel source="plugin:telegram:telegram" chat_id="4242" message_id="9" user="z">\n{said}\n</channel>'
            if phone else said)
    rows = []
    if filler:   # a long Opus record that began as an alt chat: only its end decides
        rows.append({"type": "assistant", "message": {"model": "qwen4", "content": []}})
        rows += [{"type": "progress", "pad": "x" * 1000}] * filler
    rows += [{"type": "user", "isMeta": phone, "message": {"role": "user", "content": text}},
             {"type": "assistant", "message": {"model": model, "content": [{"type": "text", "text": "ok"}]}}]
    if then_synthetic:
        rows.append({"type": "assistant", "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "API Error"}]}})
    if then_summary:
        rows.append({"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "This session is being continued"}})
    f = folder / f"{sid}.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    os.utime(f, (when, when))
    return f


def test_resume_lists_only_alt_chats_and_a_cancelled_pick_starts_nothing():
    root, here = TMP / "cfg" / "projects", TMP / "my app"
    here.mkdir(exist_ok=True)
    folder = CA.project_dir(here, root)
    check(folder.name == re.sub(r"[^A-Za-z0-9]", "-", str(here)), f"Claude Code's folder name for the path: {folder.name}")
    now = time.time()
    chat_record(folder, "opus-old", "claude-opus-5-5", "an opus plan", now - 500)
    chat_record(folder, "alt-phone", "qwen4", "make the pages", now - 400, phone=True, then_summary=True)
    big = chat_record(folder, "opus-big", "claude-opus-5-5[1m]", "the big opus chat", now - 300, filler=5000)
    chat_record(folder, "alt-new", "qwen4", "fix  the\nbug", now - 200, then_synthetic=True)
    chat_record(folder, "opus-new", "claude-opus-5-5", "newest of all, opus", now - 100)
    mixed = chat_record(folder, "opus-then-alt", "claude-opus-5-5", "old words on opus", now - 150)
    with open(mixed, "a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "user", "message": {"role": "user", "content": "new words on alt"}}) + "\n")
        f.write(json.dumps({"type": "assistant", "message": {"model": "qwen4", "content": []}}) + "\n")
    os.utime(mixed, (now - 150, now - 150))
    check(big.stat().st_size > 4_500_000, "one record is bigger than the slice read from its end")
    chats = CA.alt_chats(here, root)
    check([c[0] for c in chats] == ["opus-then-alt", "alt-new", "alt-phone"], f"only alt chats, newest first: {chats}")
    chats = chats[1:]
    check(CA.alt_chats(here, root)[0][2] == "new words on alt", "a chat that went on in alt: its last reply decides, the owner's last words show")
    check(chats[0][2] == "fix the bug" and chats[1][2] == "make the pages",
          f"the owner's last words, from the terminal or the owner's phone (a compaction summary is not the owner's): {chats}")
    NS = lambda **k: type("NS", (), {"resume": None, "cont": False, **k})()  # noqa: E731
    check(CA.pick_chat(NS()) == [] and CA.pick_chat(NS(resume="abc-123")) == ["--resume", "abc-123"],
          "plain claude-alt is a new chat; an id passes straight on")
    import builtins
    real_input, real_alt = builtins.input, CA.alt_chats
    CA.alt_chats = lambda cwd=None, root_=None: chats
    try:
        check(CA.pick_chat(NS(cont=True)) == ["--resume", "alt-new"], "-c: the newest alt chat")
        for typed, want in (("2", ["--resume", "alt-phone"]), ("", None), ("9", None), ("x", None)):
            builtins.input = lambda prompt="": typed
            check(CA.pick_chat(NS(resume=True)) == want, f"-r then {typed!r}: {want}")
        CA.alt_chats = lambda cwd=None, root_=None: []
        check(CA.pick_chat(NS(cont=True)) == [] and CA.pick_chat(NS(resume=True)) == [],
              "no alt chat here yet: a new one starts")
    finally:
        builtins.input, CA.alt_chats = real_input, real_alt
    r = run_alt("-r", cwd=here, input_text="\n", extra_env={"CLAUDE_CONFIG_DIR": str(TMP / "cfg")})
    out = r.stdout + r.stderr
    check(r.returncode == 0 and '"fix the bug"' in out and '"make the pages"' in out and "an opus plan" not in out
          and "nothing started." in out, f"the real command lists alt chats only, and Enter alone starts nothing: {out[-600:]}")
    check(FAKE.created == [] and FAKE.catalog_queries == [], "a cancelled pick rents nothing and asks Runpod nothing")


def test_an_alt_chat_is_listed_by_the_name_he_gave_it():
    """Plan 3m: the name the owner gives an alt chat (/rename) is how `claude-alt -r` lists it."""
    root, here = TMP / "cfg-names" / "projects", TMP / "named app"
    here.mkdir(exist_ok=True)
    folder = CA.project_dir(here, root)
    now = time.time()
    name = lambda n: {"type": "custom-title", "customTitle": n, "sessionId": "s"}  # noqa: E731
    reply = {"type": "assistant", "message": {"model": "qwen4", "content": [{"type": "text", "text": "ok"}]}}

    def add(f, when, *rows):
        with open(f, "a", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
        os.utime(f, (when, when))

    renamed = chat_record(folder, "alt-renamed", "qwen4", "build the shop", now - 100)
    mention = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t",
               "content": json.dumps(name("Not a name")) + "\n" + json.dumps(name("Nor this"))}]}}
    nested = {"type": "attachment", "attachment": name("Nested name")}   # a name inside another record
    add(renamed, now - 100, name("ALT · qwen4"), name("Shop  chat\n"), mention, nested, reply)
    old = chat_record(folder, "alt-old-name", "qwen4", "older words", now - 200)
    add(old, now - 200, name("Old name"), *[{"type": "progress", "pad": "x" * 1000}] * 5000, reply)
    default = chat_record(folder, "alt-default", "qwen4", "default words", now - 300)
    add(default, now - 300, name("ALT · qwen4"), reply)
    chat_record(folder, "alt-plain", "qwen4", "plain words", now - 400)
    opus = chat_record(folder, "opus-named", "claude-opus-5-5", "an opus plan", now - 50)
    add(opus, now - 50, name("Opus chat"))
    check(old.stat().st_size > 5_000_000, "one name sits further back than one read from the end")
    check(CA.chat_title(renamed) == "Shop chat", f"the newest name, spaces tidied, never one a tool printed: "
                                                 f"{CA.chat_title(renamed)!r}")
    check(all(CA.chat_title(renamed, chunk=k) == "Shop chat" for k in (1, 2, 3, 7, 64)),
          "the same name whatever size the reads are cut into")
    check(CA.chat_title(old) == "Old name" and CA.chat_title(old, chunk=1 << 20) == "Old name",
          "a name saved long ago is still found")
    check(CA.chat_title(folder / "alt-plain.jsonl") == "" and CA.chat_title(folder / "missing.jsonl") == "",
          "no name, or no record: nothing")
    chats = {c[0]: c for c in CA.alt_chats(here, root)}
    check(sorted(chats) == ["alt-default", "alt-old-name", "alt-plain", "alt-renamed"]
          and chats["alt-renamed"][3] == "Shop chat" and chats["alt-old-name"][3] == "Old name"
          and chats["alt-default"][3] == "ALT · qwen4" and chats["alt-plain"][3] == "",
          f"each alt chat with its name; a named Opus chat is still never listed: {chats}")
    stamp = f"{CA.dt.datetime.fromtimestamp(now):%d %b %H:%M}"
    check(CA.chat_line(now, "build the shop", "Shop chat") == f"Shop chat · {stamp}", "the owner's name, then the time")
    check(CA.chat_line(now, "default words", "ALT · qwen4") == f'{stamp}  "default words"'
          and CA.chat_line(now, "", "") == f"{stamp}  (no message yet)" and CA.chat_line(now, "w") == f'{stamp}  "w"',
          "the launcher's own name, or none: listed by the owner's last words, as before")
    long = CA.chat_line(now, "", "n" * 100)
    check(long.startswith("n" * 69 + "... · ") and len(long) < 100, f"a long name is cut: {long}")
    r = run_alt("-r", cwd=here, input_text="\n", extra_env={"CLAUDE_CONFIG_DIR": str(TMP / "cfg-names")})
    out = r.stdout + r.stderr
    check(r.returncode == 0 and " 1. Shop chat · " in out and " 2. Old name · " in out and '"default words"' in out
          and '"plain words"' in out and "Not a name" not in out and "Nested name" not in out and "Opus chat" not in out
          and "nothing started." in out,
          f"the real list shows the owner's names first, the owner's words for the rest: {out[-700:]}")
    check(FAKE.created == [], "listing rents nothing")


def test_cli_accepts_resume_and_continue_like_claude():
    seen = []
    real = CA.cmd_drive
    CA.cmd_drive = lambda ns, pt: seen.append((ns.model, ns.resume, ns.cont, ns.no_phone, pt)) or 0
    try:
        for argv in (["-r"], ["-c"], ["-r", "abc-123"], ["qwen4", "-c"], ["--no-phone", "-r"], ["--", "-r"], ["server", "-c"]):
            CA.main(argv)
    finally:
        CA.cmd_drive = real
    check(seen == [(None, True, False, False, []), (None, None, True, False, []), (None, "abc-123", False, False, []),
                   ("qwen4", None, True, False, []), (None, True, False, True, []), (None, None, False, False, ["-r"]),
                   (None, None, True, False, [])], f"-r, -c and -r <id> reach the launcher; -- still passes on: {seen}")


def model_call(relay, text="hi", key="k", path="/v1/messages?beta=true", timeout=30, before=()):
    msgs = [*before, {"role": "user", "content": text}]
    body = json.dumps({"model": "qwen4", "max_tokens": 16, "messages": msgs}).encode()
    req = urllib.request.Request(relay.url + path, data=body, headers={"content-type": "application/json",
                                                                       "authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def wait_for(cond, secs=8.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return cond()


def test_idle_server_is_deleted_and_the_next_call_wakes_one():
    rp = CA.Runpod("fake-runpod-key")
    srv = CA.Server(rp, "qwen4", CA.SERVER_MODELS["qwen4"], 1.5)
    srv.start()
    relay = CA.Relay(srv.url, server=srv)
    phone_env = CA.TELEGRAM_ENV
    saved_retry = CA.WAKE_RETRY_SEC
    try:
        srv.idle_sec = 0.5
        code, ans = model_call(relay, key=srv.key)
        check(code == 200 and FAKE.messages[-1]["pod"] == "pod1", f"a call reaches the machine: {code} {ans}")
        FAKE.first_byte_delay = 2.5
        held = threading.Thread(target=model_call, args=(relay,), kwargs={"key": srv.key})
        held.start()
        time.sleep(1.8)
        check("pod1" in FAKE.pods, "a call still running keeps the machine, however long it takes")
        held.join()
        check(wait_for(lambda: srv.pod_id is None and FAKE.pods == {}), f"idle: the machine is deleted: {FAKE.pods}")
        check(not (CA.STATE / "servers" / "pod1.json").exists(), "and a quick `ask` can no longer borrow it")
        code, _ = model_call(relay, key=srv.key, path="/v1/messages/count_tokens?beta=true")
        check(code == 404 and len(FAKE.created) == 1, f"a token count while it is off wakes nothing: {code}")
        srv.idle_sec = 600
        out = []
        both = [threading.Thread(target=lambda: out.append(model_call(relay, key=srv.key))) for _ in range(2)]
        [th.start() for th in both]
        [th.join() for th in both]
        check([c for c, _ in out] == [200, 200] and len(FAKE.created) == 2 and FAKE.messages[-1]["pod"] == "pod2"
              and FAKE.messages[-2]["pod"] == "pod2", f"two calls at once wake one machine and both get answers: {out}")
        FAKE.pods["pod2"]["status"] = "EXITED"   # its lease ran out while the laptop slept
        srv.lease_until = 0
        code, _ = model_call(relay, key=srv.key)
        check(code == 200 and FAKE.messages[-1]["pod"] == "pod3" and "pod2" not in FAKE.pods,
              f"a machine that stopped by itself is replaced on the next call: {code} {list(FAKE.pods)}")
        FAKE.pods["pod3"]["status"] = "EXITED"   # stopped although its lease looked fine: the renewals notice
        check(wait_for(lambda: srv.pod_id is None and "pod3" not in FAKE.pods), "the lease check notices a stopped machine")
        FAKE.gpus = []
        queries = len(FAKE.catalog_queries)
        code, ans = model_call(relay, key=srv.key)
        check(code == 503 and "no suitable GPU" in ans["error"]["message"], f"a start that fails says why: {code} {ans}")
        asked = len(FAKE.catalog_queries)
        code, _ = model_call(relay, key=srv.key)
        check(code == 503 and len(FAKE.catalog_queries) == asked > queries,
              "Claude Code's own retries do not start machine after machine")
        CA.WAKE_RETRY_SEC = 0
        model_call(relay, key=srv.key)
        check(len(FAKE.catalog_queries) > asked, "after a pause, the next call tries again")
        phone_env.parent.mkdir(parents=True, exist_ok=True)
        phone_env.write_text(f"TELEGRAM_BOT_TOKEN={STUDIO_TOKEN}\n", encoding="utf-8")
        relay.phone = CA.phone_note
        FAKE.gpus = [GPU_A40]
        FAKE.tg_calls.clear()
        from_phone = '<channel source="plugin:telegram:telegram" chat_id="4242" message_id="7" user="z">\nhi\n</channel>'
        model_call(relay, key=srv.key, before=[{"role": "user", "content": from_phone}, {"role": "assistant", "content": "ok"}])
        check(not FAKE.tg_calls, "a wake for a message typed in the terminal sends nothing to the phone, "
                                 "even when an earlier one came from it")
        srv._delete_current()
        code, _ = model_call(relay, text=from_phone, key=srv.key)
        notes = [c for c in FAKE.tg_calls if c["method"] == "sendMessage"]
        check(code == 200 and len(notes) == 1 and str(notes[0]["chat_id"]) == "4242"
              and "Waking up the alt server" in notes[0]["text"], f"a phone message that wakes it is told so: {notes}")
        srv._delete_current()
        FAKE.gpus, FAKE.tg_calls = [], []
        model_call(relay, text=from_phone, key=srv.key)
        texts_ = [c["text"] for c in FAKE.tg_calls if c["method"] == "sendMessage"]
        check(len(texts_) == 2 and "could not start" in texts_[1] and "claude-alt:" not in texts_[1],
              f"and so is a start that fails: {texts_}")
    finally:
        CA.WAKE_RETRY_SEC = saved_retry
        relay.close()
        srv.stop()
        phone_env.unlink(missing_ok=True)
    check(FAKE.pods == {}, "nothing left running")


# ---- wifi drops (19 Dec): the internet went away during a session, three times in 46 s and then
# for 5 minutes. The switch-off's Runpod call raised an error nothing caught, which ended the lease
# loop with a traceback over the owner's screen; and a model call cut before its answer started ended the turn.
OFFLINE_API = "http://claude-alt-offline.invalid/v2"   # fails as it did that day: [Errno 11001] getaddrinfo failed


def log_events(name=None):
    try:
        rows = [json.loads(x) for x in (CA.STATE / "log.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    except OSError:
        return []
    return [r for r in rows if name is None or r.get("event") == name]


def relay_raw(relay, path="/v1/messages?beta=true", key="k", stream=False, timeout=60):
    """One call through the relay: (status, content type, body text), a cut stream included."""
    conn = http.client.HTTPConnection("127.0.0.1", relay.httpd.server_address[1], timeout=timeout)
    body = json.dumps({"model": "qwen4", "max_tokens": 16, "stream": stream, "messages": [{"role": "user", "content": "hi"}]})
    conn.request("POST", path, body=body, headers={"content-type": "application/json", "authorization": f"Bearer {key}"})
    r = conn.getresponse()
    try:
        data = r.read()
    except (http.client.IncompleteRead, OSError) as e:
        data = getattr(e, "partial", b"")
    conn.close()
    return r.status, r.getheader("content-type") or "", data.decode("utf-8", "replace")


def test_no_internet_never_ends_the_lease_loop_or_loses_the_machine():
    rp = CA.Runpod("fake-runpod-key")
    srv = CA.Server(rp, "qwen4", CA.SERVER_MODELS["qwen4"], 1.5)
    srv.start()
    relay = CA.Relay(srv.url, server=srv)
    online, saved_retry, crashes, hook = CA.RUNPOD_API, CA.WAKE_RETRY_SEC, [], threading.excepthook
    threading.excepthook = lambda a: crashes.append(f"{a.exc_type.__name__}: {a.exc_value}")
    try:
        srv.quiet, srv.idle_sec = True, 600   # as in a driven session
        check(wait_for(lambda: FAKE.renewals >= 1), "the lease is renewed")
        CA.RUNPOD_API = OFFLINE_API
        check(wait_for(lambda: log_events("lease_failed")), "a renewal without internet fails...")
        check(srv._lease.is_alive() and not crashes, f"...and is only logged; the loop goes on: {crashes}")
        real = srv._renew_once
        srv._renew_once = lambda: 1 / 0   # any other surprise inside one round
        check(wait_for(lambda: log_events("lease_loop_error")), "a surprise in one round is logged...")
        srv._renew_once = real
        check(srv._lease.is_alive() and not crashes, f"...and the loop goes on: {crashes}")
        srv.idle_sec = 0.1   # idle now: the switch-off runs while the internet is down (14:19 that day)
        check(wait_for(lambda: log_events("delete_unconfirmed"), 20), "the switch-off ran and could not confirm")
        check(srv._lease.is_alive() and not crashes, f"the lease loop survives it: {crashes}")
        check(srv.pod_id == "pod1" and "pod1" in FAKE.pods and (CA.STATE / "servers" / "pod1.json").exists(),
              "the machine it could not delete stays on the list")
        srv.idle_sec = 600   # the owner is back before the next round, Runpod's API still out of reach
        code, _ = model_call(relay, key=srv.key)
        check(code == 200 and FAKE.messages[-1]["pod"] == "pod1" and len(FAKE.created) == 1,
              f"the owner's next message reaches that same machine, no new one rented: {code} {len(FAKE.created)}")
        CA.RUNPOD_API = online
        renewed = FAKE.renewals
        check(wait_for(lambda: FAKE.renewals > renewed, 15), "back online, its lease is renewed again")
        srv.idle_sec = 0.1
        check(wait_for(lambda: srv.pod_id is None and FAKE.pods == {}, 15), "and once idle, the next round deletes it")
        CA.RUNPOD_API, CA.WAKE_RETRY_SEC = OFFLINE_API, 0
        srv.idle_sec = 600
        code, ans = model_call(relay, key=srv.key)
        check(code == 503 and "did not answer" in ans["error"]["message"] and len(FAKE.created) == 1,
              f"a message while Runpod is out of reach starts nothing and says why: {code} {ans}")
        CA.RUNPOD_API = online
        code, _ = model_call(relay, key=srv.key)
        check(code == 200 and len(FAKE.created) == 2, f"online again, the next message starts a machine: {code}")
        check(not crashes, f"no thread ever died: {crashes}")
    finally:
        threading.excepthook = hook
        CA.RUNPOD_API, CA.WAKE_RETRY_SEC = online, saved_retry
        relay.close()
        srv.stop()
    check(FAKE.pods == {}, "nothing left running")


def test_a_switch_off_or_rental_whose_answer_was_lost_is_handled_safely():
    rp = CA.Runpod("fake-runpod-key")
    srv = CA.Server(rp, "qwen4", CA.SERVER_MODELS["qwen4"], 1.5)
    srv.start()
    relay = CA.Relay(srv.url, server=srv)
    try:
        srv.quiet, srv.idle_sec = True, 0   # the lease loop only renews here
        FAKE.pod_get_broken = True          # the delete goes through; Runpod's answers about it fail
        srv._delete_current(keep=True)      # the idle switch-off
        check(srv.pod_id == "pod1" and "pod1" not in FAKE.pods and log_events("delete_unconfirmed"),
              "deleted at Runpod, not confirmed: still on the list")
        FAKE.pod_get_broken = False
        code, _ = model_call(relay, key=srv.key)
        check(code == 200 and FAKE.messages[-1]["pod"] == "pod2",
              f"the owner's next message asks Runpod first, finds it gone and starts a new machine: {code}")
        srv._delete_current()
        FAKE.cut_creates = 1   # a rental that gets no answer may still have made a machine
        code, ans = model_call(relay, key=srv.key)
        check(code == 503 and "did not answer" in ans["error"]["message"] and len(FAKE.created) == 2,
              f"so no second machine is rented after it: {code} {len(FAKE.created)}")
    finally:
        FAKE.pod_get_broken, FAKE.cut_creates = False, 0
        relay.close()
        srv.stop()
    check(FAKE.pods == {}, "nothing left running")


def test_no_internet_at_start_says_so_in_one_line():
    for args in (["server-status"], ["server-stop"], ["ask", "server", "hi"], ["server", "--no-phone"]):
        r = run_alt(*args, extra_env={"CLAUDE_ALT_RUNPOD_API": OFFLINE_API}, timeout=60)
        out = (r.stdout + r.stderr).strip()
        check(r.returncode == 1 and "Traceback" not in out and "reach Runpod" in out and len(out.splitlines()) == 1,
              f"{args}: one plain line, no traceback: rc {r.returncode} {out[-800:]!r}")
    check(not FAKE.created, "and nothing was rented")


def test_relay_rides_out_a_short_drop_before_the_answer_starts():
    rp = CA.Runpod("fake-runpod-key")
    srv = CA.Server(rp, "qwen4", CA.SERVER_MODELS["qwen4"], 1.5)
    srv.start()
    relay = CA.Relay(srv.url, server=srv)
    saved = CA.RELAY_RETRY_SEC, CA.RELAY_PAUSE_SEC
    CA.RELAY_PAUSE_SEC = 0.05
    try:
        FAKE.cut_calls = 3   # 19 Dec: the line dropped three times before the answer started
        code, ans = model_call(relay, key=srv.key)
        check(code == 200 and ans["content"][0]["text"] == "pong" and FAKE.model_calls == 4,
              f"cut three times: still one answer and no error: {code} {FAKE.model_calls}")
        FAKE.statuses = [524, 524]   # Runpod's proxy gave up waiting for a busy server
        code, ans = model_call(relay, key=srv.key)
        check(code == 200 and FAKE.model_calls == 7, f"two 524s: still one answer: {code} {FAKE.model_calls}")
        check(len(log_events("relay_retry")) == 5 and len(log_events("relay_recovered")) == 2, "each try is logged")
        FAKE.cut_after_start = True
        code, _, text = relay_raw(relay, key=srv.key, stream=True)
        check(code == 200 and "message_start" in text and "message_stop" not in text and FAKE.model_calls == 8,
              f"a drop after the answer started is never sent again (Claude Code re-sends it): {FAKE.model_calls}")
        FAKE.cut_calls = 2
        code, _, _ = relay_raw(relay, path="/v1/messages/count_tokens?beta=true", key=srv.key)
        check(code == 502 and FAKE.cut_calls == 1, f"only model calls wait; a token count fails at once: {code}")
        CA.RELAY_RETRY_SEC, FAKE.cut_calls = 1.5, 10 ** 6
        t = time.time()
        code, _, text = relay_raw(relay, key=srv.key)
        took = time.time() - t
        check(code == 502 and "could not reach" in text and 1.0 < took < 6,
              f"a line that stays down ends with the error after the waiting time: {code} {took:.1f}s")
        FAKE.cut_calls, FAKE.statuses = 0, [524] * 100
        code, ctype, _ = relay_raw(relay, key=srv.key)
        check(code == 524 and "text/html" in ctype, f"so does a server that stays busy (Runpod's own answer): {code}")
        check(len(log_events("relay_gave_up")) == 2, "giving up is logged")
        FAKE.statuses = []
        CA.RELAY_RETRY_SEC, FAKE.cut_calls = 60, 10 ** 6   # the owner presses Esc while it waits
        before = FAKE.model_calls
        s = socket.create_connection(("127.0.0.1", relay.httpd.server_address[1]))
        body = json.dumps({"model": "qwen4", "max_tokens": 16, "messages": [{"role": "user", "content": "hi"}]}).encode()
        s.sendall(b"POST /v1/messages HTTP/1.1\r\nHost: x\r\ncontent-type: application/json\r\n"
                  + f"authorization: Bearer {srv.key}\r\ncontent-length: {len(body)}\r\n\r\n".encode() + body)
        check(wait_for(lambda: FAKE.model_calls >= before + 3), "it is trying again")
        s.close()
        check(wait_for(lambda: srv.busy == 0 and log_events("relay_client_gone")), "Esc: it stops waiting at once")
        calls = FAKE.model_calls
        time.sleep(1)
        check(FAKE.model_calls == calls, "and nothing more reaches the server")
    finally:
        CA.RELAY_RETRY_SEC, CA.RELAY_PAUSE_SEC = saved
        FAKE.cut_calls, FAKE.statuses = 0, []
        relay.close()
        srv.stop()
    check(FAKE.pods == {}, "nothing left running")


def test_real_claude_code_never_sees_a_drop_the_relay_rode_out():
    FAKE.cut_calls, FAKE.statuses = 2, [524]
    r = run_alt("ask", "server", "say pong", extra_env={"CLAUDE_ALT_RELAY_PAUSE_SEC": "0.05"})
    check(r.returncode == 0 and "pong" in r.stdout, f"the real Claude Code gets its answer: rc {r.returncode} "
                                                    f"{r.stdout[-400:]!r} {r.stderr[-400:]!r}")
    check(len(log_events("relay_retry")) == 3 and log_events("relay_recovered"), "after the relay tried three more times")
    check(FAKE.pods == {}, "nothing left running")


class SseLines:
    """A streamed answer as the relay reads it, one line at a time."""

    def __init__(self, text):
        self.lines = [x.encode() + b"\n" for x in text.split("\n")]

    def readline(self):
        return self.lines.pop(0) if self.lines else b""


def sse(*events):
    return "\n".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n" for e in events)


def test_a_one_piece_answer_is_put_together_like_the_sdk_does():
    start = {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "model": "qwen4",
             "content": [], "stop_reason": None, "stop_sequence": None,
             "usage": {"input_tokens": 120, "output_tokens": 1, "cache_read_input_tokens": 100}}}
    blocks = [
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Plan it. "}},
        {"type": "ping"},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Then act."}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Running it "}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "now."}},
        {"type": "content_block_stop", "index": 1},
        {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {}}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"command": "ec'}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": 'ho hi", "timeout": 5}'}},
        {"type": "content_block_stop", "index": 2},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None}, "usage": {"output_tokens": 42}},
    ]
    stream = ": keep-alive\n\n" + sse(start, *blocks, {"type": "message_stop"})
    code, msg = CA.one_piece_answer(SseLines(stream))
    check(code == 200 and msg == {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "qwen4",
        "content": [{"type": "thinking", "thinking": "Plan it. Then act.", "signature": "sig"},
                    {"type": "text", "text": "Running it now."},
                    {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "echo hi", "timeout": 5}}],
        "stop_reason": "tool_use", "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 42, "cache_read_input_tokens": 100}}, f"thinking, text and a tool call: {msg}")
    code, msg = CA.one_piece_answer(SseLines(sse(start, {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}})))
    check(code == 500 and msg == {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}, f"an error event: {code} {msg}")
    code, _ = CA.one_piece_answer(SseLines(sse({"type": "error", "error": {"type": "invalid_request_error", "message": "x"}})))
    check(code == 400, "a refused request stays a 400")
    try:
        CA.one_piece_answer(SseLines(sse(start, *blocks)))
        check(False, "a stream cut before message_stop must not pass as an answer")
    except http.client.IncompleteRead:
        pass


def test_relay_streams_a_one_piece_call_and_hands_it_over_whole():
    rp = CA.Runpod("fake-runpod-key")
    srv = CA.Server(rp, "qwen4", CA.SERVER_MODELS["qwen4"], 1.5)
    srv.start()
    relay = CA.Relay(srv.url, server=srv)
    saved = CA.RELAY_PAUSE_SEC
    CA.RELAY_PAUSE_SEC = 0.05
    try:
        code, ctype, text = relay_raw(relay, key=srv.key)
        answer = json.loads(text)
        direct = json.loads(urllib.request.urlopen(urllib.request.Request(
            srv.url + "/v1/messages", data=json.dumps({"model": "qwen4", "max_tokens": 16, "messages": [
                {"role": "user", "content": "hi"}]}).encode(), headers={"content-type": "application/json"}), timeout=30).read())
        same = lambda m: {k: v for k, v in m.items() if k != "id"}  # noqa: E731
        check(code == 200 and "application/json" in ctype and FAKE.messages[-2]["stream"] is True
              and same(answer) == same(direct), f"streamed from the server, handed over whole, the same answer: {answer} | {direct}")
        check([e.get("status") for e in log_events("one_piece")] == [200], "and logged")
        calls = FAKE.model_calls
        FAKE.cut_after_start = True   # the line drops while it comes in: nothing went out yet, so it goes again
        code, _, text = relay_raw(relay, key=srv.key)
        check(code == 200 and json.loads(text)["content"][0]["text"] == "pong" and FAKE.model_calls == calls + 2,
              f"a cut while it comes in is sent again: {code} {FAKE.model_calls - calls}")
        code, ctype, text = relay_raw(relay, key=srv.key, stream=True)
        check(code == 200 and "text/event-stream" in ctype and "message_stop" in text and FAKE.messages[-1]["stream"],
              "a streamed call is passed through as before")
        FAKE.slow_start = 20   # the owner presses Esc while a long one-piece answer is still on its way
        s = socket.create_connection(("127.0.0.1", relay.httpd.server_address[1]))
        body = json.dumps({"model": "qwen4", "max_tokens": 16, "messages": [{"role": "user", "content": "hi"}]}).encode()
        s.sendall(b"POST /v1/messages HTTP/1.1\r\nHost: x\r\ncontent-type: application/json\r\n"
                  + f"authorization: Bearer {srv.key}\r\ncontent-length: {len(body)}\r\n\r\n".encode() + body)
        check(wait_for(lambda: srv.busy == 1), "it is waiting for the answer")
        time.sleep(1)
        s.close()
        check(wait_for(lambda: srv.busy == 0 and log_events("relay_client_gone"), 6),
              "Esc: it stops collecting, which closes the line to the server")
    finally:
        CA.RELAY_PAUSE_SEC = saved
        relay.close()
        srv.stop()
    check(FAKE.pods == {}, "nothing left running")


def test_real_claude_code_re_sent_in_one_piece_gets_its_answer():
    FAKE.cut_comments_only = True   # 19 Dec: the line dropped while the server was still re-reading the chat
    r = run_alt("ask", "server", "say pong", extra_env={"CLAUDE_ALT_RELAY_PAUSE_SEC": "0.05"})
    check(r.returncode == 0 and "pong" in r.stdout, f"the real Claude Code gets its answer: rc {r.returncode} "
                                                    f"{r.stdout[-400:]!r} {r.stderr[-400:]!r}")
    asked = [m["stream"] for m in FAKE.messages]
    check(asked == [True, True] and [e.get("status") for e in log_events("one_piece")] == [200],
          f"its re-send in one piece reached the server as a stream: {asked} {log_events('one_piece')}")
    check(FAKE.pods == {}, "nothing left running")


def test_a_relay_thread_that_fails_never_prints_over_the_session():
    relay = CA.Relay("http://127.0.0.1:9")
    saved, sys.stderr = sys.stderr, io.StringIO()
    try:
        try:
            raise ValueError("a surprise")
        except ValueError:
            relay.httpd.handle_error(None, ("127.0.0.1", 1))
        printed = sys.stderr.getvalue()
    finally:
        sys.stderr = saved
        relay.close()
    check(printed == "" and any("a surprise" in e.get("error", "") for e in log_events("relay_crash")),
          f"logged, not printed: {printed!r}")


def read_lines(proc):
    """A queue fed with the process's output lines."""
    import queue
    q = queue.Queue()
    threading.Thread(target=lambda: [q.put(line) for line in proc.stdout], daemon=True).start()
    return q


def until_result(q, secs=90):
    import queue
    end, seen = time.time() + secs, []
    while time.time() < end:
        try:
            line = q.get(timeout=max(0.1, end - time.time()))
        except queue.Empty:
            break
        seen.append(line)
        if line.startswith("{") and '"type":"result"' in line.replace(" ", ""):
            return json.loads(line), seen
    raise AssertionError("no result: " + "".join(seen)[-1500:])


def test_driven_session_sleeps_when_idle_and_wakes_for_the_same_chat():
    repo = git_repo("idle-repo", {"README.md": "hi\n"})
    env = dict(ENV, CLAUDE_ALT_IDLE_MIN="0.25")   # 15 seconds: longer than Claude Code takes to open
    proc = subprocess.Popen([sys.executable, str(SCRIPT), "server", "--no-phone", "--", "-p", "--input-format", "stream-json",
                             "--output-format", "stream-json", "--verbose"], cwd=repo, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    q = read_lines(proc)
    say_ = lambda text: (proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"),  # noqa: E731
                         proc.stdin.flush())
    try:
        say_("the code word is plum-77; answer ok")
        first, lines = until_result(q)
        calls = len(FAKE.messages)
        gone = wait_for(lambda: FAKE.pods == {}, 30)
        check(gone and proc.poll() is None and len(FAKE.created) == 1,
              f"idle: the machine is deleted while the session stays open: pods {FAKE.pods}, exit {proc.poll()}, "
              f"machines {len(FAKE.created)}, said: {''.join(l for l in lines if not l.startswith('{'))[-800:]}")
        time.sleep(2)
        check(len(FAKE.messages) == calls, f"an idle Claude Code calls nothing on its own: {len(FAKE.messages) - calls}")
        say_("what was the code word?")
        second, _ = until_result(q)
        main = [m for m in FAKE.messages if m.get("tools")]
        check(len(FAKE.created) == 2 and main[-1]["pod"] == "pod2" and "plum-77" in main[-1]["convo"]
              and not second.get("is_error"),
              f"the next message woke a new machine, which got the whole chat: {len(FAKE.created)} {main[-1]['pod']}")
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
    check(FAKE.pods == {}, "closing the session deletes everything")


def test_continue_goes_on_with_the_same_chat_on_a_new_server():
    repo = git_repo("resume-repo", {"README.md": "hi\n"})
    folder = CA.project_dir(repo)   # Claude Code's real chats folder, as for every real session in this file
    try:
        r1 = drive("the code word is plum-77; answer ok", repo)
        check(r1.returncode == 0 and len(FAKE.created) == 1, f"a first chat: {(r1.stdout + r1.stderr)[-500:]}")
        chats = CA.alt_chats(repo)
        check(len(chats) == 1 and "plum-77" in chats[0][2], f"it is an alt chat: {chats}")
        r2 = run_alt("server", "--no-phone", "-c", "--", "-p", "what was the code word?", cwd=repo)
        out = r2.stdout + r2.stderr
        main = [m for m in FAKE.messages if m.get("tools")]
        check(r2.returncode == 0 and "going on with your latest alt chat here" in out and len(FAKE.created) == 2
              and main[-1]["pod"] == "pod2" and "plum-77" in main[-1]["convo"],
              f"-c resumed that chat on a new machine, with what came before: {out[-600:]}")
        path = folder / f"{chats[0][0]}.jsonl"
        record = path.read_text(encoding="utf-8")
        check("ALT · qwen4" in record and CA.chat_title(path) == "ALT · qwen4", "the chat carries its ALT name")
        # Plan 3m: the owner names it (Claude Code's own --name saves the same record as /rename), then reopens it.
        r3 = run_alt("server", "--no-phone", "-c", "--", "--name", "Shop chat", "-p", "answer ok", cwd=repo)
        check(r3.returncode == 0 and CA.chat_title(path) == "Shop chat",
              f"the owner named the chat: {CA.chat_title(path)!r} {(r3.stdout + r3.stderr)[-300:]}")
        r4 = run_alt("server", "--no-phone", "-c", "--", "-p", "answer ok again", cwd=repo)
        record = path.read_text(encoding="utf-8")
        check(r4.returncode == 0 and CA.chat_title(path) == "Shop chat"
              and record.rfind("ALT · qwen4") < record.rfind("Shop chat")
              and "going on with your latest alt chat here: Shop chat · " in r4.stdout + r4.stderr,
              f"reopened by claude-alt, it keeps the owner's name: {CA.chat_title(path)!r} {(r4.stdout + r4.stderr)[-300:]}")
        listed = run_alt("-r", cwd=repo, input_text="\n")
        check(" 1. Shop chat · " in listed.stdout and "nothing started." in listed.stdout + listed.stderr,
              f"claude-alt -r lists it by the owner's name: {listed.stdout[-300:]}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    check(FAKE.pods == {}, "every machine deleted")


def relay_call(relay, msgs, stream=False, key="k"):
    """One model call through the relay, as Claude Code makes it: (status, content type, text)."""
    body = json.dumps({"model": "qwen4", "max_tokens": 64, "stream": stream, "messages": msgs,
                       "tools": [{"name": "Bash", "description": "run a command", "input_schema": {
                           "type": "object", "properties": {"command": {"type": "string"}}}}]}).encode()
    req = urllib.request.Request(relay.url + "/v1/messages?beta=true", data=body,
                                 headers={"content-type": "application/json", "authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, r.headers.get("content-type") or "", r.read().decode("utf-8")


def test_relay_notes_a_repeat_and_ends_the_tenth_itself():
    relay = CA.Relay(f"http://127.0.0.1:{PORT_}/proxy/pod1-8080")
    srv = CA.Server(CA.Runpod("fake-runpod-key"), "qwen4", CA.SERVER_MODELS["qwen4"], 1.5)
    off = CA.Relay("http://127.0.0.1:9", server=srv)   # a driven session whose machine is off while idle
    phone_env = CA.TELEGRAM_ENV
    try:
        code, _, _ = relay_call(relay, looping(4))
        check(code == 200 and NOTE_MARK not in FAKE.messages[-1]["result_text"], "4 repeats: sent on unchanged")
        code, _, _ = relay_call(relay, looping(5))
        res = FAKE.messages[-1]["results_list"]
        check(code == 200 and "5 times in a row" in res[-1] and NOTE_MARK not in res[-2],
              f"the 5th answer reaches the model with the note, the 4th without: {res[-2:]}")
        sent_before = len(FAKE.messages)
        code, kind, text = relay_call(relay, looping(10))
        ans = json.loads(text)
        check(code == 200 and len(FAKE.messages) == sent_before and ans["stop_reason"] == "end_turn"
              and ans["role"] == "assistant" and "stopped a loop" in ans["content"][0]["text"]
              and "10 times in a row" in ans["content"][0]["text"] and ans["usage"]["input_tokens"] > 0,
              f"the 10th: the relay answers and ends the turn, nothing reaches the model: {ans}")
        code, kind, text = relay_call(relay, looping(10), stream=True)
        events = re.findall(r"^event: (\w+)$", text, re.M)
        datas = [json.loads(d) for d in re.findall(r"^data: (.+)$", text, re.M)]
        check(code == 200 and "text/event-stream" in kind and len(FAKE.messages) == sent_before
              and events == ["message_start", "content_block_start", "content_block_delta", "content_block_stop",
                             "message_delta", "message_stop"]
              and [d["type"] for d in datas] == events and datas[4]["delta"]["stop_reason"] == "end_turn"
              and "stopped a loop" in datas[2]["delta"]["text"], f"and as a stream: {text[:600]}")
        code, _, _ = relay_call(relay, looping(10) + [{"role": "assistant", "content": [{"type": "text", "text": "x"}]},
                                                      {"role": "user", "content": "try something else"}])
        check(code == 200 and len(FAKE.messages) == sent_before + 1, "the owner's next message goes to the model as usual")
        phone_env.parent.mkdir(parents=True, exist_ok=True)
        phone_env.write_text(f"TELEGRAM_BOT_TOKEN={STUDIO_TOKEN}\n", encoding="utf-8")
        from_phone = '<channel source="plugin:telegram:telegram" chat_id="4242" message_id="7" user="z">\nexecute it\n</channel>'
        FAKE.tg_calls.clear()
        relay_call(relay, looping(10, first=from_phone))    # a session without the phone: nothing to it
        relay.phone = CA.phone_note
        relay_call(relay, looping(10))                      # a chat with no phone messages: nothing either
        relay_call(relay, looping(10, first=from_phone))
        # The line goes out just after the answer, so Claude Code never waits on Telegram.
        notes = lambda: [c for c in FAKE.tg_calls if c["method"] == "sendMessage"]  # noqa: E731
        wait_for(lambda: notes(), 8)
        time.sleep(0.5)
        check(len(notes()) == 1 and str(notes()[0]["chat_id"]) == "4242" and "stopped a loop" in notes()[0]["text"]
              and "**" not in notes()[0]["text"], f"one plain line, to the chat the owner's last phone message came from, "
                                                  f"and none without the phone or its messages: {notes()}")
        code, _, text = relay_call(off, looping(10))
        check(code == 200 and "stopped a loop" in text and not FAKE.created and srv.pod_id is None,
              "a loop stopped while the machine is off wakes nothing")
        events = [json.loads(line).get("event") for line in (CA.STATE / "log.jsonl").read_text(encoding="utf-8").splitlines()]
        check("loop_note" in events and "loop_stop" in events, "both are in the launcher's log")
        # two steps taking turns (plan 3r)
        (CA.STATE / "log.jsonl").unlink()
        FAKE.tg_calls.clear()
        relay_call(relay, circle(5))
        res = FAKE.messages[-1]["results_list"]
        check(CIRCLE_MARK in res[-1] and "5 times in a row" in res[-1] and CIRCLE_MARK not in res[-2],
              f"the answer that ends the 5th round reaches the model with the note: {res[-2:]}")
        relay_call(relay, circle(5, more=1))
        check(FAKE.messages[-1]["results_list"][:-1] == res, "and it stays as it was while the 6th goes on")
        check([(e["repeats"], e["steps"]) for e in log_events("loop_note")] == [(5, 2)], "logged once, with the steps in a round")
        sent_before = len(FAKE.messages)
        code, _, text = relay_call(relay, circle(10, first=from_phone))
        ans = json.loads(text)
        check(code == 200 and len(FAKE.messages) == sent_before and ans["stop_reason"] == "end_turn"
              and "stopped a loop: the same 2 steps went round with the same results 10 times in a row" in ans["content"][0]["text"],
              f"the 10th round ends the turn, nothing reaches the model: {ans}")
        wait_for(lambda: notes(), 8)
        check(len(notes()) == 1 and "went round the same 2 steps 10 times" in notes()[0]["text"]
              and [(e["repeats"], e["steps"]) for e in log_events("loop_stop")] == [(10, 2)], f"and the owner's phone hears it: {notes()}")
    finally:
        relay.close()
        off.close()
        srv.stop()
        phone_env.unlink(missing_ok=True)


def test_real_claude_code_ends_a_looping_turn():
    repo = git_repo("loop-repo", {"README.md": "hi\n"})
    FAKE.script = [("Bash", {"command": "echo same", "description": "check again"})] * 15   # never changes its mind
    r = drive("keep checking until it changes", repo)
    out = r.stdout + r.stderr
    main = [m for m in FAKE.messages if m.get("tools")]
    check(r.returncode == 0 and len(main) == 10 and main[-1]["results"] == 9,
          f"ten model calls (the 10th repeat's answer never reached the model): {len(main)} / {out[-800:]}")
    answers = {a.split("\n\n<system-reminder>")[0] for a in main[-1]["results_list"]}
    check(answers == {"same"}, f"Claude Code's own answers were identical: {answers}")
    noted = [m for m in main if NOTE_MARK in m["result_text"]]
    check(len(noted) == 5 and noted[0]["results"] == 5, "the calls after the 5th to 9th repeat carried the note")
    check("stopped a loop" in out and "API Error" not in out, f"the turn ended cleanly, saying why: {out[-500:]}")
    check(FAKE.pods == {}, "the server is deleted")


def test_real_claude_code_ends_a_turn_going_round_two_steps():
    """20 Dec's circle with the real Claude Code: two commands taking turns, every answer the same."""
    repo = git_repo("circle-repo", {"README.md": "hi\n"})
    FAKE.script = [("Bash", {"command": f"echo {w}", "description": f"check {w}"}) for w in ("one", "two")] * 15
    r = drive("keep at it until it passes", repo)
    out = r.stdout + r.stderr
    main = [m for m in FAKE.messages if m.get("tools")]
    check(r.returncode == 0 and len(main) == 20 and main[-1]["results"] == 19,
          f"twenty model calls (the 10th round's last answer never reached the model): {len(main)} / {out[-800:]}")
    noted = [m["results"] for m in main if CIRCLE_MARK in m["result_text"]]
    check(noted == list(range(10, 20)), f"every call from the end of the 5th round carried a note: {noted}")
    check("stopped a loop: the same 2 steps" in out and "API Error" not in out, f"the turn ended cleanly, saying why: {out[-500:]}")
    check(FAKE.pods == {}, "the server is deleted")


# ---- thinking loops and the owner's phone (plan 3p, 19 Dec): 19 answers stuck writing one 4-character pattern
# inside the thinking until the answer limit, and six hours without a word to the owner's phone.

def varied(n, seed=0):
    """Healthy thinking: n characters in which nothing repeats back to back."""
    parts, i = [], seed
    while sum(len(p) + 1 for p in parts) < n:
        parts.append(f"step {i} checks file_{i * 7 % 101}.ts near line {i * 13 % 997}, then "
                     f"{('reads', 'edits', 'runs', 'greps')[i % 4]} part {i * 31 % 89};")
        i += 1
    return " ".join(parts)[:n]


def fed_in_pieces(watch, text, seed=7):
    """Feeds text the way a stream brings it, 1 to 300 characters at a time: where it fired, or None."""
    import random
    rnd, at = random.Random(seed), 0
    while at < len(text):
        n = rnd.randint(1, 300)
        if watch.feed(text[at:at + n]):
            return at + n
        at += n
    return None


def test_a_stuck_thought_is_spotted_the_way_the_backtest_found():
    check(fed_in_pieces(CA.ThinkWatch(), varied(60_000)) is None, "a long healthy thought is never taken for a loop")
    stuck = varied(3_000) + "→ .." * 2_000
    at = fed_in_pieces(CA.ThinkWatch(), stuck)
    check(at is not None and at <= 3_000 + 800, f"the 19 Dec pattern is caught within a few hundred characters: {at}")
    once = CA.ThinkWatch()
    check(once.feed(stuck) and once.fired and not once.feed("→ .." * 100), "in one piece too, and reported once")
    quote = varied(260, 900)
    check(fed_in_pieces(CA.ThinkWatch(), varied(400, 2000) + quote + varied(410, 3000) + quote + varied(390, 4000) + quote) is None,
          "one long passage quoted three times in different places is not a loop (checked at every character, "
          "4 healthy thoughts of the owner's chat were cut that way)")
    check(fed_in_pieces(CA.ThinkWatch(), varied(500, 5000) + quote * 30) is not None, "a long passage repeating back to back is")
    events = [{"type": "message_start", "message": {"id": "msg_x"}},
              {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
              {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "plan"}},
              {"type": "content_block_stop", "index": 0},
              {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
              {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Sending it now."}},
              {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "name": "Bash"}},
              {"type": "content_block_start", "index": 3, "content_block": {"type": "tool_use",
                                                                            "name": "mcp__plugin_telegram_telegram__reply"}},
              {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}]
    a = CA.AnswerWatch()
    hits = [a.line(x.encode() + b"\n") for x in (": keep-alive\n\n" + sse(*events)).split("\n")]
    check(not any(hits) and a.id == "msg_x" and a.tools == ["Bash", "mcp__plugin_telegram_telegram__reply"]
          and a.text == "Sending it now." and a.stop == "tool_use" and not a.cut, f"an answer read as it passes: {vars(a)}")
    two = CA.AnswerWatch()
    for i, (name, parts) in enumerate((("Bash", ['{"command": "ls', ' -la"}']), ("Read", ['{"file_path": "a.ts"}']))):
        two.event({"type": "content_block_start", "index": i, "content_block": {"type": "tool_use", "name": name, "input": {}}})
        for part in parts:
            two.event({"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": part}})
    check(two.tools == ["Bash", "Read"] and two.calls == ['Bash{"command": "ls -la"}', 'Read{"file_path": "a.ts"}'],
          f"each tool call is heard whole, name and input: {two.calls}")
    loop = CA.AnswerWatch()
    hits = [loop.event({"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "→ .." * 10}})
            for _ in range(40)]
    check(hits.count(True) == 1, "a stuck thought is reported once")


def test_relay_ends_a_stuck_thought_and_the_answer_still_arrives():
    relay = CA.Relay(f"http://127.0.0.1:{PORT_}/proxy/pod1-8080")
    try:
        FAKE.think_loop = 1
        code, _, text = relay_call(relay, [{"role": "user", "content": "fix the build"}], stream=True)
        datas = [json.loads(d) for d in re.findall(r"^data: (.+)$", text, re.M)]
        mid = datas[0]["message"]["id"]
        thought = "".join(d["delta"].get("thinking", "") for d in datas if d["type"] == "content_block_delta")
        check(code == 200 and FAKE.controls == [{"id": mid, "action": "reasoning_end", "auth": "Bearer k"}],
              f"the relay asked the server to end that thought, by its id, with the session key: {FAKE.controls}")
        check(thought.endswith(CA.THINK_STOP_LINE) and thought.count("→ ..") < 300,
              f"within a few hundred characters, then Qwen's line: {thought.count('→ ..')} repeats")
        check([d["type"] for d in datas][-5:] == ["content_block_start", "content_block_delta", "content_block_stop",
                                                  "message_delta", "message_stop"]
              and datas[-4]["delta"]["text"] == "pong" and datas[-2]["delta"]["stop_reason"] == "end_turn",
              "and the answer follows in the same stream, untouched")
        check(FAKE.messages[-1]["extra"] == {"reasoning_control": True}, f"each model call arms it: {FAKE.messages[-1]['extra']}")
        check(wait_for(lambda: [e.get("ok") for e in log_events("thinking_loop_cut")] == [True]), "and the launcher's log says so")
        FAKE.think_text = varied(20_000)
        code, _, text = relay_call(relay, [{"role": "user", "content": "plan it"}], stream=True)
        check(code == 200 and len(FAKE.controls) == 1 and '"pong"' in text, "a long healthy thought runs to its end untouched")
        FAKE.think_text, FAKE.think_loop = "", 1
        code, kind, text = relay_call(relay, [{"role": "user", "content": "again"}])   # Claude Code's re-send in one piece
        ans = json.loads(text)
        check(code == 200 and "application/json" in kind and len(FAKE.controls) == 2
              and ans["content"][0]["thinking"].endswith(CA.THINK_STOP_LINE) and ans["content"][1]["text"] == "pong"
              and ans["stop_reason"] == "end_turn", f"an answer handed over whole has it ended the same way: {str(ans)[:300]}")
    finally:
        relay.close()


def phone_msg(text, mid):
    return f'<channel source="plugin:telegram:telegram" chat_id="4242" message_id="{mid}" user="z">\n{text}\n</channel>'


def phone_lines():
    return [c["text"] for c in FAKE.tg_calls if c["method"] == "sendMessage"]


def tool_turn(first, name="Bash", inp=None, answer="ok"):
    """A conversation after one tool step: the owner's message, the model's call, the tool's answer."""
    return [{"role": "user", "content": first},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_0", "name": name,
                                               "input": inp or {"command": "npm run build"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_0", "content": answer}]}]


def test_phone_hears_when_a_task_stops_and_how_it_goes():
    saved = CA.STOP_GRACE_SEC, CA.PROGRESS_SEC, CA.WATCH_SEC, CA.RELAY_RETRY_SEC, CA.RELAY_PAUSE_SEC
    CA.STOP_GRACE_SEC, CA.PROGRESS_SEC, CA.WATCH_SEC, CA.RELAY_RETRY_SEC, CA.RELAY_PAUSE_SEC = 0.5, 1.5, 0.05, 0.3, 0.05
    quiet = CA.Relay(f"http://127.0.0.1:{PORT_}/proxy/pod1-8080")   # a session without the phone
    relay = CA.Relay(f"http://127.0.0.1:{PORT_}/proxy/pod1-8080")
    relay.phone = CA.phone_note
    phone_env = CA.TELEGRAM_ENV
    phone_env.parent.mkdir(parents=True, exist_ok=True)
    phone_env.write_text(f"TELEGRAM_BOT_TOKEN={STUDIO_TOKEN}\n", encoding="utf-8")
    try:
        relay_call(quiet, [{"role": "user", "content": phone_msg("check the build", 1)}])
        relay_call(relay, [{"role": "user", "content": "check the build"}])
        relay_call(relay, [{"role": "user", "content": phone_msg("earlier", 2)}, {"role": "assistant", "content": "done"},
                           {"role": "user", "content": "now this, typed at the laptop"}])
        time.sleep(1)
        check(phone_lines() == [], f"nothing without the phone, nor for messages typed at the laptop: {phone_lines()}")
        relay_call(relay, [{"role": "user", "content": phone_msg("what is in the readme?", 20)}])
        check(wait_for(lambda: phone_lines(), 5) and phone_lines() == ["✅ Alt finished, but it did not reply here. "
                                                                      "Its last message:\n\npong"],
              f"a one-answer task with no reply to the phone: its last words: {phone_lines()}")
        FAKE.tg_calls.clear()
        FAKE.script = [("Bash", {"command": "npm run build", "description": "build"})]
        first = phone_msg("fix the build", 3)
        relay_call(relay, [{"role": "user", "content": first}])
        time.sleep(0.8)
        check(phone_lines() == [], "a step still running is not a stop")
        relay_call(relay, tool_turn(first))
        check(wait_for(lambda: phone_lines(), 5) and len(phone_lines()) == 1 and "finished" in phone_lines()[0]
              and phone_lines()[0].endswith("pong") and FAKE.tg_calls[-1]["chat_id"] == "4242",
              f"the turn ended without a reply: its last words, to the chat the message came from: {phone_lines()}")
        time.sleep(0.8)
        check(len(phone_lines()) == 1, "once")
        FAKE.tg_calls.clear()
        reply = ("mcp__plugin_telegram_telegram__reply", {"chat_id": "4242", "text": "fixed"})
        FAKE.script = [reply]
        first = phone_msg("fix it again", 4)
        relay_call(relay, [{"role": "user", "content": first}])
        relay_call(relay, tool_turn(first, *reply, answer="sent"))
        time.sleep(1.2)
        check(phone_lines() == [], f"its own reply to the phone was its last step: nothing added: {phone_lines()}")
        FAKE.script, FAKE.limit_answers = [], 2
        first = phone_msg("think hard", 5)
        relay_call(relay, [{"role": "user", "content": first}])
        time.sleep(0.3)
        check(phone_lines() == [], "an answer cut at the limit is not a stop while Claude Code can still try again")
        relay_call(relay, [{"role": "user", "content": first}, {"role": "assistant", "content": [{"type": "thinking", "thinking": "x"}]},
                           {"role": "user", "content": "Output token limit hit. Resume directly."}])
        check(wait_for(lambda: phone_lines(), 5) and len(phone_lines()) == 1 and "length limit" in phone_lines()[0]
              and "continue" in phone_lines()[0], f"once it stops trying, the phone hears why: {phone_lines()}")
        limits = log_events("answer_limit")
        check(len(limits) == 2 and all(e["thought"] > 0 and e["words"] == 0 and e["cut"] is False for e in limits),
              f"each answer cut at the limit is logged by size, thinking or words: {limits}")
        FAKE.tg_calls.clear()
        FAKE.cut_calls = 1000   # every try: the line drops before any answer
        try:
            relay_call(relay, [{"role": "user", "content": phone_msg("still there?", 6)}])
            check(False, "a server that cannot be reached gives no answer")
        except urllib.error.HTTPError as e:
            check(e.code == 502, f"the relay gave up: {e.code}")
        FAKE.cut_calls = 0
        check(wait_for(lambda: phone_lines(), 5) and "could not reach its server" in phone_lines()[0],
              f"and the phone hears that: {phone_lines()}")
        FAKE.tg_calls.clear()
        FAKE.script = [("Bash", {"command": "npm test", "description": "tests"})]
        first = phone_msg("run the tests", 7)
        relay_call(relay, [{"role": "user", "content": first}])
        check(wait_for(lambda: phone_lines(), 4) and "still working on your message" in phone_lines()[0]
              and "1 step since your message: 1 command" in phone_lines()[0], f"a progress line while a step runs: {phone_lines()}")
        relay_call(relay, tool_turn(first))
        check(wait_for(lambda: len(phone_lines()) == 2, 5) and "finished" in phone_lines()[1], f"then how it ended: {phone_lines()}")
        kinds = [e.get("kind") for e in log_events("phone_line")]
        check(kinds.count("progress") == 1 and kinds.count("stop") == 5 and all(e.get("sent") for e in log_events("phone_line")),
              f"each line is in the launcher's log: {kinds}")

        def twelve_steps(msgs, start, cmd):
            """12 more steps of a task, each answer new (so the loop stop stays out of it), then its progress line."""
            FAKE.tg_calls.clear()
            FAKE.script = [("Bash", {"command": cmd(n), "description": "check"}) for n in range(start + 13)]
            for n in range(start, start + 12):
                relay_call(relay, msgs, stream=n % 3 > 0)   # some answers streamed, some in one piece
                msgs += tool_step(n, cmd=cmd(n), answer=f"answer {n}")
            check(wait_for(lambda: phone_lines(), 8), "the progress line came")
            return phone_lines()[0]
        CA.PROGRESS_SEC = 3.0
        task = [{"role": "user", "content": phone_msg("fix the types", 8)}]
        line = twelve_steps(task, 0, lambda n: f"node -e step{n}")
        check("12 steps since your message: 12 commands" in line and "circles" not in line, f"twelve different steps: {line}")
        line = twelve_steps(task, 12, lambda n: f"node -e step{n % 2}")
        check("12 steps since the last update: 12 commands" in line and "Only 2 of those steps were different" in line
              and "Esc" in line, f"then two taking turns: it says it may be going in circles (20 Dec), counted afresh: {line}")
    finally:
        CA.STOP_GRACE_SEC, CA.PROGRESS_SEC, CA.WATCH_SEC, CA.RELAY_RETRY_SEC, CA.RELAY_PAUSE_SEC = saved
        FAKE.cut_calls = 0
        for r in (quiet, relay):
            r.close()
        phone_env.unlink(missing_ok=True)


def test_when_the_runpod_credit_runs_out_it_says_so():
    """20 Dec, 10:29: Runpod stopped the machine, its proxy answered 404 and each new rental 402, and the
    phone heard "HTTP 404"."""
    r = None
    FAKE.no_credit = True
    r = run_alt("ask", "server", "what is in the readme?", cwd=git_repo("credit-repo", {"README.md": "hi\n"}))
    out = r.stdout + r.stderr
    check(r.returncode != 0 and CA.CREDIT_OUT in out and "402" not in out and FAKE.refused_creates == 1,
          f"at a start: one plain line, after one try, not one for every card: {FAKE.refused_creates} {out[-400:]}")
    FAKE.no_credit = False
    saved = CA.STOP_GRACE_SEC, CA.WATCH_SEC, CA.WAKE_RETRY_SEC
    CA.STOP_GRACE_SEC, CA.WATCH_SEC, CA.WAKE_RETRY_SEC = 0.3, 0.05, 0
    srv = CA.Server(CA.Runpod("fake-runpod-key"), "qwen4", CA.SERVER_MODELS["qwen4"], 1.5)
    srv.start()
    relay = CA.Relay(srv.url, server=srv)
    relay.phone = CA.phone_note
    phone_env = CA.TELEGRAM_ENV
    phone_env.parent.mkdir(parents=True, exist_ok=True)
    phone_env.write_text(f"TELEGRAM_BOT_TOKEN={STUDIO_TOKEN}\n", encoding="utf-8")

    def fails(text, mid):
        """The HTTP status a message from the owner's phone ends with, and what the owner's phone then hears."""
        FAKE.tg_calls.clear()
        try:
            relay_call(relay, [{"role": "user", "content": phone_msg(text, mid)}], key=srv.key)
            code = 200
        except urllib.error.HTTPError as e:
            code = e.code
        wait_for(lambda: phone_lines(), 3)
        time.sleep(0.6)
        return code, phone_lines()
    try:
        FAKE.statuses = [404]
        code, lines = fails("fix it", 50)
        check(code == 404 and len(lines) == 1 and "answered with an error (HTTP 404)" in lines[0],
              f"a 404 while the machine runs is said as before: {code} {lines}")
        FAKE.pods.clear()   # Runpod stopped the machine
        code, lines = fails("fix it again", 51)
        check(code == 404 and len(lines) == 1 and "Runpod stopped its server" in lines[0] and "credit" in lines[0]
              and "console.runpod.io/user/billing" in lines[0] and "404" not in lines[0], f"the machine is gone: {code} {lines}")
        srv._delete_current()   # what the next lease round does
        FAKE.no_credit, FAKE.refused_creates = True, 0
        code, lines = fails("continue", 52)
        check(code == 503 and FAKE.refused_creates == 1 and len(lines) == 2 and "Waking up" in lines[0]
              and lines[1] == "❌ The alt server could not start. " + CA.CREDIT_OUT, f"the owner's reply before topping up: {code} {lines}")
        FAKE.tg_calls.clear()
        first = phone_msg("go on", 53)
        FAKE.no_credit, FAKE.script = False, [("Bash", {"command": "npm run build", "description": "build"})]
        relay_call(relay, [{"role": "user", "content": first}], key=srv.key)   # the owner topped up: a machine, a step ...
        srv._delete_current()                                                   # ... its idle switch-off during a long command
        FAKE.no_credit = True
        FAKE.tg_calls.clear()
        try:
            relay_call(relay, tool_turn(first), key=srv.key)
        except urllib.error.HTTPError as e:
            check(e.code == 503, f"no machine in the middle of a task: {e.code}")
        check(wait_for(lambda: phone_lines(), 3) and "credit ran out" in phone_lines()[-1] and "Alt stopped" in phone_lines()[-1],
              f"the stop line says why too: {phone_lines()}")
    finally:
        CA.STOP_GRACE_SEC, CA.WATCH_SEC, CA.WAKE_RETRY_SEC = saved
        FAKE.no_credit = False
        relay.close()
        srv.stop()
        phone_env.unlink(missing_ok=True)
    check(FAKE.pods == {}, "nothing left running")


def test_real_claude_code_tells_the_phone_how_its_turn_ended():
    """The real Claude Code makes the calls. A tool step and a last answer without a reply reach the phone
    as its last words, once. When every answer stops at the answer limit, Claude Code gives up and the
    phone hears that; its own follow-up calls come well inside the grace."""
    repo = git_repo("phone-repo", {"README.md": "hi\n"})
    saved = CA.STOP_GRACE_SEC, CA.WATCH_SEC
    CA.STOP_GRACE_SEC, CA.WATCH_SEC = 3.0, 0.1
    relay = CA.Relay(f"http://127.0.0.1:{PORT_}/proxy/pod1-8080")
    relay.phone = CA.phone_note
    phone_env = CA.TELEGRAM_ENV
    phone_env.parent.mkdir(parents=True, exist_ok=True)
    phone_env.write_text(f"TELEGRAM_BOT_TOKEN={STUDIO_TOKEN}\n", encoding="utf-8")
    env = CA.lane_env(relay.url, "k", "qwen4", 131072, "server")
    argv = [CA.resolve_claude()] + CA.lane_args("qwen4", "Qwen 4", "a test server", "drive", named=False)

    def run(text):   # the message goes in on stdin: on Windows, < and > in an argument reach cmd as redirections
        return subprocess.run(argv + ["-p"], input=text, env=env, cwd=repo, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=150)
    try:
        FAKE.script = [("Bash", {"command": "echo hi", "description": "say hi"})]
        r = run(phone_msg("check the readme", 31))
        main = [m for m in FAKE.messages if m.get("tools")]
        check(r.returncode == 0 and len(main) == 2 and main[-1]["extra"] == {"reasoning_control": True},
              f"a tool step and a last answer, each call armed: rc {r.returncode} {len(main)} {(r.stdout + r.stderr)[-500:]}")
        check(wait_for(lambda: phone_lines(), 10) and len(phone_lines()) == 1 and phone_lines()[0].endswith("pong"),
              f"the phone gets its last words: {phone_lines()}")
        time.sleep(3.5)
        check(len(phone_lines()) == 1, f"once, whatever Claude Code sends after its turn: {phone_lines()}")
        FAKE.tg_calls.clear()
        FAKE.messages.clear()
        FAKE.script, FAKE.limit_answers = [], 30
        r = run(phone_msg("think it through", 32))
        main = [m for m in FAKE.messages if m.get("tools")]
        gaps = [round(b["at"] - a["at"], 2) for a, b in zip(main, main[1:])]
        check(2 <= len(main) < 30 and max(gaps) < CA.STOP_GRACE_SEC,
              f"Claude Code tried again {len(main) - 1} times, each within the grace (gaps {gaps}), then gave up")
        check(wait_for(lambda: phone_lines(), 10) and len(phone_lines()) == 1 and "length limit" in phone_lines()[0],
              f"and the phone hears why it stopped: {phone_lines()} / {(r.stdout + r.stderr)[-300:]}")
    finally:
        CA.STOP_GRACE_SEC, CA.WATCH_SEC = saved
        relay.close()
        phone_env.unlink(missing_ok=True)


# ---- what the model re-reads of its own thinking (plans 3q and 3r, 20 Dec): Qwen 4 re-reads every
# thought it ever wrote and copies what it sees: a stuck pattern, and also not thinking at all.
STUCK = "Plan: check the build " + "→ .." * 300 + CA.THINK_STOP_LINE   # a thought the relay had ended


def thought_step(thought, n):
    """One step of a turn: the model's thought, words and call, then the tool's answer."""
    return [{"role": "assistant", "content": [{"type": "thinking", "thinking": thought, "signature": ""},
                                              {"type": "text", "text": f"Step {n}."},
                                              {"type": "tool_use", "id": f"toolu_{n}", "name": "Bash",
                                               "input": {"command": f"npm run step{n}"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"toolu_{n}", "content": f"done {n}"}]}]


def thoughts_in(body):
    return [b["thinking"] for m in body["messages"] if m.get("role") == "assistant" and isinstance(m.get("content"), list)
            for b in m["content"] if b.get("type") == "thinking"]


def test_what_the_model_re_reads_of_its_thinking():
    first, last = varied(900, 10) + "  \n", varied(700, 20)
    sign = varied(400, 30) + "\n\n → ..→ .." + varied(400, 40)   # the pattern's first sign, as at 13:26 on 19 Dec
    budget = varied(500, 35) + CA.THINK_STOP_LINE   # ended by the server's budget: long, not stuck
    nothing = "→ .." * 50 + CA.THINK_STOP_LINE      # stuck from its first character
    lone = {"role": "assistant", "content": [{"type": "thinking", "thinking": nothing}]}
    body = {"model": "qwen4", "messages": [{"role": "user", "content": "fix the build"}, *thought_step(first, 1),
                                           *thought_step(STUCK, 2), *thought_step(sign, 3), *thought_step(budget, 4),
                                           *thought_step(nothing, 5), *thought_step(last, 6), lone,
                                           {"role": "assistant", "content": "plain words"}, {"role": "user", "content": "go on"}]}
    sent = json.dumps(body)
    out = CA.adapt_request(body)
    check(thoughts_in(out) == [first, "Plan: check the build", varied(400, 30), varied(500, 35), last, nothing],
          f"healthy thoughts stay to the last space, a stuck one up to the pattern's first sign, one ended early up to that "
          f"line, one with nothing healthy goes unless its message holds nothing else: {[t[-25:] for t in thoughts_in(out)]}")
    others = lambda b: [(m["role"], [x for x in m["content"] if x.get("type") != "thinking"]  # noqa: E731
                         if isinstance(m["content"], list) else m["content"]) for m in b["messages"]]
    check(others(out) == others(body) and len(out["messages"]) == len(body["messages"]),
          "every word, call and tool answer stays, in order")
    check(json.dumps(body) == sent and CA.adapt_request(out) == out, "the chat Claude Code sent is untouched; twice is once")
    plain = {"model": "qwen4", "messages": [{"role": "user", "content": "hi"},
                                            {"role": "assistant", "content": [{"type": "text", "text": "hey"}]},
                                            {"role": "user", "content": "more"}]}
    check(CA.adapt_request(plain) == {**plain, "messages": plain["messages"]}, "a chat without thinking goes on unchanged")
    stuck = lambda t: bool(CA.STUCK_SIGN.search(t))  # noqa: E731
    check(stuck("→ .." * 2) and stuck("x → ..→ .. y") and stuck("so → . → . → . on") and not stuck("→ .. then → .."),
          "the pattern twice back to back is the sign; once, or apart, is not")
    check(not stuck(varied(60_000, 70)) and not any(stuck(t) for t in (
        "-" * 40, "=" * 40, " " * 40, "." * 12, "*" * 8, "a → b → c → d", "| a | b | c |", "x => y => z", "1, 2, 3, 4, 5",
        "if (a && (b || c)) { return [[1, 2], [3, 4]]; }", "const f = async () => {};\n\n    await f();\n    await g();\n")),
        "rules, lines, indents, arrows between words, tables and code are not")


def test_healthy_thoughts_stay_for_every_server_and_stuck_ones_are_cut_short():
    """Through the relay to the fake server: what reaches the model, step by step, across a new machine."""
    rp = CA.Runpod("fake-runpod-key")
    srv = CA.Server(rp, "qwen4", CA.SERVER_MODELS["qwen4"], 1.5)
    srv.start()
    relay = CA.Relay(srv.url, server=srv)

    def thought_of(text):   # the thinking of an answer as Claude Code puts it together
        if text.lstrip().startswith("{"):
            return "".join(b.get("thinking", "") for b in json.loads(text)["content"] if b.get("type") == "thinking")
        datas = [json.loads(d) for d in re.findall(r"^data: (.+)$", text, re.M)]
        return "".join(d["delta"].get("thinking", "") for d in datas if d["type"] == "content_block_delta")

    def turn(thought, then):
        return [{"role": "assistant", "content": [{"type": "thinking", "thinking": thought}, {"type": "text", "text": "pong"}]},
                {"role": "user", "content": then}]
    try:
        old = varied(800, 30)
        chat = [{"role": "user", "content": "an older task"}, *turn(old, "fix the build")]
        FAKE.think_text = varied(2500, 40)
        _, _, text = relay_call(relay, chat, stream=True, key=srv.key)
        first = thought_of(text)
        check(first == FAKE.think_text and FAKE.messages[-1]["thoughts"] == [old] and FAKE.messages[-1]["pod"] == "pod1",
              "a healthy thought from before this server goes to it too, so it sees that it thinks before it acts")
        chat += turn(first, "now the tests")
        FAKE.think_text, FAKE.think_loop = "", 1
        _, _, text = relay_call(relay, chat, stream=True, key=srv.key)
        stuck = thought_of(text)
        check(FAKE.messages[-1]["thoughts"] == [old, first] and stuck.endswith(CA.THINK_STOP_LINE), "its own come back as it wrote them")
        chat += turn("Check the docs build " + stuck, "and the docs")
        FAKE.think_text = varied(600, 50) + "→ ..→ .." + varied(600, 55)   # 19 Dec, 13:26: once inside a healthy thought
        _, kind, text = relay_call(relay, chat, key=srv.key)   # Claude Code's re-send in one piece
        sign = thought_of(text)
        want = [old, first, "Check the docs build"]
        check("application/json" in kind and FAKE.messages[-1]["thoughts"] == want and sign == FAKE.think_text,
              f"the stuck one goes back up to where it got stuck, the very next call: {[t[:25] for t in FAKE.messages[-1]['thoughts']]}")
        chat += turn(sign, "go on")
        want += [varied(600, 50)]
        FAKE.think_text = ""
        relay_call(relay, chat, stream=True, key=srv.key)
        check(FAKE.messages[-1]["thoughts"] == want and FAKE.messages[-1]["pod"] == "pod1",
              "and so does the one with its first sign, on the same server, before it can spread")
        srv._delete_current()   # the idle switch-off: the next call wakes a new machine
        relay_call(relay, chat, stream=True, key=srv.key)
        check(FAKE.messages[-1]["pod"] == "pod2" and FAKE.messages[-1]["thoughts"] == want,
              f"a new machine re-reads just the same: {FAKE.messages[-1]['pod']} {len(FAKE.messages[-1]['thoughts'])}")
        check(all(m["results"] == 0 and m["last"] for m in FAKE.messages) and "pong" in FAKE.messages[-1]["convo"],
              "and the words of every answer still reach it")
    finally:
        FAKE.think_text, FAKE.think_loop = "", 0
        relay.close()
        srv.stop()
    check(FAKE.pods == {}, "nothing left running")


def test_real_claude_code_gets_back_the_thought_the_relay_kept():
    """The real Claude Code puts each thought back into the chat exactly as it streamed in: a healthy one
    goes back to the model whole, one that got stuck only up to the pattern's first sign."""
    repo = git_repo("thought-repo", {"README.md": "hi\n"})
    relay = CA.Relay(f"http://127.0.0.1:{PORT_}/proxy/pod1-8080")
    env = CA.lane_env(relay.url, "k", "qwen4", 131072, "server")
    argv = [CA.resolve_claude()] + CA.lane_args("qwen4", "Qwen 4", "a test server", "drive", named=False)

    def run(text):   # on stdin: on Windows, < and > in an argument reach cmd as redirections
        return subprocess.run(argv + ["-p"], input=text, env=env, cwd=repo, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=150)
    try:
        FAKE.think_text = "First I look at the readme.\n\n  Then I say hi: ünïcödé ✓ 日本語 → done.  \n" + varied(700, 60)
        FAKE.script = [("Bash", {"command": "echo hi", "description": "say hi"})]
        r = run("say hi")
        main = [m for m in FAKE.messages if m.get("tools")]
        check(r.returncode == 0 and len(main) == 2 and main[1]["results"] == 1,
              f"a tool step, then the last answer: rc {r.returncode} {len(main)} {(r.stdout + r.stderr)[-400:]}")
        check(main[1]["thoughts"] == [FAKE.think_text],
              f"the step's thought comes back to the model exactly: {[t[:40] for t in main[1]['thoughts']]}")
        FAKE.messages.clear()
        FAKE.think_text, FAKE.think_loop = "", 1
        FAKE.script = [("Bash", {"command": "echo again", "description": "say it again"})]
        r = run("say it again")
        main = [m for m in FAKE.messages if m.get("tools")]
        check(r.returncode == 0 and len(main) == 2 and main[1]["results"] == 1 and main[1]["thoughts"] == []
              and len(FAKE.controls) == 1, f"a cut thought never goes back: rc {r.returncode} "
                                           f"{[len(t) for t in (main[1]['thoughts'] if len(main) > 1 else [])]}")
        FAKE.messages.clear()
        FAKE.think_text = varied(300, 80) + "→ ..→ .." + varied(300, 85)
        FAKE.script = [("Bash", {"command": "echo more", "description": "say more"})]
        r = run("say more")
        main = [m for m in FAKE.messages if m.get("tools")]
        check(r.returncode == 0 and len(main) == 2 and main[1]["results"] == 1 and main[1]["thoughts"] == [varied(300, 80)]
              and len(FAKE.controls) == 1, f"one with the pattern's first sign goes back up to it: rc {r.returncode} {len(main)}")
    finally:
        FAKE.think_text, FAKE.think_loop = "", 0
        relay.close()


if __name__ == "__main__":
    only = sys.argv[1:]
    for fn in (test_bare_command_and_shortcuts_open_a_session, test_bot_token_file_gets_plain_line_endings,
               test_pinned_file_beats_an_ambiguous_quant,
               test_gpu_choice_cheapest_fitting_nvidia_in_stock, test_a_card_that_just_failed_goes_last,
               test_ipv4_is_tried_first, test_pod_body_is_locked_leased_and_correct,
               test_start_script_fetches_fast_and_falls_back_to_todays_start,
               test_lane_args_carry_every_safeguard, test_tool_search_is_answered_by_the_relay,
               test_schemas_llama_cpp_refuses_are_rewritten, test_a_tool_the_server_still_refuses_is_left_out,
               test_saved_model_is_put_back,
               test_any_hugging_face_model_is_sized_from_its_files, test_system_messages_are_folded_into_user_turns,
               test_a_loop_is_counted_only_when_the_call_and_its_answer_repeat,
               test_a_circle_of_steps_counts_like_one_repeated_step,
               test_pdfs_and_pictures_reach_the_model_server,
               test_relay_turns_pictures_into_a_note_when_the_server_cannot_see,
               test_ask_end_to_end_starts_leases_answers_and_deletes, test_full_market_falls_back_to_the_next_card,
               test_a_machine_that_dies_while_starting_is_replaced, test_price_limit_starts_nothing, test_server_that_never_loads_is_deleted,
               test_leftover_from_a_dead_launcher_is_deleted_and_status_and_stop_work,
               test_delegate_end_to_end_commits_on_a_worktree_branch,
               test_driven_session_runs_commands_without_asking_and_the_guards_hold,
               test_web_search_goes_to_the_search_server, test_pictures_and_pdfs_reach_a_server_that_sees,
               test_a_server_that_cannot_see_gets_a_note_not_an_error,
               test_studio_graphs_follow_the_makers_workflows, test_studio_machine_is_locked_pinned_and_placed,
               test_studio_lock_needs_the_key_and_forwards, test_studio_image_job_end_to_end_then_idle_off,
               test_studio_strangers_and_groups_are_ignored,
               test_studio_video_runs_only_in_allowed_places_and_asks_before_a_dearer_card,
               test_studio_big_clip_is_made_smaller_without_generating_again, test_studio_limit_status_and_errors,
               test_studio_a_machine_that_cannot_start_is_not_retried,
               test_studio_command_runs_from_any_folder_and_cleans_up,
               test_studio_plain_english_is_understood_without_accidents, test_studio_photo_graphs_follow_the_makers_workflows,
               test_studio_photo_edit_end_to_end, test_studio_albums_replies_and_waiting_photos,
               test_studio_photo_videos_and_reference_video, test_studio_every_clip_is_fast_unless_quality_mode,
               test_studio_stuck_gpu_is_replaced,
               test_studio_album_arrives_through_the_poller,
               test_resume_lists_only_alt_chats_and_a_cancelled_pick_starts_nothing,
               test_an_alt_chat_is_listed_by_the_name_he_gave_it,
               test_cli_accepts_resume_and_continue_like_claude, test_idle_server_is_deleted_and_the_next_call_wakes_one,
               test_no_internet_never_ends_the_lease_loop_or_loses_the_machine,
               test_a_switch_off_or_rental_whose_answer_was_lost_is_handled_safely,
               test_no_internet_at_start_says_so_in_one_line,
               test_relay_rides_out_a_short_drop_before_the_answer_starts,
               test_real_claude_code_never_sees_a_drop_the_relay_rode_out,
               test_a_relay_thread_that_fails_never_prints_over_the_session,
               test_a_one_piece_answer_is_put_together_like_the_sdk_does,
               test_relay_streams_a_one_piece_call_and_hands_it_over_whole,
               test_real_claude_code_re_sent_in_one_piece_gets_its_answer,
               test_driven_session_sleeps_when_idle_and_wakes_for_the_same_chat,
               test_continue_goes_on_with_the_same_chat_on_a_new_server,
               test_relay_notes_a_repeat_and_ends_the_tenth_itself, test_real_claude_code_ends_a_looping_turn,
               test_real_claude_code_ends_a_turn_going_round_two_steps,
               test_a_stuck_thought_is_spotted_the_way_the_backtest_found,
               test_relay_ends_a_stuck_thought_and_the_answer_still_arrives,
               test_phone_hears_when_a_task_stops_and_how_it_goes,
               test_when_the_runpod_credit_runs_out_it_says_so,
               test_real_claude_code_tells_the_phone_how_its_turn_ended,
               test_what_the_model_re_reads_of_its_thinking,
               test_healthy_thoughts_stay_for_every_server_and_stuck_ones_are_cut_short,
               test_real_claude_code_gets_back_the_thought_the_relay_kept):
        if not only or any(o in fn.__name__ for o in only):
            case(fn)
    SERVER.shutdown()
    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed" + (f"; FAILED: {', '.join(failed)}" if failed else ""))
    # git marks its object files read-only, which Windows will not delete: make each writable and
    # try again, or every run leaves its test repositories behind in the temp folder.
    again = lambda func, path, _exc: (os.chmod(path, 0o700), func(path))  # noqa: E731
    try:
        shutil.rmtree(TMP, **({"onexc": again} if sys.version_info >= (3, 12) else {"onerror": again}))
    except OSError:
        pass
    # The real Claude Code files each test session's chat under ~/.claude/projects, in a folder named
    # after the test's own temporary path: remove this run's, or every run leaves some behind.
    for chats in CA.project_dir(TMP).parent.glob(CA.project_dir(TMP).name + "*"):
        shutil.rmtree(chats, ignore_errors=True)
    sys.exit(1 if failed else 0)
