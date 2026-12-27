"""Endpoints de cartas de referencia, generación de inits.json y ejecución EXOTIC."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from backend.models.schemas import SaveStarsRequest
from backend.services.charts_service import fetch_reference_charts
from backend.services.exotic_runner import (
    build_inits_payload,
    cancel_exotic_job,
    get_job_status,
    locate_exotic_outputs,
    start_exotic_job,
    write_inits_file,
)
from backend.services.fits_service import get_fits_geometry, list_fits_files
from backend.services.session_store import get_session, save_session

router = APIRouter(prefix="/api", tags=["reduction"])


@router.get("/sessions/{session_id}/charts")
def api_get_reference_charts(
    session_id: str,
    star_name: str = Query(..., min_length=1),
    planet_name: str = Query(""),
    ra_deg: float | None = Query(None),
    dec_deg: float | None = Query(None),
    telescope: str | None = Query(None),
):
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    chosen_telescope = telescope or session.get("telescope", "MicroObservatory")
    resolved_star = star_name.strip()
    resolved_planet = (planet_name or session.get("planet_name", "")).strip()

    # Si falta RA/Dec o parámetros del planeta, consultarlos automáticamente en NASA Exoplanet Archive
    p_params = session.get("planetary_params") or {}
    if (ra_deg is None or dec_deg is None) and not p_params.get("Target Star RA"):
        from backend.services.nasa_archive import lookup_planet_parameters

        candidates = []
        if resolved_planet:
            candidates.append(resolved_planet)
        if resolved_star and resolved_star not in candidates:
            candidates.append(resolved_star)
            if not resolved_star.lower().endswith(" b"):
                candidates.append(f"{resolved_star} b")

        for cand in candidates:
            try:
                found = lookup_planet_parameters(cand)
                p_params = found["planetary_parameters"]
                session["planetary_params"] = p_params
                session["planet_name"] = found["planet_name"]
                save_session(session)
                resolved_planet = found["planet_name"]
                resolved_star = found["host_star"]
                ra_deg = found["ra_deg"]
                dec_deg = found["dec_deg"]
                break
            except Exception:
                continue

    # Si el frontend no envió ra_deg/dec_deg, recuperarlos de planetary_params guardados en la sesión
    if (ra_deg is None or dec_deg is None) and p_params:
        raw_ra = p_params.get("Target Star RA")
        raw_dec = p_params.get("Target Star Dec")

        def _parse_coord(val, unit: str) -> float | None:
            if val is None or val == "":
                return None
            try:
                return float(val)
            except (TypeError, ValueError):
                try:
                    from astropy.coordinates import Angle  # type: ignore

                    return float(Angle(str(val), unit=unit).degree)
                except Exception:
                    return None

        if ra_deg is None:
            ra_deg = _parse_coord(raw_ra, "hourangle")
        if dec_deg is None:
            dec_deg = _parse_coord(raw_dec, "degree")
        if p_params.get("Host Star Name"):
            resolved_star = p_params["Host Star Name"]

    # Evitar enviar el nombre con la letra del planeta ('WASP-12 b') a AAVSO VSP
    import re as _re

    resolved_star = _re.sub(r"\s+[b-z]$", "", resolved_star, flags=_re.IGNORECASE).strip()

    geometry = None
    if session.get("fits_dir"):
        try:
            listing = list_fits_files(session["fits_dir"])
            if listing["first_image"]:
                geometry = get_fits_geometry(listing["first_image"], telescope=chosen_telescope)
        except Exception:
            geometry = None

    charts = fetch_reference_charts(
        telescope=chosen_telescope,
        star_target=resolved_star,
        planet_name=resolved_planet,
        ra_deg=ra_deg,
        dec_deg=dec_deg,
        geometry=geometry,
    )
    charts["resolved_star"] = resolved_star
    charts["resolved_planet"] = resolved_planet
    charts["ra_deg"] = ra_deg
    charts["dec_deg"] = dec_deg
    charts["planetary_parameters"] = p_params or None
    return charts


@router.post("/sessions/{session_id}/inits")
def api_save_stars_and_inits(session_id: str, body: SaveStarsRequest):
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if not session.get("fits_dir"):
        raise HTTPException(status_code=400, detail="Esta sesión no tiene carpeta FITS.")

    listing = list_fits_files(session["fits_dir"])
    if not listing["first_image"]:
        raise HTTPException(status_code=400, detail="No hay imágenes FITS activas en la sesión.")

    output_dir = session.get("output_dir") or str(Path(session["fits_dir"]).parent / f"{Path(session['fits_dir']).name}_output")
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    obs_date = body.observation_date
    filter_name = body.filter_name
    if not obs_date:
        try:
            geom = get_fits_geometry(listing["first_image"], telescope=body.telescope)
            obs_date = geom.get("obs_date", "")
            if not filter_name:
                filter_name = geom.get("filter", "CV")
        except Exception:
            pass

    planetary_params = body.planetary_params or session.get("planetary_params") or {}
    payload = build_inits_payload(
        fits_dir=session["fits_dir"],
        output_dir=output_dir,
        first_image=listing["first_image"],
        target_coords=body.target_coords,
        comp_coords=body.comp_coords,
        planetary_params=planetary_params,
        observation_date=obs_date,
        primary_obscode=body.primary_obscode or session.get("primary_obscode", ""),
        secondary_obscodes=body.secondary_obscodes or session.get("secondary_obscodes", ""),
        telescope=body.telescope,
        pixel_scale_arcsec=body.pixel_scale_arcsec,
        filter_name=filter_name,
    )

    inits_path = Path(output_dir) / "inits.json"
    write_inits_file(payload, inits_path)

    session["target_coords"] = body.target_coords
    session["comp_coords"] = body.comp_coords
    session["planetary_params"] = planetary_params
    session["telescope"] = body.telescope
    session["planet_name"] = planetary_params.get("Planet Name") or session.get("planet_name", "")
    session["primary_obscode"] = body.primary_obscode or session.get("primary_obscode", "")
    session["secondary_obscodes"] = body.secondary_obscodes or session.get("secondary_obscodes", "")
    session["output_dir"] = str(output_dir)
    session["inits_file_path"] = str(inits_path)
    session["status"] = "READY"
    save_session(session)

    return {"inits_file_path": str(inits_path), "inits": payload, "session": session}


@router.post("/sessions/{session_id}/run")
def api_run_exotic(session_id: str):
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    inits_path = session.get("inits_file_path")
    if not inits_path or not Path(inits_path).is_file():
        raise HTTPException(status_code=400, detail="Primero debes guardar las estrellas y generar inits.json.")

    if session.get("fits_dir"):
        listing = list_fits_files(session["fits_dir"])
        if listing["total_active"] < 5:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Solo hay {listing['total_active']} imagen(es) FITS activa(s) "
                    f"({listing['total_removed']} en 'Bad Images'). "
                    "Restaura las imágenes buenas antes de ejecutar EXOTIC (mínimo 5 para iniciar; ideal >20)."
                ),
            )

    output_dir = session["output_dir"]
    session["status"] = "RUNNING"
    save_session(session)

    def _on_complete(ok: bool, outputs, error_msg):
        try:
            current = get_session(session_id)
            if ok and outputs:
                current["outputs"] = outputs
                current["status"] = "PENDING_REVIEW"
            else:
                current["status"] = "ERROR"
                current["last_error"] = error_msg
            save_session(current)
        except Exception:
            pass

    try:
        status = start_exotic_job(session_id, inits_path, output_dir, on_complete=_on_complete)
        return {"job": status}
    except RuntimeError as exc:
        session["status"] = "READY"
        save_session(session)
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/sessions/{session_id}/run/status")
def api_get_run_status(session_id: str):
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    job = get_job_status(session_id)
    if job["status"] == "IDLE" and session.get("output_dir"):
        found = locate_exotic_outputs(session["output_dir"])
        if any(found.values()) and not session.get("outputs"):
            session["outputs"] = found
        # Si el servidor se reinició mientras estaba en RUNNING, restaurar estado coherente
        if session.get("status") == "RUNNING":
            has_core = bool(found.get("aavso_txt") or found.get("lightcurve_png"))
            session["status"] = "PENDING_REVIEW" if has_core else "READY"
            save_session(session)
        # Recuperar últimos logs guardados en disco si existen
        log_path = Path(session["output_dir"]) / "exotic_run.log"
        if not job["logs"] and log_path.is_file():
            try:
                job["logs"] = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-500:]
            except Exception:
                pass
    return {"job": job, "session_status": session["status"], "outputs": session.get("outputs", {})}


@router.post("/sessions/{session_id}/run/cancel")
def api_cancel_run(session_id: str):
    cancelled = cancel_exotic_job(session_id)
    return {"cancelled": cancelled}
