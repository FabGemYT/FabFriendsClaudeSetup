#!/usr/bin/env python3
"""claude-alt: open this same Claude Code harness on another model.

Same CLAUDE.md, rules, skills, memory, hooks and guards; only the model behind the session
changes. The plan and its reasons are in ~/.claude/hq/CLAUDE_ALT_PLAN.md.

ROUTES
  server [MODEL]   your own GPU server on Runpod, running a Hugging Face model with llama.cpp.
                   Created when you start, deleted when you finish and after 30 idle minutes
                   (your next message starts a new one for the same chat), and it stops itself if
                   this launcher dies (Runpod's stop timer, pushed forward while you work).

USES
  claude-alt [MODEL]                           a new chat in this terminal, like `claude`
  claude-alt -r                                pick one of this folder's alt chats and go on with it,
                                               like `claude -r` (Opus chats are never listed); a
                                               chat named with /rename is listed by that name
  claude-alt -c                                go on with this folder's newest alt chat
  claude-alt server [MODEL] [-- claude args]   the same, spelled out
  claude-alt ask ROUTE "question"              one answer; it can read files, never change them
  claude-alt delegate ROUTE "task"             works on a new git worktree, commits, never pushes
  claude-alt models                            the server models you can name
  claude-alt server-status                     any running server, its price, its stop time
  claude-alt server-stop                       delete every claude-alt server now
  claude-alt studio                            your Telegram studio bot: uncensored images and
                                               videos on your own GPU (claude-alt-studio.py)

MODEL is a name from `claude-alt models`, or any Hugging Face GGUF as hf:<user>/<repo>:<quant>.

What these sessions do not have (Anthropic's rules, nothing here can change them): Remote
Control (it only works on Anthropic's own servers) and auto mode (its safety check would run
on the other model). A driven session runs commands without asking (The owner's choice, 17 Dec); the owner's
deny rules and guard hooks still apply. Web search goes through Exa's free search server, and
pictures and PDFs reach the model (plan step 3h). A model that goes round the same step, or up to 5
of them, and gets the same answers is told so from the 5th round, and its turn ends at the 10th (plan
steps 3k and 3r). A model call the line cuts before its answer starts (a wifi drop) is sent again for
up to 7 minutes, and no internet never ends the server's lease (19 Dec). An answer Claude Code asks
for in one piece (its re-send after a cut) is streamed from the server and handed over whole, since
Runpod's proxy cuts any answer that sends nothing for 2 minutes (19 Dec). A thought that starts
repeating itself is ended within seconds and the model goes on to act, and the owner's phone hears when a task
The owner sent from it stops without a reply, plus a progress line every 30 minutes while it runs (plan step
3p), which says so when half or more of its steps were repeats. Of its own past thoughts the model
re-reads each one up to where it got stuck or was ended early (plan steps 3q and 3r).
Standard library only. Tests: bin/test-claude-alt.py (fake Runpod, fake model, no money).
"""
import argparse
import base64
import datetime as dt
import hashlib
import http.client
import importlib.util
import json
import os
import re
import secrets
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# The owner's network (measured 16 Dec) hands out IPv6 addresses it cannot reach. Python tries a host's
# addresses in the order the system lists them, IPv6 first, and Windows gives each up after 21 s,
# so every call to Telegram waited 21 s and every call to Runpod's API or a pod 42 s before IPv4
# answered in 0.1 s. IPv4 first, for this process (the relay, ask, delegate and the studio); IPv6
# is still tried after it.
_system_getaddrinfo = socket.getaddrinfo


def _ipv4_first(*args, **kwargs):
    return sorted(_system_getaddrinfo(*args, **kwargs), key=lambda info: info[0] != socket.AF_INET)


socket.getaddrinfo = _ipv4_first

HOME = Path(os.environ.get("CLAUDE_ALT_HOME") or Path.home())
CLAUDE_DIR = HOME / ".claude"
STATE = CLAUDE_DIR / "state" / "claude-alt"
ENV_FILE = CLAUDE_DIR / ".env.local"
SETTINGS = CLAUDE_DIR / "settings.json"

RUNPOD_API = os.environ.get("CLAUDE_ALT_RUNPOD_API", "https://api.runpod.io/v2")
HF_API = os.environ.get("CLAUDE_ALT_HF_API", "https://huggingface.co/api")
# Runpod's HTTPS address for a pod's port; the tests point this at a local fake.
PROXY_URL = os.environ.get("CLAUDE_ALT_PROXY_URL", "https://{pod}-{port}.proxy.runpod.net")
# llama.cpp's official CUDA 12.8 build (hosts need CUDA >= 12.8), pinned to the release every live
# check ran on (v1.2.0 of 16 Dec, the same digest as `server-cuda` that day). The plain tag moves
# with each release, and December's updates gave other Qwen 4 users slowdowns and garbled output
# (plan 3i), so a new release comes in on purpose, after a test.
IMAGE = "ghcr.io/ggml-org/llama.cpp:server-cuda-v1.2.0"
MIN_CUDA = "12.8"
PORT = 8080
POD_PREFIX = "claude-alt-"
LEASE_MIN = int(os.environ.get("CLAUDE_ALT_LEASE_MIN", "20"))        # pod stops itself this long after the last renewal
RENEW_SEC = int(os.environ.get("CLAUDE_ALT_RENEW_SEC", "240"))       # renew every 4 minutes
READY_TIMEOUT_SEC = int(os.environ.get("CLAUDE_ALT_READY_TIMEOUT", "1200"))
POLL_SEC = float(os.environ.get("CLAUDE_ALT_POLL_SEC", "5"))
DEFAULT_MAX_PRICE = 1.50   # $/hour; anything dearer needs --max-price, so a busy market never surprises you
# A driven session's machine is deleted after this many minutes without a model call; the next
# call rents a new one for the same chat (plan 3j). A start that failed is not tried again for
# WAKE_RETRY_SEC, so Claude Code's own retries cannot rent machine after machine.
IDLE_MIN = float(os.environ.get("CLAUDE_ALT_IDLE_MIN", "30"))
WAKE_RETRY_SEC = float(os.environ.get("CLAUDE_ALT_WAKE_RETRY_SEC", "120"))
# Wifi drops (19 Dec): a model call that cannot reach the server, or that Runpod's proxy gave up on,
# goes to the server again while Claude Code waits, as long as nothing of the answer has gone out,
# for up to RELAY_RETRY_SEC from when it came in. Measured live that day (A40): a call whose line
# dies keeps its slot writing, unread, to its token limit (about 70 tokens/s, so up to 7.6 minutes
# at Claude Code's 32,000), and with both slots taken Runpod's proxy answers a new call 524 after
# 126 s. A try begun at 7 minutes ends by about 9.1, inside the 10 minutes Claude Code waits for an
# answer to start (API_TIMEOUT_MS; measured: it waited 5.5 and 9.7 minutes without sending again).
# Pauses between tries double from RELAY_PAUSE_SEC up to RELAY_PAUSE_MAX, so a line that is back
# is noticed within seconds.
RELAY_RETRY_SEC = float(os.environ.get("CLAUDE_ALT_RELAY_RETRY_SEC", "420"))
RELAY_PAUSE_SEC = float(os.environ.get("CLAUDE_ALT_RELAY_PAUSE_SEC", "1"))
RELAY_PAUSE_MAX = 15
RETRY_STATUSES = (524,)
TELEGRAM_API = os.environ.get("CLAUDE_ALT_TELEGRAM_API", "https://api.telegram.org")
# Thinking loops (plan 3p, 19 Dec): 19 of that day's answers got stuck writing one 4-character
# pattern of symbols over and over inside the thinking, each until Claude Code's answer limit (7 or
# 30 minutes); the answer was then thrown away and tried again from the same place, about 4.5 of 6
# hours. The relay watches every thought as it streams in: the LOOP_SEEN-th time the same
# LOOP_WINDOW characters come back, it asks llama.cpp to end that thought (reasoning_end), and the
# model writes THINK_STOP_LINE and acts, in the same answer. Replayed on all 734 thoughts of that
# chat: 19 of 19 caught after a median of 1,260 characters (about 5 s), none of the 715 healthy ones
# touched (the longest 37,246 characters). Gemini CLI's content rule (loopDetectionService.ts) caught
# the 19 too, but cut 2 healthy ones. Windows start every LOOP_STEP characters, so they line up only
# on text that repeats back to back; checked at every character, the same rule also cut 4 healthy
# thoughts that quoted one long passage three times.
LOOP_WINDOW, LOOP_STEP, LOOP_SEEN = 200, 25, 3
# And the server ends any thought at THINK_BUDGET tokens the same way (llama.cpp's
# --reasoning-budget; the longest healthy thought was about 10,000 tokens). The line is Qwen's own,
# from its thinking-budget guide; no line break in it, so it passes unchanged through every start.
THINK_BUDGET = 16384
THINK_STOP_LINE = " Considering the limited time by the user, I have to give the solution based on the thinking directly now."
# The owner's phone hears how a task the owner sent from it is going (plan 3p): the model is told to post a line
# every five minutes and posted none in six hours. When the turn ends without a reply to the phone,
# STOP_GRACE_SEC after its last answer (Claude Code's own retries and follow-ups come within
# seconds), the phone gets the model's last words or what stopped it; while it runs, a progress line
# every PROGRESS_SEC.
STOP_GRACE_SEC = float(os.environ.get("CLAUDE_ALT_STOP_GRACE_SEC", "120"))
PROGRESS_SEC = float(os.environ.get("CLAUDE_ALT_PROGRESS_SEC", "1800"))
WATCH_SEC = float(os.environ.get("CLAUDE_ALT_WATCH_SEC", "10"))
# The progress line also says when half or more of its steps were repeats (plan 3r): on 20 Dec the
# phone got five "still working" lines while two steps went round. It catches the circles the loop
# stop lets pass, those whose answers differ a little each time. On 790 half-hours of the owner's chats it
# would have said so in the 17 that were loops and in one that was not.
CIRCLE_MIN = 10   # fewer steps than this say nothing about a circle

# Server models. ctx is the context the server allocates; VRAM sums: weights + KV cache (q8_0) + ~2 GB.
# Qwen 3.8 27B has 16 full-attention layers of 64 (the rest are linear), so its KV cache is small:
# about 34 KB per token at q8_0, 4.3 GiB for 128k tokens.
SERVER_MODELS = {
    "qwen38": {
        "hf": "JonathanColetti/Qwen3.8-27B-Uncensored-GGUF:Q6_K",
        "about": "Qwen 3.8 27B uncensored, the exact copy from the video (Q6_K, 22.4 GB)",
        "min_vram": 32, "ctx": 131072,
        "extra": ["--spec-type", "draft-mtp", "--spec-draft-n-max", "2"],
    },
    "qwen38-small": {
        "hf": "JonathanColetti/Qwen3.8-27B-Uncensored-GGUF:Q4_K_M",
        "about": "the same model, smaller copy (Q4_K_M, 16.8 GB): fits a 24 GB card, about half the price",
        "min_vram": 24, "ctx": 131072,
        "extra": ["--spec-type", "draft-mtp", "--spec-draft-n-max", "2"],
    },
    # Picked from Hugging Face on 12 Dec 2026 (most downloaded and liked recent uncensored GGUFs,
    # official base model, GGUF files only). The repo holds several Q4_K_M builds (the split v6
    # build at the root and a single-file build in recompute-20261205/), so the file is pinned:
    # shard 1 of the split build, whose shard 2 is only the n-gram lookup table, fetched beside it.
    # Memory (15 Dec): trained for 1,048,576 tokens. Only 10 of its 40 layers keep a cache (2 KV
    # heads of 256): 10,880 bytes a token at q8_0, so 1M is 11.4 GB.
    # Sampling: Qwen's thinking-mode settings, which Atomic Chat's own guide for this model uses;
    # Claude Code sends none, so these are what the model runs with.
    # Pictures (17 Dec): Qwen 4 is a vision model and the repo carries its projector (0.90 GB). The
    # second shard is the n-gram table (per_layer_token_embd), an input-layer tensor llama.cpp keeps
    # in system RAM, so the GPU holds about 24.5 GB of weights beside the memory: q8_0 keys and
    # values fit a 48 GB card. Until 17 Dec the values were q4_0 (thought needed to fit), but the
    # official image compiles fast attention only for matching pairs, so for every token written
    # that mix converted the whole cache to f16: 79.6 tokens/s at 32.5k, 70.3 at 50.9k (plan 3i).
    "qwen4": {
        "hf": "AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF",
        "hf_file": "Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00001-of-00002.gguf",
        "lora_url": "https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF/resolve/main/"
                    "Qwen4-35B-A3B-Uncensored-Repair-LoRA.gguf",
        "mmproj_url": "https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF/resolve/main/"
                      "mmproj-Qwen4-35B-A3B-F16.gguf",
        "about": "Qwen 4 35B-A3B uncensored by Atomic Chat, the newest Qwen and the most downloaded uncensored model (Q4_K_M, 38.6 GB, 1M memory, sees pictures)",
        "min_vram": 48, "ctx": 1048576,
        "extra": ["--temp", "1.0", "--top-p", "0.95", "--top-k", "20", "--min-p", "0"],
    },
    "qwen38-huihui": {
        "hf": "huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF:Q6_K",
        "about": "Qwen 3.8 27B abliterated by huihui-ai, the best-known abliteration publisher (Q6_K, 22.4 GB)",
        "min_vram": 32, "ctx": 131072, "extra": [],
    },
}
DEFAULT_SERVER_MODEL = "qwen4"   # live-tested 12 Dec: answered, and fixed + committed a bug as a delegate

# Phone control for driven sessions: Anthropic's own Telegram channel plugin. It is installed but
# DISABLED in settings.json, because once enabled it connects in every session and each new one
# takes the bot from the last; claude-alt switches it on for its own session only.
PHONE_PLUGIN = "telegram@claude-plugins-official"
TELEGRAM_ENV = CLAUDE_DIR / "channels" / "telegram" / ".env"


def plain_line_endings(path):
    """The plugin reads its token with /^(\\w+)=(.*)$/, which a Windows "\\r" at the line end
    defeats: the bot then quits at once ("TELEGRAM_BOT_TOKEN required"), as it did on 12 Dec.
    Strip any \\r before the bot starts. True if the file was changed."""
    try:
        data = path.read_bytes()
    except OSError:
        return False
    if b"\r" not in data:
        return False
    path.write_bytes(data.replace(b"\r\n", b"\n").replace(b"\r", b""))
    log("telegram_env_fixed")
    return True

SECRET_READ_DENY = ["Read(**/.env*)", "Read(~/.claude/.env.local)", "Read(~/.claude/secrets/**)",
                    "Read(**/*.pem)", "Read(**/*.key)", "Read(**/.credentials*)"]
# A driven session runs without prompts (The owner's choice, 17 Dec), and in that mode Claude Code no longer
# asks before writing protected paths such as ~/.claude, so the guard files are denied outright:
# deny rules hold in every mode. A shell edit of them already meets hooks/block-guard-tamper.sh.
GUARD_EDIT_DENY = [f"{tool}({path})" for tool in ("Edit", "Write", "MultiEdit", "NotebookEdit")
                   for path in ("~/.claude/settings.json", "~/.claude/settings.local.json", "~/.claude/hooks/**")]

# Web search (17 Dec): Claude Code's WebSearch runs on Anthropic's servers (a server tool), which an
# open model server cannot do: the relay leaves it out and the model would answer from memory as
# "search results". Lanes take the built-in tool away and load Exa's hosted MCP server instead: no
# account, no key, a daily free limit (measured 17 Dec: current results in 0.7 s).
SEARCH_MCP_URL = os.environ.get("CLAUDE_ALT_SEARCH_MCP_URL", "https://mcp.exa.ai/mcp")
SEARCH_TOOL = "mcp__exa__web_search_exa"
# PDFs (17 Dec): llama.cpp drops a "document" block without a word, so the relay sends its text.
PDFTOTEXT = os.environ.get("CLAUDE_ALT_PDFTOTEXT", "pdftotext")


# --------------------------------------------------------------------------- small helpers

def say(msg):
    print(f"claude-alt: {msg}", flush=True)


def log(event, **kw):
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        with open(STATE / "log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                "event": event, **kw}) + "\n")
    except OSError:
        pass


def iso_in(minutes):
    t = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=minutes)
    return t.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_env_key(name):
    """A key from the process env, else from ~/.claude/.env.local. Never printed."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return None


def pid_alive(pid):
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def resolve_claude():
    """The real Claude Code binary (on Windows the npm shim is a .cmd; run the .exe behind it)."""
    found = shutil.which("claude")
    if os.name == "nt":
        candidates = []
        if found:
            candidates.append(Path(found).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe")
        candidates.append(HOME / ".local" / "bin" / "claude.exe")
        for c in candidates:
            if c.exists():
                return str(c)
    if not found:
        sys.exit("claude-alt: the claude command was not found on PATH")
    return found


# --------------------------------------------------------------------------- the saved model

def saved_model():
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8")).get("model")
    except (OSError, ValueError):
        return None


def restore_saved_model(before):
    """`/model` inside a lane writes the GLOBAL default. Put the owner's value back."""
    after = saved_model()
    if before is None or after == before:
        return False
    text = SETTINGS.read_text(encoding="utf-8")
    pattern = re.compile(r'^(\s*"model"\s*:\s*)"' + re.escape(after or "") + r'"', re.M)
    if after is None or len(pattern.findall(text)) != 1:
        say(f"your saved model changed during this session ({after!r}); it was {before!r}. "
            "Put it back with /model in a normal session.")
        return False
    SETTINGS.write_text(pattern.sub(lambda m: m.group(1) + json.dumps(before), text, count=1), encoding="utf-8")
    say(f"/model changed your saved default to {after}; put it back to {before}.")
    log("model_restored", was=after, now=before)
    return True


# --------------------------------------------------------------------------- Runpod

# The owner's credit ran out on 20 Dec: Runpod stopped the machine (its docs: at zero balance running pods are
# stopped, and one without a network volume is terminated), its proxy then answered 404, and each new
# rental 402 "balance is too low". The phone only heard "HTTP 404". Our key cannot read the balance (403).
CREDIT_OUT = "Your Runpod credit ran out. Add credit at console.runpod.io/user/billing, then try again."
SERVER_STOPPED = ("Runpod stopped its server, which is what happens when the Runpod credit runs out "
                  "(check console.runpod.io/user/billing)")


class RunpodNoAnswer(RuntimeError):
    """Runpod's API gave no usable answer: no internet, a DNS failure, a timeout, a cut line."""


class Runpod:
    def __init__(self, key):
        self.key = key

    def call(self, method, path, body=None, ok404=False):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(RUNPOD_API + path, data=data, method=method,
                                     headers={"Authorization": f"Bearer {self.key}",
                                              "Content-Type": "application/json",
                                              "User-Agent": "claude-alt"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if ok404 and e.code == 404:
                return None
            try:
                detail = e.read().decode("utf-8", "replace")[:400]
            except (OSError, http.client.HTTPException):
                detail = ""
            raise RuntimeError(f"Runpod {method} {path} -> {e.code}: {detail}") from None
        except (OSError, http.client.HTTPException, ValueError) as e:
            # 19 Dec: with the wifi down this was a URLError ("getaddrinfo failed"), which went past
            # every caller (they handle RuntimeError) and ended the lease loop. Now a failed call.
            raise RunpodNoAnswer(f"can't reach Runpod ({method} {path.split('?')[0]}: "
                                 f"{getattr(e, 'reason', None) or e})") from None

    def gpus(self, cloud, min_cuda=None):
        q = f"/catalog/gpus?include=AVAILABILITY&product=POD&cloud={cloud}&minCudaVersion={min_cuda or MIN_CUDA}"
        res = self.call("GET", q)
        return res.get("gpus", res if isinstance(res, list) else [])

    def pods(self):
        res = self.call("GET", "/pods")
        items = res.get("pods", res if isinstance(res, list) else [])
        return [p for p in items if str(p.get("name", "")).startswith(POD_PREFIX)]

    def pod(self, pod_id):
        return self.call("GET", f"/pods/{pod_id}", ok404=True)

    def create(self, body):
        return self.call("POST", "/pods", body)

    def renew(self, pod_id):
        return self.call("PATCH", f"/pods/{pod_id}", {"stopAt": iso_in(LEASE_MIN)})

    def delete(self, pod_id):
        return self.call("DELETE", f"/pods/{pod_id}", ok404=True)


FAILED_GPUS = STATE / "failed-gpus.json"
FAILED_GPU_HOURS = 6


def _failed_gpus():
    try:
        d = json.loads(FAILED_GPUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: t for k, t in d.items() if time.time() - t < FAILED_GPU_HOURS * 3600}


def record_failed_gpu(gpu):
    """A card type whose machine just failed goes to the back of the queue for a few hours: the
    same broken community host otherwise gets picked again (it did, twice, on 12 Dec)."""
    d = _failed_gpus()
    d[f"{gpu['id']}|{gpu['cloud']}"] = time.time()
    STATE.mkdir(parents=True, exist_ok=True)
    FAILED_GPUS.write_text(json.dumps(d), encoding="utf-8")


def pick_gpus(rp, min_vram, max_price, places=None, min_cuda=None, prefer=()):
    """Cheapest first: community cards, then secure ones, all at or under max_price. A card type
    that failed in the last few hours goes last. With places (data-centre name prefixes; the
    studio's video model may only run in some countries), only cards the catalog shows in stock
    in one of them, each carrying those data centres as "dcs". With min_cuda, only hosts whose
    driver runs that CUDA. With prefer (words in a card's id or name, e.g. "H100"), affordable
    cards matching one come first; the full list stays cheapest first."""
    out = []
    for cloud in ("COMMUNITY", "SECURE"):
        try:
            items = rp.gpus(cloud, min_cuda)
        except RunpodNoAnswer:
            raise   # no internet is not "no GPU free": the caller says Runpod did not answer
        except RuntimeError as e:
            log("catalog_error", cloud=cloud, error=str(e)[:200])
            continue
        for g in items:
            price = (g.get("price") or {}).get(cloud.lower())
            avail = str(g.get("availability") or "").upper()
            if (str(g.get("manufacturer") or "NVIDIA").upper() != "NVIDIA" or not price
                    or (g.get("memory") or 0) < min_vram or avail in ("NONE", "UNAVAILABLE", "OUT_OF_STOCK")
                    or not g.get(cloud.lower(), True)):
                continue
            card = {"id": g["id"], "name": g.get("name") or g["id"], "memory": g.get("memory"),
                    "price": float(price), "cloud": cloud}
            if places:
                card["dcs"] = [str(d.get("id")) for d in g.get("dataCenters") or []
                               if str(d.get("id") or "").startswith(tuple(places))
                               and str(d.get("availability") or "").upper() not in ("NONE", "UNAVAILABLE", "OUT_OF_STOCK")]
                if not card["dcs"]:
                    continue
            out.append(card)
    failed = _failed_gpus()
    out.sort(key=lambda x: (f"{x['id']}|{x['cloud']}" in failed, x["price"], x["cloud"] != "COMMUNITY"))
    affordable = [g for g in out if g["price"] <= max_price]
    if prefer:
        liked = lambda g: any(p.lower() in f"{g['id']} {g['name']}".lower() for p in prefer)  # noqa: E731
        affordable.sort(key=lambda x: (f"{x['id']}|{x['cloud']}" in failed, not liked(x)))   # stable: price order kept
    return affordable, out


VRAM_TIERS = (24, 32, 48, 80, 96, 141, 180)


def hf_gguf_gb(hf):
    """Size in GB of the GGUF file(s) a -hf spec would download (split files summed)."""
    repo, _, quant = hf.partition(":")
    quant = (quant or "Q4_K_M").lower()
    url = f"{HF_API}/models/{repo}/tree/main?recursive=true"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "claude-alt"}), timeout=30) as r:
        files = json.load(r)
    sizes = [f.get("size", 0) for f in files
             if str(f.get("path", "")).lower().endswith(".gguf") and quant in str(f.get("path", "")).lower()
             and "mmproj" not in str(f.get("path", "")).lower() and "draft" not in str(f.get("path", "")).lower()
             and "nomtp" not in str(f.get("path", "")).lower()]
    if not sizes:
        raise RuntimeError(f"no {quant.upper()} GGUF file in {repo}")
    return sum(sizes) / 1e9


def model_spec(name):
    if name.startswith("hf:"):
        hf = name[3:]
        try:
            gb = hf_gguf_gb(hf)
        except (RuntimeError, OSError, ValueError) as e:
            sys.exit(f"claude-alt: could not size {hf} on Hugging Face ({e}). Check the name and quant.")
        need = gb + 6  # weights + a 64k-token cache + working memory; a generous margin for unknown models
        tier = next((t for t in VRAM_TIERS if t >= need), None)
        if tier is None:
            sys.exit(f"claude-alt: {hf} is {gb:.0f} GB, too big for one GPU here.")
        return {"hf": hf, "about": f"Hugging Face {hf} ({gb:.1f} GB)", "min_vram": tier, "ctx": 65536,
                "extra": []}, re.sub(r"[^a-z0-9.-]+", "-", hf.lower()).strip("-")[:40]
    if name not in SERVER_MODELS:
        sys.exit(f"claude-alt: unknown model {name!r}. Run `claude-alt models`, or use hf:<user>/<repo>:<quant>.")
    return SERVER_MODELS[name], name


def pod_body(alias, spec, gpu, api_key):
    # Vision: a model with a pinned projector gets exactly that file (Qwen 4, 17 Dec: screenshots,
    # Telegram photos and PDF pages are pictures). Every other model keeps --no-mmproj, since -hf
    # would fetch whichever projector the repo has (12 Dec: a broken host crashed while loading one;
    # broken hosts are replaced now), and the relay turns pictures into a note for it.
    vision = ["--mmproj-url", spec["mmproj_url"]] if spec.get("mmproj_url") else ["--no-mmproj"]
    args = ["-hf", spec["hf"], *vision, "--alias", alias, "-c", str(spec["ctx"]), "-ngl", "99", "-fa", "on",
            "--cache-type-k", spec.get("cache_k", "q8_0"), "--cache-type-v", spec.get("cache_v", "q8_0"),
            "-np", "2", "--kv-unified", "--jinja",
            "--reasoning-budget", str(THINK_BUDGET), "--reasoning-budget-message", THINK_STOP_LINE,
            "--port", str(PORT), "--host", "0.0.0.0"] + list(spec.get("extra", []))
    if spec.get("hf_file"):
        args[2:2] = ["-hff", spec["hf_file"]]   # an exact file beats a quant tag that matches several
    body = {
        "name": f"{POD_PREFIX}{alias}-{dt.datetime.now().strftime('%m%d-%H%M%S')}"[:60],
        "image": IMAGE,
        "cmd": args,
        "env": {"LLAMA_API_KEY": api_key},
        "ports": [f"{PORT}/http"],
        "disk": 60,
        "cloud": gpu["cloud"],
        "gpu": {"id": gpu["id"], "count": 1, "minCudaVersion": MIN_CUDA},
        "stopAt": iso_in(LEASE_MIN),
        # A crash must stop the container, not loop it: a looping container looks RUNNING forever
        # (measured 2026-12-12: a community host whose GPU was "busy or unavailable" restarted
        # llama.cpp every few seconds for minutes). Stopped, it reads EXITED and we move on.
        "restarts": {"policy": "NEVER"},
    }
    if spec.get("lora_url") or spec.get("hf_file"):
        # Such a model starts through START_SCRIPT, which runs the same llama-server with the same
        # arguments ("$@" is cmd) after fetching the repair add-on and, for a pinned file, the model.
        body["entrypoint"] = ["/bin/sh", "-c", START_SCRIPT, "sh"]
        if spec.get("lora_url"):
            body["env"]["LORA_URL"] = spec["lora_url"]
        if spec.get("hf_file"):
            body["env"]["MODEL_URLS"] = " ".join(model_urls(spec))
    return body


def model_urls(spec):
    """Download addresses of a pinned model file and, for a split GGUF, every other shard of it."""
    repo, name = spec["hf"].partition(":")[0], spec["hf_file"]
    split = re.search(r"-00001-of-(\d{5})\.gguf$", name)
    names = [f"{name[:split.start()]}-{i:05d}-of-{split.group(1)}.gguf" for i in range(1, int(split.group(1)) + 1)] \
        if split else [name]
    return [f"https://huggingface.co/{repo}/resolve/main/{n}" for n in names]


# The start of a model with a repair add-on or a pinned file. The add-on first: llama.cpp's --lora
# reads only a local file, so curl (in the image: its HEALTHCHECK uses it) fetches it; no add-on, no
# failure, and the launcher says which (lora_status). Then the model: llama.cpp's own download runs
# one connection a file (common/download.cpp), which took 4 min 23 s for the 39.5 GB on 17 Dec and
# 1.6 min on 15 Dec, the host decides. So aria2c, installed at start, fetches every shard and the
# projector side by side over 16 connections a file, the studio's proven way (PR #92), and
# llama-server starts from those files. The install does not stop at a failed `apt-get update`:
# the CUDA base image also lists NVIDIA's own package source, and one bad source must not block
# Ubuntu's aria2. Anything wrong on that path deletes the partial files (the 60 GB disk cannot
# hold a second copy) and starts exactly as before: llama.cpp downloads them.
LORA_FILE = "/tmp/repair-lora.gguf"
START_SCRIPT = f"""set -f
L=
if [ -n "${{LORA_URL:-}}" ]; then
  if curl -fsSL --retry 3 --max-time 120 -o {LORA_FILE} "$LORA_URL"; then L="--lora {LORA_FILE}"
  else echo "claude-alt: the repair add-on did not download; starting without it" >&2; fi
fi
if [ -n "${{MODEL_URLS:-}}" ]; then
  t=$(date +%s) ok=no P= prev=
  for a in "$@"; do [ "$prev" = --mmproj-url ] && P=$a; prev=$a; done
  if {{ command -v aria2c > /dev/null 2>&1 || {{ apt-get update -qq; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends aria2; }} > /tmp/claude-alt-apt.log 2>&1; }} && mkdir -p /models; then
    ok=yes pids=
    for u in $MODEL_URLS $P; do
      aria2c -q -x 16 -s 16 -k 64M --max-tries=10 --retry-wait=3 --file-allocation=none --allow-overwrite=true --auto-file-renaming=false -d /models -o "${{u##*/}}" "$u" &
      pids="$pids $!"
    done
    for p in $pids; do wait "$p" || ok=no; done
  fi
  if [ "$ok" = yes ]; then
    echo "claude-alt: model downloaded in $(( $(date +%s) - t )) s, 16 connections a file" >&2
    F=${{MODEL_URLS%% *}} skip=
    for a in "$@"; do
      shift
      if [ -n "$skip" ]; then skip=; continue; fi
      case "$a" in -hf|-hff|--mmproj-url) skip=1; continue ;; esac
      set -- "$@" "$a"
    done
    if [ -n "$P" ]; then set -- --mmproj "/models/${{P##*/}}" "$@"; fi
    set -- -m "/models/${{F##*/}}" "$@"
  else
    echo "claude-alt: the fast download did not work; llama.cpp downloads the model itself" >&2
    command -v aria2c > /dev/null 2>&1 || tail -n 3 /tmp/claude-alt-apt.log >&2 2> /dev/null
    rm -rf /models
  fi
fi
exec /app/llama-server $L "$@"
"""


MAX_MACHINES = 3   # machines tried per launch before giving up


class Server:
    """One Runpod pod running llama.cpp: created, leased, and deleted by this process.
    A machine that fails while starting is deleted and the next card is tried."""

    def __init__(self, rp, alias, spec, max_price, allow_reuse=False):
        self.rp, self.alias, self.spec, self.max_price = rp, alias, spec, max_price
        self.allow_reuse = allow_reuse   # only a quick `ask` may borrow another session's server
        self.pod_id = None
        self.url = None
        self.key = secrets.token_urlsafe(32)
        self.gpu = None           # the card the current machine runs on
        self.price = 0.0
        self.started = None
        self.first_started = None
        self.spent = 0.0          # dollars on machines already deleted this launch
        self._stop = threading.Event()
        self._lease = None
        self.reused = False
        self.vision = None        # True/False once the server said whether it sees pictures
        self.machine_minutes = 0.0   # machine minutes this launch, deleted machines included
        self.lease_until = 0.0    # when the current machine's lease runs out
        # Driven sessions (plan 3j): the machine is deleted after idle_sec without a model call and a
        # new one is rented by the next call (ensure). The lock keeps a start, an idle stop and a
        # call's beginning apart; quiet sends progress to the log while Claude Code owns the terminal.
        self.idle_sec = 0
        self.lock = threading.Lock()
        self.busy = 0
        self.last_used = time.time()
        self.wake_problem = None  # (time, why) of the last start that failed during a session
        self.quiet = False

    def _say(self, msg):
        if self.quiet:
            log("say", msg=msg)
        else:
            say(msg)

    # -- lifecycle
    def start(self):
        clean_leftovers(self.rp)
        reuse = find_live_server(self.alias) if self.allow_reuse else None
        if reuse:
            self.pod_id, self.url, self.key, self.price = reuse["pod"], reuse["url"], reuse["key"], reuse["price"]
            self.reused = True
            say(f"using the {self.alias} server another claude-alt session already has running.")
            return
        problem = self._launch()
        if problem:
            self.stop()
            sys.exit(problem)

    def _launch(self):
        """Rent machines until one is ready: None when one is, else why not, with nothing left running."""
        affordable, everything = pick_gpus(self.rp, self.spec["min_vram"], self.max_price, self.spec.get("places"),
                                           self.spec.get("min_cuda"), self.spec.get("prefer", ()))
        if not affordable:
            if everything:
                cheapest = everything[0]
                return (f"claude-alt: the cheapest card free right now is {cheapest['name']} at "
                        f"${cheapest['price']:.2f}/hour, over your ${self.max_price:.2f} limit. Nothing was started. "
                        f"Run again with --max-price {cheapest['price']:.2f} to accept it.")
            return "claude-alt: Runpod has no suitable GPU free right now. Nothing was started; try again in a few minutes."
        deadline = time.time() + (self.spec.get("ready_sec") or READY_TIMEOUT_SEC)   # the studio's video: 25 min
        last_error, machines = None, 0
        for gpu in affordable[:8]:
            if machines >= MAX_MACHINES or time.time() >= deadline:
                break
            try:
                pod = self.rp.create(self.make_pod_body(gpu))
            except RunpodNoAnswer:
                raise   # no answer at all: that machine may exist, so no second one (its lease stops it)
            except RuntimeError as e:
                last_error = str(e)
                log("create_failed", gpu=gpu["id"], cloud=gpu["cloud"], error=last_error[:200])
                if " -> 402: " in last_error:
                    return f"claude-alt: {CREDIT_OUT}"   # no other card will start either (20 Dec: it tried all 7)
                continue
            machines += 1
            self.gpu = gpu
            self.pod_id = pod.get("id")
            self.price = float(pod.get("cost") or gpu["price"])
            self.url = PROXY_URL.format(pod=self.pod_id, port=self.spec.get("port", PORT))
            self.started = time.time()
            self.first_started = self.first_started or self.started
            self.lease_until = self.started + LEASE_MIN * 60
            self._write_state()
            log("pod_created", pod=self.pod_id, gpu=gpu["name"], cloud=gpu["cloud"], price=self.price, model=self.spec["hf"])
            self._say(f"server starting on {gpu['name']} ({gpu['cloud'].lower()} cloud) at ${self.price:.2f}/hour; "
                      f"it stops itself {LEASE_MIN} min after this launcher stops renewing it.")
            if self._lease is None:
                self._lease = threading.Thread(target=self._renew_loop, daemon=True)
                self._lease.start()
            result = self._wait_ready(deadline)
            if result == "ready":
                return None
            if result == "gone":
                record_failed_gpu(gpu)
            self._delete_current(quiet=True)
            if result == "timeout":
                break
            self._say("  that machine failed while starting (its GPU or host); deleted it, trying another card.")
        return ("claude-alt: no server could be made ready this time. Everything started has been deleted; "
                f"nothing is running.{' Last answer from Runpod: ' + last_error if last_error and not machines else ''}")

    def make_pod_body(self, gpu):
        """The machine's start settings for this card. The studio's servers bring their own."""
        return pod_body(self.alias, self.spec, gpu, self.key)

    def _wait_ready(self, deadline):
        self._say(f"loading {self.spec['about']}. A new machine downloads the model first; this takes a few minutes.")
        last, uptime, resets = "", None, 0
        while time.time() < deadline:
            state, up = self._health()
            if state == "ready":
                mins = (time.time() - self.started) / 60
                self._say(f"server ready after {mins:.1f} min.")
                log("pod_ready", pod=self.pod_id, minutes=round(mins, 1))
                if self.spec.get("lora_url"):
                    on = self.lora_status()
                    if on is not None:
                        self._say("  repair add-on: on." if on else
                                  "  repair add-on: off (it did not download; the model works without it).")
                        log("lora_status", pod=self.pod_id, on=on)
                self.vision = self.vision_status() if self.spec.get("mmproj_url") else False
                if self.spec.get("mmproj_url") and self.vision is not None:
                    self._say("  vision: on." if self.vision else
                              "  vision: off (pictures reach the model as a short note instead).")
                    log("vision_status", pod=self.pod_id, on=self.vision)
                return "ready"
            if up is not None and uptime is not None and up < uptime:
                resets += 1   # the container started over: a crash the restart policy did not stop
            uptime = up if up is not None else uptime
            if resets >= 2:
                state = "gone"
            if state != last:
                self._say({"starting": "  the machine is starting...",
                           "downloading": "  downloading the model from Hugging Face...",
                           "loading": "  loading the model into the GPU...",
                           "gone": "  the server stopped unexpectedly."}.get(state, f"  waiting ({state})..."))
                last = state
            if state == "gone":
                log("pod_failed", pod=self.pod_id, resets=resets)
                return "gone"
            time.sleep(POLL_SEC)
        self._say("  the server did not become ready in time.")
        return "timeout"

    def lora_status(self):
        """True when llama.cpp loaded an adapter, False when none, None when it could not be asked."""
        req = urllib.request.Request(self.url + "/lora-adapters", headers={"Authorization": f"Bearer {self.key}",
                                                                           "User-Agent": "claude-alt"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return bool(json.load(r))
        except (urllib.error.URLError, OSError, TimeoutError, ValueError):
            return None

    def vision_status(self):
        """True when llama.cpp loaded the projector (/props modalities.vision), False when not,
        None when it could not be asked."""
        req = urllib.request.Request(self.url + "/props", headers={"Authorization": f"Bearer {self.key}",
                                                                   "User-Agent": "claude-alt"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return bool((json.load(r).get("modalities") or {}).get("vision"))
        except (urllib.error.URLError, OSError, TimeoutError, ValueError, AttributeError):
            return None

    def _health(self):
        """(state, container uptime in seconds or None)."""
        # A named User-Agent is required: Runpod's proxy (Cloudflare) answers Python's default
        # "Python-urllib" with 403 "error code: 1010" (measured 2026-12-12), so a ready server
        # looked like it was still downloading.
        req = urllib.request.Request(self.url + "/health", headers={"Authorization": f"Bearer {self.key}",
                                                                    "User-Agent": "claude-alt"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return ("ready" if r.status == 200 else "loading"), None
        except urllib.error.HTTPError as e:
            if e.code == 503:
                return "loading", None
        except (urllib.error.URLError, OSError, TimeoutError):
            pass
        try:
            pod = self.rp.pod(self.pod_id)
        except RuntimeError:
            return "starting", None
        if not pod or pod.get("status") in ("TERMINATED", "EXITED", "ERROR"):
            return "gone", None
        up = (pod.get("runtime") or {}).get("uptime")
        # llama.cpp opens its port only after a -hf download finishes, so a running container
        # with no answer yet is downloading.
        return ("downloading" if pod.get("status") == "RUNNING" else "starting"), up

    def _renew_loop(self):
        while not self._stop.wait(RENEW_SEC):
            try:
                self._renew_once()
            except Exception as e:  # noqa: BLE001  one bad round must never end the lease (19 Dec)
                log("lease_loop_error", error=f"{type(e).__name__}: {e}"[:300])

    def _renew_once(self):
        pod_id = self.pod_id
        if not pod_id or self.reused:
            return
        if self.idle_sec and self._idle_check(pod_id):
            return
        try:
            self.rp.renew(pod_id)
            if self.pod_id == pod_id:
                self.lease_until = time.time() + LEASE_MIN * 60
            log("lease_renewed", pod=pod_id)
        except RuntimeError as e:   # no internet included: the next round tries again
            log("lease_failed", pod=pod_id, error=str(e)[:200])

    # -- a driven session's machine, there when a model call needs it (plan 3j)
    def _idle_check(self, pod_id):
        """Delete the machine when no model call has run for idle_sec, or when it stopped by itself
        (its lease ran out while the laptop slept, or its host failed). True if it was deleted. A
        start in progress holds the lock and is left alone, so its lease keeps being renewed."""
        if not self.lock.acquire(blocking=False):
            return False
        try:
            if self.pod_id != pod_id:
                return False
            idle = time.time() - self.last_used
            if not self.busy and idle >= self.idle_sec:
                log("idle_off", pod=pod_id, idle_min=round(idle / 60, 1))
                self._delete_current(keep=True)
                return True
            if not self._running():
                log("server_gone", pod=pod_id)
                self._delete_current()
                return True
            return False
        finally:
            self.lock.release()

    def _running(self):
        try:
            pod = self.rp.pod(self.pod_id)
        except RuntimeError:
            return True     # Runpod's API hiccuped: let the machine's own answer decide
        return bool(pod) and pod.get("status") not in ("TERMINATED", "EXITED", "ERROR")

    def ensure(self, notify=None):
        """Before a model call: the server's address, after renting a new machine when the last one
        was deleted for idleness or stopped by itself. (url, None), or (None, why) when none would
        start. notify(None) is called before a start and notify(why) after a failed one."""
        with self.lock:
            if self.pod_id and time.time() > self.lease_until - 60 and not self._running():
                log("server_gone", pod=self.pod_id)
                self._delete_current()
            if not self.pod_id:
                if self.wake_problem and time.time() - self.wake_problem[0] < WAKE_RETRY_SEC:
                    return None, self.wake_problem[1]
                log("wake", idle_min=round((time.time() - self.last_used) / 60, 1))
                if notify:
                    notify(None)
                try:
                    problem = self._launch()
                except (RuntimeError, OSError) as e:   # Runpod's API itself failed
                    self._delete_current()
                    problem = f"claude-alt: Runpod did not answer ({str(e)[:200]}). Nothing is running; try again in a few minutes."
                if problem:
                    self.wake_problem = (time.time(), problem)
                    log("wake_failed", why=problem[:300])
                    if notify:
                        notify(problem)
                    return None, problem
                self.wake_problem = None
            self.busy += 1
            self.last_used = time.time()
            return self.url, None

    def done(self):
        with self.lock:
            self.busy = max(0, self.busy - 1)
            self.last_used = time.time()

    def _delete_current(self, quiet=False, keep=False):
        """Delete the current pod, confirm it, and add its cost to this launch's total. keep (the idle
        switch-off): when Runpod cannot confirm it (no internet, 19 Dec), the pod stays on the list,
        so the next lease round tries again and a model call before then still finds it, after
        asking Runpod. While stopping it is forgotten as before; its lease stops it."""
        pod_id = self.pod_id
        if not pod_id:
            return
        for attempt in range(3):
            try:
                self.rp.delete(pod_id)
                pod = self.rp.pod(pod_id)
                if not pod or pod.get("status") == "TERMINATED":
                    break
            except RuntimeError as e:
                log("delete_failed", pod=pod_id, attempt=attempt, error=str(e)[:200])
            time.sleep(2)
        else:
            if keep and not self._stop.is_set():
                log("delete_unconfirmed", pod=pod_id)
                self.lease_until = 0   # its state is unknown: ensure() asks Runpod before the next call uses it
                return
            self._say(f"WARNING: could not confirm server {pod_id} was deleted. Run `claude-alt server-stop`. "
                      f"It stops itself within {LEASE_MIN} minutes either way.")
        mins = (time.time() - (self.started or time.time())) / 60
        cost = self.price * mins / 60
        self.spent += cost
        self.machine_minutes += mins
        log("pod_deleted", pod=pod_id, minutes=round(mins, 1), cost=round(cost, 3))
        try:
            (STATE / "servers" / f"{pod_id}.json").unlink()
        except OSError:
            pass
        self.pod_id = None

    def stop(self):
        self._stop.set()
        if self.reused:
            return
        had_any = self.first_started is not None
        self._delete_current()
        if had_any:
            # Machine minutes, not wall time: a driven session's machine is off while it is idle.
            self._say(f"server deleted. This launch: {self.machine_minutes:.0f} min, about ${self.spent:.2f}.")
            self.first_started = None

    def _write_state(self):
        d = STATE / "servers"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{self.pod_id}.json").write_text(json.dumps({
            "pod": self.pod_id, "pid": os.getpid(), "alias": self.alias, "url": self.url, "key": self.key,
            "price": self.price, "started": self.started}), encoding="utf-8")


def find_live_server(alias):
    d = STATE / "servers"
    for f in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if s.get("alias") == alias and pid_alive(s.get("pid")) and s.get("pid") != os.getpid():
            return s
    return None


def clean_leftovers(rp):
    """Delete claude-alt pods whose launcher is gone (crash, restart, closed window)."""
    live = set()
    d = STATE / "servers"
    for f in (d.glob("*.json") if d.exists() else []):
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if pid_alive(s.get("pid")):
            live.add(s.get("pod"))
        else:
            f.unlink(missing_ok=True)
    for p in rp.pods():
        if p.get("id") in live or p.get("status") == "TERMINATED":
            continue
        rp.delete(p["id"])
        log("leftover_deleted", pod=p["id"], status=p.get("status"))
        say(f"deleted a leftover server from an earlier session ({p.get('name')}, {p.get('status')}).")


# --------------------------------------------------------------------------- the local relay

def _blocks(content):
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    return [b for b in (content or []) if isinstance(b, dict)]


def send_error(h, code, etype, message):
    """An error answer in the Messages API's shape, which Claude Code shows (and retries if 5xx)."""
    msg = json.dumps({"type": "error", "error": {"type": etype, "message": message}}).encode()
    try:
        h.send_response(code)
        h.send_header("content-type", "application/json")
        h.send_header("Content-Length", str(len(msg)))
        h.end_headers()
        h.wfile.write(msg)
    except OSError:
        pass


def client_gone(h):
    """True when Claude Code has closed its connection to the relay (Esc, or its own timeout)."""
    try:
        ready, _, _ = select.select([h.connection], [], [], 0)
        return bool(ready) and h.connection.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


TELEGRAM_CHAT = re.compile(r'<channel source="plugin:telegram[^"]*" chat_id="(-?\d+)"')


def phone_chat(body, anywhere=False):
    """The Telegram chat a model call answers: set when the newest user message came from the owner's phone.
    anywhere: the chat of the newest message in the conversation that came from it."""
    for m in reversed((body or {}).get("messages") or []):
        if isinstance(m, dict) and m.get("role") == "user":
            for b in _blocks(m.get("content")):
                hit = TELEGRAM_CHAT.search(b.get("text") or "") if b.get("type") == "text" else None
                if hit:
                    return hit.group(1)
            if not anywhere:
                return None
    return None


def telegram_send(chat, text):
    """One line to the owner's phone from the launcher itself, with the phone bot's own token."""
    token = None
    try:
        for line in TELEGRAM_ENV.read_text(encoding="utf-8").splitlines():
            if line.startswith("TELEGRAM_BOT_TOKEN="):
                token = line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    if not token:
        return False
    req = urllib.request.Request(f"{TELEGRAM_API}/bot{token}/sendMessage",
                                 data=json.dumps({"chat_id": chat, "text": text}).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "claude-alt"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as e:
        log("phone_note_failed", error=str(e)[:200])
        return False


def phone_note(chat, why, size):
    """A start after an idle stop takes minutes, and a silent phone looks broken: say so (plan 3j).
    The wait is about a minute for the machine plus the chat read again (~4 bytes a token, ~2,500
    tokens a second on an A40)."""
    if why is None:
        mins = max(2, round(1 + size / 4 / 2500 / 60))
        text = f"⏳ Waking up the alt server (it was off while idle). Your reply comes in about {mins} minutes."
    else:
        text = "❌ The alt server could not start. " + why.replace("claude-alt: ", "", 1)
    telegram_send(chat, text)


CHANNEL_TAG = re.compile(r'<channel source="plugin:telegram[^"]*"[^>]*>')
# What the owner's phone's progress line calls each kind of step, and the model's own reply to the phone.
TOOL_KINDS = {"Bash": "command", "PowerShell": "command", "Edit": "edit", "MultiEdit": "edit", "Write": "edit",
              "NotebookEdit": "edit", "Read": "read", "Grep": "search", "Glob": "search", "WebFetch": "web page",
              SEARCH_TOOL: "web search"}
PHONE_REPLY = re.compile(r"^mcp__plugin_telegram_.*__reply$")
FINAL_KEEP = 3500   # characters of its last words in one Telegram message (its limit is 4,096)


def phone_message(msgs):
    """(chat, message id) of a message from the owner's phone in the newest user message of a call, or None:
    a task the owner sends from the phone starts there (plan 3p). One further up the chat is an old one,
    and a message typed at the laptop has no tag, so neither starts anything."""
    for m in reversed(msgs or []):
        if not (isinstance(m, dict) and m.get("role") == "user"):
            continue
        for b in reversed(_blocks(m.get("content"))):
            tag = CHANNEL_TAG.search(b.get("text") or "") if b.get("type") == "text" else None
            chat = re.search(r'chat_id="(-?\d+)"', tag.group(0)) if tag else None
            if chat:
                mid = re.search(r'message_id="([^"]+)"', tag.group(0))
                return chat.group(1), mid.group(1) if mid else hashlib.sha1(b["text"].encode()).hexdigest()[:12]
        return None
    return None


def _span(secs):
    mins = max(1, round(secs / 60))
    return f"{mins // 60}h {mins % 60:02d}m" if mins >= 60 else f"{mins} min"


def _count(n, noun):
    return f"{n} {noun}" if n == 1 else f"{n} {noun}{'es' if noun.endswith('ch') else 's'}"


def stop_line(t):
    """What the owner's phone gets when the turn of a task the owner sent from it ended without a reply (plan 3p)."""
    if t["stop"] in ("end_turn", "stop_sequence"):
        words = (t["final"] or "").strip()
        if len(words) > FINAL_KEEP:
            words = words[:FINAL_KEEP].rstrip() + " …"
        return ("✅ Alt finished, but it did not reply here. Its last message:\n\n" + words if words else
                "✅ Alt finished, but it did not reply here and left no last message. The laptop window has the details.")
    why = ("its answer ran past the length limit and Claude Code gave up on it" if t["stop"] == "max_tokens"
           else t["why"] or "something went wrong")
    return (f"⚠️ Alt stopped: {why}. Reply here, for example \"continue\", to carry on. The server switches off "
            f"after {IDLE_MIN:g} idle minutes and comes back with your reply.")


def progress_line(t, now, busy_for):
    """What the owner's phone gets every PROGRESS_SEC while a task the owner sent from it runs (plan 3p)."""
    kinds = ", ".join(_count(c, k) for k, c in t["steps"].most_common())
    since = "since your message" if t["line_at"] == t["since"] else "since the last update"
    lines = [f"⏳ Alt is still working on your message ({_span(now - t['since'])} so far).",
             f"• {_count(sum(t['steps'].values()), 'step')} {since}" + (f": {kinds}" if kinds else "")]
    total, different = sum(t["steps"].values()), len(t["different"])
    if total >= CIRCLE_MIN and different * 2 <= total:
        lines.append(f"• ⚠️ Only {different} of those steps {'was' if different == 1 else 'were'} different, so it may be going "
                     "in circles. To stop it, press Esc in its window on the laptop.")
    if t["cuts"]:
        lines.append(f"• {_count(t['cuts'], 'stuck thought')} cut short")
    if busy_for >= 300:
        lines.append(f"• One step has been running for {_span(busy_for)}")
    note = " ".join(t["note"].split())
    if note:
        lines.append("• Its latest note: " + (note[:200].rstrip() + " …" if len(note) > 200 else note))
    return "\n".join(lines)


def fold_system_messages(body):
    """Claude Code sends role:"system" messages in the middle of a conversation (reminders, the
    environment). Many open models' chat templates refuse that: Qwen 3.x raises "System message must
    be at the beginning." Fold each one into the neighbouring user message as a <system-reminder>,
    which is how Claude Code itself formats reminders for Claude. Tool results stay first in their
    message, as the Messages API requires."""
    msgs = body.get("messages")
    if not isinstance(msgs, list) or not any(isinstance(m, dict) and m.get("role") == "system" for m in msgs):
        return body

    def attach(msg, blocks, at_end):
        content = _blocks(msg.get("content"))
        if at_end:
            return {**msg, "content": content + blocks}
        i = 0
        while i < len(content) and content[i].get("type") == "tool_result":
            i += 1
        return {**msg, "content": content[:i] + blocks + content[i:]}

    out, pending = [], []
    for m in msgs:
        if isinstance(m, dict) and m.get("role") == "system":
            text = "\n".join(b.get("text", "") for b in _blocks(m.get("content")) if b.get("type") == "text").strip()
            if not text:
                continue
            block = {"type": "text", "text": f"<system-reminder>\n{text}\n</system-reminder>"}
            if out and out[-1].get("role") == "user":
                out[-1] = attach(out[-1], [block], at_end=True)
            else:
                pending.append(block)
            continue
        if pending and isinstance(m, dict) and m.get("role") == "user":
            m, pending = attach(m, pending, at_end=False), []
        out.append(m)
    if pending:
        if out and out[-1].get("role") == "user":
            out[-1] = attach(out[-1], pending, at_end=True)
        else:
            out.append({"role": "user", "content": pending})
    return {**body, "messages": out}


def sanitize_schema(schema):
    """Rewrite what llama.cpp's grammar converter refuses in a tool's input schema to the same
    meaning. It refuses a `false` sub-schema ("false matches nothing, the grammar cannot express
    it", common/json-schema.cpp), and Higgsfield's 3D tool has `"prefixItems": [...], "items":
    false`, which failed every request in an online store. Only the places that converter reads are
    touched; values such as enum, const and default never are."""
    if not isinstance(schema, dict):
        return schema
    out = dict(schema)
    props = out.get("properties")
    if isinstance(props, dict):
        gone = [k for k, v in props.items() if v is False]       # false: "must not be present"
        out["properties"] = {k: sanitize_schema(v) for k, v in props.items() if v is not False}
        if gone and isinstance(out.get("required"), list):
            out["required"] = [r for r in out["required"] if r not in gone]
    if isinstance(out.get("additionalProperties"), dict):
        out["additionalProperties"] = sanitize_schema(out["additionalProperties"])
    for key in ("anyOf", "oneOf", "allOf"):
        if isinstance(out.get(key), list):
            out[key] = [sanitize_schema(s) for s in out[key] if s is not False]   # false never matches
    for key in ("prefixItems", "items"):
        if isinstance(out.get(key), list):                        # a tuple: a false entry ends it
            cut = next((i for i, s in enumerate(out[key]) if s is False), len(out[key]))
            out[key] = [sanitize_schema(s) for s in out[key][:cut]]
    if out.get("items") is False:                                 # nothing beyond the tuple
        del out["items"]
        if "prefixItems" not in out:
            out["maxItems"] = 0
    elif isinstance(out.get("items"), dict):
        out["items"] = sanitize_schema(out["items"])
    for key in ("$defs", "definitions"):
        if isinstance(out.get(key), dict):
            out[key] = {k: sanitize_schema(v) for k, v in out[key].items()}
    return out


def _tool_refs(msgs):
    names = set()
    for m in msgs if isinstance(msgs, list) else []:
        for b in _blocks(m.get("content")) if isinstance(m, dict) else []:
            if b.get("type") == "tool_result" and isinstance(b.get("content"), list):
                names.update(c.get("tool_name") for c in b["content"]
                             if isinstance(c, dict) and c.get("type") == "tool_reference")
    return names


def _expand_refs(msg, defs):
    """Each tool_reference in a tool result becomes the <functions> text that ToolSearch's own
    description promises, which Anthropic's server would have rendered."""
    if not isinstance(msg, dict) or not isinstance(msg.get("content"), list):
        return msg
    content = []
    for b in msg["content"]:
        inner = b.get("content") if isinstance(b, dict) and b.get("type") == "tool_result" else None
        if isinstance(inner, list) and any(isinstance(c, dict) and c.get("type") == "tool_reference" for c in inner):
            kept, lines = [], []
            for c in inner:
                if not (isinstance(c, dict) and c.get("type") == "tool_reference"):
                    kept.append(c)
                    continue
                if not lines:
                    kept.append(None)                             # where the <functions> block goes
                t = defs.get(c.get("tool_name"))
                lines.append("<function>" + json.dumps({"description": t.get("description", ""), "name": t["name"],
                             "parameters": t["input_schema"]}, ensure_ascii=False) + "</function>" if t else
                             f"{c.get('tool_name')} cannot be used in this session: the model server cannot read it.")
            block = {"type": "text", "text": "<functions>\n" + "\n".join(lines) + "\n</functions>"}
            b = {**b, "content": [block if c is None else c for c in kept]}
        content.append(b)
    return {**msg, "content": content}


PICTURE_NOTE = ("[A picture was here. This model server cannot see pictures, so it was left out: tell the user, "
                "or ask them to describe it.]")
PDF_NOTE = ("[A PDF was here, but no text could be read from it (a scanned PDF, or pdftotext is missing on this "
            "computer). Read the file again with the pages parameter to get its pages as pictures.]")
PDF_TEXT_MAX = 400_000   # characters, about 100k tokens; beyond that, a Read with pages
_pdf_text = {}           # sha256 of the file -> its text: every turn re-sends the PDF, and the same
                         # words each time keep the server's prompt cache valid


def pdf_to_text(data):
    """A PDF's text from poppler's pdftotext (on this computer), or "" when it has none or the tool
    is missing."""
    key = hashlib.sha256(data).hexdigest()
    if key not in _pdf_text:
        text, (fd, path) = "", tempfile.mkstemp(suffix=".pdf")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            r = subprocess.run([PDFTOTEXT, "-enc", "UTF-8", path, "-"], capture_output=True, timeout=120)
            if r.returncode == 0:
                text = r.stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        _pdf_text[key] = text
    return _pdf_text[key]


def document_text(block):
    """What a "document" block (a PDF Claude Code read) says, as text an open model server reads:
    llama.cpp's Anthropic endpoint drops document blocks without a word (server-chat.cpp)."""
    src = block.get("source") if isinstance(block.get("source"), dict) else {}
    text = ""
    if src.get("type") == "text":
        text = str(src.get("data") or "")
    elif src.get("type") == "content" and isinstance(src.get("content"), list):
        text = "\n".join(c.get("text", "") for c in src["content"] if isinstance(c, dict) and c.get("type") == "text")
    elif src.get("type") == "base64" and "pdf" in str(src.get("media_type") or "").lower():
        try:
            text = pdf_to_text(base64.b64decode(src.get("data") or ""))
        except (ValueError, TypeError):
            text = ""
    if not text.strip():
        return PDF_NOTE
    if len(text) > PDF_TEXT_MAX:
        text = text[:PDF_TEXT_MAX] + "\n[The rest of this PDF was cut here; read it with the pages parameter.]"
    title = block.get("title") if isinstance(block.get("title"), str) and block.get("title") else ""
    return f"[The text of a PDF{': ' + title if title else ''}]\n{text}"


def _media(blocks, images):
    """Pictures and PDFs in one content list, in a form the model server takes: each PDF becomes its
    text, and pictures become a short note when the server cannot see (images False)."""
    out = []
    for b in blocks:
        kind = b.get("type") if isinstance(b, dict) else None
        if kind == "document":
            out.append({"type": "text", "text": document_text(b)})
        elif kind == "image" and not images:
            out.append({"type": "text", "text": PICTURE_NOTE})
        elif kind == "tool_result" and isinstance(b.get("content"), list):
            out.append({**b, "content": _media(b["content"], images)})
        else:
            out.append(b)
    return out


# A loop stop (plan 3k). The owner's first overnight run (18 Dec) repeated one read-only command 2,082
# times in a row, six and a half hours, until Claude Code's own summary ended it; nothing else stops
# a loop: the idle stop never fires while the model keeps calling. Like Gemini CLI (5 identical
# calls in a row), Roo Code (3) and the OpenHands SDK (the same action with the same observation,
# 4 times), a step counts only when its call AND its answer repeat, so polling whose answer changes
# and tests re-run after an edit never count. From the 5th repeat the answer carries a note; at the
# 10th the relay ends the turn itself.
# Circles (plan 3r): on 20 Dec two steps took turns, the same edit and check, then the same look at the
# file, 300 times in 2 h 50 min, and a rule that sees one step in a row never counted. Now up to
# LOOP_STEPS steps going round count the same way, one whole round as one repeat, which is Gemini CLI's
# rule since July (cycles of 1 to 5 calls, 5 rounds). Replayed on 114,890 steps of the owner's chats, the stop
# fires only on those two loops.
LOOP_NOTE_AT = 5
LOOP_STOP_AT = 10
LOOP_STEPS = 5


def _step_key(call_msg, answer_msg):
    """What one model step did: its tool calls and their answers, without tool ids or the reminders
    Claude Code attaches. None when the pair is not a tool step."""
    calls = [[b.get("name"), b.get("input")] for b in _blocks(call_msg.get("content")) if b.get("type") == "tool_use"]
    answers = [[b.get("content"), bool(b.get("is_error"))]
               for b in _blocks(answer_msg.get("content")) if b.get("type") == "tool_result"]
    return json.dumps([calls, answers], sort_keys=True) if calls and answers else None


def _steps_back(msgs):
    """The tool steps since the owner's last message, newest first: (position of the user message holding the
    answers, _step_key). Claude Code's mid-conversation system messages are skipped."""
    def back(i):
        while i >= 0 and isinstance(msgs[i], dict) and msgs[i].get("role") == "system":
            i -= 1
        return i

    i = back(len(msgs) - 1)
    while i >= 1 and isinstance(msgs[i], dict) and msgs[i].get("role") == "user":
        j = back(i - 1)
        if j < 0 or not isinstance(msgs[j], dict) or msgs[j].get("role") != "assistant":
            return
        key = _step_key(msgs[j], msgs[i])
        if key is None:
            return
        yield i, key
        i = back(j - 1)


def repeat_run(msgs):
    """(rounds, steps): the newest steps going round in the same circle, the same tool call(s) with the
    same answer(s) each time: one step again and again, or up to LOOP_STEPS of them taking turns.
    rounds: for each whole round, oldest first, the position of the user message that ended it. steps:
    how many steps a round has, the fewest that reach LOOP_NOTE_AT rounds, else 1. A message without a
    tool answer (The owner's) ends the circle."""
    found, more, single = [], _steps_back(msgs), []

    def key(n):   # the n-th newest step, read only when asked for
        while len(found) <= n:
            step = next(more, None)
            if step is None:
                return None
            found.append(step)
        return found[n][1]

    for steps in range(1, LOOP_STEPS + 1):
        if key(steps - 1) is None:
            break
        n = steps   # how many of the newest steps are in this circle
        while key(n) is not None and key(n) == key(n - steps):
            n += 1
        rounds = [found[n - r * steps][0] for r in range(1, n // steps + 1)]
        if len(rounds) >= LOOP_NOTE_AT:
            return rounds, steps
        single = single or rounds
    return single, 1


def loop_note(count, steps=1):
    what, it = ("this same tool call has now returned this same result", "it") if steps == 1 else (
        f"you are going round in a circle: the same {steps} steps have now given the same results", "them")
    return (f"<system-reminder>claude-alt: {what} {count} times in a "
            f"row. Repeating {it} will not change the result. Stop and think about why, then change your approach, "
            f"or tell the user what is blocking you. At {LOOP_STOP_AT} in a row this turn is ended.</system-reminder>")


def note_repeats(msgs):
    """From the LOOP_NOTE_AT-th round on, the answer that ends each round carries loop_note, on its
    last tool answer. Worked out again from Claude Code's history on every call, so each note stays the
    same from one call to the next and the server's cache of the conversation holds."""
    rounds, steps = repeat_run(msgs)
    if len(rounds) < LOOP_NOTE_AT:
        return msgs
    msgs = list(msgs)
    for count, i in enumerate(rounds, 1):
        if count < LOOP_NOTE_AT:
            continue
        content = _blocks(msgs[i].get("content"))
        last = max(n for n, b in enumerate(content) if b.get("type") == "tool_result")
        answer, note = dict(content[last]), loop_note(count, steps)
        inner = answer.get("content")
        answer["content"] = (inner + [{"type": "text", "text": note}] if isinstance(inner, list)
                             else f"{inner or ''}\n\n{note}")
        msgs[i] = {**msgs[i], "content": content[:last] + [answer] + content[last + 1:]}
    return msgs


def loop_stop_text(n, steps=1):
    what, it = ("the same tool call came back with the same result", "it") if steps == 1 else (
        f"the same {steps} steps went round with the same results", "them")
    return (f"⏸ claude-alt stopped a loop: {what} {n} times in a row, "
            f"so this turn ended here instead of running {it} again. Nothing else was changed. Reply to continue.")


def send_text_answer(h, body, text, size):
    """A finished assistant turn written by the relay itself, in the Messages API's shape: streamed
    when the call asked for a stream. The input count is the conversation's rough size (about 4
    bytes a token), so Claude Code's view of how full the window is stays about right."""
    usage = {"input_tokens": size // 4, "output_tokens": 0, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0}
    message = {"id": f"msg_claude_alt_{secrets.token_hex(8)}", "type": "message", "role": "assistant",
               "model": body.get("model"), "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}
    try:
        if not body.get("stream"):
            data = json.dumps({**message, "content": [{"type": "text", "text": text}],
                               "stop_reason": "end_turn"}).encode()
            h.send_response(200)
            h.send_header("content-type", "application/json")
            h.send_header("Content-Length", str(len(data)))
            h.end_headers()
            h.wfile.write(data)
            return
        h.send_response(200)
        h.send_header("content-type", "text/event-stream")
        h.end_headers()
        for name, event in (
                ("message_start", {"type": "message_start", "message": message}),
                ("content_block_start", {"type": "content_block_start", "index": 0,
                                         "content_block": {"type": "text", "text": ""}}),
                ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                         "delta": {"type": "text_delta", "text": text}}),
                ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                                   "usage": {"output_tokens": 0}}),
                ("message_stop", {"type": "message_stop"})):
            h.wfile.write(f"event: {name}\ndata: {json.dumps(event)}\n\n".encode())
        h.wfile.flush()
    except OSError:
        pass


def one_piece_answer(resp, gone=None, watch=None):
    """A streamed answer put together into the one-piece answer Claude Code asked for, the way
    Anthropic's SDK puts a stream together. (status, body): 200 and the message at message_stop, or
    the error an error event carries; (None, None) when gone() says Claude Code stopped waiting
    (asked every 2 s, as nothing is written to it until the end). Raises IncompleteRead when the
    stream ends before message_stop: a cut line, and as nothing went out yet the relay may send
    the call again. watch(event) sees each event as it comes (plan 3p).
    19 Dec: after a line is cut while the server is still re-reading the chat (only keep-alive
    bytes so far), Claude Code re-sends without streaming, and Runpod's proxy cuts an answer that
    sends nothing for 120 s (524), which a long answer, written whole before it is sent, always is."""
    message, blocks, tool_json = None, [], {}
    ask_at = time.time() + 2
    while True:
        if gone and time.time() >= ask_at:
            if gone():
                return None, None
            ask_at = time.time() + 2
        line = resp.readline()
        if not line:
            raise http.client.IncompleteRead(b"")
        line = line.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue   # event names, keep-alive comments, blank lines
        try:
            event = json.loads(line[5:])
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if watch:
            watch(event)
        kind = event.get("type")
        i = event.get("index")
        block = blocks[i] if isinstance(i, int) and 0 <= i < len(blocks) else None
        if kind == "message_start":
            message = dict(event.get("message") or {}, content=blocks)
        elif kind == "content_block_start":
            blocks.append(dict(event.get("content_block") or {}))
        elif kind == "content_block_delta" and block is not None:
            delta = event.get("delta") or {}
            step = delta.get("type")
            if step == "text_delta":
                block["text"] = block.get("text", "") + delta.get("text", "")
            elif step == "thinking_delta":
                block["thinking"] = block.get("thinking", "") + delta.get("thinking", "")
            elif step == "signature_delta":
                block["signature"] = delta.get("signature", "")
            elif step == "input_json_delta":
                tool_json[i] = tool_json.get(i, "") + delta.get("partial_json", "")
        elif kind == "content_block_stop" and block is not None and tool_json.get(i, "").strip():
            try:
                block["input"] = json.loads(tool_json[i])
            except ValueError:
                log("one_piece_bad_tool_input", chars=len(tool_json[i]))
        elif kind == "message_delta" and message is not None:
            delta = event.get("delta") or {}
            message.update({k: delta[k] for k in ("stop_reason", "stop_sequence") if k in delta})
            usage = {k: v for k, v in (event.get("usage") or {}).items() if v is not None}
            message["usage"] = {**(message.get("usage") or {}), **usage}
        elif kind == "message_stop":
            if message is None:
                raise http.client.IncompleteRead(b"")
            return 200, message
        elif kind == "error":
            error = event.get("error") or {}
            return (400 if error.get("type") == "invalid_request_error" else 500), {"type": "error", "error": error}


class ThinkWatch:
    """A thought stuck repeating itself (plan 3p): feed() is True once the same LOOP_WINDOW
    characters have come back LOOP_SEEN times, looked at every LOOP_STEP characters as they stream."""

    def __init__(self):
        self.text, self.at, self.seen, self.fired = "", 0, {}, False

    def feed(self, chunk):
        if self.fired or not chunk:
            return False
        self.text += chunk
        while self.at + LOOP_WINDOW <= len(self.text):
            window = self.text[self.at:self.at + LOOP_WINDOW]
            self.seen[window] = self.seen.get(window, 0) + 1
            if self.seen[window] >= LOOP_SEEN:
                self.fired = True
                return True
            self.at += LOOP_STEP
        return False


class AnswerWatch:
    """One answer as it passes through the relay (plan 3p): its id, its thinking (watched for a
    loop), the tools it calls, its words and how it ended. event() is True the moment the thinking
    is found stuck. calls holds each tool call whole, its name and what it was given, beside its name
    in tools (plan 3r)."""

    def __init__(self):
        self.id = self.stop = self.error = None
        self.tools, self.calls, self.text, self.cut = [], [], "", False
        self.think = ThinkWatch()

    def event(self, ev):
        kind = ev.get("type") if isinstance(ev, dict) else None
        if kind == "message_start":
            self.id = (ev.get("message") or {}).get("id")
        elif kind == "content_block_start":
            block = ev.get("content_block") or {}
            if block.get("type") == "tool_use":
                self.tools.append(str(block.get("name") or ""))
                self.calls.append(self.tools[-1] + (json.dumps(block["input"]) if block.get("input") else ""))
        elif kind == "content_block_delta":
            delta = ev.get("delta") or {}
            if delta.get("type") == "thinking_delta":
                return self.think.feed(delta.get("thinking") or "")
            if delta.get("type") == "text_delta" and len(self.text) <= FINAL_KEEP:
                self.text += delta.get("text") or ""
            if delta.get("type") == "input_json_delta" and self.calls:
                self.calls[-1] += delta.get("partial_json") or ""
        elif kind == "message_delta":
            self.stop = (ev.get("delta") or {}).get("stop_reason") or self.stop
        elif kind == "error":
            self.stop, self.error = "error", str((ev.get("error") or {}).get("message") or "")[:200]
        return False

    def line(self, raw):
        """The same for one line of the stream, as it is passed on to Claude Code."""
        text = raw.decode("utf-8", "replace").strip()
        if not text.startswith("data:"):
            return False
        try:
            return self.event(json.loads(text[5:]))
        except ValueError:
            return False


# The first sign of a stuck thought (plan 3r): four symbols or spaces, not four of the same, twice back
# to back. In the owner's chat's 664 thoughts from before the slide of 19 Dec, 2 have one.
STUCK_SIGN = re.compile(r"(?!(.)\1{3})([^\w\n]{4})\2")


def healthy_part(thought):
    """A thought up to where it went wrong: the stuck pattern's first sign, or the line it was ended
    early with (THINK_STOP_LINE). A healthy one comes back as it is."""
    sign = STUCK_SIGN.search(thought)
    ends = [i for i in (sign.start() if sign else -1, thought.find(THINK_STOP_LINE.strip())) if i >= 0]
    return thought[:min(ends)].rstrip() if ends else thought


def clean_thinking(msgs):
    """What the model re-reads of its own thinking (plans 3q and 3r): each thought up to where it went
    wrong. Qwen 4 re-reads every thought it ever wrote (its preserve_thinking is on by default) and
    copies what it sees, in two ways:
    - the stuck pattern: on 19 Dec it first came once inside one thought, then 5, 6, 4, 7, 18, 19, 19
      and 120 times in the next ones, until one never ended;
    - not thinking: its template shows a past step without a thought as <think></think>. Plan 3q left
      out every cut thought and every one from before the current machine, the model then thought once in
      about 950 steps, and both circles of plans 3k and 3r came while it was not thinking.
    Measured live with the owner's own past requests (20 Dec, A40). Healthy thoughts, all left out: 0 of 16 next
    steps began with a thought; kept: 16 of 16. The slide of 19 Dec, every thought whole: 10 of 10 next
    ones had the pattern; the bad ones left out: 10 of 10 steps without a thought; each up to its first
    sign: 10 of 10 with one, 7 of them healthy. The morning of 20 Dec, when all 12 real ones got stuck:
    10 of 10 healthy.
    So the healthy part stays, for every machine. It comes from the text alone, so it is the same on every
    call and the server's cache holds. A thought with no healthy part is left out, unless nothing else is
    in its message."""
    out = []
    for m in msgs:
        content = m.get("content") if isinstance(m, dict) and m.get("role") == "assistant" else None
        if isinstance(content, list):
            rest = []
            for b in content:
                if isinstance(b, dict) and b.get("type") == "thinking" and b.get("thinking"):
                    part = healthy_part(b["thinking"])
                    if not part.strip():
                        continue
                    b = b if part == b["thinking"] else {**b, "thinking": part}
                rest.append(b)
            if rest and rest != content:
                m = {**m, "content": rest}
        out.append(m)
    return out


def adapt_request(body, dropped=frozenset(), images=True):
    """What the relay changes in a /v1/messages body so an open model server takes it:
    - tool search answered here, as Anthropic's server would: a tool marked defer_loading goes up
      only once a tool_reference names it, without the flag (so the placeholder never does), and
      each tool_reference becomes <functions> text;
    - tool schemas rewritten where llama.cpp refuses them; Anthropic-only fields (strict,
      context_management) and Anthropic's server tools (no input schema) left out; tools the server
      refused earlier in this session (dropped) left out;
    - each PDF sent as its text, and pictures as a note when the server cannot see (images False);
    - mid-conversation system messages folded (fold_system_messages);
    - from the 5th round of the same step(s) with the same answer(s), a note in the answer that ends
      the round (note_repeats, plans 3k and 3r);
    - each past thought sent up to where it got stuck or was ended early (clean_thinking, plans 3q
      and 3r)."""
    body = dict(body)
    body.pop("context_management", None)
    if isinstance(body.get("messages"), list):
        body["messages"] = note_repeats(clean_thinking(body["messages"]))
    msgs = body.get("messages")
    refs, defs = _tool_refs(msgs), {}
    if isinstance(body.get("tools"), list):
        kept = []
        for t in body["tools"]:
            if not isinstance(t, dict) or "input_schema" not in t or t.get("name") in dropped:
                continue
            if t.get("defer_loading") and t.get("name") not in refs:
                continue
            t = {k: v for k, v in t.items() if k not in ("defer_loading", "strict")}
            t["input_schema"] = sanitize_schema(t["input_schema"])
            defs[t.get("name")] = t
            kept.append(t)
        body["tools"] = kept
        if not kept:
            body.pop("tools")
            body.pop("tool_choice", None)
    if refs and isinstance(msgs, list):
        body["messages"] = [_expand_refs(m, defs) for m in msgs]
    if isinstance(body.get("messages"), list):
        body["messages"] = [{**m, "content": _media(m["content"], images)}
                            if isinstance(m, dict) and isinstance(m.get("content"), list) else m
                            for m in body["messages"]]
    return fold_system_messages(body)


NO_VISION = "image input is not supported"   # llama.cpp's answer to a picture without a projector


SCHEMA_ERROR = re.compile(r"JSON schema error at (#[^:\s\"]*)")


def schema_error_tools(payload, body):
    """The tools whose input schema has the path named in a llama.cpp "JSON schema error at #/..."
    answer, so the relay can leave out that one tool instead of failing every request. Empty when
    the answer is something else or names a path every tool has."""
    m = SCHEMA_ERROR.search(payload.decode("utf-8", "replace") if isinstance(payload, bytes) else str(payload))
    tools = [t for t in body.get("tools") or [] if isinstance(t, dict)]
    if not m:
        return set()
    hits = set()
    for t in tools:
        node = t.get("input_schema")
        for part in [p for p in m.group(1)[1:].split("/") if p]:
            if isinstance(node, dict) and part in node:
                node = node[part]
            elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                node = node[int(part)]
            else:
                break
        else:
            hits.add(t.get("name"))
    return hits if len(hits) < len(tools) else set()


class Relay:
    """127.0.0.1 relay between Claude Code and the model server. Forwards every request and streams
    every answer back unchanged, except that /v1/messages bodies go through adapt_request(), a
    "JSON schema error" answer leaves out the tool it names and sends again, and an "image input is
    not supported" answer turns pictures into a note for the rest of the session and sends again
    (at most twice in all), so one picture can never end a session. In a driven session the server's
    machine is off while idle, and the next model call wakes it first (Server.ensure, plan 3j). A
    model going round the same step(s) is told from the 5th round and stopped at the 10th (plans 3k, 3r).
    A model call that cannot reach the server, or that Runpod's proxy gave up on (524), goes again
    while nothing of the answer has gone out, for up to RELAY_RETRY_SEC (19 Dec). A model call that
    asks for its answer in one piece is streamed from the server and handed over whole
    (one_piece_answer), so a cut while it comes in is sent again too. A thought stuck repeating
    itself is ended by the server at the relay's word (end_thought), and a task the owner sent from the owner's
    phone is reported to it when it stops and every PROGRESS_SEC while it runs (plan 3p). The model
    re-reads each of its past thoughts up to where it got stuck or was ended early (plans 3q, 3r)."""

    def __init__(self, upstream, images=True, server=None):
        self.upstream = upstream.rstrip("/")
        self.server = server      # a driven session's Server; None: always the upstream above
        self.phone = None         # phone(chat, why, size): a line to the owner's phone about a start
        self.dropped = set()
        self.images = images      # False: the server cannot see, so pictures go as a note
        self.task = None          # the task the owner's newest phone message started (task_call), plan 3p
        self.calls = 0            # main-conversation model calls on their way
        self.call_at = 0.0        # when the newest of them began
        self.tlock = threading.Lock()
        self._quit = threading.Event()
        relay = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"   # close after each answer: no length needed for a stream

            def log_message(self, *a):
                pass

            def do_GET(self):
                relay.forward(self, None)

            def do_POST(self):
                n = int(self.headers.get("content-length") or 0)
                relay.forward(self, self.rfile.read(n) if n else b"")

        class Quiet(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                # a surprise in one call goes to the log, never as a traceback over the owner's session
                log("relay_crash", error=traceback.format_exc()[-500:])

        self.httpd = Quiet(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    def forward(self, h, data):
        h.arrived = time.time()   # RELAY_RETRY_SEC counts from here, a wake included
        srv = self.server
        body = None
        if h.command == "POST" and h.path.split("?")[0] == "/v1/messages" and data:
            try:
                body = json.loads(data)
            except ValueError:
                pass
            if isinstance(body, dict) and self.stop_loop(h, body, len(data)):
                return
        tracked = self.task_call(body)
        try:
            if srv is None:
                return self._send(h, data, self.upstream, body)
            if not (h.command == "POST" and h.path.split("?")[0] == "/v1/messages"):
                if not srv.pod_id:   # off while idle: a token count or the like never wakes it
                    return send_error(h, 404, "not_found_error", "claude-alt: the model server is off while idle.")
                return self._send(h, data, srv.url)
            url, problem = srv.ensure((lambda why: self.tell_phone(data, why, h)) if self.phone else None)
            if problem:
                h.failed = "its server could not start" + (
                    ": the Runpod credit ran out (console.runpod.io/user/billing)" if CREDIT_OUT in problem else "")
                return send_error(h, 503, "api_error", problem)
            try:
                return self._send(h, data, url, body)
            finally:
                srv.done()
        finally:
            if tracked:
                self.task_answer(h)
            answer = getattr(h, "answer", None)
            if answer is not None and answer.stop == "max_tokens":
                # sizes only: how much was thinking and how much words. All 19 loops of 19 Dec were
                # thinking; asked to repeat a symbol, the model once did it in its words instead (plan 3p)
                log("answer_limit", thought=len(answer.think.text), words=len(answer.text), cut=answer.cut)

    # -- the owner's phone hears how a task the owner sent from it goes (plan 3p)
    def task_call(self, body):
        """A model call of the main conversation (the one that offers tools; Claude Code's side calls
        offer none) begins: counted, and a new message from the owner's phone in it starts a task to report
        on. False for every other call."""
        if not (isinstance(body, dict) and body.get("tools")):
            return False
        hit = phone_message(body.get("messages"))
        with self.tlock:
            self.calls += 1
            self.call_at = now = time.time()
            if hit and (self.task is None or self.task["msg"] != hit[1]):
                self.task = {"chat": hit[0], "msg": hit[1], "since": now, "line_at": now, "reply_at": None,
                             "steps": Counter(), "different": set(), "cuts": 0, "note": "", "final": "", "since_reply": None,
                             "end": None, "stop": None, "why": None, "done": False}
        return True

    def task_answer(self, h):
        """A main-conversation call ended: what its answer did goes into the task. A call with no
        answer and no error (Esc, or a line cut mid-answer that Claude Code sends again) sets no end."""
        answer, failed = getattr(h, "answer", None), getattr(h, "failed", None)
        with self.tlock:
            self.calls -= 1
            t = self.task
            if not t or t["done"]:
                return
            t["end"] = time.time()
            if answer is not None and answer.stop:
                t["stop"], t["why"] = answer.stop, ("its server reported an error" if answer.stop == "error" else None)
                for name, call in zip(answer.tools, answer.calls):
                    if not PHONE_REPLY.match(name):
                        t["steps"][TOOL_KINDS.get(name, "other step")] += 1
                        t["different"].add(hashlib.sha1(call.encode("utf-8", "replace")).digest())
                if any(PHONE_REPLY.match(name) for name in answer.tools):
                    t["reply_at"], t["since_reply"] = t["end"], 0   # answers since its last reply to the phone
                elif t["since_reply"] is not None:
                    t["since_reply"] += 1
                t["cuts"] += answer.cut
                if answer.text.strip():
                    t["note"] = answer.text
                t["final"] = answer.text.strip() or t["note"]
            elif failed:
                t["stop"], t["why"] = "error", failed
                t["done"] = bool(getattr(h, "told", False))   # the phone already heard why (tell_phone)
            else:
                t["stop"] = None

    def _watch(self):
        while not self._quit.wait(WATCH_SEC):
            try:
                self.check_task()
            except Exception as e:  # noqa: BLE001  a surprise here must never end the watch
                log("phone_watch_error", error=f"{type(e).__name__}: {e}"[:300])

    def check_task(self):
        """The line a task needs now, if any. Its turn has ended when no call is on its way and its last
        answer, which was not a tool call, is STOP_GRACE_SEC old: then one line, unless the model's own
        reply to the phone was its last step. While it runs: a progress line every PROGRESS_SEC, counted
        from the last line or the model's own last reply."""
        now = time.time()
        with self.tlock:
            t = self.task
            if not t or t["done"] or not self.phone:
                return
            text = kind = None
            if not self.calls and t["end"] and t["stop"] not in (None, "tool_use") and now - t["end"] >= STOP_GRACE_SEC:
                t["done"] = True
                replied = t["since_reply"] is not None and t["since_reply"] <= 1   # its reply, then at most a closing word
                if not (t["stop"] in ("end_turn", "stop_sequence") and replied):
                    text, kind = stop_line(t), "stop"
            elif (self.calls or t["stop"] == "tool_use") and now - max(t["line_at"], t["reply_at"] or 0) >= PROGRESS_SEC:
                busy_for = now - (self.call_at if self.calls else t["end"] or now)
                text, kind = progress_line(t, now, busy_for), "progress"
                t["line_at"], t["steps"], t["different"], t["cuts"] = now, Counter(), set(), 0
            chat = t["chat"]
        if text:
            log("phone_line", kind=kind, sent=telegram_send(chat, text))

    def end_thought(self, scheme, netloc, prefix, headers, answer):
        """Ask llama.cpp to end a thought stuck repeating itself: it writes THINK_STOP_LINE and the end
        of the thought, and the model goes on to its answer in the same stream. The call needs the
        answer's id (its message_start) and the session key; it runs beside the stream, which goes on
        reaching Claude Code meanwhile."""
        answer.cut = True
        keep = {k: v for k, v in headers.items() if k.lower() in ("authorization", "x-api-key")}

        def go():
            ok = False
            try:
                conn = (http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection)(netloc, timeout=30)
                data = json.dumps({"id": answer.id or "", "action": "reasoning_end"}).encode()
                conn.request("POST", prefix + "/v1/chat/completions/control", body=data,
                             headers={**keep, "Content-Type": "application/json", "User-Agent": "claude-alt"})
                r = conn.getresponse()
                ok = r.status == 200 and json.loads(r.read() or b"{}").get("success") is True
                conn.close()
            except (OSError, http.client.HTTPException, ValueError):
                pass
            log("thinking_loop_cut", chars=len(answer.think.text), ok=ok)
        threading.Thread(target=go, daemon=True).start()

    def stop_loop(self, h, body, size):
        """At the LOOP_STOP_AT-th round of the same step(s) with the same answer(s), end the turn here:
        nothing reaches the server (so nothing wakes it), and the owner's phone hears why once. True when it did."""
        msgs = body.get("messages")
        rounds, steps = repeat_run(msgs) if isinstance(msgs, list) else ([], 1)
        n = len(rounds)
        if n == LOOP_NOTE_AT and not any(isinstance(m, dict) and m.get("role") == "assistant" for m in msgs[rounds[-1]:]):
            log("loop_note", repeats=n, steps=steps)   # its round has just ended: once, not again on the next one's steps
        if n < LOOP_STOP_AT:
            return False
        log("loop_stop", repeats=n, steps=steps)
        send_text_answer(h, body, loop_stop_text(n, steps), size)
        chat = phone_chat(body, anywhere=True) if self.phone else None
        if chat:
            did = f"it made the same call {n} times in a row" if steps == 1 else f"it went round the same {steps} steps {n} times"
            telegram_send(chat, f"⏸️ Alt stopped a loop: {did} and got the same "
                                f"{'answer' if steps == 1 else 'answers'} every time, so it stopped instead of going on. "
                                "Nothing else changed. "
                                f"Reply here to continue. The server switches off after {IDLE_MIN:g} idle minutes.")
            with self.tlock:
                if self.task:
                    self.task["done"] = True   # this was its stop line
        return True

    def tell_phone(self, data, why, h=None):
        """When the call that wakes the server answers a message from the owner's phone, tell the phone."""
        try:
            chat = phone_chat(json.loads(data))
        except (ValueError, TypeError):
            return
        if chat:
            self.phone(chat, why, len(data))
            if h is not None and why:
                h.told = True

    def _send(self, h, data, base, body=None):
        u = urllib.parse.urlsplit(base)
        scheme, netloc, prefix = u.scheme, u.netloc, u.path.rstrip("/")
        if body is None and data and h.path.split("?")[0].startswith("/v1/messages"):
            try:
                body = json.loads(data)
            except ValueError:
                pass
        headers = {k: v for k, v in h.headers.items()
                   if k.lower() not in ("host", "content-length", "connection", "accept-encoding")}
        headers["Accept-Encoding"] = "identity"
        sent = False
        t0 = getattr(h, "arrived", None) or time.time()
        model_call = isinstance(body, dict) and h.path.split("?")[0] == "/v1/messages"
        until = t0 + RELAY_RETRY_SEC if model_call else 0   # 0: a token count or the like fails at once
        one_piece = model_call and not body.get("stream")   # Claude Code's re-send without streaming, or a side call
        resends = tries = 0
        while True:
            watch = h.answer = AnswerWatch() if model_call else None   # each try is a new answer (plan 3p)

            def seen(event, watch=watch):
                if watch is not None and watch.event(event):
                    self.end_thought(scheme, netloc, prefix, headers, watch)
            if isinstance(body, dict):
                req = adapt_request(body, self.dropped, self.images)
                if one_piece:
                    req["stream"] = True   # the server streams it; Claude Code still gets it whole
                if model_call:   # a running thought can be ended only when its call arms that (plan 3p)
                    req["extra_params"] = {**(req.get("extra_params") or {}), "reasoning_control": True}
                data = json.dumps(req).encode()
            if data is not None:
                headers["Content-Length"] = str(len(data))
            conn = (http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection)(netloc, timeout=900)
            try:
                conn.request(h.command, prefix + h.path, body=data, headers=headers)
                resp = conn.getresponse()
                if resp.status in RETRY_STATUSES and self._again(h, until, tries, f"HTTP {resp.status}"):
                    tries += 1
                    continue
                stream = "text/event-stream" in (resp.getheader("content-type") or "")
                if one_piece and stream:
                    status, answer = one_piece_answer(resp, lambda: client_gone(h), seen)   # a cut raises: sent again below
                    if answer is None:   # Esc, or Claude Code's own timeout: the server stops when this line closes
                        log("relay_client_gone", tries=tries)
                        return
                    payload = json.dumps(answer).encode()
                    if tries:
                        log("relay_recovered", tries=tries, status=status, seconds=round(time.time() - t0, 1))
                    log("one_piece", status=status, tries=tries, seconds=round(time.time() - t0, 1))
                    sent = True
                    h.send_response(status)
                    h.send_header("content-type", "application/json")
                    h.send_header("Content-Length", str(len(payload)))
                    h.end_headers()
                    h.wfile.write(payload)
                    return
                payload = None if stream else resp.read()
                if payload is not None and resp.status >= 400 and isinstance(body, dict) and resends < 2:
                    bad = schema_error_tools(payload, json.loads(data)) - self.dropped
                    if bad:
                        self.dropped |= bad
                        log("tool_dropped", tools=sorted(bad), error=payload[:300].decode("utf-8", "replace"))
                        resends += 1
                        continue
                    if self.images and NO_VISION in payload.decode("utf-8", "replace"):
                        self.images = False
                        log("images_off", error=payload[:300].decode("utf-8", "replace"))
                        resends += 1
                        continue
                if tries:
                    log("relay_recovered", tries=tries, status=resp.status, seconds=round(time.time() - t0, 1))
                if model_call and payload is not None and resp.status >= 400:
                    h.failed = (f"its server did not answer in time (HTTP {resp.status})" if resp.status in RETRY_STATUSES
                                else SERVER_STOPPED if resp.status == 404 and self.server and not self.server._running()
                                else f"its server answered with an error (HTTP {resp.status})")
                sent = True   # from here Claude Code has the start of the answer: never send it again
                h.send_response(resp.status)
                for k, v in resp.getheaders():
                    if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                        h.send_header(k, v)
                if payload is not None:
                    h.send_header("Content-Length", str(len(payload)))
                    h.end_headers()
                    h.wfile.write(payload)
                else:
                    h.end_headers()
                    while True:
                        line = resp.readline()
                        if not line:
                            break
                        h.wfile.write(line)
                        h.wfile.flush()
                        if watch is not None and watch.line(line):
                            self.end_thought(scheme, netloc, prefix, headers, watch)
                return
            except (OSError, http.client.HTTPException, ValueError) as e:
                log("relay_error", error=str(e)[:200])
                if not sent and not isinstance(e, ValueError) and self._again(h, until, tries, str(e)[:120]):
                    tries += 1
                    continue
                if not sent:
                    waited = f" for {(time.time() - t0) / 60:.0f} min" if tries else ""
                    if model_call:
                        h.failed = f"it could not reach its server{waited}"
                    try:
                        msg = json.dumps({"type": "error", "error": {"type": "api_error",
                                          "message": f"claude-alt relay could not reach the model server{waited}: {e}"}}).encode()
                        h.send_response(502)
                        h.send_header("content-type", "application/json")
                        h.send_header("Content-Length", str(len(msg)))
                        h.end_headers()
                        h.wfile.write(msg)
                    except OSError:
                        pass
                return
            finally:
                conn.close()

    def _again(self, h, until, tries, why):
        """Before a model call goes to the server again (RELAY_RETRY_SEC): a pause of 1, 2, 4 ... up to
        15 s, the last one up to the end of the waiting time. False when that time is over or Claude
        Code stopped waiting (Esc, or its own timeout); the call then ends as before, with the last
        answer or error."""
        pause = min(RELAY_PAUSE_MAX, RELAY_PAUSE_SEC * 2 ** tries, until - time.time())
        if pause <= 0:
            if until:
                log("relay_gave_up", tries=tries, why=why)
            return False
        log("relay_retry", attempt=tries + 1, why=why, pause=round(pause, 2))
        end = time.time() + pause
        while not client_gone(h):
            left = end - time.time()
            if left <= 0:
                return True
            time.sleep(min(0.5, left))
        log("relay_client_gone", tries=tries)
        return False

    def close(self):
        self._quit.set()
        self.httpd.shutdown()
        self.httpd.server_close()


# --------------------------------------------------------------------------- launching Claude Code

def lane_env(base_url, token, model, ctx, route):
    env = dict(os.environ)
    # CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS stays unset: it forces tool search off, and a project
    # like an online store does not fit the window without it. What open servers cannot use (server-side
    # context edits, server tools such as the advisor) is left out by the relay (adapt_request);
    # auto mode's server-side review never starts because these sessions never run in auto mode.
    for k in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"):
        env.pop(k, None)
    env.update({
        "ANTHROPIC_BASE_URL": base_url,
        "ANTHROPIC_AUTH_TOKEN": token,
        "ANTHROPIC_MODEL": model,
        "ANTHROPIC_DEFAULT_FABLE_MODEL": model, "ANTHROPIC_DEFAULT_OPUS_MODEL": model,
        "ANTHROPIC_DEFAULT_SONNET_MODEL": model, "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,
        "CLAUDE_CODE_SUBAGENT_MODEL": model,
        "CLAUDE_CODE_AUTO_COMPACT_WINDOW": str(ctx), "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(ctx),
        # A full re-read of a long conversation sends no events, only keep-alive bytes: 6.4 minutes
        # at 710k tokens on an A40 (measured 15 Dec), so about 9 near 1M. The event watchdog would
        # end a pings-only stream after about 10 minutes (docs, "Streaming idle watchdogs"); give
        # it 15. A dead connection still ends after 5 minutes without any bytes.
        "CLAUDE_STREAM_IDLE_TIMEOUT_MS": "900000", "CLAUDE_BYTE_STREAM_IDLE_TIMEOUT_MS": "300000",
        # An answer Claude Code asks for in one piece (its re-send after a cut, 19 Dec) arrives only
        # when it is whole: Qwen's longest, 32,000 tokens, takes about 7.6 minutes, and Claude Code
        # gives such a request 5 minutes unless API_TIMEOUT_MS is set (docs, errors "How long a
        # non-streaming attempt waits"), then sends it again, and again (measured: it gave up at
        # 303.8 s and sent again; with this set it waited 330 s for the answer). 15 minutes, the same
        # as the body idle timeout above; a streamed request waits for its headers up to this too.
        "API_TIMEOUT_MS": "900000",
        "CLAUDE_ALT_ROUTE": route,
    })
    return env


ALT_NAME = "ALT · "   # the start of a new alt chat's name (plan 3j)


def lane_args(model, about, provider, mode, phone=False, named=True):
    overlay = {
        # Tool search on: 16 tools go up front and the rest are loaded with ToolSearch when needed.
        # an online store' Higgsfield server alone is 229 tools, about 130k tokens, more than the whole
        # window. Only Anthropic's servers understand deferred tools (the August lane died on a
        # 400 at its first tool call), so the relay answers that half (adapt_request). "auto"
        # was measured to defer nothing here, so "true" (2026-12-12, 2.1.346).
        "env": {"ENABLE_TOOL_SEARCH": "true"},
        "permissions": {"deny": SECRET_READ_DENY + GUARD_EDIT_DENY},
        # auto mode sends its safety checks to this model (measured: 10 classifier calls, then a
        # block), so it is taken out of these sessions: not in Shift+Tab, not offered in a prompt.
        "disableAutoMode": "disable",
    }
    if mode != "ask":
        # The search server's tools may run in a delegate's allow-list-only run too.
        overlay["permissions"]["allow"] = ["mcp__exa__*"]
    if phone and mode == "drive":
        overlay["enabledPlugins"] = {PHONE_PLUGIN: True}
        # Kept from Manual days: a reply never waits for a "yes <code>". The plugin itself refuses any
        # chat outside access.json (assertAllowedChat) and its own token files (assertSendable).
        overlay["permissions"]["allow"].append("mcp__plugin_telegram_telegram__*")
    if mode == "delegate":
        overlay["worktree"] = {"baseRef": "head"}
    notice = (f"This session runs on {about} through {provider}, not on Claude. Everything you read is sent to "
              "that provider, so do not open .env files or other secret files, and never print a secret value: "
              "refer to variables by name. Remote Control and auto mode are not available in this session")
    notice += ("; commands run without asking. The user's guards still refuse some actions: when one refuses, "
               "tell the user what was blocked and why; never try to get around a guard." if mode == "drive" else
               "; permission prompts go to the terminal.")
    if mode != "ask":
        notice += (f" To search the web, first load the search tool with ToolSearch (query \"select:{SEARCH_TOOL}\"), "
                   "then call it; read a page with WebFetch. The built-in WebSearch is not available here.")
        # Plan 3j (18 Dec): the owner's first plan request took 46 minutes and 315 steps, one small command at
        # a time, against about 11 minutes for Opus: whole-project greps, a 1.8 GB session record read
        # over and over, a detail chased for half an hour, and no word to the owner in between.
        notice += (" Work the way Claude Opus does, in few and large steps. Put independent reads, searches and "
                   "commands into one response as several tool calls, and when you need many small facts, write one "
                   "short script that prints them all instead of running a command for each. Search with the Grep "
                   "and Glob tools, which skip dependency and build folders; never run grep -r or find over a whole "
                   "project or drive. Do not dig through Claude Code's session records (.jsonl files under "
                   "~/.claude/projects) for context: they can be gigabytes, and the project's memory files, docs "
                   "and git history hold what matters. When the user asks you to read or research everything, read "
                   "what the task depends on, then deliver: for a plan, write it as soon as you have the facts it "
                   "needs and list what is still open as questions for the user instead of digging for it; on a "
                   "follow-up, build on what you already read. During long work keep the user posted: about every "
                   "five minutes, one short line on what you found and what comes next.")
    # The owner's ask (15 Dec): replies laid out like Opus's, never cut shorter.
    notice += (" Lay out every answer so it is easy to read and navigate: a short title for each part, short "
               "paragraphs, bulleted or numbered lists, and tables where they help. That is about layout, not "
               "length: write as fully as the task or the user's request needs.")
    if mode == "delegate":
        notice += (" You are working alone in a separate git worktree on its own branch. Commit your work there "
                   "with clear messages. Never push, never open a pull request, never touch the main checkout. "
                   "End with a short summary of what you changed and what is left.")
    if mode == "ask":
        notice += " Answer the question directly. You may read files; do not change anything."
    if phone and mode == "drive":
        # Measured 2026-12-12: with tool search on, the Telegram tools are deferred like any other.
        notice += (" Messages from the user's phone arrive here through Telegram. To answer one, first load the "
                   "reply tool with ToolSearch (query \"select:mcp__plugin_telegram_telegram__reply\"), then call it. "
                   "Telegram shows plain text, so Markdown symbols (**, #, backticks, tables) appear raw: never use "
                   "them there. Lay every reply out like this instead: an emoji and an UPPERCASE title on the first "
                   "line; each part under a keycap number and an UPPERCASE heading (1️⃣ DONE, 2️⃣ LEFT TO DO), with a "
                   "line of ═ between parts and blank lines around it; • for bullets and 1. 2. 3. for steps; one "
                   "fitting emoji at the start of an item where it helps the eye (✅ done, ⚠️ risk, 📌 open, "
                   "📝 decision); and the questions for the user last, as a numbered list. Give the same content "
                   "and depth as in the terminal. Progress lines during long work go to the phone the same way, "
                   "with the reply tool.")
    # Driven sessions run commands without asking (The owner's choice, 17 Dec: the owner was answering yes to every
    # prompt anyway); the owner's deny rules and PreToolUse hooks still apply in that mode (docs:
    # permission-modes, hooks-guide). Headless uses stay in Manual with --permission-prompts none
    # (only the allow list).
    args = ["--settings", json.dumps(overlay)]
    if mode != "ask":
        # Alt chats sit beside Opus chats in `claude -r`; the name says which is which (plan 3j). Only a
        # new chat is named: a reopened one keeps the name it has, so a name the owner gives it stays (plan 3m).
        if named:
            args += ["--name", f"{ALT_NAME}{model}"]
        # Both options take several values, so each is followed by another option, never by a prompt.
        args += ["--disallowedTools", "WebSearch",
                 "--mcp-config", json.dumps({"mcpServers": {"exa": {"type": "http", "url": SEARCH_MCP_URL}}})]
    args += ["--fallback-model", model,
             "--permission-mode", "bypassPermissions" if mode == "drive" else "manual",
             "--effort", "xhigh", "--append-system-prompt", notice]
    if phone and mode == "drive":
        args += ["--channels", f"plugin:{PHONE_PLUGIN}"]
    if mode in ("ask", "delegate"):
        # Nobody is there to answer: anything the allow list does not already permit is refused.
        args += ["--permission-prompts", "none", "--output-format", "json"]
    if mode == "ask":
        # Read-only by construction: Edit and Write are on the allow list, so take the tools away,
        # and load no MCP servers (some of them are allowed to act too).
        args += ["--tools", "Read,Grep,Glob,WebFetch", "--strict-mcp-config", "--no-session-persistence"]
    return args


def run_claude(argv, env, cwd=None, capture=False):
    """Run Claude Code; Ctrl+C belongs to Claude Code, not to this launcher."""
    old = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        if capture:
            return subprocess.run(argv, env=env, cwd=cwd, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
        return subprocess.run(argv, env=env, cwd=cwd)
    finally:
        signal.signal(signal.SIGINT, old)


def guard_console_close(server):
    """Closing the terminal window kills this launcher within seconds; delete the pod first."""
    if os.name != "nt" or server is None:
        return None
    import ctypes
    handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

    def handler(event):
        if event in (2, 5, 6):  # CTRL_CLOSE_EVENT, CTRL_LOGOFF_EVENT, CTRL_SHUTDOWN_EVENT
            try:
                server.stop()
            except Exception:  # noqa: BLE001  (the lease still stops it)
                pass
            return 1
        return 0

    h = handler_type(handler)
    ctypes.windll.kernel32.SetConsoleCtrlHandler(h, True)
    return h  # keep a reference alive


# --------------------------------------------------------------------------- commands

def need_runpod():
    key = read_env_key("RUNPOD_API_KEY")
    if not key:
        sys.exit("claude-alt: no RUNPOD_API_KEY yet (it goes in ~/.claude/.env.local). "
                 "See hq/CLAUDE_ALT_PLAN.md, phase 2.")
    return Runpod(key)


def open_route(route, model_name, max_price, allow_reuse=False):
    """What the route needs before Claude Code can start: (server, model spec, model alias)."""
    if route != "server":
        sys.exit(f"claude-alt: the {route!r} route is not set up yet. Routes today: server.")
    spec, alias = model_spec(model_name or DEFAULT_SERVER_MODEL)
    server = Server(need_runpod(), alias, spec, max_price, allow_reuse=allow_reuse)
    return server, spec, alias


# --------------------------------------------------------------------------- the same chat again (plan 3j)

def project_dir(cwd=None, root=None):
    """Where Claude Code keeps a folder's chats: its own config folder (CLAUDE_CONFIG_DIR, else
    ~/.claude), then the folder's path with each character that is not a letter or a digit as "-"
    (D:\\Work\\my-app is projects/D--Work-my-app)."""
    root = root or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    name = re.sub(r"[^A-Za-z0-9]", "-", str(cwd or Path.cwd()))
    if (root / name).is_dir() or not root.is_dir():
        return root / name
    return next((d for d in root.iterdir() if d.name.lower() == name.lower()), root / name)


def his_words(content, phone_only=False):
    """What the owner wrote in a user entry, from the terminal or the owner's phone; "" for tool results and notes.
    Claude Code files phone messages as notes (isMeta), so for a note only a phone message counts."""
    for b in _blocks(content):
        text = b.get("text") or "" if b.get("type") == "text" else ""
        hit = re.search(r"<channel\b[^>]*>(.*?)</channel>", text, re.S)
        if hit:
            text = hit.group(1)
        elif phone_only or text.lstrip().startswith("<"):
            continue
        text = " ".join(text.split())
        if text:
            return text
    return ""


def chat_tail(path, size=4 << 20):
    """(model of the last reply, the owner's last message), read from the end of a chat record only, so a
    2 GB Opus record costs one small read."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - size))
            lines = f.read().splitlines()
    except OSError:
        return None, ""
    model, said = None, ""
    for line in reversed(lines):
        if model and said:
            break
        if b'"assistant"' not in line and b'"user"' not in line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue    # the first line of the slice may be cut
        msg = r.get("message") or {}
        if r.get("type") == "assistant" and not model and msg.get("model") not in (None, "<synthetic>"):
            model = msg["model"]
        elif r.get("type") == "user" and not said and not r.get("isCompactSummary"):
            said = his_words(msg.get("content"), phone_only=bool(r.get("isMeta")))
    return model, said


def chat_title(path, chunk=4 << 20):
    """The chat's name now: the newest one Claude Code saved (by --name or /rename), "" when it has
    none. Read from the end backwards, so the usual case costs one small read; a name saved long ago
    is still found. Claude Code saves a name as a record of its own; a tool's output that mentions one
    sits inside a string with its quotes escaped, so it never matches."""
    try:
        with open(path, "rb") as f:
            pos, carry = f.seek(0, 2), b""
            while pos > 0:
                start = max(0, pos - chunk)
                f.seek(start)
                lines = (f.read(pos - start) + carry).split(b"\n")
                carry = lines.pop(0) if start else b""   # cut by this read: completed by the next one
                for line in reversed(lines):
                    if b'"custom-title"' not in line:
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(r, dict) and r.get("type") == "custom-title":
                        name = r.get("customTitle")
                        return " ".join(name.split()) if isinstance(name, str) else ""
                pos = start
    except OSError:
        pass
    return ""


def alt_chats(cwd=None, root=None):
    """This folder's alt chats, newest first: (session id, last change, the owner's last message, its name). A
    chat is an alt chat when its last reply came from a model that is not Claude, so Opus chats never
    appear (and their records are never read past the end)."""
    folder = project_dir(cwd, root)
    files = sorted(folder.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True) if folder.is_dir() else []
    chats = []
    for f in files:
        model, said = chat_tail(f)
        if model and "claude" not in model.lower() and "anthropic" not in model.lower():
            chats.append((f.stem, f.stat().st_mtime, said, chat_title(f)))
    return chats


def chat_line(when, said, title=""):
    """One chat in the list: the name the owner gave it, else the owner's last message (plan 3m)."""
    stamp = f"{dt.datetime.fromtimestamp(when):%d %b %H:%M}"
    if title and not title.startswith(ALT_NAME):   # the launcher's own name is the same on every alt chat
        line = f"{title if len(title) <= 72 else title[:69].rstrip() + '...'} · {stamp}"
    else:
        words = said if len(said) <= 72 else said[:69].rstrip() + "..."
        line = f"{stamp}  " + (f'"{words}"' if words else "(no message yet)")
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"   # an emoji must not stop a pipe that is not UTF-8
    return line.encode(enc, "replace").decode(enc)


def pick_chat(ns):
    """Claude Code arguments for the chat the owner asked for: [] for a new one, ["--resume", id] to go on
    with one, None when the owner cancelled a pick (then nothing starts and nothing is billed)."""
    if isinstance(ns.resume, str):
        return ["--resume", ns.resume]
    if not (ns.cont or ns.resume):
        return []
    chats = alt_chats()
    if not chats:
        say("no alt chat in this folder yet; starting a new one.")
        return []
    if ns.cont:
        say(f"going on with your latest alt chat here: {chat_line(*chats[0][1:])}")
        return ["--resume", chats[0][0]]
    shown = chats[:15]
    say("your alt chats in this folder, newest first:")
    for i, (_, when, said, title) in enumerate(shown, 1):
        print(f"  {i:>2}. {chat_line(when, said, title)}")
    try:
        pick = input("Which one? Type its number (Enter alone starts nothing): ").strip()
    except EOFError:
        pick = ""
    if not pick.isdigit() or not 1 <= int(pick) <= len(shown):
        return None
    return ["--resume", shown[int(pick) - 1][0]]


def cmd_drive(ns, passthrough):
    chat = pick_chat(ns)
    if chat is None:
        say("nothing started.")
        return 0
    before = saved_model()
    server, spec, alias = open_route("server", ns.model, ns.max_price)
    keep = relay = None
    try:
        server.start()
        keep = guard_console_close(server)
        server.idle_sec = IDLE_MIN * 60
        relay = Relay(server.url, images=server.vision is not False, server=server)
        env = lane_env(relay.url, server.key, alias, spec["ctx"], "server")
        phone = TELEGRAM_ENV.exists() and not ns.no_phone
        if phone:
            plain_line_endings(TELEGRAM_ENV)
            relay.phone = phone_note
        argv = [resolve_claude()] + lane_args(alias, spec["about"], "your Runpod GPU server", "drive",
                                              phone=phone, named=not chat) + chat + passthrough
        if phone:
            say("phone: message your Telegram bot to talk to this session. Only one claude-alt session "
                "holds the bot at a time.")
        say(f"opening Claude Code on it. The server is off after {IDLE_MIN:g} idle minutes and back on your next "
            "message; exit Claude Code as usual and it is deleted. `claude-alt -r` brings this chat back.")
        server.quiet = True
        server.last_used = time.time()   # idle from the moment the chat opens, not from the rental
        rc = run_claude(argv, env).returncode
    finally:
        server.quiet = False
        if relay:
            relay.close()
        server.stop()
        restore_saved_model(before)
        del keep
    return rc


def cmd_ask(ns):
    before = saved_model()
    server, spec, alias = open_route(ns.route, ns.model, ns.max_price, allow_reuse=True)
    relay = None
    try:
        server.start()
        relay = Relay(server.url, images=server.vision is not False)
        env = lane_env(relay.url, server.key, alias, spec["ctx"], ns.route)
        argv = [resolve_claude(), "-p", ns.text] + lane_args(alias, spec["about"], "your Runpod GPU server", "ask")
        r = run_claude(argv, env, capture=True)
    finally:
        if relay:
            relay.close()
        server.stop()
        restore_saved_model(before)
    return report(r, alias)


def cmd_delegate(ns):
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()
        base = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        sys.exit("claude-alt: delegate needs to run inside a git repository.")
    name = f"alt-{ns.route}-{dt.datetime.now().strftime('%m%d-%H%M%S')}"
    before = saved_model()
    server, spec, alias = open_route(ns.route, ns.model, ns.max_price)
    relay = None
    try:
        server.start()
        relay = Relay(server.url, images=server.vision is not False)
        env = lane_env(relay.url, server.key, alias, spec["ctx"], ns.route)
        argv = [resolve_claude(), "-p", ns.text, "-w", name] + lane_args(alias, spec["about"], "your Runpod GPU server", "delegate")
        r = run_claude(argv, env, cwd=top, capture=True)
    finally:
        if relay:
            relay.close()
        server.stop()
        restore_saved_model(before)
    rc = report(r, alias)
    branch = f"worktree-{name}"
    path = Path(top) / ".claude" / "worktrees" / name
    log_out = subprocess.run(["git", "-C", top, "log", "--oneline", f"{base}..{branch}"], capture_output=True, text=True).stdout.strip()
    stat = subprocess.run(["git", "-C", top, "diff", "--stat", f"{base}...{branch}"], capture_output=True, text=True).stdout.strip()
    print(f"\nWORKTREE {path}\nBRANCH {branch} (from {base[:9]})")
    print("COMMITS\n" + (log_out or "(none)"))
    print("CHANGES\n" + (stat or "(none committed)"))
    print("Review it, then keep it (merge the branch or open a PR from it) or drop it: "
          f"git worktree remove --force {path} && git branch -D {branch}")
    return rc


def report(r, alias):
    try:
        d = json.loads(r.stdout)
    except (ValueError, TypeError):
        print(r.stdout or "", r.stderr[-2000:] if r.stderr else "", sep="\n")
        return r.returncode or 1
    print(d.get("result") or "(no answer)")
    usage = d.get("usage") or {}
    denied = d.get("permission_denials") or []
    print(f"\n[{alias}: {usage.get('input_tokens', 0) + usage.get('cache_read_input_tokens', 0)} tokens in, "
          f"{usage.get('output_tokens', 0)} out, {d.get('num_turns', '?')} turns"
          + (f", {len(denied)} action(s) refused because they need approval" if denied else "") + "]")
    return 1 if d.get("is_error") else 0


def cmd_models(_ns):
    for name, m in SERVER_MODELS.items():
        mark = " (default)" if name == DEFAULT_SERVER_MODEL else ""
        print(f"{name}{mark}: {m['about']}; needs a {m['min_vram']} GB+ card; context {m['ctx'] // 1024}k")
    print("Any other Hugging Face GGUF: hf:<user>/<repo>:<quant>  (for example hf:unsloth/Qwen4-35B-A3B-GGUF:Q4_K_M)")
    return 0


def cmd_status(_ns):
    rp = need_runpod()
    pods = rp.pods()
    if not pods:
        print("No claude-alt server is running. Nothing is being billed for servers.")
        return 0
    for p in pods:
        print(f"{p.get('name')}  status {p.get('status')}  ${float(p.get('cost') or 0):.2f}/hour  "
              f"stops itself at {p.get('stopAt') or 'no stop time'}  id {p.get('id')}")
    return 0


def cmd_stop(_ns):
    rp = need_runpod()
    pods = [p for p in rp.pods() if p.get("status") != "TERMINATED"]
    for p in pods:
        rp.delete(p["id"])
        log("manual_delete", pod=p["id"])
        (STATE / "servers" / f"{p['id']}.json").unlink(missing_ok=True)
        print(f"deleted {p.get('name')} ({p.get('status')})")
    if not pods:
        print("No claude-alt server was running.")
    return 0


def cmd_studio(_ns):
    """The Telegram studio lives in its own file and reuses this one (Server, Runpod, helpers)."""
    spec_ = importlib.util.spec_from_file_location("claude_alt_studio", Path(__file__).with_name("claude-alt-studio.py"))
    studio = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(studio)
    return studio.run(sys.modules[__name__])


COMMANDS = ("server", "ask", "delegate", "models", "server-status", "server-stop", "studio")


def normalize_args(argv):
    """`claude-alt` alone opens a session like `claude` does (The owner's first try, 12 Dec, got a
    usage error), and `claude-alt qwen4` or `claude-alt --no-phone` mean `claude-alt server ...`."""
    if argv and (argv[0] in COMMANDS or argv[0] in ("-h", "--help")):
        return argv
    return ["server"] + argv


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    passthrough = []
    if "--" in argv:
        i = argv.index("--")
        argv, passthrough = argv[:i], argv[i + 1:]
    argv = normalize_args(argv)
    ap = argparse.ArgumentParser(prog="claude-alt", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("server", "ask", "delegate"):
        p = sub.add_parser(name)
        if name != "server":
            p.add_argument("route", choices=["server"])
            p.add_argument("text")
        p.add_argument("model", nargs="?", default=None) if name == "server" else p.add_argument("--model", default=None)
        p.add_argument("--max-price", type=float, default=DEFAULT_MAX_PRICE,
                       help=f"highest $/hour to accept for the GPU (default {DEFAULT_MAX_PRICE})")
        if name == "server":
            p.add_argument("--no-phone", action="store_true",
                           help="do not connect the Telegram bot to this session")
            p.add_argument("-r", "--resume", nargs="?", const=True, default=None, metavar="ID",
                           help="go on with one of this folder's alt chats: pick it from a list, or give its id")
            p.add_argument("-c", "--continue", dest="cont", action="store_true",
                           help="go on with this folder's newest alt chat")
    sub.add_parser("models")
    sub.add_parser("server-status")
    sub.add_parser("server-stop")
    sub.add_parser("studio")
    ns = ap.parse_args(argv)
    try:
        if ns.cmd == "server":
            return cmd_drive(ns, passthrough)
        return {"ask": cmd_ask, "delegate": cmd_delegate, "models": cmd_models,
                "server-status": cmd_status, "server-stop": cmd_stop, "studio": cmd_studio}[ns.cmd](ns)
    except RuntimeError as e:
        # Runpod out of reach (no internet) or refusing: one plain line, not a traceback (19 Dec).
        log("command_failed", cmd=ns.cmd, error=f"{type(e).__name__}: {e}"[:300], where=traceback.format_exc()[-300:])
        say(" ".join(str(e).split()) + (". Is the internet down? Try again once it is back."
                                        if isinstance(e, RunpodNoAnswer) else ""))
        return 1


if __name__ == "__main__":
    sys.exit(main())
