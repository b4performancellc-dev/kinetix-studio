"""
Apple Silicon hardware probe and pluggable zero-cost video generation engines.

Supported local engines ($0/video):
1. preview       - Built-in Pillow/FFmpeg cinema preview engine (works everywhere, instant).
                   Renders real 6-axis camera motion (pan, tilt, dolly, roll), start/end
                   keyframe interpolation, and element reference compositing.
2. ltx_mps       - Lightricks LTX-Video 2B via Hugging Face diffusers on Apple Silicon MPS.
3. wan_mps       - Alibaba Wan 2.1 (1.3B / 14B) via Hugging Face diffusers on Apple Silicon MPS.
4. comfyui       - Local ComfyUI API bridge (http://127.0.0.1:8188) for Wan 2.1 / LTX-Video /
                   First-Last-Frame / IP-Adapter multi-element workflows.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import platform
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .database import EXPORTS_DIR, MEDIA_DIR, RENDERS_DIR

ProgressCallback = Callable[[int, str], None]

import urllib.parse

_raw_comfy = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
_parsed_comfy = urllib.parse.urlparse(_raw_comfy)
if (
    _parsed_comfy.hostname not in ("127.0.0.1", "localhost", "::1")
    and os.environ.get("ALLOW_REMOTE_COMFYUI") != "1"
):
    COMFYUI_URL = "http://127.0.0.1:8188"
else:
    COMFYUI_URL = _raw_comfy


def detect_hardware() -> dict[str, Any]:
    """Detect Apple Silicon / CUDA / CPU, PyTorch, diffusers, FFmpeg, and ComfyUI status."""
    arch = platform.machine().lower()
    sys_name = platform.system()
    is_apple_silicon = sys_name == "Darwin" and arch in ("arm64", "aarch64")

    torch_installed = importlib.util.find_spec("torch") is not None
    diffusers_installed = importlib.util.find_spec("diffusers") is not None
    ffmpeg_path = shutil.which("ffmpeg")

    mps_available = False
    cuda_available = False
    ram_gb: float | None = None

    if is_apple_silicon:
        try:
            out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()
            ram_gb = round(int(out) / (1024**3), 1)
        except Exception:
            ram_gb = None

    if torch_installed:
        try:
            import torch  # type: ignore

            mps_available = bool(
                hasattr(torch.backends, "mps") and torch.backends.mps.is_available()
            )
            cuda_available = bool(torch.cuda.is_available())
        except Exception:
            pass

    comfyui_online = _ping_comfyui()

    recommended_model = "preview-cinema"
    if mps_available and diffusers_installed:
        if ram_gb and ram_gb >= 32:
            recommended_model = "wan-2.1-t2v-1.3b"
        else:
            recommended_model = "ltx-video-2b"
    elif comfyui_online:
        recommended_model = "comfyui-wan-2.1"

    return {
        "os": sys_name,
        "arch": arch,
        "is_apple_silicon": is_apple_silicon,
        "ram_gb": ram_gb,
        "torch_installed": torch_installed,
        "diffusers_installed": diffusers_installed,
        "mps_available": mps_available,
        "cuda_available": cuda_available,
        "ffmpeg_available": bool(ffmpeg_path),
        "comfyui_online": comfyui_online,
        "comfyui_url": COMFYUI_URL,
        "recommended_model": recommended_model,
        "engines": [
            {
                "id": "preview",
                "name": "Cinema Preview (Instant)",
                "model_id": "preview-cinema",
                "ready": True,
                "cost": "$0",
                "vram_note": "CPU only • Instant camera & keyframe animatic",
                "supports_i2v": True,
                "supports_keyframes": True,
                "supports_elements": True,
            },
            {
                "id": "ltx_mps",
                "name": "LTX-Video 2B (Apple MPS)",
                "model_id": "Lightricks/LTX-Video",
                "ready": mps_available and diffusers_installed,
                "cost": "$0 (Open Weights)",
                "vram_note": "16GB+ Apple Silicon Unified Memory",
                "supports_i2v": True,
                "supports_keyframes": True,
                "supports_elements": True,
            },
            {
                "id": "wan_mps",
                "name": "Wan 2.1 1.3B (Apple MPS)",
                "model_id": "Wan-AI/Wan2.1-T2V-1.3B-Diffusers",
                "ready": mps_available and diffusers_installed,
                "cost": "$0 (Open Weights)",
                "vram_note": "16GB–24GB+ Apple Silicon Unified Memory",
                "supports_i2v": True,
                "supports_keyframes": True,
                "supports_elements": True,
            },
            {
                "id": "wan_14b_mps",
                "name": "Wan 2.1 14B (Pro Mac MPS)",
                "model_id": "Wan-AI/Wan2.1-T2V-14B-Diffusers",
                "ready": mps_available and diffusers_installed and (ram_gb is None or ram_gb >= 36),
                "cost": "$0 (Open Weights)",
                "vram_note": "36GB–64GB+ M2/M3/M4 Max/Ultra",
                "supports_i2v": True,
                "supports_keyframes": True,
                "supports_elements": True,
            },
            {
                "id": "comfyui",
                "name": "ComfyUI Local Bridge (Wan 1.3B / I2V)",
                "model_id": "comfyui-wan-2.1",
                "ready": comfyui_online,
                "cost": "$0 (Local Server)",
                "vram_note": f"Connects to {COMFYUI_URL} (T2V & Start-Frame I2V)",
                "supports_i2v": True,
                "supports_keyframes": True,
                "supports_elements": True,
            },
            {
                "id": "comfyui_wan14b_gguf",
                "name": "Wan 2.1 14B GGUF (Best $0 Mac Quality)",
                "model_id": "wan2.1-t2v-14b-Q4_K_M.gguf",
                "ready": comfyui_online,
                "cost": "$0 (Quantized 14B)",
                "vram_note": "24GB+ Mac mini via ComfyUI-GGUF — closest $0 match to Kling 2.0",
                "supports_i2v": True,
                "supports_keyframes": True,
                "supports_elements": True,
            },
            {
                "id": "kling_byok",
                "name": "Kling AI Cloud (Optional BYOK Hero Shots)",
                "model_id": "kling-v2-master",
                "ready": bool(os.environ.get("KLING_API_KEY")),
                "cost": "Optional BYOK (Off by default)",
                "vram_note": "Disabled unless KLING_API_KEY is set locally — $0 default",
                "supports_i2v": True,
                "supports_keyframes": True,
                "supports_elements": True,
            },
        ],
    }


def _ping_comfyui() -> bool:
    try:
        req = urllib.request.Request(f"{COMFYUI_URL}/system_stats", method="GET")
        with urllib.request.urlopen(req, timeout=0.6) as resp:
            return resp.status == 200
    except Exception:
        return False


def resolve_dimensions(aspect_ratio: str, resolution: str) -> tuple[int, int]:
    scale = {"480p": 480, "720p": 720, "1080p": 1080}.get(resolution, 720)
    if aspect_ratio == "9:16":
        w = int(round(scale * 9 / 16 / 16) * 16)
        h = scale
    elif aspect_ratio == "1:1":
        w = scale
        h = scale
    elif aspect_ratio == "2.39:1":
        h = int(round(scale * 0.75 / 16) * 16)
        w = int(round(h * 2.39 / 16) * 16)
    else:  # 16:9
        h = scale
        w = int(round(scale * 16 / 9 / 16) * 16)
    return max(256, w), max(256, h)


def build_enriched_prompt(
    prompt: str,
    camera: dict[str, Any],
    elements: list[dict[str, Any]],
) -> str:
    """Expand @Element mentions and 6-axis camera rig parameters into a Kling-style cinematic prompt."""
    text = prompt.strip()
    element_notes: list[str] = []
    for el in elements:
        handle = el.get("handle", "")
        desc = (el.get("description") or "").strip()
        name = el.get("name", "")
        if handle and f"@{handle}" in text and desc:
            text = text.replace(f"@{handle}", f"{name} ({desc})")
        elif desc:
            element_notes.append(f"{name}: {desc}")

    cam_parts: list[str] = []
    preset = camera.get("preset")
    if preset and preset != "custom" and preset != "static":
        cam_parts.append(preset.replace("_", " "))
    pan = float(camera.get("pan", 0))
    tilt = float(camera.get("tilt", 0))
    zoom = float(camera.get("zoom", 0))
    roll = float(camera.get("roll", 0))
    if abs(pan) >= 0.15:
        cam_parts.append(f"smooth camera pan {'right' if pan > 0 else 'left'}")
    if abs(tilt) >= 0.15:
        cam_parts.append(f"camera tilt {'up' if tilt > 0 else 'down'}")
    if abs(zoom) >= 0.15:
        cam_parts.append(f"cinematic dolly {'in' if zoom > 0 else 'out'}")
    if abs(roll) >= 0.15:
        cam_parts.append(f"subtle dutch roll {'clockwise' if roll > 0 else 'counter-clockwise'}")

    segments = [text]
    if element_notes:
        segments.append("Consistent elements: " + "; ".join(element_notes))
    if cam_parts:
        segments.append("Camera movement: " + ", ".join(cam_parts))
    return ". ".join(s for s in segments if s)


def run_generation_job(
    job: dict[str, Any],
    elements: list[dict[str, Any]],
    on_progress: ProgressCallback,
) -> dict[str, str]:
    """
    Dispatch a video generation job to the selected engine.
    Returns {"output_path": relative_media_path, "thumbnail_path": relative_media_path, "output_type": "mp4"|"webp"}.
    """
    engine = job.get("engine", "preview")
    enriched_prompt = build_enriched_prompt(job["prompt"], job.get("camera", {}), elements)

    if engine in ("ltx_mps", "wan_mps", "wan_14b_mps"):
        return _run_diffusers_mps(job, enriched_prompt, on_progress)
    if engine in ("comfyui", "comfyui_wan14b_gguf"):
        return _run_comfyui(job, enriched_prompt, elements, on_progress)
    if engine == "kling_byok":
        return _run_kling_byok(job, enriched_prompt, on_progress)
    return _run_preview_engine(job, enriched_prompt, elements, on_progress)


# ---------------------------------------------------------------------------
# 1. Built-in Instant Cinema Preview Engine (Zero GPU / Always Works)
# ---------------------------------------------------------------------------

def _seed_palette(prompt: str, seed: int) -> tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
    h = hashlib.sha256(f"{prompt}:{seed}".encode("utf-8")).digest()
    p = prompt.lower()
    if any(k in p for k in ("neon", "cyber", "night", "rain", "tokyo")):
        return (12, 18, 34), (30, 58, 92), (229, 160, 75)
    if any(k in p for k in ("desert", "sunset", "golden", "dune", "warm")):
        return (44, 24, 16), (138, 72, 34), (242, 186, 102)
    if any(k in p for k in ("forest", "nature", "jungle", "ocean", "sea")):
        return (12, 32, 30), (28, 78, 72), (168, 212, 186)
    c1 = (16 + (h[0] % 30), 18 + (h[1] % 30), 24 + (h[2] % 36))
    c2 = (44 + (h[3] % 56), 48 + (h[4] % 56), 58 + (h[5] % 64))
    c3 = (195 + (h[6] % 50), 140 + (h[7] % 60), 75 + (h[8] % 60))
    return c1, c2, c3


def _load_fitted_image(rel_path: str, width: int, height: int) -> Image.Image | None:
    if not rel_path:
        return None
    full = MEDIA_DIR / rel_path
    if not full.exists():
        return None
    try:
        img = Image.open(full).convert("RGB")
        # Cover crop
        src_ratio = img.width / max(1, img.height)
        dst_ratio = width / max(1, height)
        if src_ratio > dst_ratio:
            new_h = height
            new_w = int(round(height * src_ratio))
        else:
            new_w = width
            new_h = int(round(width / src_ratio))
        img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        left = (new_w - width) // 2
        top = (new_h - height) // 2
        return img.crop((left, top, left + width, top + height))
    except Exception:
        return None


def _synthesize_cinema_canvas(
    width: int,
    height: int,
    prompt: str,
    seed: int,
    elements: list[dict[str, Any]],
) -> Image.Image:
    """Create a richly textured atmospheric cinema canvas when no start frame is provided."""
    c1, c2, accent = _seed_palette(prompt, seed)
    # Build oversampled canvas (1.28x) so pan/tilt/zoom/roll has clean headroom
    ow, oh = int(width * 1.28), int(height * 1.28)
    base = Image.new("RGB", (ow, oh), c1)
    draw = ImageDraw.Draw(base, "RGBA")

    # Vertical atmospheric gradient
    for y in range(oh):
        t = y / max(1, oh - 1)
        r = int(c1[0] * (1 - t) + c2[0] * t)
        g = int(c1[1] * (1 - t) + c2[1] * t)
        b = int(c1[2] * (1 - t) + c2[2] * t)
        draw.line([(0, y), (ow, y)], fill=(r, g, b, 255))

    # Deterministic volumetric light bokeh & horizon silhouettes
    digest = hashlib.sha256(f"scene:{prompt}:{seed}".encode()).digest()
    for i in range(9):
        bx = int((digest[i] / 255.0) * ow)
        by = int((digest[(i + 9) % 32] / 255.0) * oh * 0.72)
        rad = int((0.06 + (digest[(i + 18) % 32] / 255.0) * 0.16) * min(ow, oh))
        alpha = 26 + (digest[(i + 24) % 32] % 48)
        draw.ellipse(
            [bx - rad, by - rad, bx + rad, by + rad],
            fill=(accent[0], accent[1], accent[2], alpha),
        )

    # Horizon / architectural silhouette bands for depth parallax feeling
    horizon_y = int(oh * 0.64)
    draw.rectangle([0, horizon_y, ow, oh], fill=(8, 10, 14, 150))
    for i in range(14):
        x0 = int((i / 14.0) * ow)
        bw = int(ow / 12.0)
        bh = int(((digest[(i * 2) % 32] / 255.0) * 0.24 + 0.04) * oh)
        draw.rectangle(
            [x0, horizon_y - bh, x0 + bw, horizon_y + 18],
            fill=(10, 12, 18, 180),
        )

    base = base.filter(ImageFilter.GaussianBlur(radius=3.5))

    # Composite any attached @Element reference thumbnails subtly into the stage
    el_imgs = [
        _load_fitted_image(el.get("image_path", ""), int(ow * 0.18), int(oh * 0.32))
        for el in elements[:2]
        if el.get("image_path")
    ]
    el_imgs = [im for im in el_imgs if im is not None]
    if el_imgs:
        for idx, eim in enumerate(el_imgs):
            ex = int(ow * (0.32 + idx * 0.24))
            ey = int(oh * 0.34)
            # Soft vignette mask
            mask = Image.new("L", eim.size, 225)
            mask_draw = ImageDraw.Draw(mask)
            mask_draw.rectangle([0, 0, eim.width - 1, eim.height - 1], outline=40, width=10)
            mask = mask.filter(ImageFilter.GaussianBlur(radius=8))
            base.paste(eim, (ex, ey), mask)

    return base


def _render_camera_frame(
    canvas: Image.Image,
    out_w: int,
    out_h: int,
    t: float,
    camera: dict[str, Any],
    end_canvas: Image.Image | None,
    prompt_label: str,
    frame_idx: int,
    total_frames: int,
) -> Image.Image:
    """Apply smooth eased 6-axis camera motion (pan, tilt, dolly zoom, roll) + keyframe blend."""
    # Smoothstep easing for cinematic camera inertia
    ease = t * t * (3 - 2 * t)
    pan = float(camera.get("pan", 0.0))  # -1..1
    tilt = float(camera.get("tilt", 0.0))  # -1..1
    zoom = float(camera.get("zoom", 0.25))  # -1..1
    roll = float(camera.get("roll", 0.0))  # -1..1

    # Subtle breathing motion even on static shots
    cw, ch = canvas.size
    zoom_factor = 1.0 + (zoom * 0.22 * ease) + (0.015 * math.sin(t * math.pi))
    zoom_factor = max(0.84, min(1.32, zoom_factor))

    crop_w = int(min(cw, max(out_w * 0.72, out_w / zoom_factor)))
    crop_h = int(min(ch, max(out_h * 0.72, out_h / zoom_factor)))

    max_dx = max(0, (cw - crop_w) // 2)
    max_dy = max(0, (ch - crop_h) // 2)

    cx = cw // 2 + int(pan * max_dx * (ease * 2 - 1) * 0.85)
    cy = ch // 2 - int(tilt * max_dy * (ease * 2 - 1) * 0.85)

    left = max(0, min(cw - crop_w, cx - crop_w // 2))
    top = max(0, min(ch - crop_h, cy - crop_h // 2))

    frame = canvas.crop((left, top, left + crop_w, top + crop_h)).resize(
        (out_w, out_h), Image.Resampling.BICUBIC
    )

    if abs(roll) >= 0.05:
        angle = roll * 7.5 * (ease - 0.5)
        frame = frame.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False)

    if end_canvas is not None:
        end_frame = end_canvas.crop((left, top, left + crop_w, top + crop_h)).resize(
            (out_w, out_h), Image.Resampling.BICUBIC
        )
        frame = Image.blend(frame, end_frame, ease)

    # Subtle filmic exposure sweep + cinema letterbox HUD metadata
    frame = ImageEnhance.Contrast(frame).enhance(1.06)
    draw = ImageDraw.Draw(frame, "RGBA")

    # Subtle top & bottom gradient scrim
    draw.rectangle([0, out_h - 44, out_w, out_h], fill=(8, 9, 12, 140))
    sec = (frame_idx / max(1, total_frames)) * 5.0
    tc = f"00:00:{int(sec):02d}:{int((sec % 1) * 24):02d}"
    short_prompt = (prompt_label[:64] + "…") if len(prompt_label) > 65 else prompt_label
    try:
        font = ImageFont.load_default()
    except Exception:
        font = None
    draw.text((14, out_h - 28), f"ANIMATIC PREVIEW  |  {short_prompt}", fill=(235, 236, 240, 210), font=font)
    draw.text((out_w - 92, out_h - 28), tc, fill=(229, 160, 75, 235), font=font)
    return frame


def _run_preview_engine(
    job: dict[str, Any],
    enriched_prompt: str,
    elements: list[dict[str, Any]],
    on_progress: ProgressCallback,
) -> dict[str, str]:
    on_progress(10, "Preparing cinema canvas & keyframe assets…")
    w, h = resolve_dimensions(job["aspect_ratio"], "480p")
    # Cap preview dimensions for snappy rendering
    max_dim = 640
    if max(w, h) > max_dim:
        ratio = max_dim / max(w, h)
        w = int(round(w * ratio / 8) * 8)
        h = int(round(h * ratio / 8) * 8)

    ow, oh = int(w * 1.28), int(h * 1.28)
    start_img = _load_fitted_image(job.get("start_frame_path", ""), ow, oh)
    end_img = _load_fitted_image(job.get("end_frame_path", ""), ow, oh)
    if start_img is None:
        start_img = _synthesize_cinema_canvas(w, h, enriched_prompt, int(job.get("seed", 42)), elements)

    duration = max(2.0, min(10.0, float(job.get("duration", 5.0))))
    fps = 12
    total_frames = int(duration * fps)
    camera = job.get("camera") or {}

    frames: list[Image.Image] = []
    for i in range(total_frames):
        t = i / max(1, total_frames - 1)
        frame = _render_camera_frame(
            start_img,
            w,
            h,
            t,
            camera,
            end_img,
            job["prompt"],
            i,
            total_frames,
        )
        frames.append(frame)
        if i % 6 == 0:
            pct = 15 + int((i / max(1, total_frames)) * 65)
            on_progress(pct, f"Rendering frame {i + 1}/{total_frames}…")

    clip_id = job["id"]
    thumb_name = f"{clip_id}_thumb.jpg"
    thumb_abs = RENDERS_DIR / thumb_name
    frames[len(frames) // 2].save(thumb_abs, format="JPEG", quality=86)

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        on_progress(86, "Encoding H.264 MP4 via FFmpeg…")
        out_name = f"{clip_id}.mp4"
        out_abs = RENDERS_DIR / out_name
        tmp_dir = RENDERS_DIR / f"_tmp_{clip_id}"
        tmp_dir.mkdir(exist_ok=True)
        try:
            for idx, fr in enumerate(frames):
                fr.save(tmp_dir / f"f_{idx:04d}.png")
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-framerate",
                    str(fps),
                    "-i",
                    str(tmp_dir / "f_%04d.png"),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    str(out_abs),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            on_progress(100, "Completed MP4 animatic")
            return {
                "output_path": f"renders/{out_name}",
                "thumbnail_path": f"renders/{thumb_name}",
                "output_type": "mp4",
            }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # Pure-Python fallback (no FFmpeg required): animated WebP supported natively in all browsers
    on_progress(88, "Packaging animated WebP preview…")
    out_name = f"{clip_id}.webp"
    out_abs = RENDERS_DIR / out_name
    frames[0].save(
        out_abs,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=int(1000 / fps),
        loop=0,
        quality=82,
        method=4,
    )
    on_progress(100, "Completed instant preview")
    return {
        "output_path": f"renders/{out_name}",
        "thumbnail_path": f"renders/{thumb_name}",
        "output_type": "webp",
    }


# ---------------------------------------------------------------------------
# 2. Apple Silicon MPS Open-Weights Diffusers Engine (LTX-Video & Wan 2.1)
# ---------------------------------------------------------------------------

def _run_diffusers_mps(
    job: dict[str, Any],
    enriched_prompt: str,
    on_progress: ProgressCallback,
) -> dict[str, str]:
    import gc

    try:
        import torch  # type: ignore
        from diffusers.utils import export_to_video  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "PyTorch + diffusers are not installed in this environment. "
            "Run ./setup-mac.sh on your Apple Silicon Mac to install MPS open-weights engines, "
            "or switch to 'Cinema Preview (Instant)' to test immediately."
        ) from exc

    device = "mps" if torch.backends.mps.is_available() else ("cuda" if torch.cuda.is_available() else "cpu")
    dtype = torch.bfloat16 if device in ("mps", "cuda") else torch.float32
    engine = job["engine"]
    model_id = job.get("model_id") or (
        "Lightricks/LTX-Video" if engine == "ltx_mps" else "Wan-AI/Wan2.1-T2V-1.3B-Diffusers"
    )

    # Detect Mac Unified Memory to tune safe peak-memory settings (e.g. 24GB Mac mini)
    ram_gb: float | None = None
    if platform.system() == "Darwin":
        try:
            ram_gb = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()) / (1024**3)
        except Exception:
            ram_gb = None
    low_or_mid_ram = ram_gb is not None and ram_gb <= 26

    req_res = job.get("resolution", "480p")
    if low_or_mid_ram and req_res == "1080p":
        # Prevent MPS OOM on 16GB-24GB Macs while keeping crisp 480p/720p output
        req_res = "480p" if engine != "ltx_mps" else "720p"

    w, h = resolve_dimensions(job["aspect_ratio"], req_res)
    # Wan 2.1 native training cadence is 16 fps; LTX-Video uses 24 fps
    fps = 16 if engine != "ltx_mps" else int(job.get("fps", 24))
    max_frames = 81 if low_or_mid_ram else 121
    num_frames = max(17, min(max_frames, int(float(job.get("duration", 4.0)) * fps)))
    # Wan & LTX expect 4k+1 / 8k+1 frame counts
    num_frames = ((num_frames - 1) // 8) * 8 + 1
    total_steps = 25 if low_or_mid_ram else 30

    on_progress(12, f"Loading {model_id} onto Apple {device.upper()} ({w}x{h}, {num_frames}f)…")
    generator = torch.Generator(device="cpu").manual_seed(int(job.get("seed", 42)))

    def _step_cb(_pipe: Any, step_idx: int, _timestep: Any, cb_kwargs: dict[str, Any]) -> dict[str, Any]:
        pct = 24 + int(((step_idx + 1) / max(1, total_steps)) * 62)
        on_progress(min(86, pct), f"Denoising step {step_idx + 1}/{total_steps} on Apple {device.upper()}…")
        return cb_kwargs

    pipe = None
    try:
        if device == "mps" and hasattr(torch, "mps"):
            torch.mps.empty_cache()

        if engine == "ltx_mps":
            from diffusers import LTXImageToVideoPipeline, LTXPipeline  # type: ignore

            start_img = _load_fitted_image(job.get("start_frame_path", ""), w, h)
            if start_img is not None:
                pipe = LTXImageToVideoPipeline.from_pretrained(model_id, torch_dtype=dtype)
            else:
                pipe = LTXPipeline.from_pretrained(model_id, torch_dtype=dtype)
            pipe.to(device)
            if hasattr(pipe, "enable_attention_slicing"):
                pipe.enable_attention_slicing()
            if hasattr(pipe, "vae"):
                if hasattr(pipe.vae, "enable_tiling"):
                    pipe.vae.enable_tiling()
                if hasattr(pipe.vae, "enable_slicing"):
                    pipe.vae.enable_slicing()

            on_progress(24, f"Starting LTX-Video ({total_steps} steps on Apple {device.upper()})…")
            kwargs: dict[str, Any] = {
                "prompt": enriched_prompt,
                "negative_prompt": job.get("negative_prompt") or "worst quality, inconsistent motion, blurry, jittery",
                "width": w,
                "height": h,
                "num_frames": num_frames,
                "num_inference_steps": total_steps,
                "generator": generator,
                "callback_on_step_end": _step_cb,
            }
            if start_img is not None:
                kwargs["image"] = start_img
            video_frames = pipe(**kwargs).frames[0]
        else:
            from diffusers import AutoencoderKLWan, WanImageToVideoPipeline, WanPipeline  # type: ignore

            vae = AutoencoderKLWan.from_pretrained(model_id, subfolder="vae", torch_dtype=torch.float32)
            start_img = _load_fitted_image(job.get("start_frame_path", ""), w, h)
            if start_img is not None and "I2V" in model_id:
                pipe = WanImageToVideoPipeline.from_pretrained(model_id, vae=vae, torch_dtype=dtype)
            else:
                pipe = WanPipeline.from_pretrained(model_id, vae=vae, torch_dtype=dtype)
            pipe.to(device)
            if hasattr(pipe, "enable_attention_slicing"):
                pipe.enable_attention_slicing()
            if hasattr(pipe, "vae"):
                if hasattr(pipe.vae, "enable_tiling"):
                    pipe.vae.enable_tiling()
                if hasattr(pipe.vae, "enable_slicing"):
                    pipe.vae.enable_slicing()

            on_progress(24, f"Starting Wan 2.1 ({total_steps} steps on Apple {device.upper()})…")
            kwargs = {
                "prompt": enriched_prompt,
                "negative_prompt": job.get("negative_prompt") or "blurry, low quality, distorted, artifacts",
                "height": h,
                "width": w,
                "num_frames": num_frames,
                "num_inference_steps": total_steps,
                "guidance_scale": 5.0,
                "generator": generator,
                "callback_on_step_end": _step_cb,
            }
            if start_img is not None and "I2V" in model_id:
                kwargs["image"] = start_img
            video_frames = pipe(**kwargs).frames[0]

        on_progress(88, "Encoding H.264 MP4…")
        clip_id = job["id"]
        out_name = f"{clip_id}.mp4"
        thumb_name = f"{clip_id}_thumb.jpg"
        export_to_video(video_frames, str(RENDERS_DIR / out_name), fps=fps)

        mid = video_frames[len(video_frames) // 2]
        if isinstance(mid, Image.Image):
            mid.save(RENDERS_DIR / thumb_name, format="JPEG", quality=88)
        else:
            Image.fromarray(mid).save(RENDERS_DIR / thumb_name, format="JPEG", quality=88)

        on_progress(100, "Generation complete")
        return {
            "output_path": f"renders/{out_name}",
            "thumbnail_path": f"renders/{thumb_name}",
            "output_type": "mp4",
        }
    finally:
        del pipe
        gc.collect()
        if device == "mps" and hasattr(torch, "mps"):
            torch.mps.empty_cache()


# ---------------------------------------------------------------------------
# 3. ComfyUI Local Bridge (Wan 2.1 / LTX-Video / First-Last Frame Workflows)
# ---------------------------------------------------------------------------

def _upload_image_to_comfyui(local_path: Path) -> str:
    boundary = f"----KinetixComfy{int(time.time() * 1000)}"
    img_bytes = local_path.read_bytes()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="{local_path.name}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8") + img_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(
        f"{COMFYUI_URL}/upload/image",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["name"]


def _run_comfyui(
    job: dict[str, Any],
    enriched_prompt: str,
    elements: list[dict[str, Any]],
    on_progress: ProgressCallback,
) -> dict[str, str]:
    if not _ping_comfyui():
        raise RuntimeError(
            f"ComfyUI is not reachable at {COMFYUI_URL}. "
            "Start ComfyUI locally (python main.py --force-fp16) or switch to Apple MPS / Cinema Preview."
        )

    start_rel = job.get("start_frame_path", "")
    start_abs = (MEDIA_DIR / start_rel) if start_rel else None
    use_i2v = bool(start_abs and start_abs.exists())

    on_progress(15, f"Building ComfyUI Wan 2.1 {'I2V' if use_i2v else ('14B GGUF' if job.get('engine') == 'comfyui_wan14b_gguf' else 'T2V')} workflow graph…")
    w, h = resolve_dimensions(job["aspect_ratio"], job.get("resolution", "480p"))
    if use_i2v:
        wf_name = "wan21_i2v_api.json"
    elif job.get("engine") == "comfyui_wan14b_gguf":
        wf_name = "wan21_14b_gguf_mac_api.json"
    else:
        wf_name = "wan21_t2v_api.json"
    workflow_path = Path(__file__).resolve().parent / "workflows" / wf_name
    workflow = json.loads(workflow_path.read_text(encoding="utf-8"))

    uploaded_name = _upload_image_to_comfyui(start_abs) if use_i2v and start_abs else ""
    length = max(17, min(81, int(float(job.get("duration", 4.0)) * 16) + 1))

    # Inject prompt, negative prompt, seed, start frame, and resolution into workflow nodes
    for node in workflow.values():
        cls = node.get("class_type", "")
        inputs = node.get("inputs", {})
        if cls == "CLIPTextEncode" and inputs.get("_role") == "positive":
            inputs["text"] = enriched_prompt
            inputs.pop("_role", None)
        elif cls == "CLIPTextEncode" and inputs.get("_role") == "negative":
            inputs["text"] = job.get("negative_prompt") or "blurry, watermark, distorted, low quality"
            inputs.pop("_role", None)
        elif cls == "LoadImage" and inputs.get("_role") == "start_frame":
            inputs["image"] = uploaded_name
            inputs.pop("_role", None)
        elif cls in ("EmptyHunyuanLatentVideo", "WanImageToVideo"):
            inputs["width"] = w
            inputs["height"] = h
            inputs["length"] = length
        elif cls == "KSampler":
            inputs["seed"] = int(job.get("seed", 42))

    payload = json.dumps({"prompt": workflow}).encode("utf-8")
    req = urllib.request.Request(
        f"{COMFYUI_URL}/prompt",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        queued = json.loads(resp.read().decode("utf-8"))
    prompt_id = queued["prompt_id"]
    on_progress(30, f"Queued on ComfyUI ({prompt_id[:8]})…")

    # Poll ComfyUI history
    start_t = time.time()
    while time.time() - start_t < 900:
        time.sleep(2.0)
        with urllib.request.urlopen(f"{COMFYUI_URL}/history/{prompt_id}", timeout=10) as resp:
            hist = json.loads(resp.read().decode("utf-8"))
        if prompt_id in hist:
            outputs = hist[prompt_id].get("outputs", {})
            for node_out in outputs.values():
                for key in ("gifs", "videos", "images"):
                    items = node_out.get(key) or []
                    if items:
                        item = items[0]
                        fname = item["filename"]
                        sub = item.get("subfolder", "")
                        ftype = item.get("type", "output")
                        url = f"{COMFYUI_URL}/view?filename={fname}&subfolder={sub}&type={ftype}"
                        ext = Path(fname).suffix.lstrip(".") or "mp4"
                        out_name = f"{job['id']}.{ext}"
                        urllib.request.urlretrieve(url, RENDERS_DIR / out_name)
                        on_progress(100, "Imported render from ComfyUI")
                        return {
                            "output_path": f"renders/{out_name}",
                            "thumbnail_path": "",
                            "output_type": ext,
                        }
            raise RuntimeError("ComfyUI finished without producing a video output node.")
        on_progress(min(90, 30 + int((time.time() - start_t) / 2)), "Rendering in local ComfyUI…")

    raise RuntimeError("Timed out waiting for ComfyUI render.")


def _run_kling_byok(
    job: dict[str, Any],
    enriched_prompt: str,
    on_progress: ProgressCallback,
) -> dict[str, str]:
    api_key = os.environ.get("KLING_API_KEY", "").strip()
    api_base = os.environ.get("KLING_API_BASE", "https://api.klingai.com/v1/videos/text2video").strip()
    if not api_key:
        raise RuntimeError(
            "Kling AI Cloud (BYOK) is disabled by default so you never spend money accidentally. "
            "Use a $0 local engine (Wan 2.1 / LTX-Video / ComfyUI GGUF), or set KLING_API_KEY in your local shell to opt in."
        )

    on_progress(20, "Submitting hero shot to Kling AI (BYOK)…")
    payload = json.dumps(
        {
            "model_name": job.get("model_id") or "kling-v2-master",
            "prompt": enriched_prompt,
            "negative_prompt": job.get("negative_prompt") or "",
            "aspect_ratio": job.get("aspect_ratio", "16:9"),
            "duration": "5" if float(job.get("duration", 5.0)) <= 5.0 else "10",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        api_base,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    task_id = (data.get("data") or {}).get("task_id")
    if not task_id:
        raise RuntimeError(f"Unexpected Kling API response: {data}")

    status_base = api_base.rstrip("/")
    for step in range(90):
        time.sleep(3.0)
        poll_req = urllib.request.Request(
            f"{status_base}/{task_id}",
            headers={"Authorization": f"Bearer {api_key}"},
            method="GET",
        )
        with urllib.request.urlopen(poll_req, timeout=20) as resp:
            poll = json.loads(resp.read().decode("utf-8"))
        d = poll.get("data") or {}
        st = d.get("task_status", "")
        if st == "succeed":
            videos = (d.get("task_result") or {}).get("videos") or []
            if not videos or not videos[0].get("url"):
                raise RuntimeError("Kling task succeeded but returned no video URL.")
            out_name = f"{job['id']}.mp4"
            urllib.request.urlretrieve(videos[0]["url"], RENDERS_DIR / out_name)
            on_progress(100, "Downloaded Kling hero shot")
            return {"output_path": f"renders/{out_name}", "thumbnail_path": "", "output_type": "mp4"}
        if st == "failed":
            raise RuntimeError(d.get("task_status_msg") or "Kling generation failed.")
        on_progress(min(92, 25 + step), f"Rendering on Kling AI ({st or 'processing'})…")

    raise RuntimeError("Timed out waiting for Kling AI task.")


# ---------------------------------------------------------------------------
# 4. Multi-Shot Storyboard Stitcher (FFmpeg MP4 or Animated WebP Reel)
# ---------------------------------------------------------------------------

def export_storyboard(project_id: str, shots: list[dict[str, Any]]) -> dict[str, str]:
    """Stitch ordered storyboard clips into a single downloadable film."""
    if not shots:
        raise ValueError("Add at least one clip to the storyboard timeline before exporting.")

    ts = int(time.time())
    ffmpeg = shutil.which("ffmpeg")
    mp4_inputs = [
        MEDIA_DIR / s["output_path"]
        for s in shots
        if s.get("output_path") and (MEDIA_DIR / s["output_path"]).exists()
    ]
    if not mp4_inputs:
        raise ValueError("No rendered clip files found for timeline shots.")

    if ffmpeg and all(p.suffix.lower() == ".mp4" for p in mp4_inputs):
        out_name = f"{project_id}_reel_{ts}.mp4"
        out_abs = EXPORTS_DIR / out_name
        concat_file = EXPORTS_DIR / f"_concat_{ts}.txt"
        concat_file.write_text(
            "\n".join(f"file '{p.resolve()}'" for p in mp4_inputs),
            encoding="utf-8",
        )
        try:
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_file),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    str(out_abs),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        finally:
            concat_file.unlink(missing_ok=True)
        return {"export_path": f"exports/{out_name}", "format": "mp4"}

    # Pure-Python WebP multi-shot reel stitching (works without FFmpeg!)
    all_frames: list[Image.Image] = []
    target_size: tuple[int, int] | None = None
    for p in mp4_inputs:
        if p.suffix.lower() in (".webp", ".gif"):
            im = Image.open(p)
            n = getattr(im, "n_frames", 1)
            for idx in range(n):
                im.seek(idx)
                fr = im.convert("RGB")
                if target_size is None:
                    target_size = fr.size
                elif fr.size != target_size:
                    fr = fr.resize(target_size, Image.Resampling.BICUBIC)
                all_frames.append(fr)

    if not all_frames:
        raise ValueError("Install FFmpeg (brew install ffmpeg) to stitch MP4 clips into a single film.")

    out_name = f"{project_id}_reel_{ts}.webp"
    out_abs = EXPORTS_DIR / out_name
    all_frames[0].save(
        out_abs,
        format="WEBP",
        save_all=True,
        append_images=all_frames[1:],
        duration=83,
        loop=0,
        quality=82,
    )
    return {"export_path": f"exports/{out_name}", "format": "webp"}
