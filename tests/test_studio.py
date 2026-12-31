"""
Zero-dependency automated test suite for Kinetix Studio backend, engines, and Mac mini security guards.
Run with: python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import io
import json
import threading
import time
import unittest
import urllib.error
import urllib.request

import uvicorn
from PIL import Image

from backend.database import init_db
from backend.engines import build_enriched_prompt, resolve_dimensions
from backend.main import _sanitize_media_relpath, app

TEST_PORT = 8765
BASE = f"http://127.0.0.1:{TEST_PORT}"


def _req(path: str, method: str = "GET", body: bytes | None = None, headers: dict[str, str] | None = None):
    req = urllib.request.Request(BASE + path, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")


def _multipart_file(field: str, filename: str, content: bytes, extra_fields: dict[str, str] | None = None):
    boundary = "----KinetixTestBoundary"
    parts: list[bytes] = []
    for k, v in (extra_fields or {}).items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"}


class TestKinetixStudio(unittest.TestCase):
    server: uvicorn.Server
    thread: threading.Thread

    @classmethod
    def setUpClass(cls) -> None:
        init_db()
        config = uvicorn.Config(app, host="127.0.0.1", port=TEST_PORT, log_level="error")
        cls.server = uvicorn.Server(config)
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        for _ in range(40):
            try:
                urllib.request.urlopen(f"{BASE}/api/system", timeout=1)
                break
            except Exception:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.should_exit = True
        cls.thread.join(timeout=3)

    def test_system_hardware_endpoint(self) -> None:
        st, data = _req("/api/system")
        self.assertEqual(st, 200)
        engine_ids = [e["id"] for e in data["engines"]]
        self.assertIn("preview", engine_ids)
        self.assertIn("ltx_mps", engine_ids)
        self.assertIn("wan_mps", engine_ids)
        self.assertIn("comfyui", engine_ids)

    def test_prompt_enrichment_with_elements_and_camera(self) -> None:
        enriched = build_enriched_prompt(
            "@Hero walking across neon bridge",
            {"preset": "dolly_in", "pan": 0.5, "tilt": 0.0, "zoom": 0.4, "roll": 0.0},
            [{"handle": "Hero", "name": "Mira", "description": "silver bob haircut, olive jacket"}],
        )
        self.assertIn("Mira (silver bob haircut, olive jacket)", enriched)
        self.assertIn("dolly in", enriched)
        self.assertIn("pan right", enriched)

    def test_aspect_ratio_dimensions_divisible_by_16(self) -> None:
        for ar in ("16:9", "9:16", "1:1", "2.39:1"):
            w, h = resolve_dimensions(ar, "720p")
            self.assertEqual(w % 16, 0)
            self.assertEqual(h % 16, 0)

    def test_security_rejects_invalid_upload_and_path_traversal(self) -> None:
        body, hdrs = _multipart_file("file", "evil.png", b"not-a-real-image")
        st, _ = _req("/api/projects/proj_default/uploads", "POST", body, hdrs)
        self.assertEqual(st, 400)

        with self.assertRaises(Exception):
            _sanitize_media_relpath("../../etc/passwd")

    def test_full_end_to_end_generation_and_export(self) -> None:
        # Create project
        st, proj = _req(
            "/api/projects",
            "POST",
            json.dumps({"name": "Test Mini Film"}).encode(),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(st, 200)
        pid = proj["id"]

        # Upload a real PNG keyframe
        buf = io.BytesIO()
        Image.new("RGB", (128, 72), (40, 60, 90)).save(buf, format="PNG")
        body, hdrs = _multipart_file("file", "start.png", buf.getvalue())
        st, up = _req(f"/api/projects/{pid}/uploads", "POST", body, hdrs)
        self.assertEqual(st, 200)
        start_path = up["path"]

        # Create @Element with reference image
        body, hdrs = _multipart_file(
            "image",
            "kaito.png",
            buf.getvalue(),
            {"name": "Kaito", "category": "character", "description": "cyberpunk courier"},
        )
        st, el = _req(f"/api/projects/{pid}/elements", "POST", body, hdrs)
        self.assertEqual(st, 200)

        # Generate shot
        gen_body = json.dumps(
            {
                "mode": "i2v",
                "prompt": f"@{el['handle']} running through mist",
                "engine": "preview",
                "aspect_ratio": "16:9",
                "resolution": "480p",
                "duration": 2.0,
                "start_frame_path": start_path,
                "element_ids": [el["id"]],
                "camera": {"preset": "pan_right", "pan": 0.6, "tilt": 0.0, "zoom": 0.1, "roll": 0.0},
            }
        ).encode()
        st, clip = _req(f"/api/projects/{pid}/generate", "POST", gen_body, {"Content-Type": "application/json"})
        self.assertEqual(st, 200)
        cid = clip["id"]

        # Poll until done
        final = None
        for _ in range(40):
            time.sleep(0.25)
            _, c = _req(f"/api/clips/{cid}")
            if c["status"] in ("completed", "failed"):
                final = c
                break
        self.assertIsNotNone(final)
        self.assertEqual(final["status"], "completed", final.get("error"))

        # Add to timeline & export
        st, _ = _req(
            f"/api/projects/{pid}/timeline",
            "POST",
            json.dumps({"clip_id": cid, "transition": "crossfade"}).encode(),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(st, 200)

        st, exp = _req(f"/api/projects/{pid}/export", "POST")
        self.assertEqual(st, 200)
        self.assertTrue(exp["url"].startswith("/media/exports/"))


if __name__ == "__main__":
    unittest.main()
