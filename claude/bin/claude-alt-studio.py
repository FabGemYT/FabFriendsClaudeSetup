#!/usr/bin/env python3
"""claude-alt studio: uncensored images and videos from Telegram, on your own Runpod GPU.

Start it with `claude-alt studio` from any folder and leave the window open. Then message the
studio bot in plain English: an idea makes a picture, the word "video" makes a clip with sound,
and photos are edited, combined, turned into a clip or put into a new scene. Nothing runs and
nothing is billed until a message arrives. The GPU is deleted after 20 idle minutes, on /stop,
when this window closes, and by Runpod's stop timer within 20 minutes if the laptop dies.

Models, licences and the reasons for every choice: hq/CLAUDE_ALT_PLAN.md, steps 6 to 6f.
claude-alt.py loads this file and passes itself in; its Server, Runpod and helpers are reused
unchanged. Standard library only. Tests: bin/test-claude-alt.py (fake Telegram, ComfyUI, Runpod).
"""
import datetime as dt
import json
import os
import queue
import random
import re
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

TELEGRAM_API = os.environ.get("CLAUDE_ALT_TELEGRAM_API", "https://api.telegram.org")
IDLE_MIN = float(os.environ.get("CLAUDE_ALT_STUDIO_IDLE_MIN", "20"))       # GPU off after this many idle minutes
POLL_SEC = float(os.environ.get("CLAUDE_ALT_STUDIO_POLL_SEC", "3"))         # how often a running job is checked
LONG_POLL = int(os.environ.get("CLAUDE_ALT_STUDIO_LONG_POLL", "25"))        # Telegram long-poll seconds
MAX_UPLOAD = int(os.environ.get("CLAUDE_ALT_STUDIO_MAX_UPLOAD", "49000000"))  # Telegram: 50 MB a file from a bot
MAX_DOWNLOAD = 20 * 1024 * 1024   # Telegram: a bot may download files of up to 20 MB (getFile)
ALBUM_SEC = 2.0           # an album's photos arrive as separate messages; the rest come within this
MAX_EDIT_PHOTOS = 4       # photos combined into one picture
MAX_REF_PHOTOS = 9        # MiniMax H3 reference video takes up to nine pictures
DAILY_LIMIT = 10.00
# A machine that is stuck while starting is deleted and the next card rented (step 6f): no answer
# from it this long after it is rented (its container began 5 to 10 s after renting, measured), or
# not ready this long after (starts took 2.3 to 8.1 minutes, 10.8 with the reference model too).
ALIVE_SEC = float(os.environ.get("CLAUDE_ALT_STUDIO_ALIVE_SEC", "300"))
MACHINE_SEC = float(os.environ.get("CLAUDE_ALT_STUDIO_MACHINE_SEC", "900"))
PENDING_MIN = 15          # a "reply yes" question, and photos waiting for words, expire after this
PORT = 8188               # the lock listens here; ComfyUI itself only on the pod's 127.0.0.1:8189

# The official Python image, pinned (3.12-slim, 28 Nov, 43 MB). Measured 16 Dec on two A40s at
# once: Runpod took 0.1 min to fetch it and 3.8 min to fetch its own ComfyUI image (5.6 GB, whose
# ComfyUI 0.30 is too old here anyway). The start script adds PyTorch 2.10 for the spec's CUDA
# ("torch_cuda") and COMFYUI_VERSION; both run, to the same result, on either image.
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
# The text encoder and video decoder of ComfyUI's current official H3 template (11.5 GB and 2.4 GB
# smaller than the INT8 encoder and fp16 decoder step 6 used; Comfy-Org measured that decoder at
# 67.7 dB PSNR against the fp16 one, and 1.4-2.7x faster).
VID_CLIP = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
VID_VAE = "minimax_h3_video_vae_int8_convrot.safetensors"
VID_AUDIO_VAE = "minimax_h3_audio_vae_fp32.safetensors"
# The official H3 templates' Turbo LoRA: every clip unless "quality mode" (steps 6d-6f). It fits every
# layer of Sulphur 3, a pruned build; lightx2v's newer v1.2 does not (51 of its 259 layers are skipped).
VID_TURBO = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"
VID_REF_UNET = "s3_ref2va.safetensors"          # Sulphur 3's own reference-video model
# The official R2V template's speed LoRA, for reference videos unless "quality mode" (steps 6e, 6f).
VID_REF_TURBO = "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors"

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
        "about": "Sulphur 3, uncensored MiniMax H3 (61 GB of model files)",
        "min_vram": 80, "max_price": 4.50, "disk": 150, "places": PLACES, "first_wait": "about 6 to 8 minutes",
        "first_wait_reference": "about 8 to 11 minutes",   # its 42 GB model comes at start too (step 6f)
        # ComfyUI 0.48 runs its fast kernels only on PyTorch for CUDA 13 ("Performance will be terrible
        # with PyTorch CUDA versions below 13.0"), so only hosts whose driver runs CUDA 13. The H100
        # first: 2.1x the A100's speed for the same cost per clip (step 6c, 16 Dec); the A100 when no
        # H100 is free.
        "torch_cuda": "cu130", "min_cuda": "13.0", "prefer": ("H100",),
        "ready_sec": 30 * 60,   # room for a second card after a stuck one (step 6f; claude-alt's default is 20)
        "files": [
            (f"diffusion_models/{VID_UNET}", 40225724328, hf(*SULPHUR, VID_UNET)),
            (f"text_encoders/{VID_CLIP}", 15687142551, hf(*H3, f"text_encoders/{VID_CLIP}")),
            (f"vae/{VID_VAE}", 2811065184, hf(*H3, f"vae/{VID_VAE}")),
            (f"vae/{VID_AUDIO_VAE}", 605254808, hf(*H3, f"vae/{VID_AUDIO_VAE}")),
            (f"loras/{VID_TURBO}", 1956193000, hf(*H3, f"loras/{VID_TURBO}")),
        ],
        # Reference video's own model: fetched only when the first reference video on a GPU needs it.
        # Measured 16 Dec: the same-size s3.safetensors took 5.6 min on that A100's start; the
        # reference files were done within 7 min while two clips were being made.
        "extra_wait": "about 6 minutes",
        "extra": [
            (f"diffusion_models/{VID_REF_UNET}", 40225730400, hf(*SULPHUR, VID_REF_UNET)),
            (f"loras/{VID_REF_TURBO}", 1956193000, hf(*H3, f"loras/{VID_REF_TURBO}")),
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


def load_image(name):
    return {"class_type": "LoadImage", "inputs": {"image": name}}


# The picture keeps photo 1's shape at about one megapixel: chatrlabs' own two expressions.
EDIT_WIDTH = "max(256, 32 * round(sqrt(1048576 * min(4, max(0.25, a / b))) / 32))"
EDIT_HEIGHT = "max(256, 32 * round(sqrt(1048576 / min(4, max(0.25, a / b))) / 32))"


def edit_graph(prompt, photos, seed):
    """chatrlabs' own Turbo 8-step image-editing workflow (ComfyUI_workflows, same revision), in API
    form, with up to four uploaded photos as <image1>, <image2>, ... Their benchmark keeps a person's
    identity far better with it than at 35 steps (72.1 against 55.8), so edits always use it."""
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": IMG_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": IMG_CLIP, "type": "qwen_image", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": IMG_VAE}},
        "4": {"class_type": "TextEncodeQwenImage21",
              "inputs": {"clip": ["2", 0], "prompt": prompt, "negative_prompt": "", "resolution": 1024, "vae": ["3", 0],
                         **{f"images.image_{i}": [str(39 + i), 0] for i in range(1, len(photos) + 1)}}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": ["13", 1], "height": ["14", 1], "batch_size": 1}},
        "6": {"class_type": "QwenImage21Cache", "inputs": {"model": ["11", 0], "device": "auto", "dtype": "default"}},
        "7": {"class_type": "ModelSamplingFlux", "inputs": {"model": ["6", 0], "max_shift": 0.6935483870967742,
                                                             "base_shift": 0.5, "width": ["13", 1], "height": ["14", 1]}},
        "8": {"class_type": "KSampler", "inputs": {"model": ["7", 0], "seed": seed, "steps": 8, "cfg": 1.0,
                                                    "sampler_name": "euler", "scheduler": "simple", "positive": ["4", 0],
                                                    "negative": ["4", 1], "latent_image": ["5", 0], "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": "studio/edit"}},
        "11": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": IMG_TURBO, "strength_model": 1.0}},
        "12": {"class_type": "GetImageSize", "inputs": {"image": ["30", 0]}},
        "13": {"class_type": "ComfyMathExpression", "inputs": {"expression": EDIT_WIDTH, "values.a": ["12", 0], "values.b": ["12", 1]}},
        "14": {"class_type": "ComfyMathExpression", "inputs": {"expression": EDIT_HEIGHT, "values.a": ["12", 0], "values.b": ["12", 1]}},
    }
    for i, name in enumerate(photos, 1):
        g[str(29 + i)] = load_image(name)
        g[str(39 + i)] = {"class_type": "JoinImageWithAlpha", "inputs": {"image": [str(29 + i), 0], "alpha": [str(29 + i), 1]}}
    return g


def video_graph(prompt, width, height, frames, seed, fast=False, crf=18, first=None, last=None, refs=()):
    """The official ComfyUI MiniMax H3 templates (Comfy-Org/workflow_templates 3c1df78), in API
    form, with Sulphur 3 as the model and H.264 at the given quality. Text to video; with `first`
    (and `last`) an uploaded photo the clip starts (and ends) on, the canvas taken from that photo
    by the template's own helper; with `refs`, reference video from up to nine uploaded photos,
    on Sulphur's reference model. The node numbers stay the same in every form. Plain attention:
    ComfyUI's INT8 "comfy kitchen attention" was 12-13% faster in step 6c but changed the picture
    more than a different GPU does and measured about 10% less sharp, so it is not used. `fast`:
    the templates' Turbo LoRA at their `turbo_steps` (8; the reference template's 4)."""
    model = ["11", 0] if fast else ["1", 0]
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": VID_REF_UNET if refs else VID_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": VID_CLIP, "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": VID_VAE}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": VID_AUDIO_VAE}},
        "5": {"class_type": "MiniMaxH3ImageToVideo", "inputs": {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt,
                                                                 "width": width, "height": height, "length": frames}},
        "6": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "8": {"class_type": "BasicScheduler", "inputs": {"model": model, "scheduler": "simple",
                                                          "steps": (4 if refs else 8) if fast else 20, "denoise": 1.0}},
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
    if refs:   # the R2V template's node: ref_image_0 is <Picture 1> in the prompt
        g["5"] = {"class_type": "MiniMaxH3ReferenceToVideo",
                  "inputs": {"clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0], "prompt": prompt, "width": width,
                             "height": height, "length": frames, "ref_image_size": "match",
                             **{f"ref_images.ref_image_{i}": [str(20 + i), 0] for i in range(len(refs))}}}
        for i, name in enumerate(refs):
            g[str(20 + i)] = load_image(name)
    if first:   # the photo goes in whole; the node stretches it to the canvas, so the canvas takes its shape
        g["20"] = load_image(first)
        g["30"] = {"class_type": "ImageScaleToTotalPixels",
                   "inputs": {"image": ["20", 0], "upscale_method": "nearest-exact", "megapixels": 0.9, "resolution_steps": 32}}
        g["31"] = {"class_type": "GetImageSize", "inputs": {"image": ["30", 0]}}
        g["5"]["inputs"].update(first_frame=["20", 0], width=["31", 0], height=["31", 1])
    if last:
        g["21"] = load_image(last)
        g["5"]["inputs"]["last_frame"] = ["21", 0]
    if fast:
        g["11"] = {"class_type": "LoraLoaderModelOnly",
                   "inputs": {"model": ["1", 0], "lora_name": VID_REF_TURBO if refs else VID_TURBO, "strength_model": 1.0}}
    return g


# --------------------------------------------------------------------------- plain English

# Words that ask for a video, and everyday phrases holding one of them that still ask for a picture.
VIDEO_WORDS = re.compile(r"\b(videos?|clips?|animate|animating|animation|gif|"
                         r"make (?:it|this|that|them|The owner|her|me|us) (?:move|animated)|"
                         r"bring (?:it|this|that|them|The owner|her|me|us) to life)\b", re.I)
NOT_VIDEO = re.compile(r"\b(video ?(?:games?|cameras?|calls?|chats?|editors?|players?|tapes?|stores?|consoles?|"
                       r"thumbnails?|covers?)|clip ?art|clip-?ons?|clipboards?|"
                       r"(?:paper|hair|money|tie|nose|binder|bulldog|belt|chip) ?clips?|"
                       r"animation (?:style|still|frame|cel)s?)\b", re.I)
NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
           "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "twenty": 20, "thirty": 30,
           "a": 1, "an": 1, "half a": 0.5, "half an": 0.5}
# "10 seconds", "ten-second", "15 sec", "a minute"; a bare "10s" only up to 15 ("80s", "1990s" are decades)
LENGTH = re.compile(r"\b(\d{1,3}(?:\.\d+)?|" + "|".join(sorted(NUMBERS, key=len, reverse=True)) +
                    r")[\s-]*(secs?|seconds?|mins?|minutes?)\b|\b(\d{1,2})s\b", re.I)
SHAPES = (
    ("tall", re.compile(r"\b(vertical(?! (?:stripes?|lines?|blinds?|garden|farm\w*|jump|takeoff|drop))|portrait|"
                        r"9 ?: ?16|tik ?toks?|youtube shorts?|phone wallpaper|"
                        r"(?:instagram|insta|ig|facebook|fb|snapchat|snap|whatsapp) (?:stor(?:y|ies)|reels?)|"
                        r"(?:for|as|an?|my) (?:an? |my |the )?(?:stor(?:y|ies)|reels?)\b(?! (?:about|of|that|where))|"
                        r"(?:story|reel) format)\b", re.I)),
    ("wide", re.compile(r"\b(horizontal(?! (?:stripes?|lines?|bars?))|landscape|wide ?screen|16 ?: ?9|"
                        r"youtube(?! shorts?)|desktop wallpaper)\b", re.I)),
    ("square", re.compile(r"\b(square (?:format|frame|shape|crop|size|picture|photo|image|pic|video|clip|post)s?|"
                          r"(?:make (?:it|this) |in |as an? |into an? )square|1 ?: ?1)\b", re.I)),
)
SHAPE_WORDS = {"square": "square", "tall": "vertical", "wide": "horizontal"}
# two photos and these words: a clip from the first photo to the second
TRANSITION = re.compile(r"\b(transitions?|transitioning|morph(?:s|ing)?|turns? into|turning into|transforms? into|"
                        r"transforming into|first and last frames?|start and end frames?|"
                        r"from (?:the |my )?(?:first|1st|photo 1|picture 1|image 1)\b.*\b(?:to|into) (?:the |my )?"
                        r"(?:second|2nd|last|other|photo 2|picture 2|image 2)|"
                        r"(?:start|starts|starting|begin|begins|beginning) (?:with|from|at|on) (?:the |my )?(?:first|1st|photo 1|picture 1)|"
                        r"(?:end|ends|ending|finish|finishes|finishing) (?:with|on|at|in) (?:the |my )?"
                        r"(?:second|2nd|last|other|photo 2|picture 2))\b", re.I | re.S)
ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5,
            "5th": 5, "sixth": 6, "6th": 6, "seventh": 7, "7th": 7, "eighth": 8, "8th": 8, "ninth": 9, "9th": 9, "last": 0}
PHOTO_REF = re.compile(r"(?<![<\w])(?:(?:the|my|this) )?(?:(?:photo|picture|pic|image|img) ?(?:no\.? ?|number |#)?([1-9])\b|"
                       r"(" + "|".join(ORDINALS) + r") (?:photo|picture|pic|image|img)\b)", re.I)


def understand(text, force=None):
    """What the owner's words ask for: (kind, seconds, shape or None, transition, capped)."""
    kind = force or ("video" if VIDEO_WORDS.search(NOT_VIDEO.sub(" ", text)) else "image")
    seconds, capped = 5, False
    for m in LENGTH.finditer(text):
        if m.group(3):
            value = float(m.group(3))
            if value > 15:
                continue
        else:
            n = m.group(1).lower()
            value = (float(n) if n[0].isdigit() else NUMBERS[n]) * (60 if m.group(2).lower().startswith("min") else 1)
        seconds, capped = int(round(max(5.0, min(15.0, value)))), value > 15
        break
    found = [(m_.start(), shape) for shape, rx in SHAPES for m_ in [rx.search(text)] if m_]
    shape = min(found)[1] if found else None
    return kind, seconds, shape, bool(TRANSITION.search(text)), capped


def name_photos(text, count, video):
    """"photo 1", "the second picture", "last photo" become the tag each model puts before that
    photo: "<image1>" for Qwen-Image 2.1 (its template), "<Picture 1>" for MiniMax H3."""
    def tag(m):
        n = int(m.group(1)) if m.group(1) else (ORDINALS[m.group(2).lower()] or count)
        if not 1 <= n <= count:
            return m.group(0)
        return f"<Picture {n}>" if video else f"<image{n}>"
    return PHOTO_REF.sub(tag, text)


def png_size(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        return (w, h) if w and h else None
    return None


def mp4_size(data):
    """The video track's width and height, from its 'tkhd' box (the last 8 bytes, 16.16 fixed point)."""
    i = data.find(b"tkhd")
    while i >= 4:
        end = i - 4 + struct.unpack(">I", data[i - 4:i])[0]
        if i + 8 < end <= len(data):
            w, h = struct.unpack(">II", data[end - 8:end])
            if w >> 16 and h >> 16:
                return w >> 16, h >> 16
        i = data.find(b"tkhd", i + 4)
    return None


IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


def photo_of(msg):
    """(photo, problem): the picture in one message, or why it cannot be used."""
    if msg.get("photo"):
        best = max(msg["photo"], key=lambda p: (p.get("width", 0) * p.get("height", 0), p.get("file_size", 0)))
        return {"file_id": best["file_id"], "mime": "image/jpeg"}, None
    doc = msg.get("document")
    if doc:
        mime = (doc.get("mime_type") or "").lower()
        if mime not in IMAGE_TYPES:
            return None, ("I can't open that kind of picture file. Send it as a photo (not as a file) and it works."
                          if mime.startswith("image/") else "I can only use photos. Send a picture as a photo.")
        if (doc.get("file_size") or 0) > MAX_DOWNLOAD:
            return None, "That file is over 20 MB, Telegram's limit for bots. Send it as a photo (not as a file) and it works."
        return {"file_id": doc["file_id"], "mime": mime}, None
    if msg.get("video") or msg.get("animation") or msg.get("video_note") or msg.get("sticker"):
        return None, "I work from photos, not videos or stickers. Send a photo."
    return None, None


# --------------------------------------------------------------------------- the machine

# The lock: the only thing reachable from outside. Every request needs the session key; /health
# says how far the start has got (and where the machine is); /extra fetches the reference-video
# files once, on the first request that needs them, and says how far that has got; the rest goes
# to ComfyUI.
GATE_PY = r'''
import hmac, http.client, http.server, json, os, socketserver, subprocess, threading
KEY = os.environ.get("STUDIO_KEY", "")
GATE_PORT = int(os.environ.get("STUDIO_GATE_PORT", "8188"))
COMFY_PORT = int(os.environ.get("STUDIO_COMFY_PORT", "8189"))
PHASE = os.environ.get("STUDIO_PHASE_FILE", "/tmp/studio-phase")
EXTRA_SH = os.environ.get("STUDIO_EXTRA_SH", "/tmp/studio-extra.sh")
EXTRA_STATE = os.environ.get("STUDIO_EXTRA_STATE", "/tmp/studio-extra-state")
EXTRA_RUN = os.environ.get("STUDIO_EXTRA_RUN", "bash")
EXTRA_LOCK = threading.Lock()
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
        if self.path == "/extra":
            return self.extra(self.command == "POST")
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

    def extra(self, start):
        if not os.path.exists(EXTRA_SH):
            return self.reply(200, {"state": "none"})
        with EXTRA_LOCK:
            try:
                with open(EXTRA_STATE) as f:
                    state = f.read().strip()
            except OSError:
                state = ""
            if start and (not state or state.startswith("failed")):
                with open(EXTRA_STATE, "w") as f:
                    f.write("downloading")
                subprocess.Popen([EXTRA_RUN, EXTRA_SH], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                state = "downloading"
        return self.reply(200, {"state": state or "idle"})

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
#    16 Dec), uv installs PyTorch 2.10 for the machine's CUDA and ComfyUI's packages several times
#    faster than pip. If either cannot be installed, curl and pip do the same job, slower.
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
cat > /tmp/studio-get.sh <<'GET'
mark() { echo "$(( $(date +%s) - $(cat /tmp/studio-boot) ))s $1" >> /tmp/studio-timeline; }
get() {
  if command -v aria2c > /dev/null 2>&1; then
    aria2c -q -x 16 -s 16 -k 64M --max-tries=10 --retry-wait=3 --file-allocation=none --allow-overwrite=true \
      --auto-file-renaming=false -d "models/$(dirname "$1")" -o "$(basename "$1")" "$3"
  else
    curl -fsSL --retry 8 --retry-all-errors -C - -o "models/$1" "$3"
  fi && [ "$(stat -c %s "models/$1")" = "$2" ] && mark "got $(basename "$1")"
}
GET
. /tmp/studio-get.sh
__EXTRA_SCRIPT__
# Reference video's model too, beside the rest, when the job that rented this machine is a
# reference video; the lock reports it as if asked, and does not start it again.
if [ "${STUDIO_EXTRA_AT_BOOT:-}" = 1 ] && [ -f /tmp/studio-extra.sh ]; then
  echo downloading > /tmp/studio-extra-state
  bash /tmp/studio-extra.sh < /dev/null > /dev/null 2>&1 &
fi
# Up to three tries with long network timeouts: on 16 Dec one machine timed out fetching a single
# NVIDIA wheel and the whole start failed. What a try already fetched is not fetched again.
install() {
  INSTALL="python3 -m pip install --no-cache-dir -q"
  python3 -m pip install --no-cache-dir -q uv && INSTALL="python3 -m uv pip install --system --quiet"
  { python3 -c "import torch" 2> /dev/null || { $INSTALL torch==2.10.0 torchvision==0.25.0 torchaudio==2.10.0 --index-url https://download.pytorch.org/whl/__TORCH_CUDA__ && mark "PyTorch installed"; }; } \
  && python3 -c 'import importlib.metadata as m
for p in ("torch", "torchvision", "torchaudio"):
    try: print(p + "==" + m.version(p))
    except m.PackageNotFoundError: pass' > /tmp/studio-constraints.txt \
  && $INSTALL -c /tmp/studio-constraints.txt -r requirements.txt && mark "ComfyUI installed"
}
( export UV_HTTP_TIMEOUT=120 UV_HTTP_CONNECT_TIMEOUT=60 UV_HTTP_RETRIES=6 PIP_DEFAULT_TIMEOUT=120
  for try in 1 2 3; do install && exit 0; mark "install try $try failed"; sleep 10; done; exit 1 ) > /tmp/studio-pip.log 2>&1 &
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


# Reference video's files, written as a script the lock runs on the first request that needs them:
# the same size-checked downloader, and a state file the lock reports.
EXTRA_SH = r'''cat > /tmp/studio-extra.sh <<'EXTRA'
cd /comfy || exit 1
. /tmp/studio-get.sh
PIDS=""
while IFS='|' read -r dest size url; do
  [ -z "$dest" ] && continue
  mkdir -p "models/$(dirname "$dest")"
  get "$dest" "$size" "$url" &
  PIDS="$PIDS $!"
done <<'FILES'
__EXTRA_FILES__
FILES
for p in $PIDS; do wait "$p" || { echo "failed: a reference model file did not download" > /tmp/studio-extra-state; exit 4; }; done
echo ready > /tmp/studio-extra-state
EXTRA'''


def start_script(spec):
    lines = lambda files: "\n".join(f"{dest}|{size}|{url}" for dest, size, url in files)  # noqa: E731
    extra = EXTRA_SH.replace("__EXTRA_FILES__", lines(spec["extra"])) if spec.get("extra") else ""
    return (START_SH.replace("__GATE__", GATE_PY.strip("\n")).replace("__EXTRA_SCRIPT__", extra)
            .replace("__FILES__", lines(spec["files"])).replace("__COMFYUI__", COMFYUI_VERSION)
            .replace("__TORCH_CUDA__", spec.get("torch_cuda", "cu128")))


def pod_body(ca, alias, spec, gpu, key, extra_at_boot=False):
    body = {
        "name": f"{ca.POD_PREFIX}{alias}-{dt.datetime.now().strftime('%m%d-%H%M%S')}"[:60],
        "image": IMAGE,
        "entrypoint": ["/bin/bash", "-c", start_script(spec)],
        "env": {"STUDIO_KEY": key, "STUDIO_PLACES": " ".join(spec["places"] or ())},
        "ports": [f"{PORT}/http"],
        "disk": spec["disk"],
        "cloud": gpu["cloud"],
        "gpu": {"id": gpu["id"], "count": 1, "minCudaVersion": spec.get("min_cuda") or ca.MIN_CUDA},
        "stopAt": ca.iso_in(ca.LEASE_MIN),
        "restarts": {"policy": "NEVER"},
        "startSsh": False,
        "startJupyter": False,
    }
    if spec["places"]:
        if not gpu.get("dcs"):   # an empty list would mean "any data centre"
            raise RuntimeError(f"{gpu.get('name')} is not in stock in an allowed data centre")
        body["dataCenterIds"] = list(gpu["dcs"])
    if extra_at_boot and spec.get("extra"):
        body["env"]["STUDIO_EXTRA_AT_BOOT"] = "1"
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


class Stalled(Exception):
    """A new machine that never answered: deleted, and the next card rented (step 6f)."""


# An install that failed on the network is that machine's connection, not the packages: the next
# card is tried, as for a model file that did not download (16 Dec: a timed-out NVIDIA wheel).
NETWORK_TROUBLE = ("timed out", "error sending request", "connection", "name resolution", "unreachable",
                   "network", "temporarily unavailable")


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
            self.extra_ready = False   # reference video's model is on this machine
            self.warm = False       # a job has run here, so the model is loaded
            self.prefetch_extra = False   # the job renting it is a reference video: its model comes at start
            self.notify = None      # tells the owner when a stuck machine is replaced
            self.stuck = []         # each replaced or failed machine, in the owner's words
            self.answered, self.state, self.dc, self.host_cuda, self.uptime = False, "", None, None, None

        def make_pod_body(self, gpu):
            if self._stop.is_set():
                raise RuntimeError("the studio stopped this start")
            return pod_body(ca, self.alias, self.spec, gpu, self.key, self.prefetch_extra)

        def _wait_ready(self, deadline):
            """claude-alt's wait, with step 6f's limits for each machine: no answer from it after
            ALIVE_SEC, or not ready after MACHINE_SEC, and it is "stalled": claude-alt deletes it and
            rents the next card (not booked as a failed card type), while time is left for one."""
            self.answered, self.state, self.timeline = False, "", []
            self.dc, self.host_cuda, self.uptime = None, None, None
            try:
                result = super()._wait_ready(min(deadline, (self.started or time.time()) + MACHINE_SEC))
                why = (f"not ready after {self.minutes():.0f} minutes" if result == "timeout" else
                       self.state.replace("failed: ", "", 1) if self.state.startswith("failed") else
                       "it stopped while starting" if result == "gone" else None)
            except Stalled as e:
                result, why = "timeout", str(e)
            if result == "ready":
                return result
            retry = result == "timeout" and time.time() + ALIVE_SEC < deadline
            self.note_stuck(why, tell=retry or result == "gone")
            return "stalled" if retry else result

        def minutes(self):
            return (time.time() - self.started) / 60 if self.started else 0.0

        def note_stuck(self, why, tell):
            gpu = (self.gpu or {}).get("name") or "the GPU"
            where = self.place or self.dc
            doing = {"downloading": "still downloading", "loading": "still loading the model",
                     "starting": "still starting"}.get(self.state, "")
            said = f"{gpu} in {country(where)}" if where else gpu
            said += f": {why}" + (f", {doing}" if doing else "")
            self.stuck.append(said)
            ca.say(f"  {said}")
            ca.log("studio_start_stuck", kind=self.kind, gpu=gpu, place=where, host_cuda=self.host_cuda,
                   state=self.state, why=why, minutes=round(self.minutes(), 1), uptime=self.uptime,
                   steps=self.timeline[-12:])
            if tell and self.notify:
                self.notify(said)

        def _health(self):
            if self._stop.is_set():
                raise Cancelled()
            req = urllib.request.Request(self.url + "/health", headers={"Authorization": f"Bearer {self.key}",
                                                                        "User-Agent": "claude-alt"})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    info = json.load(r) or {}
                    self.answered = True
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
                    self.answered = True
                    self.place = info.get("place") or self.place
                    self.timeline = [x for x in info.get("timeline") or [] if x] or self.timeline
                    state = self.state = str(info.get("state"))
                    if state.startswith("failed"):
                        ca.say(f"  the machine reports: {state}")
                        ca.log("studio_start_failed", kind=self.kind, reason=state[:400])
                        if "download" in state or any(h in state.lower() for h in NETWORK_TROUBLE):
                            return "gone", None      # a network hiccup: the next card may do better
                        raise StartFailed(state.replace("failed: ", "", 1))
                    return ("downloading" if state.startswith("downloading") else "loading"), None
            except (urllib.error.URLError, OSError, TimeoutError, ValueError):
                pass
            try:
                pod = self.rp.pod(self.pod_id)
            except RuntimeError:
                pod = {}    # Runpod did not answer either: as a machine that has not answered yet
            if pod is None or pod.get("status") in ("TERMINATED", "EXITED", "ERROR"):
                return "gone", None
            self.dc = pod.get("dataCenterId") or self.dc
            self.host_cuda = pod.get("cudaVersion") or self.host_cuda
            self.uptime = (pod.get("runtime") or {}).get("uptime")
            if not self.answered and self.minutes() * 60 >= ALIVE_SEC:
                raise Stalled(f"no answer from it after {ALIVE_SEC / 60:.0f} minutes"
                              + ("; Runpod had not started it" if pod and self.uptime is None else ""))
            return "starting", self.uptime

        def cost_so_far(self):
            run = self.price * (time.time() - self.started) / 3600 if self.pod_id and self.started else 0.0
            return self.spent + run

    return StudioServer


# --------------------------------------------------------------------------- Telegram

class TelegramError(Exception):
    def __init__(self, code, description, retry_after=None):
        super().__init__(f"{code} {description}")
        self.code, self.description, self.retry_after = code, description, retry_after


def multipart(params, field, data, filename, mime):
    """(body, content type) of a form upload: the given fields and one file."""
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in params.items() if v is not None]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                 f'Content-Type: {mime}\r\n\r\n'.encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class Telegram:
    def __init__(self, token, base=None):
        self.base, self.token = base or TELEGRAM_API, token
        self.url = f"{self.base}/bot{token}/"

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
        body, ctype = multipart(params, field, data, filename, mime)
        return self._send(method, body, ctype, http_timeout)

    def download(self, file_id):
        """A file the owner sent (or the bot sent), by its file_id: getFile, then the file, up to 20 MB."""
        path = (self.call("getFile", file_id=file_id) or {}).get("file_path")
        if not path:
            raise TelegramError(0, "Telegram gave no file path")
        req = urllib.request.Request(f"{self.base}/file/bot{self.token}/{path}", headers={"User-Agent": "claude-alt"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read(MAX_DOWNLOAD + 1)
        if len(data) > MAX_DOWNLOAD:
            raise TelegramError(0, "the file is over 20 MB")
        return data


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


# What a job makes: a picture from words, a picture from the owner's photos, a clip from words, a clip
# that starts from a photo, a clip from one photo to another, a new scene with the owner's photos' people.
MODES = ("image", "edit", "video", "from_photo", "between", "reference")
# Minutes for a 5-second clip at full quality on an H100 with the model loaded (measured 16 Dec,
# step 6c: 3.5 from words, the same graph from a photo; 6.7 for a reference video from 9 photos,
# its first one loading its own model). An A100 took 2.1x as long. The first clip on a new GPU
# also loads the model (2 minutes on the H100, 3.5 on the A100).
MINUTES = {"video": 3.5, "from_photo": 3.5, "between": 3.5, "reference": 7}
# The fast mode's share of a full clip's time, from step 6f's live check on an H100: a 15-second
# clip took 9.35 minutes at 8 steps (0.47 says 9.4); a 10-second reference clip from 5 pictures
# 3.75, its model's first load included (0.2 says 4.1).
FAST_SHARE = {"video": 0.47, "from_photo": 0.47, "between": 0.47, "reference": 0.2}
# Every clip goes fast, reference video too (The owner's choices, 16 Dec: "turbo is fine i guess, i need
# speed", "use turbo there too i want speed", yes to 10 seconds, then "of course" to everything);
# these two words in the owner's request ask for the full settings instead ("something that we don't
# often use"). They are taken out of the words the model gets.
QUALITY = re.compile(r"\bquality[ -]?mode\b", re.I)


def clip_minutes(mode, seconds, gpu, first, fast=False):
    """About how long a clip takes, for the owner's message. Longer clips grow faster than their length
    (half the work grows with its square): a 15-second clip on the H100 was still running at 14.6
    minutes in step 6c, and this says 20 at full quality, 9 in the fast mode."""
    r = frames_for(seconds) / frames_for(5)
    h100 = "H100" in (gpu or "")
    m = (MINUTES[mode] * (FAST_SHARE[mode] if fast else 1) * (r * r + r) / 2 * (1 if h100 else 2.1)
         + ((2 if h100 else 3.5) if first else 0))
    return max(1, round(m))


class Job:
    def __init__(self, mode, prompt, photos=(), shape=None, seconds=5, gen=0, fast=False):
        self.mode, self.prompt, self.photos, self.seconds, self.gen = mode, prompt, list(photos), seconds, gen
        self.kind = "image" if mode in ("image", "edit") else "video"
        self.fast = fast         # the makers' speed LoRAs: every clip unless "quality mode"; pictures never
        self.shape = shape       # None: the photo decides
        self.width, self.height = SIZES[self.kind][shape] if shape else (None, None)
        self.max_price = None    # set when the owner said yes to a dearer card


def country(dc):
    return next((name for prefix, name in COUNTRIES.items() if (dc or "").startswith(prefix)), dc or "an unknown place")


def took(seconds):
    return f"{seconds:.0f} s" if seconds < 90 else f"{seconds / 60:.1f} min"


HELP = ("🎨 STUDIO\n\n"
        "Just say what you want.\n"
        "• \"a lighthouse in a storm\" makes a picture.\n"
        "• Say video, clip or animate for a video with sound: \"a 10 second vertical video of a sailboat at sunset\".\n"
        "• Shape: vertical, horizontal or square. Length: 5 to 15 seconds.\n"
        "• Videos are made in the fast mode. Add \"quality mode\" for a sharper one that takes longer.\n\n"
        "With photos:\n"
        "• One photo and a change: \"make it night, add rain\".\n"
        "• Up to 4 photos for one picture: \"put the man from photo 1 in the room from photo 2\".\n"
        "• A photo and \"make it a video, she turns and smiles\": the video starts from your photo.\n"
        "• 2 photos and \"a video that goes from the first to the second\".\n"
        "• Up to 9 photos and \"a video of me dancing on a beach in this outfit\": a new scene with "
        "the people and things in your photos.\n"
        "• Reply to any picture to change it or make it a video.\n\n"
        "/status: what's running and today's spend\n"
        "/stop: turn the GPU off now\n"
        "/limit 20: allow up to $20 today\n\n"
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
        self.waiting = None          # {"photos", "at"}: photos sent without words, for the owner's next message
        self.albums_open = {}        # media_group_id -> {"msgs", "at"}: an album still arriving
        self.albums = {}             # media_group_id -> photos: recent albums, so a reply to one photo means them all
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
        group = msg.get("media_group_id")
        if group:   # one photo of an album: the others arrive as their own messages within moments
            with self.lock:
                album = self.albums_open.setdefault(group, {"msgs": [], "at": 0.0})
                album["msgs"].append(msg)
                album["at"] = time.time()
            return
        self.take([msg])

    def flush_albums(self, now=None):
        now = now or time.time()
        with self.lock:
            due = [g for g, a in self.albums_open.items() if now - a["at"] >= ALBUM_SEC]
            albums = [(g, self.albums_open.pop(g)["msgs"]) for g in due]
        for group, msgs in albums:
            self.take(sorted(msgs, key=lambda m: m.get("message_id", 0)), group)

    def take(self, msgs, group=None):
        """One message, or a whole album: its words, its photos, then what to do."""
        text = " ".join((m.get("text") or m.get("caption") or "").strip() for m in msgs).strip()
        photos = []
        for m in msgs:
            photo, problem = photo_of(m)
            if problem:
                self.reply(f"⚠️ {problem}")
                return
            if photo:
                photos.append(photo)
        if group and photos:
            with self.lock:
                self.albums[group] = photos
                while len(self.albums) > 20:
                    self.albums.pop(next(iter(self.albums)))
        first = text.split()[0].lower() if text else ""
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
                self.reply("Send /limit and a number of dollars, for example /limit 20.")
            else:
                self.spend.set_limit(float(m.group(1)))
                self.reply(f"✅ Today's limit is now ${float(m.group(1)):.2f}. It goes back to ${DAILY_LIMIT:.0f} tomorrow.")
        elif cmd and cmd not in ("/video", "/image"):
            self.reply(f"I don't know {cmd}. /help shows what I can do.")
        elif not cmd and not photos and text.lower().rstrip(".!") in ("yes", "y", "ok", "go", "no", "n", "cancel"):
            self.answer(text.lower().rstrip(".!") not in ("no", "n", "cancel"))
        else:
            self.ask(rest, photos, msgs[0], cmd)

    def ask(self, text, photos, msg, cmd=None):
        """The owner's words and any photos (The owner's own, the picture the owner replied to, or ones waiting for words):
        the job, said back to the owner in a line, then queued."""
        now = time.time()
        with self.lock:
            waiting = self.waiting["photos"] if self.waiting and now - self.waiting["at"] <= PENDING_MIN * 60 else []
        if photos:
            photos = (waiting + photos)[-10:]       # photos sent one by one add up until words come
        elif msg.get("reply_to_message"):
            photos, problem = self.photos_in_reply(msg["reply_to_message"])
            if problem:
                self.reply(f"⚠️ {problem}")
                return
        if not photos and text:
            photos = waiting
        if not text:
            if cmd:
                self.reply(f"Add your idea after {cmd}, for example: {cmd} a sailboat at sunset, waves and gulls.")
            elif not photos:
                self.reply("Send an idea in words, or a photo and what to change. /help shows examples.")
            else:
                with self.lock:
                    self.waiting = {"photos": photos, "at": now}
                self.reply("📷 Got it. What should I do with this photo? For example: make it night, or make it a video "
                           "of her waving." if len(photos) == 1 else
                           f"📷 Got {len(photos)} photos. What should I do with them? For example: put the man from "
                           "photo 1 in the room from photo 2, or a video of us dancing in these clothes.")
            return
        job, said = self.plan(text, photos, cmd[1:] if cmd else None)
        if job is None:
            self.reply(said)
            return
        with self.lock:
            self.waiting = None
            ahead = self.jobs.qsize() + (1 if self.busy else 0)
            job.gen = self.gen
        self.jobs.put(job)
        self.reply(said + (f" Number {ahead + 1} in line." if ahead else ""))

    def plan(self, text, photos, force=None):
        """(job, what was understood, in the owner's words), or (None, why not)."""
        quality = bool(QUALITY.search(text))
        if quality:
            text = re.sub(r"\(\s*\)", "", re.sub(r"\s{2,}", " ", QUALITY.sub(" ", text))).strip(" ,.;:-")
            if not text:
                return None, "Tell me what to make as well, for example: a sunset over the sea, quality mode."
        kind, seconds, shape, transition, capped = understand(text, force)
        n = len(photos)
        if kind == "image":
            if n > MAX_EDIT_PHOTOS:
                return None, (f"⚠️ One picture can combine up to {MAX_EDIT_PHOTOS} photos, and there are {n}. Send "
                              f"{MAX_EDIT_PHOTOS} or fewer, or ask for a video (it can use up to {MAX_REF_PHOTOS}).")
            mode = "edit" if n else "image"
        else:
            if n > MAX_REF_PHOTOS:
                return None, f"⚠️ A video can use up to {MAX_REF_PHOTOS} photos, and there are {n}. Send {MAX_REF_PHOTOS} or fewer."
            mode = "video" if n == 0 else "from_photo" if n == 1 else "between" if n == 2 and transition else "reference"
        ignored = None
        if mode in ("edit", "from_photo", "between"):
            ignored, shape = shape, None          # the photo decides the shape
        else:
            shape = shape or DEFAULT_SHAPE[kind]
        prompt = name_photos(text, n, kind == "video") if n else text
        if mode == "reference" and "<Picture" not in prompt:   # as the R2V template's own prompt names them
            tags = [f"<Picture {i}>" for i in range(1, n + 1)]
            prompt = f"Use {', '.join(tags[:-1])} and {tags[-1]} as references. {prompt}"
        s = f"{seconds}-second"
        said = {
            "image": f"🎨 Got it: a {SHAPE_WORDS.get(shape)} picture.",
            "edit": "🎨 Got it: changing your photo." if n == 1 else f"🎨 Got it: one picture from your {n} photos.",
            "video": f"🎬 Got it: a {s} {SHAPE_WORDS.get(shape)} video with sound.",
            "from_photo": f"🎬 Got it: a {s} video with sound, starting from your photo.",
            "between": f"🎬 Got it: a {s} video with sound, from your first photo to your second.",
            "reference": f"🎬 Got it: a {s} {SHAPE_WORDS.get(shape)} video with sound, with the people and things in "
                         f"your {n} photos.",
        }[mode]
        fast = kind == "video" and not quality
        if kind == "video" and capped:
            said += " 15 seconds is the longest it makes."
        if kind == "video" and quality:
            said += " Quality mode: sharper, but it takes longer."
        if ignored:
            said += " It keeps your photo's shape."
        return Job(mode, prompt, photos, shape, seconds, fast=fast), said

    def photos_in_reply(self, reply):
        """The picture(s) a reply points at: the whole album if it was one, else the one picture."""
        with self.lock:
            album = list(self.albums.get(reply.get("media_group_id")) or [])
        if album:
            return album, None
        photo, _ = photo_of(reply)
        if photo:
            return [photo], None
        if reply.get("video") or reply.get("animation"):
            return [], "I can't change a video. Reply to a picture, or describe a new video."
        return [], None

    def answer(self, yes):
        with self.lock:
            pending, self.pending = self.pending, None
            dropped = not yes and not pending and self.waiting is not None
            if dropped:
                self.waiting = None
        if dropped:
            self.reply("OK, I dropped those photos.")
            return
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
                       f"Send /limit {limit + 10:.0f} to allow up to ${limit + 10:.0f} today.")
            return
        srv = self.ensure_server(job)
        if srv is None or job.gen != self.gen:
            return
        noun = KINDS[job.kind]["noun"]
        t0 = time.time()
        seed = random.randrange(2 ** 48)
        try:
            if job.mode == "reference" and not self.ensure_extra(srv, job):
                return
            if job.kind == "video":
                minutes = clip_minutes(job.mode, job.seconds, (srv.gpu or {}).get("name"), not srv.warm, job.fast)
                self.reply(f"🎬 Making it now, about {minutes} minute{'s' if minutes > 1 else ''}.")
                t0 = time.time()
            data = self.render(srv, job, seed)
            srv.warm = True
        except GpuGone:
            self.retire(job.kind)
            self.reply("❌ The GPU stopped working, so I deleted it. Send your idea again to start a fresh one.")
            return
        except StudioError as e:
            self.reply(f"❌ That {noun} didn't work: {e}. Send it again to retry.")
            self.ca.log("studio_job", kind=job.kind, mode=job.mode, photos=len(job.photos), fast=job.fast, ok=False,
                        clip=job.seconds if job.kind == "video" else None, error=str(e)[:200])
            return
        spent = time.time() - t0
        self.deliver(job, srv, data, spent)
        # `clip`: the clip's length; `seconds`: how long it took (with `fast`, what the times are fitted to)
        self.ca.log("studio_job", kind=job.kind, mode=job.mode, photos=len(job.photos), fast=job.fast, ok=True,
                    clip=job.seconds if job.kind == "video" else None, seconds=round(spent), mb=round(len(data) / 1e6, 1))
        self.ca.say(f"studio: {noun} delivered ({job.mode}, {took(spent)}, {len(data) / 1e6:.1f} MB).")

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
        affordable, everything = self.ca.pick_gpus(self.rp, spec["min_vram"], cap, spec["places"],
                                                   spec.get("min_cuda"), spec.get("prefer", ()))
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
        srv.prefetch_extra = job.mode == "reference"
        with self.lock:
            self.servers[kind] = srv
        after = ("The reference-video model downloads with it, and your clip comes soon after."
                 if job.mode == "reference" else f"Your {spec['noun']} comes right after.")
        wait = spec.get("first_wait_reference") if job.mode == "reference" else None
        note = self.reply(f"⏳ Starting the {kind} GPU, {wait or spec['first_wait']} the first time. {after}")
        srv.notify = lambda said: self.edit(note, f"⏳ {said}, so I deleted it. Trying another {kind} GPU now.")
        t0 = time.time()
        try:
            srv.start()
        except SystemExit as e:
            self.retire(kind, srv)
            if job.gen == self.gen:
                self.edit(note, (f"❌ No {kind} GPU would start this time. " + " ".join(f"{s}." for s in srv.stuck)
                                 + " Everything I started is deleted; nothing is running. Send it again to try fresh GPUs.")
                          if srv.stuck else "❌ " + str(e.code).replace("claude-alt: ", "", 1))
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

    def comfy(self, srv, method, path, body=None, timeout=60, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {srv.key}", "User-Agent": "claude-alt"}
        if data is not None:
            headers["Content-Type"] = ctype
        req = urllib.request.Request(srv.url + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        return raw

    def send_photo(self, srv, photo):
        """One of the owner's photos, from Telegram straight to the GPU (ComfyUI's own upload, through the
        lock). Nothing is written on the laptop. Returns the name ComfyUI's LoadImage knows it by."""
        try:
            data = self.tg.download(photo["file_id"])
        except (TelegramError, urllib.error.URLError, OSError, TimeoutError, ValueError) as e:
            raise StudioError(f"Telegram did not give me your photo ({str(e)[:100]})") from None
        mime = photo.get("mime") or "image/jpeg"
        body, ctype = multipart({"type": "input", "overwrite": "true"}, "image", data,
                                f"studio-{uuid.uuid4().hex[:12]}{IMAGE_TYPES.get(mime, '.jpg')}", mime)
        try:
            res = json.loads(self.comfy(srv, "POST", "/upload/image", body, timeout=120, ctype=ctype))
        except urllib.error.HTTPError as e:
            raise StudioError(f"the GPU did not take your photo (HTTP {e.code})") from None
        except (urllib.error.URLError, OSError, TimeoutError, ValueError):
            if not self.alive(srv):
                raise GpuGone() from None
            raise StudioError("the GPU did not take your photo") from None
        name = res.get("name") or ""
        if not name:
            raise StudioError("the GPU did not take your photo")
        return f"{res['subfolder']}/{name}" if res.get("subfolder") else name

    def ensure_extra(self, srv, job):
        """Reference video's own model, fetched on this GPU the first time a reference video needs
        it (about 42 GB). True when it is there; False (and the owner is told) when it did not download."""
        if srv.extra_ready:
            return True
        note, t0, start, fails = None, time.time(), True, 0
        while True:
            if job.gen != self.gen or srv.pod_id is None:
                raise Cancelled()
            try:
                state = str(json.loads(self.comfy(srv, "POST" if start else "GET", "/extra", {} if start else None,
                                                  timeout=30)).get("state") or "")
                start, fails = False, 0
            except urllib.error.HTTPError as e:
                state = f"failed: the GPU answered {e.code}"
            except (urllib.error.URLError, OSError, TimeoutError, ValueError):
                fails += 1
                if fails >= 5:
                    if not self.alive(srv):
                        raise GpuGone() from None
                    fails = 0
                time.sleep(POLL_SEC)
                continue
            if state == "ready":
                srv.extra_ready = True
                try:
                    srv._health()     # the machine's own timeline, with when each reference file arrived, for the log
                except Exception:  # noqa: BLE001
                    pass
                if note is not None:
                    self.edit(note, f"✅ Reference-video model ready in {took(time.time() - t0)}.")
                self.ca.log("studio_extra_ready", minutes=round((time.time() - t0) / 60, 1), steps=srv.timeline)
                return True
            if state.startswith("failed") or state == "none" or time.time() - t0 > 40 * 60:
                why = (state.replace("failed: ", "", 1) if state.startswith("failed") else
                       "this GPU has no reference model" if state == "none" else "it took over 40 minutes")
                self.edit(note, f"❌ The reference-video model didn't download ({why}). Send it again to retry.")
                self.ca.log("studio_extra_failed", reason=why[:200])
                return False
            if note is None:
                note = self.reply(f"⏳ Getting the reference-video model onto the GPU, {KINDS['video']['extra_wait']}. "
                                  "Only the first reference video on this GPU waits for it.")
            time.sleep(POLL_SEC)

    def render(self, srv, job, seed):
        names = [self.send_photo(srv, p) for p in job.photos]
        if job.mode == "image":
            return self.run_graph(srv, image_graph(job.prompt, job.width, job.height, seed, job.fast), job, 20 * 60)
        if job.mode == "edit":
            return self.run_graph(srv, edit_graph(job.prompt, names, seed), job, 20 * 60)
        frames = frames_for(job.seconds)
        photos = ({"first": names[0]} if job.mode == "from_photo" else {"first": names[0], "last": names[1]}
                  if job.mode == "between" else {"refs": names} if job.mode == "reference" else {})

        def graph(crf):
            return video_graph(job.prompt, job.width, job.height, frames, seed, job.fast, crf, **photos)
        data = self.run_graph(srv, graph(18), job, 90 * 60)
        if len(data) > MAX_UPLOAD:
            # Same graph, only the saved file changes: ComfyUI reuses everything it already made.
            data = self.run_graph(srv, graph(28), job, 30 * 60)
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
            w, h = png_size(data) or (job.width, job.height)
            size = f"{w}×{h}" if w else "picture"
            caption = f"🖼 {size}{fast} · took {took(spent)} · {self.money_line(srv)}"
            try:
                self.tg.upload("sendPhoto", "photo", data, f"studio-{stamp}.png", "image/png",
                               chat_id=self.user_id, caption=caption)
            except (TelegramError, urllib.error.URLError, OSError, TimeoutError) as e:
                self.ca.log("studio_photo_failed", error=str(e)[:160])
                caption = None
            try:   # the full-quality file: Telegram shrinks photos, never files
                self.tg.upload("sendDocument", "document", data, f"studio-{stamp}.png", "image/png",
                               chat_id=self.user_id, caption=None if caption else f"🖼 {size}{fast}")
            except (TelegramError, urllib.error.URLError, OSError, TimeoutError) as e:
                self.reply(f"❌ Telegram did not take the image file ({e}).")
            return
        w, h = mp4_size(data) or (job.width, job.height)
        caption = (f"🎬 {job.seconds} s with sound · " + (f"{w}×{h}" if w else "from your photo") + f"{fast} · "
                   f"took {took(spent)} · {self.money_line(srv)}")
        try:
            self.tg.upload("sendVideo", "video", data, f"studio-{stamp}.mp4", "video/mp4", chat_id=self.user_id,
                           caption=caption, supports_streaming="true", width=w, height=h, duration=job.seconds)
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
            if self.waiting and now - self.waiting["at"] > PENDING_MIN * 60:
                self.waiting = None
        for kind, srv in servers.items():
            if busy == kind or srv.pod_id is None:
                continue
            if now - self.last_used.get(kind, srv.started or now) >= self.idle_sec:
                minutes = (time.time() - (srv.first_started or time.time())) / 60
                self.retire(kind, srv)
                self.reply(f"💤 The {kind} GPU is off after {self.idle_sec / 60:g} idle minutes. It ran {minutes:.0f} min, "
                           f"about ${srv.spent:.2f}. Today: ${self.today()[0]:.2f} of ${self.today()[1]:.0f}.")
        total, limit = self.today()
        if total >= limit and not busy:
            with self.lock:
                on = [k for k, s in self.servers.items() if s.pod_id]
            for kind in on:
                self.retire(kind)
            if on:
                self.reply(f"⚠️ Today's limit of ${limit:.2f} is reached, so the GPU is off. "
                           f"Send /limit {limit + 10:.0f} to allow up to ${limit + 10:.0f} today.")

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
        with self.lock:
            photos = len(self.waiting["photos"]) if self.waiting else 0
        if photos:
            lines.append(f"• Photos waiting for your words: {photos}")
        lines.append(f"• Today: ${total:.2f} of ${limit:.2f}")
        return "\n".join(lines)

    def stop(self, final=True):
        """/stop (final=False) or the end of the studio: drop queued jobs, delete every GPU."""
        with self.lock:
            self.gen += 1
            self.pending = None
            self.waiting = None
            self.albums_open.clear()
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
        with self.lock:
            collecting = bool(self.albums_open)    # an album is arriving: look again within a second
        ups = self.tg.call("getUpdates", http_timeout=LONG_POLL + 15, offset=offset, timeout=1 if collecting else LONG_POLL,
                           allowed_updates=["message"])
        if ups:
            offset = ups[-1]["update_id"] + 1
            try:   # confirm before handling, so a crash never repeats a job
                self.tg.call("getUpdates", offset=offset, timeout=0, limit=1)
            except (TelegramError, urllib.error.URLError, OSError, TimeoutError, ValueError):
                pass
            for u in ups:
                self.handle(u)
        self.flush_albums()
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
                {"command": "video", "description": "make a video (or just say video)"},
                {"command": "image", "description": "make a picture (or just type)"},
                {"command": "status", "description": "what's running, today's spend"},
                {"command": "stop", "description": "turn the GPU off now"},
                {"command": "limit", "description": "raise today's limit, e.g. /limit 20"},
                {"command": "help", "description": "examples and tips"}])
        except (TelegramError, urllib.error.URLError, OSError, TimeoutError, ValueError):
            pass
        self.ca.say(f"studio: @{me.get('username')} is waiting for your messages. Nothing runs or bills until one arrives.")
        self.ca.say("studio: close this window or press Ctrl+C to stop it; any GPU is deleted.")
        try:
            self.tg.call("sendMessage", chat_id=self.user_id,
                         text="🟢 Studio is on. Say what you want, or send photos and what to do with them. "
                              "/help shows examples.")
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
