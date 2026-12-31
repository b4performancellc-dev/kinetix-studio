# Kinetix Studio

A **$0 local AI Video Studio** built for **Apple Silicon (M1 / M2 / M3 / M4)** Macs—giving you a Kling-style production workflow that you own and keep forever, with zero subscriptions and zero API bills.

## What's Included

- **Text-to-Video & Image-to-Video Composer** — Director's prompt studio, negative prompt, seed lock, aspect ratios (`16:9`, `2.39:1`, `9:16`, `1:1`), and duration/resolution controls.
- **Reusable `@Elements` Consistency Library** — Save characters, props, environments, and styles with reference images and visual DNA. Bind `@Element` chips into any shot prompt to keep subjects consistent across scenes.
- **Camera Motion Rig & Start/End Keyframes** — 8 cinematic camera presets (`Dolly In`, `Dolly Out`, `Pan`, `Crane Up`, `Orbit`, `Handheld`, `Static`), 4-axis sliders (`Pan`, `Tilt`, `Dolly/Zoom`, `Roll`), and Start/End keyframe dropzones.
- **Multi-Shot Storyboard Timeline & Exporter** — Assemble clips into an ordered sequence, set shot transitions (`Cut`, `Crossfade`, `Fade Black`), preview continuous sequence playback, and stitch into a downloadable film.
- **Pluggable $0 Local Engines**:
  1. **LTX-Video 2B (Apple MPS)** — Fast open-weights T2V & I2V for 16GB+ Macs.
  2. **Wan 2.1 1.3B / 14B (Apple MPS)** — High-fidelity open-weights motion physics & aesthetics.
  3. **ComfyUI Local Bridge** — Automatically connects to `http://127.0.0.1:8188` for quantized GGUF / First-Last-Frame / IP-Adapter Wan 2.1 workflows.
  4. **Cinema Preview Engine (Instant)** — Built-in zero-GPU animatic engine that renders real camera motion, keyframe blending, and element staging immediately so you can storyboard before running heavy diffusion passes.

## Quick Start on Apple Silicon Mac

```bash
cd kinetix-studio
chmod +x setup-mac.sh start.sh
./setup-mac.sh
./start.sh
```

Then open **http://127.0.0.1:8000** (it opens automatically on macOS).

## Recommended Models by Mac Unified Memory

| Mac Unified Memory | Recommended Engine | Notes |
| --- | --- | --- |
| **16 GB** (M1/M2/M3/M4) | `LTX-Video 2B (Apple MPS)` or ComfyUI GGUF | Best balance of speed and quality at 480p–720p |
| **24 GB – 32 GB** | `Wan 2.1 1.3B (Apple MPS)` | Strong motion physics and prompt fidelity |
| **36 GB – 64 GB+** (Max/Ultra) | `Wan 2.1 14B (Pro Mac MPS)` | Closest open-weights quality to Kling 2.0 |

## Safe & 100% Local on Your Mac Mini

- **Loopback-Only Binding (`127.0.0.1`)** — The studio server never binds to `0.0.0.0`, so no other device on your Wi-Fi or local network can access it.
- **Strict Local CORS** — Only `http://127.0.0.1:8000` and `http://localhost:8000` are allowed; external websites in your browser cannot make requests to your studio.
- **Zero Telemetry & Zero CDNs** — No analytics, no external fonts or scripts, and `HF_HUB_DISABLE_TELEMETRY=1` is enforced automatically in `start.sh` and `setup-mac.sh`.
- **Upload & Path-Traversal Validation** — Uploaded keyframes and `@Element` references are verified with Pillow and capped at 25 MB, and all media paths are confined strictly inside `backend/data/media/`.
- **100% Offline After Model Download** — Pre-download your model once, then generate forever with zero internet access required:

```bash
source .venv/bin/activate
python download-models.py --model auto
```

## Using with ComfyUI (Optional)

If you prefer running quantized GGUF Wan 2.1 models in ComfyUI:
1. Start ComfyUI locally on port `8188` (`python main.py --force-fp16`).
2. Refresh Kinetix Studio — it will automatically detect `ComfyUI Connected`.
3. Select **ComfyUI Local Bridge** in the Video Engine dropdown (automatically uses `wan21_t2v_api.json` for Text-to-Video and `wan21_i2v_api.json` when a Start Frame is attached).
4. Customize the API graphs anytime in `backend/workflows/`.
