"""Parseo de reportes AAVSO_*.txt y control obligatorio de valoración humana."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from backend.services.session_store import now_iso


def parse_aavso_report(file_path: str | Path) -> dict[str, Any]:
    """Lee un archivo `AAVSO_*.txt` generado por EXOTIC sin modificarlo."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"No se encontró el archivo AAVSO: {path}")

    headers: dict[str, str] = {}
    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()

    for line in raw_lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            body = stripped[1:].strip()
            if "=" in body:
                k, v = body.split("=", 1)
                headers[k.strip().upper()] = v.strip()
            elif not columns and ("," in body or "\t" in body) and any(
                tok in body.upper() for tok in ("JD", "BJD", "FLUX", "ERR")
            ):
                sep = "," if "," in body else "\t"
                columns = [c.strip() for c in body.split(sep)]
            continue

        sep = "," if "," in stripped else ("\t" if "\t" in stripped else None)
        parts = [p.strip() for p in (stripped.split(sep) if sep else stripped.split())]
        if len(parts) < 2:
            continue

        def to_float(val: str) -> float | None:
            try:
                f = float(val)
                return f if math.isfinite(f) else None
            except ValueError:
                return None

        time_val = to_float(parts[0])
        flux_val = to_float(parts[1])
        err_val = to_float(parts[2]) if len(parts) >= 3 else None

        if time_val is not None and flux_val is not None:
            rows.append(
                {
                    "time": time_val,
                    "flux": flux_val,
                    "error": err_val,
                    "raw": parts[:6],
                }
            )

    flux_values = [r["flux"] for r in rows]
    err_values = [r["error"] for r in rows if r["error"] is not None]
    min_flux = min(flux_values) if flux_values else None
    max_flux = max(flux_values) if flux_values else None
    median_flux = sorted(flux_values)[len(flux_values) // 2] if flux_values else None
    estimated_depth = (
        round((median_flux - min_flux), 5)
        if (median_flux is not None and min_flux is not None)
        else None
    )
    mean_err = round(sum(err_values) / len(err_values), 5) if err_values else None

    obscode = headers.get("OBSCODE", "")
    has_valid_obscode = bool(obscode) and obscode.upper() not in {"N/A", "NONE", "PENDING", ""}

    warnings: list[str] = []
    if not has_valid_obscode:
        warnings.append("Falta #OBSCODE válido en el archivo AAVSO_*.txt (requerido para enviar a AAVSO).")
    if len(rows) < 5:
        warnings.append("El archivo contiene muy pocos puntos de fotometría (< 5).")

    return {
        "file_path": str(path),
        "file_name": path.name,
        "file_size_bytes": path.stat().st_size,
        "headers": headers,
        "columns": columns or ["BJD_TDB", "Relative_Flux", "Relative_Flux_Uncertainty"],
        "point_count": len(rows),
        "obscode": obscode,
        "has_valid_obscode": has_valid_obscode,
        "target_name": headers.get(
            "NAME",
            headers.get(
                "OBJECT",
                headers.get("STAR", headers.get("STAR_NAME", headers.get("PLANET", headers.get("TARGET", "")))),
            ),
        ),
        "filter_name": headers.get("FILTER", ""),
        "metrics": {
            "min_flux": round(min_flux, 5) if min_flux is not None else None,
            "max_flux": round(max_flux, 5) if max_flux is not None else None,
            "median_flux": round(median_flux, 5) if median_flux is not None else None,
            "estimated_depth": estimated_depth,
            "mean_error": mean_err,
            "results_raw": headers.get("RESULTS", headers.get("PRIORS", "")),
        },
        "warnings": warnings,
        "lightcurve_points": rows[:2000],
    }


def record_review_decision(
    session: dict[str, Any],
    decision: str,
    reviewer_name: str,
    notes: str,
    checklist: dict[str, bool],
) -> dict[str, Any]:
    """Registra la valoración explícita del usuario antes de permitir cualquier envío a AAVSO."""
    review_entry = {
        "decision": decision,
        "reviewer_name": reviewer_name.strip() or "Observador Local",
        "notes": notes.strip(),
        "checklist": checklist,
        "reviewed_at": now_iso(),
    }
    session["review"] = review_entry
    session["status"] = "APPROVED" if decision == "APPROVED" else "REJECTED"
    return session


def assert_session_approved(session: dict[str, Any]) -> None:
    """Bloquea por código cualquier envío a AAVSO si el usuario no aprobó explícitamente."""
    review = session.get("review") or {}
    if session.get("status") not in {"APPROVED", "SUBMITTED"} or review.get("decision") != "APPROVED":
        raise PermissionError(
            "Envío bloqueado: el usuario debe revisar y APROBAR explícitamente el resultado antes de enviarlo a AAVSO."
        )
