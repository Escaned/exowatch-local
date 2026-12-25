"""Consulta de parámetros planetarios en NASA Exoplanet Archive (TAP API)."""

from __future__ import annotations

import re
from typing import Any

import httpx

from backend.config import load_settings


def _normalize_planet_query(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip())


def lookup_planet_parameters(planet_name: str) -> dict[str, Any]:
    """Consulta la tabla `pscomppars` del NASA Exoplanet Archive usando ADQL/TAP."""
    query_name = _normalize_planet_query(planet_name)
    if not query_name:
        raise ValueError("El nombre del exoplaneta no puede estar vacío.")

    settings = load_settings()
    tap_url = settings.get("nasa_archive", {}).get(
        "tap_url", "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
    )

    escaped = query_name.replace("'", "''")
    compact = escaped.replace(" ", "")
    with_b = f"{escaped} b" if not re.search(r"\s+[b-z]$", query_name, re.IGNORECASE) else escaped
    adql = (
        "select top 1 "
        "pl_name, hostname, rastr, decstr, ra, dec, "
        "pl_orbper, pl_orbpererr1, pl_orbpererr2, "
        "pl_tranmid, pl_tranmiderr1, pl_tranmiderr2, "
        "pl_ratror, pl_ratrorerr1, pl_ratrorerr2, "
        "pl_ratdor, pl_ratdorerr1, pl_ratdorerr2, "
        "pl_orbincl, pl_orbinclerr1, pl_orbinclerr2, "
        "pl_orbeccen, pl_orblper, pl_trandur, "
        "st_teff, st_tefferr1, st_tefferr2, "
        "st_met, st_meterr1, st_meterr2, "
        "st_logg, st_loggerr1, st_loggerr2 "
        "from pscomppars "
        f"where lower(pl_name) = lower('{escaped}') "
        f"or lower(pl_name) = lower('{compact}') "
        f"or lower(pl_name) = lower('{with_b}')"
    )

    with httpx.Client(timeout=20.0) as client:
        resp = client.get(tap_url, params={"query": adql, "format": "json"})
        resp.raise_for_status()
        rows = resp.json()

    if not rows:
        raise LookupError(
            f"No se encontró '{query_name}' en el NASA Exoplanet Archive. "
            "Prueba el formato estándar, por ejemplo: 'HAT-P-32 b'."
        )

    r = rows[0]

    def sym_err(e1: Any, e2: Any, default: float = 0.0) -> float:
        vals = [abs(float(v)) for v in (e1, e2) if v is not None]
        return round(max(vals), 8) if vals else default

    planetary_params: dict[str, Any] = {
        "Target Star RA": r.get("rastr") or str(r.get("ra", "")),
        "Target Star Dec": r.get("decstr") or str(r.get("dec", "")),
        "Planet Name": r.get("pl_name") or query_name,
        "Host Star Name": r.get("hostname") or re.sub(r"\s+[a-z]$", "", query_name),
        "Orbital Period (days)": r.get("pl_orbper"),
        "Orbital Period Uncertainty": sym_err(r.get("pl_orbpererr1"), r.get("pl_orbpererr2")),
        "Published Mid-Transit Time (BJD-UTC)": r.get("pl_tranmid"),
        "Mid-Transit Time Uncertainty": sym_err(r.get("pl_tranmiderr1"), r.get("pl_tranmiderr2")),
        "Ratio of Planet to Stellar Radius (Rp/Rs)": r.get("pl_ratror"),
        "Ratio of Planet to Stellar Radius (Rp/Rs) Uncertainty": sym_err(
            r.get("pl_ratrorerr1"), r.get("pl_ratrorerr2")
        ),
        "Ratio of Distance to Stellar Radius (a/Rs)": r.get("pl_ratdor"),
        "Ratio of Distance to Stellar Radius (a/Rs) Uncertainty": sym_err(
            r.get("pl_ratdorerr1"), r.get("pl_ratdorerr2")
        ),
        "Orbital Inclination (deg)": r.get("pl_orbincl"),
        "Orbital Inclination (deg) Uncertainty": sym_err(
            r.get("pl_orbinclerr1"), r.get("pl_orbinclerr2")
        ),
        "Orbital Eccentricity (0 if null)": r.get("pl_orbeccen") or 0.0,
        "Argument of Periastron (deg)": r.get("pl_orblper") or 0.0,
        "Star Effective Temperature (K)": r.get("st_teff"),
        "Star Effective Temperature (+) Uncertainty": abs(r.get("st_tefferr1") or 0.0),
        "Star Effective Temperature (-) Uncertainty": abs(r.get("st_tefferr2") or 0.0),
        "Star Metallicity ([FE/H])": r.get("st_met") or 0.0,
        "Star Metallicity (+) Uncertainty": abs(r.get("st_meterr1") or 0.0),
        "Star Metallicity (-) Uncertainty": abs(r.get("st_meterr2") or 0.0),
        "Star Surface Gravity (log(g))": r.get("st_logg"),
        "Star Surface Gravity (+) Uncertainty": abs(r.get("st_loggerr1") or 0.0),
        "Star Surface Gravity (-) Uncertainty": abs(r.get("st_loggerr2") or 0.0),
    }

    return {
        "found": True,
        "planet_name": planetary_params["Planet Name"],
        "host_star": planetary_params["Host Star Name"],
        "ra_deg": r.get("ra"),
        "dec_deg": r.get("dec"),
        "transit_duration_hours": r.get("pl_trandur"),
        "planetary_parameters": planetary_params,
    }
