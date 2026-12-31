#!/usr/bin/env python3
"""
Pre-download free, open-weights AI video models for Apple Silicon Macs ($0).
Automatically recommends the best model for your Mac's Unified Memory.
"""

from __future__ import annotations

import argparse
import platform
import subprocess
import sys

MODELS = {
    "ltx-2b": {
        "repo": "Lightricks/LTX-Video",
        "min_ram": 16,
        "label": "LTX-Video 2B (Fastest T2V & I2V — ideal for 16GB Macs)",
    },
    "wan-1.3b": {
        "repo": "Wan-AI/Wan2.1-T2V-1.3B-Diffusers",
        "min_ram": 16,
        "label": "Wan 2.1 1.3B (Great motion physics — ideal for 16GB–32GB Macs)",
    },
    "wan-14b-gguf": {
        "repo": "city96/Wan2.1-T2V-14B-gguf",
        "filename": "wan2.1-t2v-14b-Q4_K_M.gguf",
        "min_ram": 24,
        "label": "Wan 2.1 14B Q4_K_M GGUF (Best $0 Mac mini quality — 24GB+ RAM via ComfyUI)",
    },
    "wan-14b": {
        "repo": "Wan-AI/Wan2.1-T2V-14B-Diffusers",
        "min_ram": 36,
        "label": "Wan 2.1 14B Full (Kling-tier fidelity — for 36GB–64GB+ Max/Ultra Macs)",
    },
}


def detect_mac_ram_gb() -> int | None:
    if platform.system() != "Darwin":
        return None
    try:
        raw = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()
        return int(raw) // (1024**3)
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Download free open-weights video models for Kinetix Studio.")
    parser.add_argument(
        "--model",
        choices=["auto", *MODELS.keys()],
        default="auto",
        help="Model key to download, or 'auto' to pick based on Mac RAM.",
    )
    args = parser.parse_args()

    try:
        from huggingface_hub import hf_hub_download, snapshot_download  # type: ignore
    except ImportError:
        print("Error: huggingface_hub is not installed. Run ./setup-mac.sh first.", file=sys.stderr)
        return 1

    ram_gb = detect_mac_ram_gb()
    target = args.model
    if target == "auto":
        if ram_gb is not None and ram_gb >= 36:
            target = "wan-14b"
        elif ram_gb is not None and ram_gb >= 24:
            target = "wan-14b-gguf"
        else:
            target = "ltx-2b"

    info = MODELS[target]
    print(f"Detected Mac RAM: {ram_gb or 'Unknown'} GB")
    print(f"Downloading {info['label']} ({info['repo']})...")
    if "filename" in info:
        path = hf_hub_download(repo_id=info["repo"], filename=info["filename"])
    else:
        path = snapshot_download(repo_id=info["repo"])
    print(f"\nModel cached locally at: {path}")
    print("You can now generate videos offline for $0 in Kinetix Studio.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
