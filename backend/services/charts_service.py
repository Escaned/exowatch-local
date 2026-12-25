"""Generación de cartas de referencia AAVSO VSP y NextFinder."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import httpx


def _default_fov_arcmin(telescope: str) -> float:
    if telescope == "Exoplanet Watch .4 Meter":
        return 38.42
    return 56.44


def build_aavso_vsp_urls(
    telescope: str,
    star_target: str,
    ra_deg: float | None = None,
    dec_deg: float | None = None,
    fov_arcmin: float | None = None,
) -> dict[str, str]:
    """Construye URLs de la API pública VSP de AAVSO (sin autenticación)."""
    settings: dict[str, Any] = {
        "scale": "D",
        "orientation": "CCD",
        "type": "chart",
        "fov": round(fov_arcmin or _default_fov_arcmin(telescope), 2),
        "maglimit": 15,
        "resolution": 150,
        "north": "down",
        "east": "left",
        "lines": "True",
    }
    if ra_deg is not None and dec_deg is not None:
        settings["ra"] = ra_deg
        settings["dec"] = dec_deg
    else:
        settings["star"] = star_target

    json_url = "https://apps.aavso.org/vsp/api/chart/?" + urlencode({**settings, "format": "json"})
    web_url = "https://apps.aavso.org/vsp/?" + urlencode(settings)
    return {"json_url": json_url, "web_url": web_url}


def build_nextfinder_url(
    star_target: str,
    planet_name: str,
    ra_deg: float | None,
    dec_deg: float | None,
    telescope: str,
    geometry: dict[str, Any] | None = None,
) -> str | None:
    """Construye el enlace embebible de NextFinder (idéntico al Paso 3 de EXOTIC Standard)."""
    if ra_deg is None or dec_deg is None:
        return None
    geom = geometry or {}
    width_deg = float(geom.get("width_deg", _default_fov_arcmin(telescope) / 60.0))
    height_deg = float(geom.get("height_deg", width_deg * 0.77))
    field_ra = float(geom.get("ra_deg", ra_deg))
    field_dec = float(geom.get("dec_deg", dec_deg))
    label = f"{star_target} ({planet_name})" if planet_name else star_target

    return "https://arbiter.nextastro.org/toolkit/star-chart?" + urlencode(
        {
            "embed": "1",
            "catalogues": "local",
            "target": label,
            "show_coordinates": "0",
            "ra": field_ra,
            "dec": field_dec,
            "target_ra": ra_deg,
            "target_dec": dec_deg,
            "fov": width_deg,
            "fov_width": width_deg,
            "fov_height": height_deg,
            "field_source": geom.get("source", f"{telescope} nominal field"),
            "mag": 15,
            "orientation": "south-up-east-left",
        }
    )


def fetch_reference_charts(
    telescope: str,
    star_target: str,
    planet_name: str = "",
    ra_deg: float | None = None,
    dec_deg: float | None = None,
    geometry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Obtiene la imagen JSON de AAVSO VSP y la URL embebible de NextFinder."""
    fov_arcmin = None
    if geometry and geometry.get("width_deg") and geometry.get("height_deg"):
        fov_arcmin = max(float(geometry["width_deg"]), float(geometry["height_deg"])) * 60.0

    vsp_urls = build_aavso_vsp_urls(
        telescope=telescope,
        star_target=star_target,
        ra_deg=geometry.get("ra_deg", ra_deg) if geometry else ra_deg,
        dec_deg=geometry.get("dec_deg", dec_deg) if geometry else dec_deg,
        fov_arcmin=fov_arcmin,
    )

    aavso_image_url = None
    aavso_chart_id = None
    aavso_error = None
    comparison_stars: list[dict[str, Any]] = []

    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(vsp_urls["json_url"])
            resp.raise_for_status()
            payload = resp.json()
            raw_uri = payload.get("image_uri", "")
            aavso_image_url = raw_uri.split("?")[0] if raw_uri else None
            aavso_chart_id = payload.get("chartid")
            comparison_stars = payload.get("photometry", [])[:15]
    except Exception as exc:
        aavso_error = str(exc)

    nextfinder_url = build_nextfinder_url(
        star_target=star_target,
        planet_name=planet_name,
        ra_deg=ra_deg,
        dec_deg=dec_deg,
        telescope=telescope,
        geometry=geometry,
    )

    return {
        "aavso_image_url": aavso_image_url,
        "aavso_chart_id": aavso_chart_id,
        "aavso_web_url": vsp_urls["web_url"],
        "aavso_json_url": vsp_urls["json_url"],
        "aavso_error": aavso_error,
        "comparison_stars": comparison_stars,
        "nextfinder_url": nextfinder_url,
        "geometry": geometry,
    }
