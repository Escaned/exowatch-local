"""Endpoints de sesiones, carga/limpieza FITS e importación desde Google Colab."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response

from backend.config import get_aavso_runtime_config
from backend.models.schemas import CentroidRequest, CreateSessionRequest, ToggleFitsRequest
from backend.services.exotic_runner import locate_exotic_outputs
from backend.services.fits_service import (
    auto_detect_target_and_comps,
    compute_star_centroid,
    compute_zscale_png,
    discard_fits_batch,
    get_fits_geometry,
    get_observation_telemetry,
    list_fits_files,
    toggle_fits_image,
)
from backend.services.charts_service import fetch_reference_charts
from pydantic import BaseModel, Field


class AutoDetectStarsRequest(BaseModel):
    filename: str | None = None
    num_comps: int = Field(5, ge=1, le=10)
    ra_deg: float | None = None
    dec_deg: float | None = None
    use_aavso_vsp: bool = True
    exclude_coords: list[list[int]] = Field(default_factory=list)


class DiscardBatchRequest(BaseModel):
    filenames: list[str] = Field(default_factory=list)
from backend.services.nasa_archive import lookup_planet_parameters
from backend.services.session_store import (
    create_session,
    delete_session,
    get_session,
    list_sessions,
    save_session,
)

router = APIRouter(prefix="/api", tags=["sessions"])


@router.get("/sessions")
def api_list_sessions():
    cleaned: list[dict[str, str]] = []
    try:
        from backend.services.observations_db import cleanup_sessions_without_fits

        cleaned = cleanup_sessions_without_fits()
    except Exception:
        cleaned = []
    return {"sessions": list_sessions(), "cleaned_sessions": cleaned}


@router.post("/sessions")
def api_create_session(body: CreateSessionRequest):
    aavso_cfg = get_aavso_runtime_config()
    primary_obscode = body.primary_obscode.strip() or aavso_cfg["primary_obscode"]
    secondary_obscodes = body.secondary_obscodes.strip() or aavso_cfg["secondary_obscodes"]

    payload = {
        "name": body.name.strip(),
        "mode": body.mode,
        "fits_dir": body.fits_dir.strip(),
        "colab_output_dir": body.colab_output_dir.strip(),
        "output_dir": "",
        "planet_name": body.planet_name.strip(),
        "observation_date": body.observation_date.strip(),
        "telescope": body.telescope,
        "primary_obscode": primary_obscode,
        "secondary_obscodes": secondary_obscodes,
        "planetary_params": {},
        "outputs": {},
    }

    # Si planet_name u observation_date están vacíos y existe un readme.txt en fits_dir, leerlo automáticamente
    if body.mode == "local_fits" and (not payload["planet_name"] or not payload["observation_date"]) and payload["fits_dir"]:
        fp = Path(payload["fits_dir"])
        if fp.is_dir():
            for cand in sorted(fp.iterdir()):
                if cand.is_file() and cand.suffix.lower() == ".txt" and "readme" in cand.name.lower():
                    try:
                        parsed = _parse_readme_text(cand.read_text(encoding="utf-8", errors="replace"))
                        if not payload["planet_name"] and parsed.get("planet_name"):
                            payload["planet_name"] = parsed["planet_name"]
                        if not payload["observation_date"] and parsed.get("observation_date"):
                            payload["observation_date"] = parsed["observation_date"]
                        if parsed.get("telescope") and not payload["telescope"]:
                            payload["telescope"] = parsed["telescope"]
                        break
                    except Exception:
                        continue

    # Precargar automáticamente los parámetros de NASA Exoplanet Archive si se indicó planeta
    if payload["planet_name"]:
        try:
            nasa_data = lookup_planet_parameters(payload["planet_name"])
            payload["planet_name"] = nasa_data["planet_name"]
            payload["planetary_params"] = nasa_data["planetary_parameters"]
        except Exception:
            pass

    if body.mode == "local_fits":
        if not payload["fits_dir"]:
            raise HTTPException(status_code=400, detail="Indica la carpeta local con archivos FITS.")
        fits_path = Path(payload["fits_dir"])
        if not fits_path.is_dir():
            raise HTTPException(status_code=404, detail=f"La carpeta FITS no existe: {fits_path}")
        payload["output_dir"] = str(fits_path.parent / f"{fits_path.name}_output")
        listing = list_fits_files(fits_path)
        if listing["total_active"] == 0 and listing["total_removed"] == 0:
            raise HTTPException(status_code=400, detail="No se encontraron archivos .fits/.fits.gz/.fit en esa carpeta.")
        record = create_session(payload)
        record["status"] = "READY"
        save_session(record)
        return {"session": record, "fits": listing}

    # Modo importación desde carpeta _output de Google Colab
    if not payload["colab_output_dir"]:
        raise HTTPException(status_code=400, detail="Indica la carpeta _output exportada de Google Colab.")
    out_path = Path(payload["colab_output_dir"])
    if not out_path.is_dir():
        raise HTTPException(status_code=404, detail=f"La carpeta _output no existe: {out_path}")
    outputs = locate_exotic_outputs(out_path)
    if not any(outputs.values()):
        raise HTTPException(
            status_code=400,
            detail="No se encontraron resultados de EXOTIC (AAVSO_*.txt, FinalLightCurve_*.png, FOV_*.png) en esa carpeta.",
        )
    payload["output_dir"] = str(out_path)
    payload["outputs"] = outputs
    record = create_session(payload)
    record["status"] = "PENDING_REVIEW"
    save_session(record)
    return {"session": record, "outputs": outputs}


@router.get("/sessions/{session_id}")
def api_get_session(session_id: str):
    try:
        return {"session": get_session(session_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/sessions/{session_id}")
def api_delete_session(session_id: str):
    if not delete_session(session_id):
        raise HTTPException(status_code=404, detail="Sesión no encontrada.")
    return {"deleted": True, "id": session_id}


@router.get("/sessions/{session_id}/fits")
def api_list_session_fits(session_id: str):
    try:
        session = get_session(session_id)
        if not session.get("fits_dir"):
            raise HTTPException(status_code=400, detail="Esta sesión no tiene carpeta FITS asociada.")
        return list_fits_files(session["fits_dir"])
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/sessions/{session_id}/fits/image")
def api_get_fits_preview(
    session_id: str,
    filename: str = Query(...),
    bucket: str = Query("active", pattern="^(active|removed)$"),
    max_size: int | None = Query(None, ge=120, le=2048),
    colormap: str = Query("viridis", pattern="^(gray|viridis)$"),
):
    try:
        session = get_session(session_id)
        base = Path(session["fits_dir"])
        safe_name = Path(filename).name
        target = (base / "Bad Images" / safe_name) if bucket == "removed" else (base / safe_name)
        png_bytes, w, h = compute_zscale_png(target, max_size=max_size, colormap=colormap)
        return Response(
            content=png_bytes,
            media_type="image/png",
            headers={"X-Image-Width": str(w), "X-Image-Height": str(h)},
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error al renderizar FITS: {exc}")


@router.get("/sessions/{session_id}/fits/geometry")
def api_get_fits_geometry(session_id: str, filename: str | None = None):
    try:
        session = get_session(session_id)
        listing = list_fits_files(session["fits_dir"])
        if filename:
            target = Path(session["fits_dir"]) / Path(filename).name
        elif listing["first_image"]:
            target = Path(listing["first_image"])
        else:
            raise HTTPException(status_code=400, detail="No hay imágenes FITS activas.")
        return get_fits_geometry(target, telescope=session.get("telescope", "MicroObservatory"))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sessions/{session_id}/fits/toggle")
def api_toggle_fits(session_id: str, body: ToggleFitsRequest):
    try:
        session = get_session(session_id)
        return toggle_fits_image(
            session["fits_dir"],
            filename=body.filename,
            action=body.action,
            mass_mode=body.mass_mode,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/sessions/{session_id}/fits/telemetry")
def api_get_fits_telemetry(session_id: str):
    try:
        session = get_session(session_id)
        if not session.get("fits_dir"):
            raise HTTPException(status_code=400, detail="Esta sesión no tiene carpeta FITS asociada.")

        ra_deg = None
        dec_deg = None
        p_params = session.get("planetary_params") or {}
        if p_params:
            def _parse_c(val, unit: str) -> float | None:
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

            ra_deg = _parse_c(p_params.get("Target Star RA"), "hourangle")
            dec_deg = _parse_c(p_params.get("Target Star Dec"), "degree")

        tel = get_observation_telemetry(
            session["fits_dir"],
            fallback_ra_deg=ra_deg,
            fallback_dec_deg=dec_deg,
        )
        # Si la sesión no tenía observation_date, guardarla desde el primer FITS en UTC
        obs_date_utc = (tel.get("summary") or {}).get("obs_date_utc")
        if obs_date_utc and not session.get("observation_date"):
            session["observation_date"] = obs_date_utc
            save_session(session)
        return tel
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error calculando telemetría FITS: {exc}")


@router.post("/sessions/{session_id}/fits/discard-batch")
def api_discard_fits_batch(session_id: str, body: DiscardBatchRequest):
    try:
        session = get_session(session_id)
        if not session.get("fits_dir"):
            raise HTTPException(status_code=400, detail="Esta sesión no tiene carpeta FITS asociada.")
        return discard_fits_batch(session["fits_dir"], body.filenames)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sessions/{session_id}/fits/centroid")
def api_compute_centroid(session_id: str, body: CentroidRequest):
    try:
        session = get_session(session_id)
        target = Path(session["fits_dir"]) / Path(body.filename).name
        return compute_star_centroid(target, body.x, body.y, box_radius=body.box_radius)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sessions/{session_id}/fits/auto-detect")
def api_auto_detect_stars(session_id: str, body: AutoDetectStarsRequest):
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if not session.get("fits_dir"):
        raise HTTPException(status_code=400, detail="Esta sesión no tiene carpeta FITS asociada.")

    listing = list_fits_files(session["fits_dir"])
    if body.filename:
        fits_path = Path(session["fits_dir"]) / Path(body.filename).name
    elif listing["first_image"]:
        fits_path = Path(listing["first_image"])
    else:
        raise HTTPException(status_code=400, detail="No hay imágenes FITS activas.")

    ra_deg = body.ra_deg
    dec_deg = body.dec_deg
    p_params = session.get("planetary_params") or {}
    if (ra_deg is None or dec_deg is None) and p_params:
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
            ra_deg = _parse_coord(p_params.get("Target Star RA"), "hourangle")
        if dec_deg is None:
            dec_deg = _parse_coord(p_params.get("Target Star Dec"), "degree")

    aavso_comps = None
    if body.use_aavso_vsp and p_params.get("Host Star Name"):
        try:
            geom = get_fits_geometry(fits_path, telescope=session.get("telescope", "MicroObservatory"))
            charts = fetch_reference_charts(
                telescope=session.get("telescope", "MicroObservatory"),
                star_target=p_params["Host Star Name"],
                planet_name=p_params.get("Planet Name", ""),
                ra_deg=ra_deg,
                dec_deg=dec_deg,
                geometry=geom,
            )
            aavso_comps = charts.get("comparison_stars")
        except Exception:
            aavso_comps = None

    try:
        # 1. Intentar primero autodetección directa si el FITS ya trae WCS celestial
        geom = get_fits_geometry(fits_path, telescope=session.get("telescope", "MicroObservatory"))
        has_wcs = geom.get("source") == "Science image FITS WCS"

        plate_errors: list[str] = []
        if not has_wcs and ra_deg is not None and dec_deg is not None:
            nominal_scale = 5.2 if session.get("telescope") == "MicroObservatory" else 0.7

            # 1º: NextAstro (mismo solver TAN-SIP oficial que usa EXOTIC)
            try:
                from backend.services.platesolve_service import solve_field_with_nextastro

                solved_na = solve_field_with_nextastro(
                    fits_path=fits_path,
                    ra0_deg=float(ra_deg),
                    dec0_deg=float(dec_deg),
                    nominal_scale_arcsec=nominal_scale,
                    aavso_comps=aavso_comps,
                    num_comps=body.num_comps,
                    exclude_coords=body.exclude_coords,
                )
                if solved_na.get("solved"):
                    solved_na["notes"] = [n for n in solved_na.get("notes", []) if n]
                    return solved_na
                if solved_na.get("reason"):
                    plate_errors.append(f"NextAstro: {solved_na['reason']}")
            except Exception as exc:
                plate_errors.append(f"NextAstro: {exc}")

            # 2º: Respaldo local con plate-solving geométrico contra Gaia DR3
            try:
                from backend.services.platesolve_service import solve_field_against_gaia

                solved = solve_field_against_gaia(
                    fits_path=fits_path,
                    ra0_deg=float(ra_deg),
                    dec0_deg=float(dec_deg),
                    nominal_scale_arcsec=nominal_scale,
                    aavso_comps=aavso_comps,
                    num_comps=body.num_comps,
                    exclude_coords=body.exclude_coords,
                )
                if solved.get("solved"):
                    return solved
                if solved.get("reason"):
                    plate_errors.append(f"Gaia DR3: {solved['reason']}")
            except Exception as exc:
                plate_errors.append(f"Gaia DR3: {exc}")

        # 3º: Usar WCS existente (o respaldo local si ambos solvers fallaron)
        res = auto_detect_target_and_comps(
            fits_path=fits_path,
            ra_deg=ra_deg,
            dec_deg=dec_deg,
            aavso_comps=aavso_comps,
            num_comps=body.num_comps,
            exclude_coords=body.exclude_coords,
        )
        for msg in reversed(plate_errors):
            res.setdefault("notes", []).insert(0, f"Aviso plate-solving {msg}")
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error en autodetección: {exc}")


@router.get("/nasa/planet")
def api_lookup_planet(name: str = Query(..., min_length=1)):
    try:
        return lookup_planet_parameters(name)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error consultando NASA Exoplanet Archive: {exc}")


def _parse_readme_text(text: str) -> dict[str, str]:
    """Extrae metadatos habituales de un archivo README.txt de Exoplanet Watch / MicroObservatory."""
    result: dict[str, str] = {}

    def _find(patterns: list[str]) -> str:
        for pat in patterns:
            m = re.search(pat, text, re.IGNORECASE | re.MULTILINE)
            if m:
                val = m.group(1).strip().strip('"').strip("'")
                if val:
                    return val
        return ""

    obj = _find([
        r"^\s*-?\s*OBJECT\s*[:=]\s*(.+)$",
        r"^\s*-?\s*TARGET\s*(?:NAME)?\s*[:=]\s*(.+)$",
        r"^\s*-?\s*PLANET\s*(?:NAME)?\s*[:=]\s*(.+)$",
        r"^\s*-?\s*NAME\s+OF\s+(?:PROJECT|OBJECT|TARGET)\s*(?:OBSERVED)?\s*[:=]\s*(.+)$",
    ])
    if obj:
        # Limpiar posibles paréntesis o espacios extra y separar estrella anfitriona vs exoplaneta
        clean_obj = re.sub(r"\s*\([^)]*\)\s*$", "", obj).strip()
        host_star = re.sub(r"\s+[b-z]$", "", clean_obj, flags=re.IGNORECASE).strip()
        planet_name = clean_obj if re.search(r"\s+[b-z]$", clean_obj, re.IGNORECASE) else f"{clean_obj} b"
        result["host_star"] = host_star
        result["planet_name"] = planet_name

    date_obs = _find([
        r"^\s*-?\s*DATE[-_ ]?OBS\s*[:=]\s*([0-9]{4}-[0-9]{2}-[0-9]{2})",
        r"^\s*-?\s*OBS(?:ERVATION)?\s*DATE(?:\s*\(UT[C]?\))?\s*[:=]\s*([0-9]{4}-[0-9]{2}-[0-9]{2})",
        r"^\s*-?\s*DATE\s*[:=]\s*([0-9]{4}-[0-9]{2}-[0-9]{2})",
    ])
    if date_obs:
        result["observation_date"] = date_obs

    obscode = _find([
        r"^\s*-?\s*(?:PRIMARY\s+)?(?:AAVSO\s+)?OBS(?:ERVER)?\s*CODE\s*[:=]\s*([A-Za-z0-9_-]+)",
        r"^\s*#?OBSCODE\s*[:=]\s*([A-Za-z0-9_-]+)",
    ])
    if obscode and obscode.upper() not in {"N/A", "NONE"}:
        result["primary_obscode"] = obscode

    sec_code = _find([
        r"^\s*-?\s*SECONDARY\s+(?:AAVSO\s+)?OBS(?:ERVER)?\s*CODE[S]?\s*[:=]\s*(.+)$",
    ])
    if sec_code and sec_code.upper() not in {"N/A", "NONE"}:
        result["secondary_obscodes"] = sec_code

    tel = _find([
        r"^\s*-?\s*TELESCOP(?:E)?\s*[:=]\s*(.+)$",
    ])
    if tel:
        low = tel.lower()
        if "micro" in low or "mobs" in low or "cecilia" in low or "annie" in low or "donald" in low or "ben" in low or "ed" in low:
            result["telescope"] = "MicroObservatory"
        elif ".4" in low or "0.4" in low or "lco" in low:
            result["telescope"] = "Exoplanet Watch .4 Meter"
        else:
            result["telescope"] = tel

    from datetime import date as _date

    today_str = _date.today().isoformat()
    if result.get("planet_name"):
        result["suggested_name"] = f"{result['planet_name']} ({today_str})"

    return result


@router.post("/utils/parse-readme-txt")
async def api_parse_readme_txt(file: UploadFile = File(...)):
    """Lee un README.txt subido por el usuario y devuelve los campos detectados para autorrellenar."""
    content = await file.read()
    text = content.decode("utf-8", errors="replace")
    parsed = _parse_readme_text(text)
    return {
        "ok": True,
        "filename": file.filename,
        "fields": parsed,
    }


@router.post("/utils/pick-folder")
def api_pick_local_folder():
    """Abre el selector nativo de carpetas de Windows en un proceso independiente y auto-lee README.txt si existe."""
    import subprocess
    import sys

    folder = ""
    try:
        # Ejecutar tkinter en su propio proceso para evitar bloqueos de hilos en FastAPI/uvicorn
        script = (
            "import tkinter as tk; from tkinter import filedialog; "
            "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); r.update(); "
            "p = filedialog.askdirectory(parent=r, title='Selecciona la carpeta de imágenes FITS o _output'); "
            "r.destroy(); print(p or '')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if proc.returncode == 0:
            folder = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
        else:
            raise RuntimeError(proc.stderr.strip() or "tkinter devolvió error")
    except Exception as tk_exc:
        # Respaldo nativo con PowerShell FolderBrowserDialog
        try:
            ps_script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$f.Description = 'Selecciona la carpeta de imágenes FITS o _output'; "
                "$f.ShowNewFolderButton = $false; "
                "if ($f.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $f.SelectedPath }"
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=180,
            )
            folder = proc.stdout.strip()
        except Exception as ps_exc:
            raise HTTPException(
                status_code=500,
                detail=f"No se pudo abrir el explorador de carpetas (tk: {tk_exc} | ps: {ps_exc})",
            )

    if not folder:
        return {"cancelled": True, "path": "", "readme_fields": {}}

    folder_path = Path(folder)
    readme_fields: dict[str, str] = {}
    readme_name = None
    for cand in sorted(folder_path.iterdir()):
        if cand.is_file() and cand.suffix.lower() == ".txt":
            if "readme" in cand.name.lower() or readme_name is None:
                try:
                    parsed = _parse_readme_text(cand.read_text(encoding="utf-8", errors="replace"))
                    if parsed:
                        readme_fields = parsed
                        readme_name = cand.name
                        if "readme" in cand.name.lower():
                            break
                except Exception:
                    continue

    return {
        "cancelled": False,
        "path": str(folder_path),
        "readme_name": readme_name,
        "readme_fields": readme_fields,
    }
