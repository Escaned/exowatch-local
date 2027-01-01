"""Base de datos SQLite de observaciones (historial, anti-repetición, CSV y Webhook opcional).

Diseñada para funcionar de forma segura en carpetas sincronizadas (Google Drive / Movistar Cloud)
usando `PRAGMA journal_mode = DELETE`, `PRAGMA synchronous = FULL` y `PRAGMA busy_timeout = 5000`.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import re
import shutil
import sqlite3
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from backend.config import get_aavso_runtime_config, get_observations_db_config
from backend.services.session_store import list_sessions

_DB_LOCK = threading.Lock()
_LAST_BACKUP_DATE: dict[str, str] = {}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT UNIQUE,
    source TEXT NOT NULL DEFAULT 'exowatch',

    planet_name TEXT NOT NULL,
    planet_name_norm TEXT NOT NULL,
    star_name TEXT NOT NULL,
    star_name_norm TEXT NOT NULL,
    constellation TEXT DEFAULT '',

    observation_date TEXT NOT NULL,
    telescope TEXT DEFAULT '',
    filter_name TEXT DEFAULT '',
    observer_name TEXT DEFAULT '',
    primary_obscode TEXT DEFAULT '',

    status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    reviewer_name TEXT DEFAULT '',
    review_notes TEXT DEFAULT '',
    reviewed_at TEXT DEFAULT '',
    submitted_at TEXT DEFAULT '',
    aavso_channel TEXT DEFAULT '',

    point_count INTEGER,
    duration_hours REAL,
    robust_depth REAL,
    expected_depth REAL,
    mean_error REAL,
    rms_approx REAL,
    snr REAL,
    oc_minutes REAL,
    quality_level TEXT DEFAULT '',

    aavso_report_file TEXT DEFAULT '',
    output_dir TEXT DEFAULT '',

    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_obs_star_norm ON observations(star_name_norm);
CREATE INDEX IF NOT EXISTS idx_obs_planet_norm ON observations(planet_name_norm);
CREATE INDEX IF NOT EXISTS idx_obs_date ON observations(observation_date DESC);
CREATE INDEX IF NOT EXISTS idx_obs_status ON observations(status);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    observation_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    target_url TEXT NOT NULL,
    http_status INTEGER,
    ok INTEGER NOT NULL DEFAULT 0,
    error_message TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (observation_id) REFERENCES observations(id) ON DELETE CASCADE
);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def derive_star_name(planet_name: str, explicit_star: str = "") -> str:
    if explicit_star and explicit_star.strip():
        return explicit_star.strip()
    clean = re.sub(r"\s+", " ", (planet_name or "").strip())
    return re.sub(r"\s+[b-z]$", "", clean, flags=re.IGNORECASE).strip() or clean


def _get_db_path() -> Path:
    cfg = get_observations_db_config()
    path = Path(cfg["db_path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _backup_if_needed(db_path: Path, force: bool = False) -> None:
    if not db_path.is_file():
        return
    today = date.today().isoformat()
    key = str(db_path)
    if not force and _LAST_BACKUP_DATE.get(key) == today:
        return
    bak_path = db_path.with_suffix(db_path.suffix + ".bak")
    try:
        shutil.copy2(str(db_path), str(bak_path))
        _LAST_BACKUP_DATE[key] = today
    except Exception:
        pass


def _connect() -> sqlite3.Connection:
    db_path = _get_db_path()
    _backup_if_needed(db_path, force=False)
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    # Reglas seguras para carpetas sincronizadas (Google Drive / Movistar Cloud)
    conn.execute("PRAGMA journal_mode = DELETE;")
    conn.execute("PRAGMA synchronous = FULL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
    # Migración suave para columnas de telemetría atmosférica/horaria
    existing_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(observations);").fetchall()
    }
    for col_name, col_type in (
        ("obs_start_utc", "TEXT DEFAULT ''"),
        ("obs_end_utc", "TEXT DEFAULT ''"),
        ("min_alt_deg", "REAL"),
        ("max_airmass", "REAL"),
        ("lightcurve_png", "TEXT DEFAULT ''"),
        ("fov_png", "TEXT DEFAULT ''"),
        ("triangle_png", "TEXT DEFAULT ''"),
        ("inits_json_path", "TEXT DEFAULT ''"),
        ("planetary_params_json", "TEXT DEFAULT ''"),
    ):
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE observations ADD COLUMN {col_name} {col_type};")
    return conn


def init_db() -> str:
    with _DB_LOCK:
        conn = _connect()
        try:
            db_path = str(_get_db_path())
        finally:
            conn.close()
    return db_path


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def _dispatch_webhook_async(observation: dict[str, Any], event_type: str) -> None:
    cfg = get_observations_db_config()
    url = cfg.get("webhook_url", "")
    if not url:
        return
    secret = cfg.get("webhook_secret", "")
    obs_id = observation.get("id")
    if obs_id is None:
        return

    payload = {
        "event": event_type,
        "sent_at": _now_iso(),
        "observation": observation,
    }
    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if secret:
        sig = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
        headers["X-ExoWatch-Signature"] = f"sha256={sig}"

    def _send() -> None:
        status_code: int | None = None
        ok = 0
        err_msg = ""
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(url, content=body_bytes, headers=headers)
                status_code = resp.status_code
                ok = 1 if 200 <= resp.status_code < 300 else 0
                if not ok:
                    err_msg = resp.text[:300]
        except Exception as exc:
            err_msg = str(exc)[:300]

        with _DB_LOCK:
            conn = _connect()
            try:
                conn.execute(
                    """
                    INSERT INTO webhook_deliveries
                        (observation_id, event_type, target_url, http_status, ok, error_message, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (obs_id, event_type, url, status_code, ok, err_msg, _now_iso()),
                )
                conn.commit()
            finally:
                conn.close()

    threading.Thread(target=_send, daemon=True).start()


def create_observation(data: dict[str, Any], event_type: str | None = None) -> dict[str, Any]:
    planet_name = (data.get("planet_name") or "").strip()
    if not planet_name:
        raise ValueError("planet_name es obligatorio.")
    star_name = derive_star_name(planet_name, data.get("star_name", ""))
    now = _now_iso()
    aavso_cfg = get_aavso_runtime_config()

    record = {
        "session_id": data.get("session_id"),
        "source": data.get("source", "manual"),
        "planet_name": planet_name,
        "planet_name_norm": normalize_key(planet_name),
        "star_name": star_name,
        "star_name_norm": normalize_key(star_name),
        "constellation": (data.get("constellation") or "").strip(),
        "observation_date": (data.get("observation_date") or "").strip()[:10],
        "telescope": (data.get("telescope") or "").strip(),
        "filter_name": (data.get("filter_name") or "").strip(),
        "observer_name": (data.get("observer_name") or aavso_cfg.get("observer_name", "")).strip(),
        "primary_obscode": (data.get("primary_obscode") or aavso_cfg.get("primary_obscode", "")).strip(),
        "status": data.get("status", "SUBMITTED"),
        "reviewer_name": (data.get("reviewer_name") or "").strip(),
        "review_notes": (data.get("review_notes") or "").strip(),
        "reviewed_at": (data.get("reviewed_at") or "").strip(),
        "submitted_at": (data.get("submitted_at") or "").strip(),
        "aavso_channel": (data.get("aavso_channel") or "").strip(),
        "point_count": data.get("point_count"),
        "duration_hours": data.get("duration_hours"),
        "robust_depth": data.get("robust_depth"),
        "expected_depth": data.get("expected_depth"),
        "mean_error": data.get("mean_error"),
        "rms_approx": data.get("rms_approx"),
        "snr": data.get("snr"),
        "oc_minutes": data.get("oc_minutes"),
        "quality_level": (data.get("quality_level") or "").strip(),
        "aavso_report_file": (data.get("aavso_report_file") or "").strip(),
        "output_dir": (data.get("output_dir") or "").strip(),
        "created_at": now,
        "updated_at": now,
    }

    cols = list(record.keys())
    placeholders = ", ".join(["?"] * len(cols))
    with _DB_LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                f"INSERT INTO observations ({', '.join(cols)}) VALUES ({placeholders})",
                [record[c] for c in cols],
            )
            conn.commit()
            row = conn.execute("SELECT * FROM observations WHERE id = ?", (cur.lastrowid,)).fetchone()
            saved = _row_to_dict(row)
        finally:
            conn.close()

    if event_type:
        _dispatch_webhook_async(saved, event_type)
    return saved


def _extract_oc_from_comparison(report: dict[str, Any] | None, session: dict[str, Any]) -> float | None:
    if not report:
        return None
    p_params = session.get("planetary_params") or {}
    t0 = p_params.get("Published Mid-Transit Time (BJD-UTC)")
    per = p_params.get("Orbital Period (days)")
    pts = report.get("lightcurve_points") or []
    fit = (report.get("metrics") or {}).get("exotic_fit") or {}
    obs_tmid = fit.get("tmid")
    if obs_tmid is None and pts:
        low_n = max(1, len(pts) // 5)
        lowest = sorted(pts, key=lambda p: p["flux"])[:low_n]
        obs_tmid = sum(p["time"] for p in lowest) / len(lowest)
    try:
        if obs_tmid is not None and t0 is not None and per is not None and float(per) > 0:
            t0_f = float(t0)
            per_f = float(per)
            epoch = round((float(obs_tmid) - t0_f) / per_f)
            return round((float(obs_tmid) - (t0_f + epoch * per_f)) * 24.0 * 60.0, 1)
    except (TypeError, ValueError):
        pass
    return None


def upsert_from_session(
    session: dict[str, Any],
    report: dict[str, Any] | None = None,
    event_type: str | None = None,
    aavso_channel: str = "",
) -> dict[str, Any] | None:
    """Inserta o actualiza en SQLite la observación correspondiente a una sesión de ExoWatch Local."""
    sid = session.get("id")
    if not sid:
        return None

    p_params = session.get("planetary_params") or {}
    planet_name = (
        session.get("planet_name")
        or p_params.get("Planet Name")
        or (report or {}).get("target_name")
        or session.get("name")
        or ""
    ).strip()
    if not planet_name:
        return None

    star_name = derive_star_name(planet_name, p_params.get("Host Star Name", ""))
    obs_date = (session.get("observation_date") or "").strip()[:10]
    if not obs_date:
        # Usar fecha de creación de la sesión si aún no hay fecha de observación
        obs_date = str(session.get("created_at") or date.today().isoformat())[:10]

    review = session.get("review") or {}
    metrics = (report or {}).get("metrics") or {}
    quality = (report or {}).get("quality_summary") or {}
    aavso_cfg = get_aavso_runtime_config()

    submissions = session.get("submissions") or []
    submitted_at = ""
    channel = aavso_channel
    for sub in reversed(submissions):
        if sub.get("ok") and not sub.get("dry_run") and sub.get("mode") != "package_only":
            submitted_at = sub.get("timestamp", "")
            channel = channel or sub.get("mode", "")
            break

    status = session.get("status", "PENDING_REVIEW")
    if status not in {"APPROVED", "REJECTED", "SUBMITTED", "PENDING_REVIEW"}:
        status = "PENDING_REVIEW"

    # Buscar constelación cacheada si ya existe el perfil NASA de este planeta
    constellation = ""
    try:
        from backend.services.nasa_archive import _profile_cache_path

        cache_file = _profile_cache_path(planet_name)
        if cache_file.is_file():
            prof = json.loads(cache_file.read_text(encoding="utf-8"))
            constellation = (prof.get("star") or {}).get("constellation") or ""
    except Exception:
        pass

    # Localizar archivos clave de la carpeta _output para que el Historial sea autosuficiente
    outputs = dict(session.get("outputs") or {})
    output_dir = (session.get("output_dir") or "").strip()
    if output_dir and Path(output_dir).is_dir() and not any(outputs.get(k) for k in ("lightcurve_png", "fov_png", "triangle_png", "aavso_txt")):
        try:
            from backend.services.exotic_runner import locate_exotic_outputs

            outputs = {**locate_exotic_outputs(output_dir), **{k: v for k, v in outputs.items() if v}}
        except Exception:
            pass

    inits_path = (session.get("inits_json_path") or "").strip()
    if not inits_path and output_dir:
        cand_inits = Path(output_dir) / "inits.json"
        if cand_inits.is_file():
            inits_path = str(cand_inits)

    p_params_to_save = dict(p_params)
    if not p_params_to_save and inits_path and Path(inits_path).is_file():
        try:
            inits_data = json.loads(Path(inits_path).read_text(encoding="utf-8"))
            p_params_to_save = inits_data.get("planetary_parameters") or {}
        except Exception:
            pass

    now = _now_iso()
    values = {
        "source": session.get("mode", "exowatch") if session.get("mode") == "colab_import" else "exowatch",
        "planet_name": planet_name,
        "planet_name_norm": normalize_key(planet_name),
        "star_name": star_name,
        "star_name_norm": normalize_key(star_name),
        "constellation": constellation,
        "observation_date": obs_date,
        "telescope": (session.get("telescope") or "").strip(),
        "filter_name": ((report or {}).get("filter_name") or "").strip(),
        "observer_name": (review.get("reviewer_name") or aavso_cfg.get("observer_name", "")).strip(),
        "primary_obscode": (session.get("primary_obscode") or (report or {}).get("obscode") or aavso_cfg.get("primary_obscode", "")).strip(),
        "status": status,
        "reviewer_name": (review.get("reviewer_name") or "").strip(),
        "review_notes": (review.get("notes") or "").strip(),
        "reviewed_at": (review.get("reviewed_at") or "").strip(),
        "submitted_at": submitted_at,
        "aavso_channel": channel,
        "point_count": (report or {}).get("point_count"),
        "duration_hours": metrics.get("duration_hours"),
        "robust_depth": metrics.get("robust_depth"),
        "expected_depth": metrics.get("expected_depth"),
        "mean_error": metrics.get("mean_error"),
        "rms_approx": metrics.get("rms_approx"),
        "snr": metrics.get("snr_vs_rms") if metrics.get("snr_vs_rms") is not None else metrics.get("snr_per_point"),
        "oc_minutes": _extract_oc_from_comparison(report, session),
        "quality_level": (quality.get("level") or "").strip(),
        "aavso_report_file": (outputs.get("aavso_txt") or "").strip(),
        "output_dir": output_dir,
        "lightcurve_png": (outputs.get("lightcurve_png") or "").strip(),
        "fov_png": (outputs.get("fov_png") or "").strip(),
        "triangle_png": (outputs.get("triangle_png") or "").strip(),
        "inits_json_path": inits_path,
        "planetary_params_json": json.dumps(p_params_to_save, ensure_ascii=False) if p_params_to_save else "",
        "updated_at": now,
    }

    with _DB_LOCK:
        conn = _connect()
        try:
            existing = conn.execute("SELECT id FROM observations WHERE session_id = ?", (sid,)).fetchone()
            if existing:
                obs_id = existing["id"]
                set_clause = ", ".join(f"{k} = ?" for k in values.keys())
                conn.execute(
                    f"UPDATE observations SET {set_clause} WHERE id = ?",
                    [*values.values(), obs_id],
                )
            else:
                cols = ["session_id", "created_at", *values.keys()]
                placeholders = ", ".join(["?"] * len(cols))
                cur = conn.execute(
                    f"INSERT INTO observations ({', '.join(cols)}) VALUES ({placeholders})",
                    [sid, now, *values.values()],
                )
                obs_id = cur.lastrowid
            conn.commit()
            row = conn.execute("SELECT * FROM observations WHERE id = ?", (obs_id,)).fetchone()
            saved = _row_to_dict(row)
        finally:
            conn.close()

    if event_type:
        _dispatch_webhook_async(saved, event_type)
    return saved


def get_observation(obs_id: int) -> dict[str, Any] | None:
    """Devuelve una observación concreta por su id."""
    with _DB_LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM observations WHERE id = ?", (obs_id,)).fetchone()
            return _row_to_dict(row) if row else None
        finally:
            conn.close()


def cleanup_sessions_without_fits() -> list[dict[str, str]]:
    """Archiva en SQLite y elimina de Pantalla 1 las sesiones local_fits cuya carpeta FITS ya no existe.

    Salvaguarda: solo elimina la sesión si la carpeta padre de fits_dir SÍ existe
    (evita borrar sesiones si un disco externo o unidad en la nube no está montada).
    """
    from backend.services.exotic_runner import locate_exotic_outputs
    from backend.services.review_service import parse_aavso_report
    from backend.services.session_store import delete_session

    cleaned: list[dict[str, str]] = []
    for s in list_sessions():
        if s.get("mode") != "local_fits":
            continue
        fits_dir = (s.get("fits_dir") or "").strip()
        if not fits_dir:
            continue
        fp = Path(fits_dir)
        # Solo limpiar si el padre existe (disco montado) pero la carpeta FITS ya fue borrada
        if fp.is_dir() or not fp.parent.is_dir():
            continue

        # Sincronizar primero con SQLite antes de retirar la sesión de Pantalla 1
        report = None
        outputs = dict(s.get("outputs") or {})
        out_dir = (s.get("output_dir") or "").strip()
        if out_dir and Path(out_dir).is_dir() and not outputs.get("aavso_txt"):
            try:
                outputs = {**locate_exotic_outputs(out_dir), **{k: v for k, v in outputs.items() if v}}
                s["outputs"] = outputs
            except Exception:
                pass
        aavso_txt = outputs.get("aavso_txt")
        if aavso_txt and Path(aavso_txt).is_file():
            try:
                report = parse_aavso_report(aavso_txt, planetary_params=s.get("planetary_params"))
            except Exception:
                report = None

        saved = upsert_from_session(s, report=report)
        if saved is not None:
            sid = s.get("id", "")
            if sid and delete_session(sid):
                cleaned.append({"id": sid, "name": s.get("name", sid)})
    return cleaned


def list_observations(
    *,
    q: str = "",
    star: str = "",
    planet: str = "",
    status: str = "",
    telescope: str = "",
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []

    if q.strip():
        like = f"%{q.strip()}%"
        norm_like = f"%{normalize_key(q)}%"
        clauses.append(
            "(planet_name LIKE ? OR star_name LIKE ? OR constellation LIKE ? OR review_notes LIKE ? OR planet_name_norm LIKE ? OR star_name_norm LIKE ?)"
        )
        params.extend([like, like, like, like, norm_like, norm_like])
    if star.strip():
        clauses.append("star_name_norm = ?")
        params.append(normalize_key(star))
    if planet.strip():
        clauses.append("planet_name_norm = ?")
        params.append(normalize_key(planet))
    if status.strip():
        clauses.append("status = ?")
        params.append(status.strip().upper())
    if telescope.strip():
        clauses.append("telescope LIKE ?")
        params.append(f"%{telescope.strip()}%")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _DB_LOCK:
        conn = _connect()
        try:
            total = conn.execute(f"SELECT COUNT(*) FROM observations {where}", params).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM observations {where} ORDER BY observation_date DESC, id DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
            items = [_row_to_dict(r) for r in rows]
        finally:
            conn.close()
    return {"total": total, "observations": items}


def get_observations_summary() -> dict[str, Any]:
    with _DB_LOCK:
        conn = _connect()
        try:
            totals_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COUNT(DISTINCT star_name_norm) AS unique_stars,
                    COUNT(DISTINCT planet_name_norm) AS unique_planets,
                    SUM(CASE WHEN status = 'APPROVED' THEN 1 ELSE 0 END) AS approved_count,
                    SUM(CASE WHEN status = 'SUBMITTED' THEN 1 ELSE 0 END) AS submitted_count,
                    SUM(CASE WHEN status = 'REJECTED' THEN 1 ELSE 0 END) AS rejected_count
                FROM observations
                """
            ).fetchone()

            grouped_rows = conn.execute(
                """
                SELECT
                    star_name_norm,
                    MAX(star_name) AS star_name,
                    MAX(planet_name) AS planet_name,
                    MAX(constellation) AS constellation,
                    COUNT(*) AS total_obs,
                    SUM(CASE WHEN status = 'SUBMITTED' THEN 1 ELSE 0 END) AS submitted_obs,
                    SUM(CASE WHEN status = 'APPROVED' THEN 1 ELSE 0 END) AS approved_obs,
                    SUM(CASE WHEN status = 'REJECTED' THEN 1 ELSE 0 END) AS rejected_obs,
                    MIN(observation_date) AS first_date,
                    MAX(observation_date) AS last_date,
                    MAX(snr) AS best_snr
                FROM observations
                GROUP BY star_name_norm
                ORDER BY last_date DESC, total_obs DESC
                """
            ).fetchall()
        finally:
            conn.close()

    return {
        "db_path": str(_get_db_path()),
        "kpis": {
            "total": int(totals_row["total"] or 0),
            "unique_stars": int(totals_row["unique_stars"] or 0),
            "unique_planets": int(totals_row["unique_planets"] or 0),
            "approved": int(totals_row["approved_count"] or 0),
            "submitted": int(totals_row["submitted_count"] or 0),
            "rejected": int(totals_row["rejected_count"] or 0),
        },
        "by_star": [_row_to_dict(r) for r in grouped_rows],
    }


def check_duplicates(planet: str, obs_date: str = "") -> dict[str, Any]:
    """Comprueba cuántas veces se ha observado ya una estrella/exoplaneta y si repite fecha."""
    clean_planet = (planet or "").strip()
    if not clean_planet:
        return {"count": 0, "exact_date_match": False, "level": "none", "matches": []}

    star_name = derive_star_name(clean_planet)
    p_norm = normalize_key(clean_planet)
    s_norm = normalize_key(star_name)
    date_prefix = (obs_date or "").strip()[:10]

    with _DB_LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                """
                SELECT id, planet_name, star_name, observation_date, status, telescope, quality_level, snr
                FROM observations
                WHERE star_name_norm = ? OR planet_name_norm = ?
                ORDER BY observation_date DESC, id DESC
                """,
                (s_norm, p_norm),
            ).fetchall()
            matches = [_row_to_dict(r) for r in rows]
        finally:
            conn.close()

    exact_matches = [m for m in matches if date_prefix and m.get("observation_date") == date_prefix]
    submitted_count = sum(1 for m in matches if m.get("status") == "SUBMITTED")
    approved_count = sum(1 for m in matches if m.get("status") == "APPROVED")

    if exact_matches:
        level = "exact_duplicate"
    elif matches:
        level = "already_observed"
    else:
        level = "new_target"

    return {
        "planet_query": clean_planet,
        "star_name": star_name,
        "observation_date": date_prefix,
        "count": len(matches),
        "submitted_count": submitted_count,
        "approved_count": approved_count,
        "exact_date_match": bool(exact_matches),
        "exact_matches": exact_matches,
        "level": level,
        "matches": matches[:10],
    }


def update_observation(obs_id: int, updates: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "planet_name", "star_name", "observation_date", "telescope",
        "filter_name", "status", "review_notes", "aavso_channel",
    }
    patch = {k: v for k, v in updates.items() if k in allowed and v is not None}
    if "planet_name" in patch:
        patch["planet_name"] = patch["planet_name"].strip()
        patch["planet_name_norm"] = normalize_key(patch["planet_name"])
        if "star_name" not in patch:
            patch["star_name"] = derive_star_name(patch["planet_name"])
    if "star_name" in patch:
        patch["star_name"] = patch["star_name"].strip()
        patch["star_name_norm"] = normalize_key(patch["star_name"])
    if "observation_date" in patch:
        patch["observation_date"] = patch["observation_date"].strip()[:10]
    patch["updated_at"] = _now_iso()

    with _DB_LOCK:
        conn = _connect()
        try:
            existing = conn.execute("SELECT id FROM observations WHERE id = ?", (obs_id,)).fetchone()
            if not existing:
                raise FileNotFoundError(f"Observación no encontrada: {obs_id}")
            set_clause = ", ".join(f"{k} = ?" for k in patch.keys())
            conn.execute(f"UPDATE observations SET {set_clause} WHERE id = ?", [*patch.values(), obs_id])
            conn.commit()
            row = conn.execute("SELECT * FROM observations WHERE id = ?", (obs_id,)).fetchone()
            return _row_to_dict(row)
        finally:
            conn.close()


def delete_observation(obs_id: int) -> bool:
    with _DB_LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM observations WHERE id = ?", (obs_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def sync_all_sessions_to_db() -> dict[str, Any]:
    """Importa/actualiza en SQLite todas las sesiones existentes en data/sessions/."""
    from backend.services.review_service import parse_aavso_report

    _backup_if_needed(_get_db_path(), force=True)
    sessions = list_sessions()
    synced = 0
    errors: list[str] = []

    for s in sessions:
        report = None
        aavso_txt = (s.get("outputs") or {}).get("aavso_txt")
        if aavso_txt and Path(aavso_txt).is_file():
            try:
                report = parse_aavso_report(aavso_txt, planetary_params=s.get("planetary_params"))
            except Exception:
                report = None
        try:
            res = upsert_from_session(s, report=report)
            if res:
                synced += 1
        except Exception as exc:
            errors.append(f"{s.get('id')}: {exc}")

    return {"synced": synced, "total_sessions": len(sessions), "errors": errors}


def import_observations_csv(csv_text: str) -> dict[str, Any]:
    """Importa observaciones históricas desde un texto CSV."""
    _backup_if_needed(_get_db_path(), force=True)
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    imported = 0
    skipped = 0
    errors: list[str] = []

    for idx, row in enumerate(reader, start=2):
        # Normalizar nombres de columnas tolerando mayúsculas/alias
        norm_row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        planet = (
            norm_row.get("planet_name")
            or norm_row.get("planet")
            or norm_row.get("objeto")
            or norm_row.get("object")
            or ""
        )
        obs_date = (
            norm_row.get("observation_date")
            or norm_row.get("date")
            or norm_row.get("fecha")
            or ""
        )[:10]
        if not planet or not obs_date:
            skipped += 1
            continue

        status_raw = (norm_row.get("status") or norm_row.get("estado") or "SUBMITTED").upper()
        if status_raw not in {"PENDING_REVIEW", "APPROVED", "REJECTED", "SUBMITTED"}:
            status_raw = "SUBMITTED"

        def _opt_float(key: str) -> float | None:
            raw = norm_row.get(key, "")
            if not raw:
                return None
            try:
                return float(raw.replace(",", "."))
            except ValueError:
                return None

        try:
            create_observation({
                "source": "csv_import",
                "planet_name": planet,
                "star_name": norm_row.get("star_name") or norm_row.get("star") or "",
                "constellation": norm_row.get("constellation") or norm_row.get("constelacion") or "",
                "observation_date": obs_date,
                "telescope": norm_row.get("telescope") or norm_row.get("telescopio") or "MicroObservatory",
                "filter_name": norm_row.get("filter_name") or norm_row.get("filter") or norm_row.get("filtro") or "CV",
                "observer_name": norm_row.get("observer_name") or norm_row.get("observador") or "",
                "primary_obscode": norm_row.get("primary_obscode") or norm_row.get("obscode") or "",
                "status": status_raw,
                "review_notes": norm_row.get("review_notes") or norm_row.get("notes") or norm_row.get("notas") or "",
                "snr": _opt_float("snr"),
                "oc_minutes": _opt_float("oc_minutes"),
                "quality_level": norm_row.get("quality_level") or "",
            })
            imported += 1
        except Exception as exc:
            errors.append(f"Fila {idx}: {exc}")

    return {"imported": imported, "skipped": skipped, "errors": errors}


EXPORT_COLUMNS = [
    "id", "source", "planet_name", "star_name", "constellation",
    "observation_date", "telescope", "filter_name", "observer_name",
    "primary_obscode", "status", "quality_level", "point_count",
    "duration_hours", "robust_depth", "expected_depth", "mean_error",
    "rms_approx", "snr", "oc_minutes", "review_notes", "reviewed_at",
    "submitted_at", "aavso_channel",
]


def export_observations_csv(q: str = "", status: str = "") -> str:
    data = list_observations(q=q, status=status, limit=50000, offset=0)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for obs in data["observations"]:
        writer.writerow({k: obs.get(k, "") for k in EXPORT_COLUMNS})
    return buf.getvalue()
