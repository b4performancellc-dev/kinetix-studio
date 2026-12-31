"""
SQLite persistence layer for Kinetix Studio.
Stores projects, reusable @Elements (characters/objects/environments),
generated video clips, and multi-shot storyboard timeline items.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

DATA_DIR = Path(__file__).resolve().parent / "data"
MEDIA_DIR = DATA_DIR / "media"
UPLOADS_DIR = MEDIA_DIR / "uploads"
RENDERS_DIR = MEDIA_DIR / "renders"
EXPORTS_DIR = MEDIA_DIR / "exports"
DB_PATH = DATA_DIR / "kinetix.db"


def ensure_dirs() -> None:
    for d in (DATA_DIR, MEDIA_DIR, UPLOADS_DIR, RENDERS_DIR, EXPORTS_DIR):
        d.mkdir(parents=True, exist_ok=True)


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    ensure_dirs()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                aspect_ratio TEXT NOT NULL DEFAULT '16:9',
                fps INTEGER NOT NULL DEFAULT 24,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS elements (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                handle TEXT NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'character',
                description TEXT NOT NULL DEFAULT '',
                image_path TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS clips (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                title TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 't2v',
                prompt TEXT NOT NULL,
                negative_prompt TEXT NOT NULL DEFAULT '',
                engine TEXT NOT NULL DEFAULT 'preview',
                model_id TEXT NOT NULL DEFAULT 'preview-cinema',
                aspect_ratio TEXT NOT NULL DEFAULT '16:9',
                resolution TEXT NOT NULL DEFAULT '720p',
                duration REAL NOT NULL DEFAULT 5.0,
                fps INTEGER NOT NULL DEFAULT 24,
                seed INTEGER NOT NULL DEFAULT 42,
                camera_json TEXT NOT NULL DEFAULT '{}',
                element_ids_json TEXT NOT NULL DEFAULT '[]',
                start_frame_path TEXT NOT NULL DEFAULT '',
                end_frame_path TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'queued',
                progress INTEGER NOT NULL DEFAULT 0,
                status_message TEXT NOT NULL DEFAULT '',
                output_path TEXT NOT NULL DEFAULT '',
                thumbnail_path TEXT NOT NULL DEFAULT '',
                output_type TEXT NOT NULL DEFAULT 'webp',
                error TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS timeline_shots (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                clip_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                trim_duration REAL NOT NULL DEFAULT 5.0,
                transition TEXT NOT NULL DEFAULT 'cut',
                notes TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
                FOREIGN KEY (clip_id) REFERENCES clips(id) ON DELETE CASCADE
            );
            """
        )

        # Ensure at least one default project exists
        row = conn.execute("SELECT id FROM projects LIMIT 1").fetchone()
        if not row:
            now = time.time()
            pid = "proj_default"
            conn.execute(
                """
                INSERT INTO projects (id, name, description, aspect_ratio, fps, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    "Untitled Cinema Reel",
                    "Local zero-cost Apple Silicon AI video project.",
                    "16:9",
                    24,
                    now,
                    now,
                ),
            )


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def row_to_clip(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["camera"] = json.loads(d.pop("camera_json", "{}") or "{}")
    d["element_ids"] = json.loads(d.pop("element_ids_json", "[]") or "[]")
    return d
