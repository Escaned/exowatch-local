"""Endpoints REST para la Base de Datos de Observaciones (Historial, anti-repetición y CSV)."""

from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response

from backend.config import get_observations_db_config, update_env_values
from backend.models.schemas import (
    ObservationCreateRequest,
    ObservationUpdateRequest,
    ObservationsConfigUpdateRequest,
)
from backend.services.observations_db import (
    check_duplicates,
    create_observation,
    delete_observation,
    export_observations_csv,
    get_observations_summary,
    import_observations_csv,
    list_observations,
    sync_all_sessions_to_db,
    update_observation,
)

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
