"""
Kinetix Studio — Local Zero-Cost AI Video Studio for Apple Silicon.
FastAPI backend serving project management, @Element consistency library,
keyframe uploads, pluggable video generation engines, and multi-shot timeline export.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .database import (
    MEDIA_DIR,
    UPLOADS_DIR,
    ensure_dirs,
    get_conn,
    init_db,
    new_id,
    row_to_clip,
)
from .engines import detect_hardware, export_storyboard, run_generation_job

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
EXECUTOR = ThreadPoolExecutor(max_workers=2)

app = FastAPI(
    title="Kinetix Studio",
    description="Zero-cost local AI Video Studio for Apple Silicon (Wan 2.1, LTX-Video, ComfyUI).",
    version="1.0.0",
)

from io import BytesIO
from PIL import Image

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB safety cap
LOCAL_ORIGINS = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "http://127.0.0.1:8080",
    "http://localhost:8080",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=LOCAL_ORIGINS,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)


def _validate_image_bytes(content: bytes) -> None:
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds 25 MB local safety limit.")
    try:
        with Image.open(BytesIO(content)) as im:
            im.verify()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid image.") from exc


def _sanitize_media_relpath(rel_path: str) -> str:
    if not rel_path:
        return ""
    candidate = (MEDIA_DIR / rel_path).resolve()
    media_root = MEDIA_DIR.resolve()
    if media_root not in candidate.parents:
        raise HTTPException(status_code=400, detail="Invalid media path.")
    return candidate.relative_to(media_root).as_posix()


@app.on_event("startup")
def _startup() -> None:
    ensure_dirs()
    init_db()


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------

class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = ""
    aspect_ratio: str = "16:9"
    fps: int = 24


class CameraRig(BaseModel):
    preset: str = "dolly_in"
    pan: float = 0.0
    tilt: float = 0.0
    zoom: float = 0.25
    roll: float = 0.0


class GenerateRequest(BaseModel):
    title: str = ""
    mode: str = "t2v"  # t2v | i2v | keyframes
    prompt: str = Field(..., min_length=1, max_length=4000)
    negative_prompt: str = ""
    engine: str = "preview"
    model_id: str = "preview-cinema"
    aspect_ratio: str = "16:9"
    resolution: str = "720p"
    duration: float = 5.0
    fps: int = 24
    seed: int = 42
    camera: CameraRig = Field(default_factory=CameraRig)
    element_ids: list[str] = Field(default_factory=list)
    start_frame_path: str = ""
    end_frame_path: str = ""


class TimelineAddRequest(BaseModel):
    clip_id: str
    trim_duration: float | None = None
    transition: str = "cut"
    notes: str = ""


class TimelineUpdateRequest(BaseModel):
    trim_duration: float | None = None
    transition: str | None = None
    notes: str | None = None


class TimelineReorderRequest(BaseModel):
    shot_ids: list[str]


# ---------------------------------------------------------------------------
# System & Hardware
# ---------------------------------------------------------------------------

@app.get("/api/system")
def api_system() -> dict[str, Any]:
    return detect_hardware()


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

@app.get("/api/projects")
def list_projects() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
        return [dict(r) for r in rows]


@app.post("/api/projects")
def create_project(payload: ProjectCreate) -> dict[str, Any]:
    pid = new_id("proj")
    now = time.time()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO projects (id, name, description, aspect_ratio, fps, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (pid, payload.name.strip(), payload.description.strip(), payload.aspect_ratio, payload.fps, now, now),
        )
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return dict(row)


# ---------------------------------------------------------------------------
# Uploads (Start / End Keyframes)
# ---------------------------------------------------------------------------

@app.post("/api/projects/{project_id}/uploads")
async def upload_keyframe(project_id: str, file: UploadFile = File(...)) -> dict[str, str]:
    ensure_dirs()
    ext = Path(file.filename or "frame.png").suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        ext = ".png"
    content = await file.read()
    _validate_image_bytes(content)
    fname = f"{project_id}_{uuid.uuid4().hex[:10]}{ext}"
    dest = UPLOADS_DIR / fname
    dest.write_bytes(content)
    return {
        "path": f"uploads/{fname}",
        "url": f"/media/uploads/{fname}",
        "filename": file.filename or fname,
    }


# ---------------------------------------------------------------------------
# Elements (@Character / @Object / @Environment / @Style Consistency)
# ---------------------------------------------------------------------------

def _slug_handle(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "", raw.strip().replace(" ", "_"))
    return cleaned[:24] or f"Element_{uuid.uuid4().hex[:4]}"


@app.get("/api/projects/{project_id}/elements")
def list_elements(project_id: str) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM elements WHERE project_id = ? ORDER BY created_at DESC",
            (project_id,),
        ).fetchall()
        return [dict(r) for r in rows]


@app.post("/api/projects/{project_id}/elements")
async def create_element(
    project_id: str,
    name: str = Form(...),
    handle: str = Form(""),
    category: str = Form("character"),
    description: str = Form(""),
    image: UploadFile | None = File(None),
) -> dict[str, Any]:
    ensure_dirs()
    eid = new_id("el")
    clean_handle = _slug_handle(handle or name)
    image_rel = ""
    if image is not None and image.filename:
        ext = Path(image.filename).suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
        content = await image.read()
        _validate_image_bytes(content)
        fname = f"{eid}{ext}"
        (UPLOADS_DIR / fname).write_bytes(content)
        image_rel = f"uploads/{fname}"

    now = time.time()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO elements (id, project_id, handle, name, category, description, image_path, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (eid, project_id, clean_handle, name.strip(), category, description.strip(), image_rel, now),
        )
        row = conn.execute("SELECT * FROM elements WHERE id = ?", (eid,)).fetchone()
        return dict(row)


@app.delete("/api/elements/{element_id}")
def delete_element(element_id: str) -> dict[str, bool]:
    with get_conn() as conn:
        conn.execute("DELETE FROM elements WHERE id = ?", (element_id,))
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Video Generation & Clips Library
# ---------------------------------------------------------------------------

def _execute_clip_job(clip_id: str) -> None:
    def update_progress(pct: int, msg: str) -> None:
        with get_conn() as conn:
            conn.execute(
                "UPDATE clips SET status = 'running', progress = ?, status_message = ? WHERE id = ?",
                (pct, msg, clip_id),
            )

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            return
        job = row_to_clip(row)
        el_ids: list[str] = job.get("element_ids") or []
        elements: list[dict[str, Any]] = []
        if el_ids:
            placeholders = ",".join("?" for _ in el_ids)
            el_rows = conn.execute(
                f"SELECT * FROM elements WHERE id IN ({placeholders})",
                el_ids,
            ).fetchall()
            elements = [dict(r) for r in el_rows]

    try:
        update_progress(5, "Starting generation pipeline…")
        result = run_generation_job(job, elements, update_progress)
        with get_conn() as conn:
            conn.execute(
                """
                UPDATE clips
                SET status = 'completed',
                    progress = 100,
                    status_message = 'Ready',
                    output_path = ?,
                    thumbnail_path = ?,
                    output_type = ?,
                    error = ''
                WHERE id = ?
                """,
                (
                    result["output_path"],
                    result.get("thumbnail_path", ""),
                    result.get("output_type", "mp4"),
                    clip_id,
                ),
            )
    except Exception as exc:
        with get_conn() as conn:
            conn.execute(
                """
                UPDATE clips
                SET status = 'failed',
                    status_message = 'Generation failed',
                    error = ?
                WHERE id = ?
                """,
                (str(exc), clip_id),
            )


@app.post("/api/projects/{project_id}/generate")
def generate_clip(project_id: str, payload: GenerateRequest) -> dict[str, Any]:
    cid = new_id("clip")
    now = time.time()
    title = payload.title.strip() or (payload.prompt.strip()[:42] + ("…" if len(payload.prompt.strip()) > 42 else ""))

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO clips (
                id, project_id, title, mode, prompt, negative_prompt,
                engine, model_id, aspect_ratio, resolution, duration, fps, seed,
                camera_json, element_ids_json, start_frame_path, end_frame_path,
                status, progress, status_message, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 0, 'Queued', ?)
            """,
            (
                cid,
                project_id,
                title,
                payload.mode,
                payload.prompt.strip(),
                payload.negative_prompt.strip(),
                payload.engine,
                payload.model_id,
                payload.aspect_ratio,
                payload.resolution,
                payload.duration,
                payload.fps,
                payload.seed,
                json.dumps(payload.camera.model_dump()),
                json.dumps(payload.element_ids),
                _sanitize_media_relpath(payload.start_frame_path),
                _sanitize_media_relpath(payload.end_frame_path),
                now,
            ),
        )
        conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, project_id))
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (cid,)).fetchone()
        clip = row_to_clip(row)

    EXECUTOR.submit(_execute_clip_job, cid)
    return clip


@app.get("/api/projects/{project_id}/clips")
def list_clips(project_id: str) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM clips WHERE project_id = ? ORDER BY created_at DESC",
            (project_id,),
        ).fetchall()
        return [row_to_clip(r) for r in rows]


@app.get("/api/clips/{clip_id}")
def get_clip(clip_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        return row_to_clip(row)


@app.delete("/api/clips/{clip_id}")
def delete_clip(clip_id: str) -> dict[str, bool]:
    with get_conn() as conn:
        conn.execute("DELETE FROM clips WHERE id = ?", (clip_id,))
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Multi-Shot Storyboard Timeline & Export
# ---------------------------------------------------------------------------

@app.get("/api/projects/{project_id}/timeline")
def get_timeline(project_id: str) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT t.id, t.project_id, t.clip_id, t.position, t.trim_duration,
                   t.transition, t.notes, t.created_at,
                   c.title, c.prompt, c.output_path, c.thumbnail_path, c.output_type,
                   c.aspect_ratio, c.duration AS clip_duration, c.engine
            FROM timeline_shots t
            JOIN clips c ON c.id = t.clip_id
            WHERE t.project_id = ?
            ORDER BY t.position ASC, t.created_at ASC
            """,
            (project_id,),
        ).fetchall()
        return [dict(r) for r in rows]


@app.post("/api/projects/{project_id}/timeline")
def add_timeline_shot(project_id: str, payload: TimelineAddRequest) -> dict[str, Any]:
    sid = new_id("shot")
    now = time.time()
    with get_conn() as conn:
        clip = conn.execute("SELECT duration FROM clips WHERE id = ?", (payload.clip_id,)).fetchone()
        if not clip:
            raise HTTPException(status_code=404, detail="Clip not found")
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) AS p FROM timeline_shots WHERE project_id = ?",
            (project_id,),
        ).fetchone()["p"]
        trim = payload.trim_duration if payload.trim_duration is not None else float(clip["duration"])
        conn.execute(
            """
            INSERT INTO timeline_shots (id, project_id, clip_id, position, trim_duration, transition, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (sid, project_id, payload.clip_id, max_pos + 1, trim, payload.transition, payload.notes, now),
        )
    return {"id": sid, "position": max_pos + 1}


@app.patch("/api/timeline/{shot_id}")
def update_timeline_shot(shot_id: str, payload: TimelineUpdateRequest) -> dict[str, bool]:
    updates: list[str] = []
    values: list[Any] = []
    if payload.trim_duration is not None:
        updates.append("trim_duration = ?")
        values.append(payload.trim_duration)
    if payload.transition is not None:
        updates.append("transition = ?")
        values.append(payload.transition)
    if payload.notes is not None:
        updates.append("notes = ?")
        values.append(payload.notes)
    if updates:
        values.append(shot_id)
        with get_conn() as conn:
            conn.execute(f"UPDATE timeline_shots SET {', '.join(updates)} WHERE id = ?", values)
    return {"updated": True}


@app.post("/api/projects/{project_id}/timeline/reorder")
def reorder_timeline(project_id: str, payload: TimelineReorderRequest) -> dict[str, bool]:
    with get_conn() as conn:
        for idx, sid in enumerate(payload.shot_ids):
            conn.execute(
                "UPDATE timeline_shots SET position = ? WHERE id = ? AND project_id = ?",
                (idx, sid, project_id),
            )
    return {"reordered": True}


@app.delete("/api/timeline/{shot_id}")
def delete_timeline_shot(shot_id: str) -> dict[str, bool]:
    with get_conn() as conn:
        conn.execute("DELETE FROM timeline_shots WHERE id = ?", (shot_id,))
    return {"deleted": True}


@app.post("/api/projects/{project_id}/export")
def api_export_storyboard(project_id: str) -> dict[str, str]:
    shots = get_timeline(project_id)
    try:
        res = export_storyboard(project_id, shots)
        res["url"] = f"/media/{res['export_path']}"
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Static Media & Frontend Hosting
# ---------------------------------------------------------------------------

ensure_dirs()
app.mount("/media", StaticFiles(directory=str(MEDIA_DIR)), name="media")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
