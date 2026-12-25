"""Almacenamiento persistente en JSON de sesiones locales."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import SESSIONS_DIR, ensure_runtime_dirs


def _session_path(session_id: str) -> Path:
    safe_id = Path(session_id).name
    return SESSIONS_DIR / f"{safe_id}.json"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_session(data: dict[str, Any]) -> dict[str, Any]:
    ensure_runtime_dirs()
    session_id = uuid.uuid4().hex[:12]
    record: dict[str, Any] = {
        "id": session_id,
        "name": data["name"],
        "mode": data.get("mode", "local_fits"),
        "status": "CREATED",
        "fits_dir": data.get("fits_dir", ""),
        "colab_output_dir": data.get("colab_output_dir", ""),
        "output_dir": data.get("output_dir", ""),
        "planet_name": data.get("planet_name", ""),
        "observation_date": data.get("observation_date", ""),
        "telescope": data.get("telescope", "MicroObservatory"),
        "primary_obscode": data.get("primary_obscode", ""),
        "secondary_obscodes": data.get("secondary_obscodes", ""),
        "planetary_params": data.get("planetary_params", {}),
        "target_coords": data.get("target_coords"),
        "comp_coords": data.get("comp_coords", []),
        "inits_file_path": data.get("inits_file_path"),
        "outputs": data.get("outputs", {}),
        "review": None,
        "submissions": [],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    save_session(record)
    return record


def save_session(record: dict[str, Any]) -> dict[str, Any]:
    ensure_runtime_dirs()
    record["updated_at"] = now_iso()
    path = _session_path(record["id"])
    with path.open("w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2, ensure_ascii=False)
    return record


def get_session(session_id: str) -> dict[str, Any]:
    path = _session_path(session_id)
    if not path.is_file():
        raise FileNotFoundError(f"Sesión no encontrada: {session_id}")
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def list_sessions() -> list[dict[str, Any]]:
    ensure_runtime_dirs()
    items: list[dict[str, Any]] = []
    for path in sorted(SESSIONS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            with path.open("r", encoding="utf-8") as fh:
                items.append(json.load(fh))
        except (OSError, json.JSONDecodeError):
            continue
    return items


def delete_session(session_id: str) -> bool:
    path = _session_path(session_id)
    if path.is_file():
        path.unlink()
        return True
    return False
