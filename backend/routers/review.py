"""Endpoints de valoración humana y visualización de resultados antes del envío a AAVSO."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.models.schemas import ReviewDecisionRequest
from backend.services.certificate_service import generate_participation_certificate
from backend.services.exotic_runner import locate_exotic_outputs
from backend.services.nasa_archive import lookup_science_profile
from backend.services.review_service import (
    build_science_comparison,
    parse_aavso_report,
    record_review_decision,
)
from backend.services.session_store import get_session, save_session

router = APIRouter(prefix="/api", tags=["review"])

ALLOWED_ASSET_KEYS = {"lightcurve_png", "fov_png", "triangle_png", "aavso_txt"}


class CertificateRequest(BaseModel):
    observer_name: str = ""


@router.get("/sessions/{session_id}/results")
def api_get_results(session_id: str):
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    outputs = session.get("outputs") or {}
    if session.get("output_dir") and not any(outputs.values()):
        outputs = locate_exotic_outputs(session["output_dir"])
        session["outputs"] = outputs
        save_session(session)

    report = None
    aavso_txt = outputs.get("aavso_txt")
    if aavso_txt and Path(aavso_txt).is_file():
        try:
            report = parse_aavso_report(
                aavso_txt,
                planetary_params=session.get("planetary_params"),
            )
        except Exception as exc:
            report = {"error": str(exc)}

    available_assets = {
        key: bool(path and Path(path).is_file()) for key, path in outputs.items() if key in ALLOWED_ASSET_KEYS
    }

    return {
        "session": session,
        "outputs": outputs,
        "available_assets": available_assets,
        "report": report,
        "approval_required_for_aavso": True,
    }


@router.get("/sessions/{session_id}/results/asset")
def api_get_result_asset(session_id: str, key: str = Query(...)):
    if key not in ALLOWED_ASSET_KEYS:
        raise HTTPException(status_code=400, detail=f"Recurso inválido: {key}")
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    path_str = (session.get("outputs") or {}).get(key)
    if not path_str or not Path(path_str).is_file():
        raise HTTPException(status_code=404, detail=f"No existe el archivo para '{key}'.")
    return FileResponse(path_str)


@router.post("/sessions/{session_id}/review")
def api_submit_review(session_id: str, body: ReviewDecisionRequest):
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    updated = record_review_decision(
        session=session,
        decision=body.decision,
        reviewer_name=body.reviewer_name,
        notes=body.notes,
        checklist=body.checklist,
    )
    save_session(updated)
    # Registrar/actualizar automáticamente en la BD de observaciones (no bloquea si falla)
    try:
        from backend.services.observations_db import upsert_from_session

        report = None
        aavso_txt = (updated.get("outputs") or {}).get("aavso_txt")
        if aavso_txt and Path(aavso_txt).is_file():
            report = parse_aavso_report(aavso_txt, planetary_params=updated.get("planetary_params"))
        event_name = "observation.approved" if body.decision == "APPROVED" else "observation.rejected"
        upsert_from_session(updated, report=report, event_type=event_name)
    except Exception:
        pass
    return {
        "ok": True,
        "status": updated["status"],
        "review": updated["review"],
        "message": (
            "Resultado APROBADO. Ya puedes preparar o enviar la observación a AAVSO."
            if body.decision == "APPROVED"
            else "Resultado RECHAZADO. El envío a AAVSO permanece bloqueado."
        ),
    }


@router.post("/sessions/{session_id}/certificate")
def api_generate_certificate(session_id: str, body: CertificateRequest):
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    result = generate_participation_certificate(session, observer_name=body.observer_name)
    session["certificate"] = result
    save_session(session)
    return {"ok": True, "certificate": result}


@router.get("/sessions/{session_id}/certificate/download")
def api_download_certificate(session_id: str):
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    cert = session.get("certificate") or {}
    path_str = cert.get("certificate_path")
    if not path_str or not Path(path_str).is_file():
        cert = generate_participation_certificate(session)
        session["certificate"] = cert
        save_session(session)
        path_str = cert["certificate_path"]

    return FileResponse(path_str, media_type="image/png", filename=cert["certificate_name"])


@router.get("/sessions/{session_id}/science-profile")
def api_get_science_profile(session_id: str, refresh: bool = Query(False)):
    """Devuelve la ficha completa del exoplaneta, su estrella y la comparativa contra tu observación."""
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    outputs = session.get("outputs") or {}
    if session.get("output_dir") and not any(outputs.values()):
        outputs = locate_exotic_outputs(session["output_dir"])
        session["outputs"] = outputs
        save_session(session)

    report = None
    aavso_txt = outputs.get("aavso_txt")
    if aavso_txt and Path(aavso_txt).is_file():
        try:
            report = parse_aavso_report(
                aavso_txt,
                planetary_params=session.get("planetary_params"),
            )
        except Exception:
            report = None

    planet_query = (
        session.get("planet_name")
        or (session.get("planetary_params") or {}).get("Planet Name")
        or (report or {}).get("target_name")
        or ""
    ).strip()

    if not planet_query:
        raise HTTPException(
            status_code=400,
            detail="Esta sesión no tiene nombre de exoplaneta asociado para consultar NASA Exoplanet Archive.",
        )

    try:
        profile = lookup_science_profile(planet_query, use_cache=not refresh)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error consultando NASA Exoplanet Archive: {exc}")

    comparison = build_science_comparison(report, profile)

    return {
        "session_id": session_id,
        "planet_name": profile["planet_name"],
        "has_observation": report is not None,
        "profile": profile,
        "comparison": comparison,
        "quality_summary": (report or {}).get("quality_summary"),
    }
