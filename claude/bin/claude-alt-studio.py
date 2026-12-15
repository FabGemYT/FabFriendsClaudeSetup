#!/usr/bin/env python3
"""claude-alt studio: uncensored images and videos from Telegram, on your own Runpod GPU.

Start it with `claude-alt studio` from any folder and leave the window open. Then message the
studio bot: any text makes an image; /video and an idea makes a clip with sound. Nothing runs
and nothing is billed until a message arrives. The GPU is deleted after 10 idle minutes, on
/stop, when this window closes, and by Runpod's stop timer within 20 minutes if the laptop dies.

Models, licences and the reasons for every choice: hq/CLAUDE_ALT_PLAN.md, step 6. claude-alt.py
loads this file and passes itself in; its Server, Runpod and helpers are reused unchanged.
Standard library only. Tests: bin/test-claude-alt.py (fake Telegram, fake ComfyUI, fake Runpod).
"""
import datetime as dt
import json
import os
import queue
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

TELEGRAM_API = os.environ.get("CLAUDE_ALT_TELEGRAM_API", "https://api.telegram.org")
IDLE_MIN = float(os.environ.get("CLAUDE_ALT_STUDIO_IDLE_MIN", "10"))       # GPU off after this many idle minutes
POLL_SEC = float(os.environ.get("CLAUDE_ALT_STUDIO_POLL_SEC", "3"))         # how often a running job is checked
LONG_POLL = int(os.environ.get("CLAUDE_ALT_STUDIO_LONG_POLL", "25"))        # Telegram long-poll seconds
MAX_UPLOAD = int(os.environ.get("CLAUDE_ALT_STUDIO_MAX_UPLOAD", "49000000"))  # Telegram: 50 MB a file from a bot
DAILY_LIMIT = 5.00
PENDING_MIN = 15          # a "reply yes" question expires after this
PORT = 8188               # the lock listens here; ComfyUI itself only on the pod's 127.0.0.1:8189

# The official Python image, pinned (3.12-slim, 28 Nov, 43 MB). Measured 16 Dec on two A40s at
# once: Runpod took 0.1 min to fetch it and 3.8 min to fetch its own ComfyUI image (5.6 GB, whose
# ComfyUI 0.30 is too old here anyway). The start script adds PyTorch 2.10 for CUDA 12.8 and
# COMFYUI_VERSION; both run, to the same result, on either image.
IMAGE = "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
COMFYUI_VERSION = "v0.48.0"

# MiniMax H3 Community License: use (running included) only outside the US, EU, UK and South
# Korea. Runpod data centres there, by name prefix (catalog, 15 Dec): India, Japan, Canada,
# Australia, Iceland, Norway. Checked twice: in the deploy request and on the machine itself.
PLACES = ("AP-IN-", "AP-JP-", "CA-", "OC-AU-", "EUR-IS-", "EUR-NO-")
COUNTRIES = {"AP-IN-": "India", "AP-JP-": "Japan", "CA-": "Canada", "OC-AU-": "Australia", "EUR-IS-": "Iceland",
             "EUR-NO-": "Norway", "EU-SE-": "Sweden", "EU-RO-": "Romania", "EU-CZ-": "Czechia",
             "EU-NL-": "the Netherlands", "EU-FR-": "France", "US-": "the US"}


def hf(repo, rev, path):
    return f"https://huggingface.co/{repo}/resolve/{rev}/{path}"


# Model files, each pinned to a revision and its exact size (Hugging Face API, 16 Dec).
QWEN_OMNI = ("chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized", "79d823a994650dd1d9ba3222f2950a4cc088570a")
QWEN_OMNI_LORA = ("chatrlabs/Qwen-Image-2.1-Uncensored-Omni-LoRA-v0.1", "63a5339deed64c829baef5600c8c199c64d18a58")
QWEN_BASE = ("Comfy-Org/Qwen-Image-2.1", "aacf31a6d48e707f352ecba714cee0680da3479b")
SULPHUR = ("SulphurAI/Sulphur-3", "988224b9913740d60ee54b5a53c7a892467edc76")
H3 = ("Comfy-Org/MiniMax-H3", "4b53a35191437de05370da548e59aeabe2a5a09a")

IMG_UNET = "chatrlabs_qwen_image21_step90000_bf16.safetensors"   # the name the maker's workflow loads
IMG_CLIP = "qwen3vl_8b_bf16.safetensors"
IMG_VAE = "qwen_image_2.1_vae_bf16.safetensors"
IMG_TURBO = "chatrlabs-omni-turbo-8step-fp32.safetensors"
VID_UNET = "s3.safetensors"
VID_CLIP = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
VID_VAE = "minimax_h3_video_vae_fp16.safetensors"
VID_AUDIO_VAE = "minimax_h3_audio_vae_fp32.safetensors"
VID_TURBO = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"

KINDS = {
    "image": {
        "alias": "studio-image", "hf": QWEN_OMNI[0], "noun": "image", "port": PORT,
        "about": "Qwen-Image 2.1 Uncensored Omni (33 GB of model files)",
        "min_vram": 48, "max_price": 1.00, "disk": 60, "places": None, "first_wait": "about 2 minutes",
        "files": [
            (f"diffusion_models/{IMG_UNET}", 14230284680,
             hf(*QWEN_OMNI, "qwen-image-2.1-step90000-BF16/diffusion_pytorch_model.safetensors")),
            (f"text_encoders/{IMG_CLIP}", 17534334616, hf(*QWEN_BASE, f"text_encoders/{IMG_CLIP}")),
            (f"vae/{IMG_VAE}", 675509688, hf(*QWEN_BASE, f"vae/{IMG_VAE}")),
            (f"loras/{IMG_TURBO}", 671148320, hf(*QWEN_OMNI_LORA, IMG_TURBO)),
        ],
    },
    "video": {
        "alias": "studio-video", "hf": SULPHUR[0], "noun": "clip", "port": PORT,
        "about": "Sulphur 3, uncensored MiniMax H3 (75 GB of model files)",
        "min_vram": 80, "max_price": 2.50, "disk": 100, "places": PLACES, "first_wait": "about 8 minutes",
        "files": [
            (f"diffusion_models/{VID_UNET}", 40225724328, hf(*SULPHUR, VID_UNET)),
            (f"text_encoders/{VID_CLIP}", 27141342152, hf(*H3, f"text_encoders/{VID_CLIP}")),
            (f"vae/{VID_VAE}", 5207808496, hf(*H3, f"vae/{VID_VAE}")),
            (f"vae/{VID_AUDIO_VAE}", 605254808, hf(*H3, f"vae/{VID_AUDIO_VAE}")),
            (f"loras/{VID_TURBO}", 1956193000, hf(*H3, f"loras/{VID_TURBO}")),
        ],
    },
}
SIZES = {"image": {"square": (1024, 1024), "tall": (768, 1152), "wide": (1152, 768)},   # the maker's sizes
         # H3-Base's limit is 768 x 1344 pixels of area, sides in steps of 32 (MiniMax's guide)
         "video": {"wide": (1344, 768), "tall": (768, 1344), "square": (992, 992)}}
DEFAULT_SHAPE = {"image": "square", "video": "wide"}


# --------------------------------------------------------------------------- ComfyUI graphs

def frames_for(seconds):
    """Frames at 24 fps on H3's 17k+5 grid, as the official template computes them (5 s = 124)."""
    n = max(5, round(seconds * 24))
    return n + (5 - n % 17) % 17


def image_graph(prompt, width, height, seed, fast=False):
    """chatrlabs' own ComfyUI workflows (35-step and Turbo 8-step text-to-image), in API form."""
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": IMG_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": IMG_CLIP, "type": "qwen_image", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": IMG_VAE}},
        "4": {"class_type": "TextEncodeQwenImage21",
              "inputs": {"clip": ["2", 0], "prompt": prompt, "negative_prompt": "", "resolution": 1024}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "6": {"class_type": "QwenImage21Cache", "inputs": {"model": ["1", 0], "device": "auto", "dtype": "default"}},
        "7": {"class_type": "ModelSamplingFlux", "inputs": {"model": ["6", 0], "max_shift": 0.6935483870967742,
                                                             "base_shift": 0.5, "width": width, "height": height}},
        "8": {"class_type": "KSampler", "inputs": {"model": ["7", 0], "seed": seed, "steps": 8 if fast else 35,
                                                    "cfg": 1.0 if fast else 5.0, "sampler_name": "euler",
                                                    "scheduler": "simple", "positive": ["4", 0], "negative": ["4", 1],
                                                    "latent_image": ["5", 0], "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": "studio/image"}},
    }
    if fast:
        g["11"] = {"class_type": "LoraLoaderBypassModelOnly",
                   "inputs": {"model": ["1", 0], "lora_name": IMG_TURBO, "strength_model": 1.0}}
        g["6"]["inputs"]["model"] = ["11", 0]
    return g


def video_graph(prompt, width, height, frames, seed, fast=False, crf=18):
    """The official ComfyUI MiniMax H3 text-to-video template (Comfy-Org/workflow_templates
    3c1df78), in API form, with Sulphur 3 as the model and H.264 at the given quality."""
    model = ["11", 0] if fast else ["1", 0]
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": VID_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": VID_CLIP, "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": VID_VAE}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": VID_AUDIO_VAE}},
        "5": {"class_type": "MiniMaxH3ImageToVideo", "inputs": {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt,
                                                                 "width": width, "height": height, "length": frames}},
        "6": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "8": {"class_type": "BasicScheduler", "inputs": {"model": model, "scheduler": "simple",
                                                          "steps": 6 if fast else 20, "denoise": 1.0}},
        "9": {"class_type": "BasicGuider", "inputs": {"model": model, "conditioning": ["5", 0]}},
        "10": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["6", 0], "guider": ["9", 0], "sampler": ["7", 0],
                                                                  "sigmas": ["8", 0], "latent_image": ["5", 1]}},
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["3", 0]}},
        "13": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["10", 0], "vae": ["4", 0]}},
        "14": {"class_type": "CreateVideo", "inputs": {"images": ["12", 0], "audio": ["13", 0], "fps": 24.0, "bit_depth": 8}},
        "15": {"class_type": "SaveVideo", "inputs": {"video": ["14", 0], "filename_prefix": "studio/video",
                                                      "format": "mp4", "format.codec": "h264",
                                                      "format.codec.encoding": "re-encode",
                                                      "format.codec.encoding.crf": float(crf)}},
    }
    if fast:
        g["11"] = {"class_type": "LoraLoaderModelOnly",
                   "inputs": {"model": ["1", 0], "lora_name": VID_TURBO, "strength_model": 1.0}}
    return g


# --------------------------------------------------------------------------- the machine

# The lock: the only thing reachable from outside. Every request needs the session key; /health
# says how far the start has got (and where the machine is); the rest goes to ComfyUI.
GATE_PY = r'''
import hmac, http.client, http.server, json, os, socketserver
KEY = os.environ.get("STUDIO_KEY", "")
GATE_PORT = int(os.environ.get("STUDIO_GATE_PORT", "8188"))
COMFY_PORT = int(os.environ.get("STUDIO_COMFY_PORT", "8189"))
PHASE = os.environ.get("STUDIO_PHASE_FILE", "/tmp/studio-phase")
PLACE = os.environ.get("RUNPOD_DC_ID", "")
PASS = ("content-type", "content-length", "content-disposition")


class Gate(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def serve_any(self):
        given = self.headers.get("Authorization", "").encode()
        if not KEY or not hmac.compare_digest(given, ("Bearer " + KEY).encode()):
            return self.reply(401, {"error": "locked"})
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(size) if size else None
        if self.path == "/health":
            return self.health()
        try:
            up = http.client.HTTPConnection("127.0.0.1", COMFY_PORT, timeout=300)
            headers = {"Content-Type": self.headers["Content-Type"]} if self.headers.get("Content-Type") else {}
            up.request(self.command, self.path, body=body, headers=headers)
            res = up.getresponse()
        except OSError as e:
            return self.reply(502, {"error": "ComfyUI is not answering: %s" % e})
        self.send_response(res.status)
        for k, v in res.getheaders():
            if k.lower() in PASS:
                self.send_header(k, v)
        self.end_headers()
        while True:
            chunk = res.read(65536)
            if not chunk:
                break
            self.wfile.write(chunk)
        up.close()

    def health(self):
        try:
            up = http.client.HTTPConnection("127.0.0.1", COMFY_PORT, timeout=5)
            up.request("GET", "/system_stats")
            res = up.getresponse()
            res.read()
            ok = res.status == 200
            up.close()
        except OSError:
            ok = False
        info = {"place": PLACE}
        for key, path in (("boot", "/tmp/studio-boot"), ("timeline", "/tmp/studio-timeline")):
            try:
                with open(path) as f:
                    info[key] = f.read().split("\n")[-9:] if key == "timeline" else f.read().strip()
            except OSError:
                pass
        if ok:
            return self.reply(200, dict(info, state="ready"))
        try:
            with open(PHASE) as f:
                state = f.read().strip() or "starting"
        except OSError:
            state = "starting"
        return self.reply(503, dict(info, state=state))

    do_GET = do_POST = serve_any


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


Server(("0.0.0.0", GATE_PORT), Gate).serve_forever()
'''

# The machine's whole start, in order. The image's own start script (SSH, Jupyter, a file
# browser, ComfyUI open to anyone) never runs.
START_SH = r'''set -u -o pipefail
PHASE=/tmp/studio-phase
date +%s > /tmp/studio-boot
mark() { echo "$(( $(date +%s) - $(cat /tmp/studio-boot) ))s $1" >> /tmp/studio-timeline; }
phase() { echo "$1" > "$PHASE"; mark "$1"; echo "studio: $1"; }
phase starting
# 1. The video model's licence: stop before anything is downloaded unless this machine is in an
#    allowed data centre (Runpod sets RUNPOD_DC_ID on every pod).
if [ -n "${STUDIO_PLACES:-}" ]; then
  ok=no
  for p in $STUDIO_PLACES; do case "${RUNPOD_DC_ID:-}" in "$p"*) ok=yes ;; esac; done
  if [ "$ok" != yes ]; then
    echo "studio: data centre '${RUNPOD_DC_ID:-unknown}' is not allowed for this model; stopping" >&2
    exit 3
  fi
fi
# 2. The lock in front of ComfyUI.
cat > /tmp/studio-gate.py <<'GATE'
__GATE__
GATE
python3 /tmp/studio-gate.py &
# 3. ComfyUI and the model files, side by side; every file is checked against its size. Tools
#    first: aria2c fetches each file over 16 connections (one connection ran as slow as 41 MB/s on
#    16 Dec), uv installs PyTorch 2.10 for CUDA 12.8 and ComfyUI's packages several times faster
#    than pip. If either cannot be installed, curl and pip do the same job, slower.
mkdir -p /comfy && cd /comfy || exit 5
phase downloading
need=""
command -v curl > /dev/null 2>&1 || need="$need curl ca-certificates"
command -v aria2c > /dev/null 2>&1 || need="$need aria2"
if [ -n "$need" ]; then
  { apt-get update -qq && apt-get install -y -qq --no-install-recommends $need; } > /tmp/studio-apt.log 2>&1 && mark "tools installed"
fi
command -v curl > /dev/null 2>&1 || { phase "failed: curl did not install"; sleep 60; exit 5; }
if ! curl -fsSL --retry 5 --retry-all-errors "https://codeload.github.com/comfyanonymous/ComfyUI/tar.gz/refs/tags/__COMFYUI__" | tar -xz --strip-components=1; then
  phase "failed: ComfyUI did not download"; sleep 60; exit 5
fi
mark "ComfyUI fetched"
get() {
  if command -v aria2c > /dev/null 2>&1; then
    aria2c -q -x 16 -s 16 -k 64M --max-tries=10 --retry-wait=3 --file-allocation=none --allow-overwrite=true \
      --auto-file-renaming=false -d "models/$(dirname "$1")" -o "$(basename "$1")" "$3"
  else
    curl -fsSL --retry 8 --retry-all-errors -C - -o "models/$1" "$3"
  fi && [ "$(stat -c %s "models/$1")" = "$2" ] && mark "got $(basename "$1")"
}
( INSTALL="python3 -m pip install --no-cache-dir -q"
  python3 -m pip install --no-cache-dir -q uv && INSTALL="python3 -m uv pip install --system --quiet"
  { python3 -c "import torch" 2> /dev/null || { $INSTALL torch==2.10.0 torchvision==0.25.0 torchaudio==2.10.0 --index-url https://download.pytorch.org/whl/cu128 && mark "PyTorch installed"; }; } \
  && python3 -c 'import importlib.metadata as m
for p in ("torch", "torchvision", "torchaudio"):
    try: print(p + "==" + m.version(p))
    except m.PackageNotFoundError: pass' > /tmp/studio-constraints.txt \
  && $INSTALL -c /tmp/studio-constraints.txt -r requirements.txt && mark "ComfyUI installed" ) > /tmp/studio-pip.log 2>&1 &
PIP=$!
PIDS=""
while IFS='|' read -r dest size url; do
  [ -z "$dest" ] && continue
  mkdir -p "models/$(dirname "$dest")"
  get "$dest" "$size" "$url" &
  PIDS="$PIDS $!"
done <<'FILES'
__FILES__
FILES
for p in $PIDS; do wait "$p" || { phase "failed: a model file did not download"; sleep 60; exit 4; }; done
wait "$PIP" || { phase "failed: ComfyUI did not install: $(tail -n 4 /tmp/studio-pip.log | tr '\n' ' ' | cut -c1-400)"; sleep 60; exit 5; }
# 4. ComfyUI, with no prompt written into the files it saves. If it ever stops, the reason stays
#    readable through the lock for a minute, then the container stops (restarts never).
phase loading
python3 main.py --listen 127.0.0.1 --port 8189 --disable-auto-launch --disable-metadata > /tmp/studio-comfy.log 2>&1
code=$?
phase "failed: ComfyUI stopped (exit $code): $(tail -n 4 /tmp/studio-comfy.log | tr '\n' ' ' | cut -c1-400)"
sleep 60
exit 6
'''


def start_script(spec):
    files = "\n".join(f"{dest}|{size}|{url}" for dest, size, url in spec["files"])
    return (START_SH.replace("__GATE__", GATE_PY.strip("\n")).replace("__FILES__", files)
            .replace("__COMFYUI__", COMFYUI_VERSION))


def pod_body(ca, alias, spec, gpu, key):
    body = {
        "name": f"{ca.POD_PREFIX}{alias}-{dt.datetime.now().strftime('%m%d-%H%M%S')}"[:60],
        "image": IMAGE,
        "entrypoint": ["/bin/bash", "-c", start_script(spec)],
        "env": {"STUDIO_KEY": key, "STUDIO_PLACES": " ".join(spec["places"] or ())},
        "ports": [f"{PORT}/http"],
        "disk": spec["disk"],
        "cloud": gpu["cloud"],
        "gpu": {"id": gpu["id"], "count": 1, "minCudaVersion": ca.MIN_CUDA},
        "stopAt": ca.iso_in(ca.LEASE_MIN),
        "restarts": {"policy": "NEVER"},
        "startSsh": False,
        "startJupyter": False,
    }
    if spec["places"]:
        if not gpu.get("dcs"):   # an empty list would mean "any data centre"
            raise RuntimeError(f"{gpu.get('name')} is not in stock in an allowed data centre")
        body["dataCenterIds"] = list(gpu["dcs"])
    return body


class Cancelled(Exception):
    """/stop or the end of the studio while this job ran."""


class GpuGone(Exception):
    """The machine stopped answering for good."""


class StudioError(Exception):
    """A job that failed in a way worth telling the owner."""


class StartFailed(Exception):
    """The machine reports a failure another machine would repeat (ComfyUI would not install or
    run): stop here instead of renting the next card."""


def server_class(ca):
    class StudioServer(ca.Server):
        """claude-alt's Server (card choice, price cap, lease, delete, cleanup) with the studio's
        own machine: ComfyUI behind the lock instead of llama.cpp."""

        def __init__(self, rp, kind, spec, max_price):
            super().__init__(rp, spec["alias"], spec, max_price)
            self.kind = kind
            self.place = None
            self.timeline = []      # the machine's own start steps, seconds after its container began
            self.pull_sec = None    # rented to container start: Runpod fetching the image

        def make_pod_body(self, gpu):
            if self._stop.is_set():
                raise RuntimeError("the studio stopped this start")
            return pod_body(ca, self.alias, self.spec, gpu, self.key)

        def _health(self):
            if self._stop.is_set():
                raise Cancelled()
            req = urllib.request.Request(self.url + "/health", headers={"Authorization": f"Bearer {self.key}",
                                                                        "User-Agent": "claude-alt"})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    info = json.load(r) or {}
                    self.place = info.get("place") or self.place
                    self.timeline = [x for x in info.get("timeline") or [] if x]
                    if str(info.get("boot") or "").isdigit() and self.started:
                        self.pull_sec = max(0, int(info["boot"]) - int(self.started))
                    return "ready", None
            except urllib.error.HTTPError as e:
                if e.code == 503:
                    try:
                        info = json.loads(e.read() or b"{}")
                    except ValueError:
                        info = {}
                    self.place = info.get("place") or self.place
                    state = str(info.get("state"))
                    if state.startswith("failed"):
                        ca.say(f"  the machine reports: {state}")
                        ca.log("studio_start_failed", kind=self.kind, reason=state[:400])
                        if "download" in state:
                            return "gone", None      # a network hiccup: the next card may do better
                        raise StartFailed(state.replace("failed: ", "", 1))
                    return ("downloading" if state.startswith("downloading") else "loading"), None
            except (urllib.error.URLError, OSError, TimeoutError, ValueError):
                pass
            try:
                pod = self.rp.pod(self.pod_id)
            except RuntimeError:
                return "starting", None
            if not pod or pod.get("status") in ("TERMINATED", "EXITED", "ERROR"):
                return "gone", None
            return "starting", (pod.get("runtime") or {}).get("uptime")

        def cost_so_far(self):
            run = self.price * (time.time() - self.started) / 3600 if self.pod_id and self.started else 0.0
            return self.spent + run

    return StudioServer


# --------------------------------------------------------------------------- Telegram

class TelegramError(Exception):
    def __init__(self, code, description, retry_after=None):
        super().__init__(f"{code} {description}")
        self.code, self.description, self.retry_after = code, description, retry_after


class Telegram:
    def __init__(self, token, base=None):
        self.url = f"{base or TELEGRAM_API}/bot{token}/"

    def _send(self, method, data, ctype, http_timeout):
        req = urllib.request.Request(self.url + method, data=data, headers={"Content-Type": ctype, "User-Agent": "claude-alt"})
        try:
            with urllib.request.urlopen(req, timeout=http_timeout) as r:
                res = json.load(r)
        except urllib.error.HTTPError as e:
            try:
                res = json.loads(e.read() or b"{}")
            except ValueError:
                res = {}
            raise TelegramError(e.code, res.get("description") or str(e),
                                (res.get("parameters") or {}).get("retry_after")) from None
        if not res.get("ok"):
            raise TelegramError(0, res.get("description") or "not ok")
        return res.get("result")

    def call(self, method, http_timeout=30, **params):
        data = json.dumps({k: v for k, v in params.items() if v is not None}).encode()
        return self._send(method, data, "application/json", http_timeout)

    def upload(self, method, field, data, filename, mime, http_timeout=300, **params):
        boundary = uuid.uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                 for k, v in params.items() if v is not None]
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                     f'Content-Type: {mime}\r\n\r\n'.encode() + data + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        return self._send(method, b"".join(parts), f"multipart/form-data; boundary={boundary}", http_timeout)


# --------------------------------------------------------------------------- the studio

class Spend:
    """Today's dollars and limit, in state/claude-alt/studio-spend.json: numbers only."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def _load(self):
        today = dt.date.today().isoformat()
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        if d.get("day") != today:
            d = {"day": today, "spent": 0.0, "limit": DAILY_LIMIT}
        return d

    def _save(self, d):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d), encoding="utf-8")

    def get(self):
        with self.lock:
            d = self._load()
            return float(d["spent"]), float(d["limit"])

    def add(self, dollars):
        if dollars <= 0:
            return
        with self.lock:
            d = self._load()
            d["spent"] = round(float(d["spent"]) + dollars, 4)
            self._save(d)

    def set_limit(self, dollars):
        with self.lock:
            d = self._load()
            d["limit"] = float(dollars)
            self._save(d)


class Job:
    def __init__(self, kind, prompt, fast, shape, seconds, gen):
        self.kind, self.prompt, self.fast, self.seconds, self.gen = kind, prompt, fast, seconds, gen
        self.width, self.height = SIZES[kind][shape]
        self.max_price = None    # set when the owner said yes to a dearer card


def country(dc):
    return next((name for prefix, name in COUNTRIES.items() if (dc or "").startswith(prefix)), dc or "an unknown place")


def took(seconds):
    return f"{seconds:.0f} s" if seconds < 90 else f"{seconds / 60:.1f} min"


HELP = ("🎨 STUDIO\n\n"
        "Type any idea to get an image.\n"
        "/video and an idea to get a clip with sound.\n\n"
        "Before the idea you can add:\n"
        "• fast: quicker, a little less detail\n"
        "• tall, wide or square: the shape\n"
        "• 10s or 15s: a longer clip (5 to 15 seconds)\n\n"
        "/status: what's running and today's spend\n"
        "/stop: turn the GPU off now\n"
        "/limit 10: allow up to $10 today\n\n"
        "Video tip: write it like a film shot: who, what happens, the camera, the sounds, any words spoken.")


class Studio:
    def __init__(self, ca, rp, tg, user_id, idle_min=IDLE_MIN):
        self.ca, self.rp, self.tg, self.user_id = ca, rp, tg, user_id
        self.idle_sec = idle_min * 60
        self.Server = server_class(ca)
        self.spend = Spend(ca.STATE / "studio-spend.json")
        self.lock = threading.RLock()
        self.jobs = queue.Queue()
        self.servers = {}
        self.last_used = {}
        self.busy = None
        self.pending = None          # (job, card, asked_at): a dearer card waiting for the owner's "yes"
        self.gen = 0                 # /stop and exit bump it; older jobs are dropped
        self.done = threading.Event()
        self.closing = False
        self.client_id = uuid.uuid4().hex

    # -- talking to the owner
    def reply(self, text):
        try:
            return (self.tg.call("sendMessage", chat_id=self.user_id, text=text) or {}).get("message_id")
        except (TelegramError, urllib.error.URLError, OSError, TimeoutError, ValueError) as e:
            self.ca.log("studio_send_failed", error=str(e)[:160])
            return None

    def edit(self, message_id, text):
        if message_id is None:
            return self.reply(text)
        try:
            self.tg.call("editMessageText", chat_id=self.user_id, message_id=message_id, text=text)
        except (TelegramError, urllib.error.URLError, OSError, TimeoutError, ValueError):
            self.reply(text)
        return message_id

    def action(self, kind):
        try:
            self.tg.call("sendChatAction", http_timeout=10, chat_id=self.user_id,
                         action="upload_video" if kind == "video" else "upload_photo")
        except (TelegramError, urllib.error.URLError, OSError, TimeoutError, ValueError):
            pass

    def today(self):
        """(dollars today including GPUs still running, today's limit)"""
        spent, limit = self.spend.get()
        with self.lock:
            live = sum(s.cost_so_far() for s in self.servers.values())
        return spent + live, limit

    def money_line(self, srv=None):
        total, limit = self.today()
        gpu = f"this GPU so far ${srv.cost_so_far():.2f} · " if srv else ""
        return f"{gpu}today ${total:.2f} of ${limit:.0f}"

    # -- messages in
    def handle(self, update):
        msg = update.get("message") or {}
        if (msg.get("from") or {}).get("id") != self.user_id or (msg.get("chat") or {}).get("type") != "private":
            self.ca.log("studio_ignored")   # someone else, or a group: never served, never answered
            return
        text = (msg.get("text") or msg.get("caption") or "").strip()
        if not text:
            self.reply("Send an idea as text, or /video and an idea. /help shows the options.")
            return
        first = text.split()[0].lower()
        cmd = first.split("@")[0] if first.startswith("/") else None
        rest = text[len(text.split()[0]):].strip() if cmd else text
        if cmd in ("/start", "/help"):
            self.reply(HELP)
        elif cmd == "/status":
            self.reply(self.status())
        elif cmd == "/stop":
            self.stop(final=False)
        elif cmd == "/limit":
            m = re.fullmatch(r"\$?(\d{1,4}(?:\.\d{1,2})?)", rest)
            if not m:
                self.reply("Send /limit and a number of dollars, for example /limit 10.")
            else:
                self.spend.set_limit(float(m.group(1)))
                self.reply(f"✅ Today's limit is now ${float(m.group(1)):.2f}. It goes back to ${DAILY_LIMIT:.0f} tomorrow.")
        elif not cmd and text.lower().rstrip(".!") in ("yes", "y", "ok", "go", "no", "n", "cancel"):
            self.answer(text.lower().rstrip(".!") not in ("no", "n", "cancel"))
        elif cmd in ("/video", "/image"):
            self.ask_for(cmd[1:], rest)
        elif cmd:
            self.reply(f"I don't know {cmd}. /help shows what I can do.")
        else:
            self.ask_for("image", text)

    def ask_for(self, kind, text):
        words = text.split()
        fast, shape, seconds = False, DEFAULT_SHAPE[kind], 5
        while words:
            w = words[0].lower().rstrip(",.:")
            if w == "fast":
                fast = True
            elif w in ("tall", "wide", "square"):
                shape = w
            elif kind == "video" and re.fullmatch(r"\d{1,2}s(ec)?", w):
                seconds = max(5, min(15, int(re.match(r"\d+", w).group())))
            else:
                break
            words.pop(0)
        prompt = " ".join(words).strip()
        if not prompt:
            self.reply("Add your idea after the options, for example: /video 10s a sailboat at sunset, waves and gulls."
                       if kind == "video" else "Add your idea, for example: tall a lighthouse in a storm.")
            return
        with self.lock:
            ahead = self.jobs.qsize() + (1 if self.busy else 0)
            job = Job(kind, prompt, fast, shape, seconds, self.gen)
        self.jobs.put(job)
        if ahead:
            self.reply(f"📝 Got it, number {ahead + 1} in line.")

    def answer(self, yes):
        with self.lock:
            pending, self.pending = self.pending, None
        if not pending:
            self.reply("Nothing is waiting for a yes or no.")
            return
        job, card, _ = pending
        if not yes:
            self.reply("OK, nothing started.")
            return
        job.max_price = card["price"]
        job.gen = self.gen
        self.jobs.put(job)

    # -- jobs
    def work_once(self, wait=1.0):
        try:
            job = self.jobs.get(timeout=wait)
        except queue.Empty:
            return False
        with self.lock:
            self.busy = job.kind
        try:
            self.work(job)
        except Cancelled:
            pass
        except Exception as e:  # noqa: BLE001  (one bad job must not end the studio)
            self.ca.log("studio_job_crashed", kind=job.kind, error=f"{type(e).__name__}: {e}"[:200])
            self.reply(f"❌ Something went wrong ({type(e).__name__}). Send it again to retry.")
        finally:
            with self.lock:
                self.busy = None
                self.last_used[job.kind] = time.time()
        return True

    def work(self, job):
        if job.gen != self.gen:
            return
        total, limit = self.today()
        if total >= limit:
            self.reply(f"⚠️ Today's limit of ${limit:.2f} is reached (${total:.2f} so far). "
                       f"Send /limit 10 to allow up to $10 today.")
            return
        srv = self.ensure_server(job)
        if srv is None or job.gen != self.gen:
            return
        noun = KINDS[job.kind]["noun"]
        # Measured 16 Dec on an A100 80 GB: a 5-second clip in 8.1 min at full quality (the first one
        # also loads the model), 3.1 min fast. Longer clips take longer than that.
        self.reply(f"🎬 Making your {job.seconds}-second clip with sound{' (fast)' if job.fast else ''}. "
                   + ("A 5-second clip takes about 3 minutes fast" if job.fast else
                      "A 5-second clip takes about 8 minutes at full quality") + "; longer clips take longer."
                   if job.kind == "video" else f"🎨 Making your image{' (fast)' if job.fast else ''}...")
        t0 = time.time()
        seed = random.randrange(2 ** 48)
        try:
            data = self.render(srv, job, seed)
        except GpuGone:
            self.retire(job.kind)
            self.reply("❌ The GPU stopped working, so I deleted it. Send your idea again to start a fresh one.")
            return
        except StudioError as e:
            self.reply(f"❌ That {noun} didn't work: {e}. Send it again to retry.")
            self.ca.log("studio_job", kind=job.kind, fast=job.fast, ok=False, error=str(e)[:200])
            return
        spent = time.time() - t0
        self.deliver(job, srv, data, spent)
        self.ca.log("studio_job", kind=job.kind, fast=job.fast, ok=True, seconds=round(spent), mb=round(len(data) / 1e6, 1))
        self.ca.say(f"studio: {noun} delivered ({took(spent)}, {len(data) / 1e6:.1f} MB).")

    def ensure_server(self, job):
        kind = job.kind
        with self.lock:
            srv = self.servers.get(kind)
        if srv is not None:
            if self.alive(srv):
                return srv
            self.retire(kind)
            self.reply(f"The {kind} GPU had stopped (the laptop may have slept), so I'm starting a fresh one.")
        spec = KINDS[kind]
        cap = max(spec["max_price"], job.max_price or 0)
        affordable, everything = self.ca.pick_gpus(self.rp, spec["min_vram"], cap, spec["places"])
        if not affordable:
            if everything:
                card = everything[0]
                with self.lock:
                    self.pending = (job, card, time.time())
                self.reply(f"💸 The cheapest free {kind} GPU is {card['name']} at ${card['price']:.2f}/hour, over your "
                           f"${cap:.2f} limit for {kind}s. Reply yes to use it, or no.")
            else:
                where = " in the countries this model is allowed in (India, Japan, Canada, Australia, Iceland, Norway)" \
                    if spec["places"] else ""
                self.reply(f"😕 No {kind} GPU is free{where} right now. Nothing started; try again in a few minutes.")
            return None
        srv = self.Server(self.rp, kind, spec, cap)
        with self.lock:
            self.servers[kind] = srv
        note = self.reply(f"⏳ Starting the {kind} GPU, {spec['first_wait']} the first time. "
                          f"Your {spec['noun']} comes right after.")
        t0 = time.time()
        try:
            srv.start()
        except SystemExit as e:
            self.retire(kind, srv)
            if job.gen == self.gen:
                self.edit(note, "❌ " + str(e.code).replace("claude-alt: ", "", 1))
            return None
        except Cancelled:
            self.retire(kind, srv)
            return None
        except StartFailed as e:
            self.retire(kind, srv)
            self.edit(note, f"❌ The {kind} GPU could not start, so I deleted it: {str(e)[:300]}")
            return None
        gpu = (srv.gpu or {}).get("name", "a GPU")
        self.edit(note, f"✅ {kind.capitalize()} GPU ready in {(time.time() - t0) / 60:.1f} min: {gpu} in "
                        f"{country(srv.place)}, ${srv.price:.2f}/hour.")
        self.ca.log("studio_gpu_ready", kind=kind, gpu=gpu, place=srv.place, minutes=round((time.time() - t0) / 60, 1),
                    image_pull_sec=srv.pull_sec, steps=srv.timeline)
        if srv.pull_sec is not None:
            self.ca.say(f"studio: the machine began {srv.pull_sec / 60:.1f} min after it was rented (Runpod fetching "
                        f"the image); then: {', '.join(srv.timeline)}")
        return srv

    def alive(self, srv):
        for attempt in range(3):
            try:
                req = urllib.request.Request(srv.url + "/health", headers={"Authorization": f"Bearer {srv.key}",
                                                                           "User-Agent": "claude-alt"})
                with urllib.request.urlopen(req, timeout=15):
                    return True
            except urllib.error.HTTPError:
                return False
            except (urllib.error.URLError, OSError, TimeoutError):
                time.sleep(2 * POLL_SEC if attempt < 2 else 0)
        return False

    def comfy(self, srv, method, path, body=None, timeout=60):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {srv.key}", "User-Agent": "claude-alt"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(srv.url + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        return raw

    def render(self, srv, job, seed):
        if job.kind == "image":
            return self.run_graph(srv, image_graph(job.prompt, job.width, job.height, seed, job.fast), job, 20 * 60)
        frames = frames_for(job.seconds)
        data = self.run_graph(srv, video_graph(job.prompt, job.width, job.height, frames, seed, job.fast), job, 90 * 60)
        if len(data) > MAX_UPLOAD:
            # Same graph, only the saved file changes: ComfyUI reuses everything it already made.
            data = self.run_graph(srv, video_graph(job.prompt, job.width, job.height, frames, seed, job.fast, crf=28),
                                  job, 30 * 60)
            if len(data) > MAX_UPLOAD:
                raise StudioError(f"the clip is {len(data) / 1e6:.0f} MB, over Telegram's 50 MB limit even made "
                                  "smaller; a shorter clip will fit")
        return data

    def run_graph(self, srv, graph, job, timeout):
        try:
            res = json.loads(self.comfy(srv, "POST", "/prompt", {"prompt": graph, "client_id": self.client_id}))
        except urllib.error.HTTPError as e:
            try:
                info = json.loads(e.read() or b"{}")
            except ValueError:
                info = {}
            errs = [f"{n}: {x.get('message')}" for n, v in (info.get("node_errors") or {}).items() for x in v.get("errors") or []]
            raise StudioError("ComfyUI refused it (" + ("; ".join(errs) or (info.get("error") or {}).get("message")
                                                         or f"HTTP {e.code}")[:300] + ")") from None
        except (urllib.error.URLError, OSError, TimeoutError, ValueError):
            if not self.alive(srv):
                raise GpuGone() from None
            raise StudioError("the GPU did not take the job") from None
        pid = res.get("prompt_id")
        deadline, fails, last_action = time.time() + timeout, 0, 0.0
        while True:
            if job.gen != self.gen or srv.pod_id is None:
                raise Cancelled()
            if time.time() > deadline:
                try:
                    self.comfy(srv, "POST", "/interrupt", {})
                except (urllib.error.URLError, OSError, TimeoutError):
                    pass
                raise StudioError(f"it took longer than {timeout // 60} minutes")
            if time.time() - last_action > 4.5:
                self.action(job.kind)
                last_action = time.time()
            try:
                hist = json.loads(self.comfy(srv, "GET", f"/history/{pid}"))
                fails = 0
            except (urllib.error.URLError, OSError, TimeoutError, ValueError):
                fails += 1
                if fails >= 5:
                    if not self.alive(srv):
                        raise GpuGone() from None
                    fails = 0
                time.sleep(POLL_SEC)
                continue
            h = hist.get(pid) or {}
            status = h.get("status") or {}
            if status.get("status_str") == "error":
                msgs = [m[1] for m in status.get("messages") or [] if m and m[0] == "execution_error"]
                why = (msgs[0].get("exception_message") or "").strip().splitlines()[0] if msgs else "an error on the GPU"
                raise StudioError(f"ComfyUI stopped with {why[:200]}")
            files = [f for out in (h.get("outputs") or {}).values() for f in out.get("images") or []]
            if files:
                f = files[0]
                q = urllib.parse.urlencode({"filename": f.get("filename"), "subfolder": f.get("subfolder") or "",
                                            "type": f.get("type") or "output"})
                return self.comfy(srv, "GET", f"/view?{q}", timeout=300)
            if status.get("completed"):
                raise StudioError("ComfyUI finished without a file")
            time.sleep(POLL_SEC)

    def deliver(self, job, srv, data, spent):
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        fast = " · fast" if job.fast else ""
        if job.kind == "image":
            caption = f"🖼 {job.width}×{job.height}{fast} · took {took(spent)} · {self.money_line(srv)}"
            try:
                self.tg.upload("sendPhoto", "photo", data, f"studio-{stamp}.png", "image/png",
                               chat_id=self.user_id, caption=caption)
            except (TelegramError, urllib.error.URLError, OSError, TimeoutError) as e:
                self.ca.log("studio_photo_failed", error=str(e)[:160])
                caption = None
            try:   # the full-quality file: Telegram shrinks photos, never files
                self.tg.upload("sendDocument", "document", data, f"studio-{stamp}.png", "image/png",
                               chat_id=self.user_id, caption=None if caption else f"🖼 {job.width}×{job.height}{fast}")
            except (TelegramError, urllib.error.URLError, OSError, TimeoutError) as e:
                self.reply(f"❌ Telegram did not take the image file ({e}).")
            return
        caption = (f"🎬 {job.seconds} s with sound · {job.width}×{job.height}{fast} · took {took(spent)} · "
                   f"{self.money_line(srv)}")
        try:
            self.tg.upload("sendVideo", "video", data, f"studio-{stamp}.mp4", "video/mp4", chat_id=self.user_id,
                           caption=caption, supports_streaming="true", width=job.width, height=job.height,
                           duration=job.seconds)
        except (TelegramError, urllib.error.URLError, OSError, TimeoutError) as e:
            self.reply(f"❌ Telegram did not take the clip ({e}).")

    # -- GPUs
    def retire(self, kind, srv=None):
        """Delete this kind's GPU (or the given one) and book its cost, once however often asked."""
        with self.lock:
            srv = self.servers.get(kind) if srv is None else srv
            if srv is not None and self.servers.get(kind) is srv:
                self.servers.pop(kind, None)
            if srv is None or getattr(srv, "retired", False):
                return None
            srv.retired = True
        srv.stop()
        self.spend.add(srv.spent)
        self.ca.log("studio_gpu_off", kind=kind, cost=round(srv.spent, 3))
        return srv

    def janitor_once(self, now=None):
        now = now or time.time()
        with self.lock:
            busy, servers = self.busy, dict(self.servers)
            if self.pending and now - self.pending[2] > PENDING_MIN * 60:
                self.pending = None
        for kind, srv in servers.items():
            if busy == kind or srv.pod_id is None:
                continue
            if now - self.last_used.get(kind, srv.started or now) >= self.idle_sec:
                minutes = (time.time() - (srv.first_started or time.time())) / 60
                self.retire(kind, srv)
                self.reply(f"💤 The {kind} GPU is off after {IDLE_MIN:g} idle minutes. It ran {minutes:.0f} min, "
                           f"about ${srv.spent:.2f}. Today: ${self.today()[0]:.2f} of ${self.today()[1]:.0f}.")
        total, limit = self.today()
        if total >= limit and not busy:
            with self.lock:
                on = [k for k, s in self.servers.items() if s.pod_id]
            for kind in on:
                self.retire(kind)
            if on:
                self.reply(f"⚠️ Today's limit of ${limit:.2f} is reached, so the GPU is off. "
                           "Send /limit 10 to allow up to $10 today.")

    def status(self):
        total, limit = self.today()
        lines = ["📊 STATUS", ""]
        with self.lock:
            servers, busy, waiting = dict(self.servers), self.busy, self.jobs.qsize()
        for kind in ("image", "video"):
            srv = servers.get(kind)
            if srv is None:
                lines.append(f"• {kind.capitalize()} GPU: off")
            elif srv.pod_id is None or srv.gpu is None:
                lines.append(f"• {kind.capitalize()} GPU: starting")
            else:
                left = max(0.0, self.idle_sec - (time.time() - self.last_used.get(kind, srv.started))) / 60
                lines.append(f"• {kind.capitalize()} GPU: on, {srv.gpu.get('name')} in {country(srv.place)}, "
                             f"${srv.price:.2f}/hour, ${srv.cost_so_far():.2f} so far"
                             + ("" if busy == kind else f", off in {left:.0f} min if unused"))
        lines.append(f"• Working on: {busy or 'nothing'}{f', {waiting} waiting' if waiting else ''}")
        lines.append(f"• Today: ${total:.2f} of ${limit:.2f}")
        return "\n".join(lines)

    def stop(self, final=True):
        """/stop (final=False) or the end of the studio: drop queued jobs, delete every GPU."""
        with self.lock:
            self.gen += 1
            self.pending = None
            while not self.jobs.empty():
                try:
                    self.jobs.get_nowait()
                except queue.Empty:
                    break
            kinds = list(self.servers)
        before = self.today()[0]
        for kind in kinds:
            self.retire(kind)
        total, limit = self.today()
        if final:
            with self.lock:
                first, self.closing = not self.closing, True
            self.done.set()
            if first:
                self.ca.say(f"studio: stopped. Any GPU is deleted. Today: ${total:.2f}.")
                self.reply(f"🔴 Studio is off. Any GPU is deleted. Today: ${total:.2f} of ${limit:.0f}.")
        else:
            self.reply("🛑 Stopped. " + ("The GPU is deleted. " if kinds else "No GPU was on. ")
                       + f"Today: ${max(before, total):.2f} of ${limit:.0f}.")

    # -- the loops
    def poll_once(self, offset):
        ups = self.tg.call("getUpdates", http_timeout=LONG_POLL + 15, offset=offset, timeout=LONG_POLL,
                           allowed_updates=["message"])
        if not ups:
            return offset
        offset = ups[-1]["update_id"] + 1
        try:   # confirm before handling, so a crash never repeats a job
            self.tg.call("getUpdates", offset=offset, timeout=0, limit=1)
        except (TelegramError, urllib.error.URLError, OSError, TimeoutError, ValueError):
            pass
        for u in ups:
            self.handle(u)
        return offset

    def _poller(self):
        offset = None
        while not self.done.is_set():
            try:
                offset = self.poll_once(offset)
            except TelegramError as e:
                if e.code in (401, 404):
                    self.ca.say("studio: Telegram rejected the studio bot's token. Stopping.")
                    self.done.set()
                    return
                if e.code == 409:
                    self.ca.say("studio: another program is already reading this bot's messages "
                                "(another `claude-alt studio`?). This one stops.")
                    self.done.set()
                    return
                time.sleep(e.retry_after or 5)
            except (urllib.error.URLError, OSError, TimeoutError, ValueError):
                time.sleep(5)   # offline or asleep: messages wait on Telegram for 24 hours

    def _worker(self):
        while not self.done.is_set():
            self.work_once(1.0)

    def _janitor(self):
        while not self.done.wait(15):
            try:
                self.janitor_once()
            except Exception as e:  # noqa: BLE001
                self.ca.log("studio_janitor_error", error=str(e)[:200])

    def serve(self):
        for target in (self._poller, self._worker, self._janitor):
            threading.Thread(target=target, daemon=True).start()

    def announce(self, me):
        try:
            self.tg.call("setMyCommands", commands=[
                {"command": "video", "description": "make a clip with sound"},
                {"command": "image", "description": "make an image (or just type)"},
                {"command": "status", "description": "what's running, today's spend"},
                {"command": "stop", "description": "turn the GPU off now"},
                {"command": "limit", "description": "raise today's limit, e.g. /limit 10"},
                {"command": "help", "description": "options and tips"}])
        except (TelegramError, urllib.error.URLError, OSError, TimeoutError, ValueError):
            pass
        self.ca.say(f"studio: @{me.get('username')} is waiting for your messages. Nothing runs or bills until one arrives.")
        self.ca.say("studio: close this window or press Ctrl+C to stop it; any GPU is deleted.")
        try:
            self.tg.call("sendMessage", chat_id=self.user_id,
                         text="🟢 Studio is on. Type an idea for an image, or /video and an idea. /help shows the options.")
        except TelegramError as e:
            if e.code == 403:
                self.ca.say("studio: open the bot in Telegram and tap Start; Telegram lets a bot answer only after that.")
        except (urllib.error.URLError, OSError, TimeoutError, ValueError):
            pass


def run(ca):
    token = ca.read_env_key("STUDIO_TELEGRAM_BOT_TOKEN")
    uid = (ca.read_env_key("STUDIO_TELEGRAM_USER_ID") or "").strip()
    if not token or not uid.isdigit():
        sys.exit("claude-alt: the studio needs STUDIO_TELEGRAM_BOT_TOKEN and STUDIO_TELEGRAM_USER_ID in "
                 "~/.claude/.env.local (hq/CLAUDE_ALT_PLAN.md, step 6).")
    tg = Telegram(token)
    try:
        me = tg.call("getMe")
    except (TelegramError, urllib.error.URLError, OSError, TimeoutError, ValueError) as e:
        sys.exit(f"claude-alt: Telegram did not answer for the studio bot ({e}). Check the connection and the token.")
    st = Studio(ca, ca.need_runpod(), tg, int(uid))
    keep = ca.guard_console_close(st)
    st.announce(me)
    try:
        st.serve()
        while not st.done.is_set():
            time.sleep(0.5)   # interruptible on Windows, unlike a blocking socket read
    except KeyboardInterrupt:
        pass
    finally:
        st.stop(final=True)
        del keep
    return 0
