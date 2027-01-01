"""Endpoints REST para la Base de Datos de Observaciones (Historial, anti-repetición y CSV)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response

from backend.config import get_observations_db_config, update_env_values
from backend.models.schemas import (
    ObservationCreateRequest,
    ObservationUpdateRequest,
    ObservationsConfigUpdateRequest,
)
from backend.services.exotic_runner import locate_exotic_outputs
from backend.services.nasa_archive import lookup_science_profile
from backend.services.observations_db import (
    check_duplicates,
    create_observation,
    delete_observation,
    export_observations_csv,
    get_observation,
    get_observations_summary,
    import_observations_csv,
    list_observations,
    sync_all_sessions_to_db,
    update_observation,
)
from backend.services.review_service import build_science_comparison, parse_aavso_report

ALLOWED_OBS_ASSET_KEYS = {"lightcurve_png", "fov_png", "triangle_png", "aavso_txt"}


def _resolve_observation_outputs(obs: dict) -> dict[str, str | None]:
    outputs: dict[str, str | None] = {
        "lightcurve_png": obs.get("lightcurve_png") or None,
        "fov_png": obs.get("fov_png") or None,
        "triangle_png": obs.get("triangle_png") or None,
        "aavso_txt": obs.get("aavso_report_file") or None,
    }
    out_dir = (obs.get("output_dir") or "").strip()
    if out_dir and Path(out_dir).is_dir():
        if not all(outputs.get(k) and Path(str(outputs[k])).is_file() for k in ALLOWED_OBS_ASSET_KEYS):
            located = locate_exotic_outputs(out_dir)
            for k in ALLOWED_OBS_ASSET_KEYS:
                if not (outputs.get(k) and Path(str(outputs[k])).is_file()) and located.get(k):
                    outputs[k] = located[k]
    return outputs


def _resolve_observation_planetary_params(obs: dict) -> dict:
    raw = (obs.get("planetary_params_json") or "").strip()
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    inits_path = (obs.get("inits_json_path") or "").strip()
    if not inits_path and obs.get("output_dir"):
        cand = Path(obs["output_dir"]) / "inits.json"
        if cand.is_file():
            inits_path = str(cand)
    if inits_path and Path(inits_path).is_file():
        try:
            inits = json.loads(Path(inits_path).read_text(encoding="utf-8"))
            if isinstance(inits, dict) and isinstance(inits.get("planetary_parameters"), dict):
                return inits["planetary_parameters"]
        except Exception:
            pass
    return {}

router = APIRouter(prefix="/api/observations", tags=["observations"])


@router.get("/config")
def api_get_observations_config():
    cfg = get_observations_db_config()
    return {
        "db_path": cfg["db_path"],
        "is_custom_path": cfg["is_custom_path"],
        "webhook_url": cfg["webhook_url"],
        "webhook_enabled": cfg["webhook_enabled"],
        "webhook_secret_configured": bool(cfg["webhook_secret"]),
    }


@router.put("/config")
def api_update_observations_config(body: ObservationsConfigUpdateRequest):
    updates: dict[str, str] = {}
    if body.observations_db_path is not None:
        updates["OBSERVATIONS_DB_PATH"] = body.observations_db_path.strip()
    if body.observations_webhook_url is not None:
        updates["OBSERVATIONS_WEBHOOK_URL"] = body.observations_webhook_url.strip()
    if body.observations_webhook_secret is not None:
        updates["OBSERVATIONS_WEBHOOK_SECRET"] = body.observations_webhook_secret.strip()
    if updates:
        update_env_values(updates)
    return {"ok": True, "config": api_get_observations_config()}


@router.get("")
def api_list_observations(
    q: str = Query(""),
    star: str = Query(""),
    planet: str = Query(""),
    status: str = Query(""),
    telescope: str = Query(""),
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
):
    return list_observations(
        q=q,
        star=star,
        planet=planet,
        status=status,
        telescope=telescope,
        limit=limit,
        offset=offset,
    )


@router.get("/summary")
def api_observations_summary():
    return get_observations_summary()


@router.get("/check")
def api_check_duplicates(
    planet: str = Query(..., min_length=1),
    date: str = Query(""),
):
    return check_duplicates(planet=planet, obs_date=date)


@router.post("")
def api_create_observation(body: ObservationCreateRequest):
    try:
        obs = create_observation(body.model_dump(), event_type="observation.created")
        return {"ok": True, "observation": obs}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/{obs_id}")
def api_update_observation(obs_id: int, body: ObservationUpdateRequest):
    try:
        obs = update_observation(obs_id, body.model_dump(exclude_none=True))
        return {"ok": True, "observation": obs}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/{obs_id}")
def api_delete_observation(obs_id: int):
    if not delete_observation(obs_id):
        raise HTTPException(status_code=404, detail="Observación no encontrada.")
    return {"ok": True, "deleted": True, "id": obs_id}


@router.post("/sync-sessions")
def api_sync_sessions_to_db():
    return sync_all_sessions_to_db()


@router.post("/import-csv")
async def api_import_observations_csv(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Debes subir un archivo .csv válido.")
    raw = await file.read()
    text = raw.decode("utf-8", errors="replace")
    return import_observations_csv(text)


@router.get("/export.csv")
def api_export_observations_csv(q: str = Query(""), status: str = Query("")):
    csv_text = export_observations_csv(q=q, status=status)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="exowatch_observations.csv"'},
    )


@router.get("/{obs_id}/results")
def api_get_observation_results(obs_id: int):
    obs = get_observation(obs_id)
    if not obs:
        raise HTTPException(status_code=404, detail="Observación no encontrada en el historial.")

    outputs = _resolve_observation_outputs(obs)
    p_params = _resolve_observation_planetary_params(obs)
    report = None
    aavso_txt = outputs.get("aavso_txt")
    if aavso_txt and Path(aavso_txt).is_file():
        try:
            report = parse_aavso_report(aavso_txt, planetary_params=p_params)
        except Exception as exc:
            report = {"error": str(exc)}

    available_assets = {
        key: bool(path and Path(path).is_file()) for key, path in outputs.items() if key in ALLOWED_OBS_ASSET_KEYS
    }
    pseudo_session = {
        "id": obs.get("session_id") or f"history-{obs_id}",
        "obs_id": obs_id,
        "name": f"{obs.get('planet_name', '')} ({obs.get('observation_date', '')})",
        "planet_name": obs.get("planet_name", ""),
        "observation_date": obs.get("observation_date", ""),
        "telescope": obs.get("telescope", ""),
        "primary_obscode": obs.get("primary_obscode", ""),
        "status": obs.get("status", "PENDING_REVIEW"),
        "output_dir": obs.get("output_dir", ""),
        "planetary_params": p_params,
        "outputs": outputs,
        "review": {
            "decision": "APPROVED" if obs.get("status") in {"APPROVED", "SUBMITTED"} else ("REJECTED" if obs.get("status") == "REJECTED" else ""),
            "reviewer_name": obs.get("reviewer_name", ""),
            "notes": obs.get("review_notes", ""),
            "reviewed_at": obs.get("reviewed_at", ""),
            "checklist": {},
        },
        "read_only": True,
    }
    return {
        "observation": obs,
        "session": pseudo_session,
        "outputs": outputs,
        "available_assets": available_assets,
        "report": report,
        "read_only": True,
    }


@router.get("/{obs_id}/asset")
def api_get_observation_asset(obs_id: int, key: str = Query(...)):
    if key not in ALLOWED_OBS_ASSET_KEYS:
        raise HTTPException(status_code=400, detail=f"Recurso inválido: {key}")
    obs = get_observation(obs_id)
    if not obs:
        raise HTTPException(status_code=404, detail="Observación no encontrada en el historial.")
    outputs = _resolve_observation_outputs(obs)
    path_str = outputs.get(key)
    if not path_str or not Path(path_str).is_file():
        raise HTTPException(status_code=404, detail=f"No existe el archivo '{key}' para esta observación.")
    return FileResponse(path_str)


@router.get("/{obs_id}/science-profile")
def api_get_observation_science_profile(obs_id: int, refresh: bool = Query(False)):
    obs = get_observation(obs_id)
    if not obs:
        raise HTTPException(status_code=404, detail="Observación no encontrada en el historial.")

    p_params = _resolve_observation_planetary_params(obs)
    planet_name = (obs.get("planet_name") or p_params.get("Planet Name") or "").strip()
    if not planet_name:
        raise HTTPException(status_code=400, detail="Esta observación no tiene nombre de exoplaneta.")

    try:
        profile = lookup_science_profile(planet_name, use_cache=not refresh)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error consultando NASA Exoplanet Archive: {exc}")

    outputs = _resolve_observation_outputs(obs)
    report = None
    aavso_txt = outputs.get("aavso_txt")
    if aavso_txt and Path(aavso_txt).is_file():
        try:
            report = parse_aavso_report(aavso_txt, planetary_params=p_params or profile.get("planetary_parameters"))
        except Exception:
            report = None

    comparison = build_science_comparison(report, profile)
    return {
        "ok": True,
        "observation_id": obs_id,
        "planet_name": profile["planet_name"],
        "profile": profile,
        "has_observation": bool(report and not report.get("error")),
        "comparison": comparison,
        "read_only": True,
    }
