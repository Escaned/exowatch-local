"""Generación de inits.json, ejecución asíncrona de EXOTIC y localización resiliente de salidas."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from backend.config import resolve_exotic_executables

# Registro en memoria de trabajos activos/recientes
_RUN_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()


def build_inits_payload(
    *,
    fits_dir: str,
    output_dir: str,
    first_image: str,
    target_coords: list[int],
    comp_coords: list[list[int]],
    planetary_params: dict[str, Any],
    observation_date: str = "",
    primary_obscode: str = "",
    secondary_obscodes: str = "",
    telescope: str = "MicroObservatory",
    pixel_scale_arcsec: float | None = None,
    filter_name: str = "CV",
) -> dict[str, Any]:
    """Construye un archivo `inits.json` compatible con EXOTIC 4.x."""
    if pixel_scale_arcsec is None:
        pixel_scale_arcsec = 5.0 if telescope == "MicroObservatory" else 0.7

    planet_name = planetary_params.get("Planet Name", "")

    return {
        "inits_guide": {
            "title": "Generado por Plataforma Local EXOTIC + AAVSO",
            "planet": planet_name,
        },
        "user_info": {
            "Directory with FITS files": str(fits_dir),
            "Directory to Save Plots": str(output_dir),
            "Directory of Flats": None,
            "Directory of Darks": None,
            "Directory of Biases": None,
            "AAVSO Observer Code (N/A if none)": primary_obscode or "N/A",
            "Secondary Observer Codes (N/A if none)": secondary_obscodes or "N/A",
            "Observation date": observation_date or "",
            "Obs. Latitude": None,
            "Obs. Longitude": None,
            "Obs. Elevation (m)": None,
            "Camera Type (CCD or DSLR)": "CCD",
            "Pixel Binning": "1x1",
            "Filter Name (aavso.org/filters)": filter_name or "CV",
            "Observing Notes": "Procesado localmente con EXOTIC Standard",
            "Plate Solution? (y/n)": "y",
            "Align Images? (y/n)": "y",
            "Target Star X & Y Pixel": [int(target_coords[0]), int(target_coords[1])],
            "Comparison Star(s) X & Y Pixel": [
                [int(c[0]), int(c[1])] for c in comp_coords
            ],
            "Demosaic Format": None,
            "Demosaic Output": None,
        },
        "planetary_parameters": planetary_params,
        "optional_info": {
            "Pixel Scale (Ex: 5.21 arcsecs/pixel)": pixel_scale_arcsec,
            "Filter Minimum Wavelength (nm)": None,
            "Filter Maximum Wavelength (nm)": None,
            "Exposure Time (s)": None,
            "Image Scale (Ex: 5.21 arcsecs/pixel)": pixel_scale_arcsec,
            "Pre-reduced File:": None,
            "Pre-reduced File Time Format (BJD_TDB, JD_UTC, MJD_UTC)": None,
            "Pre-reduced File Units of Flux (flux, magnitude, millimagnitude)": None,
            "Automated Calibration? (y/n)": "n",
            "Image-to-Image Alignment? (y/n)": "y",
            "Standardizing? (y/n)": "n",
        },
    }


def write_inits_file(payload: dict[str, Any], target_path: str | Path) -> Path:
    path = Path(target_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    return path


def locate_exotic_outputs(output_dir: str | Path) -> dict[str, str | None]:
    """Localiza salidas de EXOTIC usando rutas canónicas y respaldo glob resiliente."""
    root = Path(output_dir)
    if not root.is_dir():
        return {"aavso_txt": None, "lightcurve_png": None, "fov_png": None, "triangle_png": None}

    def find_first(patterns: list[str]) -> str | None:
        for pat in patterns:
            matches = sorted(root.glob(pat), key=lambda p: p.stat().st_mtime, reverse=True)
            for m in matches:
                if m.is_file():
                    return str(m)
        return None

    return {
        "aavso_txt": find_first([
            "AAVSO_Files/AAVSO_*.txt",
            "AAVSO_Files/*.txt",
            "AAVSO_*.txt",
            "**/AAVSO_*.txt",
        ]),
        "lightcurve_png": find_first([
            "FinalLightCurve_*.png",
            "*LightCurve*.png",
            "**/FinalLightCurve_*.png",
        ]),
        "fov_png": find_first([
            "working_artifacts/FOV_*LinearStretch*.png",
            "working_artifacts/FOV_*.png",
            "*FOV*.png",
            "**/FOV_*.png",
        ]),
        "triangle_png": find_first([
            "Diagnostics/Triangle_*.png",
            "Diagnostics/*Triangle*.png",
            "*Triangle*.png",
            "**/Triangle_*.png",
        ]),
    }


def get_job_status(session_id: str) -> dict[str, Any]:
    with _JOBS_LOCK:
        job = _RUN_JOBS.get(session_id)
        if not job:
            return {"status": "IDLE", "logs": [], "returncode": None, "outputs": None}
        return {
            "status": job["status"],
            "logs": list(job["logs"]),
            "returncode": job["returncode"],
            "started_at": job["started_at"],
            "finished_at": job["finished_at"],
            "outputs": job["outputs"],
            "command": job["command"],
        }


def start_exotic_job(session_id: str, inits_path: str | Path, output_dir: str | Path, on_complete=None) -> dict[str, Any]:
    """Lanza `exotic -red <inits.json> -ov` en segundo plano dentro de .venv-exotic."""
    execs = resolve_exotic_executables()
    if execs["cli_path"]:
        cmd = [execs["cli_path"], "-red", str(inits_path), "-ov"]
    elif execs["python_path"]:
        cmd = [execs["python_path"], "-m", "exotic", "-red", str(inits_path), "-ov"]
    else:
        raise RuntimeError(
            "No se encontró EXOTIC instalado en .venv-exotic. "
            "Ejecuta scripts/setup_environments.ps1 para instalar el motor científico Python 3.10, "
            "o usa el modo 'Importar carpeta _output de Google Colab'."
        )

    with _JOBS_LOCK:
        if session_id in _RUN_JOBS and _RUN_JOBS[session_id]["status"] == "RUNNING":
            raise RuntimeError("Ya hay una ejecución de EXOTIC en curso para esta sesión.")
        job_state: dict[str, Any] = {
            "status": "RUNNING",
            "logs": [f"$ {' '.join(cmd)}"],
            "returncode": None,
            "started_at": time.time(),
            "finished_at": None,
            "outputs": None,
            "command": " ".join(cmd),
            "process": None,
        }
        _RUN_JOBS[session_id] = job_state

    def _worker() -> None:
        import os

        run_env = os.environ.copy()
        run_env["PYTHONUNBUFFERED"] = "1"
        run_env["PYTHONIOENCODING"] = "utf-8"
        log_file_path = Path(output_dir) / "exotic_run.log"
        try:
            log_file_path.parent.mkdir(parents=True, exist_ok=True)
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=run_env,
            )
            with _JOBS_LOCK:
                job_state["process"] = proc

            assert proc.stdout is not None
            import re as _re

            thinking_re = _re.compile(r"^\s*Thinking\s+[-\\|/]")
            with log_file_path.open("w", encoding="utf-8") as lf:
                for line in proc.stdout:
                    clean_line = line.rstrip("\r\n")
                    if not clean_line.strip():
                        continue
                    is_thinking = bool(thinking_re.match(clean_line))
                    with _JOBS_LOCK:
                        if is_thinking and job_state["logs"] and thinking_re.match(job_state["logs"][-1]):
                            # Actualizar la misma línea in-place para efecto de barra girando sin saltar
                            job_state["logs"][-1] = clean_line
                        else:
                            job_state["logs"].append(clean_line)
                            if len(job_state["logs"]) > 2000:
                                job_state["logs"] = job_state["logs"][-1500:]
                            if not is_thinking:
                                lf.write(clean_line + "\n")
                                lf.flush()

            rc = proc.wait()
            outputs = locate_exotic_outputs(output_dir)
            has_core_output = bool(outputs.get("aavso_txt") or outputs.get("lightcurve_png"))
            ok = (rc == 0) and has_core_output
            error_msg = None
            if not ok:
                if rc != 0:
                    error_msg = f"EXOTIC finalizó con código {rc}"
                else:
                    error_msg = "EXOTIC terminó sin generar la curva de luz ni el archivo AAVSO_*.txt. Revisa los últimos mensajes de la consola."
                    with _JOBS_LOCK:
                        job_state["logs"].append(f"[ERROR] {error_msg}")
            with _JOBS_LOCK:
                job_state["returncode"] = rc
                job_state["finished_at"] = time.time()
                job_state["outputs"] = outputs
                job_state["status"] = "COMPLETED" if ok else "ERROR"
                job_state["process"] = None
            if on_complete:
                on_complete(ok, outputs, error_msg)
        except Exception as exc:
            with _JOBS_LOCK:
                job_state["logs"].append(f"[ERROR] {exc}")
                job_state["finished_at"] = time.time()
                job_state["status"] = "ERROR"
                job_state["process"] = None
            if on_complete:
                on_complete(False, None, str(exc))

    threading.Thread(target=_worker, daemon=True).start()
    return get_job_status(session_id)


def cancel_exotic_job(session_id: str) -> bool:
    with _JOBS_LOCK:
        job = _RUN_JOBS.get(session_id)
        if not job or not job.get("process"):
            return False
        proc: subprocess.Popen = job["process"]
        proc.terminate()
        job["logs"].append("[CANCELADO] Ejecución detenida por el usuario.")
        job["status"] = "CANCELLED"
        job["finished_at"] = time.time()
        job["process"] = None
        return True
