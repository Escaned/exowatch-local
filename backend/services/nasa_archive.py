"""Consulta de parámetros planetarios en NASA Exoplanet Archive (TAP API)."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import httpx

from backend.config import DATA_DIR, ensure_runtime_dirs, load_settings

CONSTELLATION_ES: dict[str, str] = {
    "Andromeda": "Andrómeda", "Antlia": "Máquina Neumática", "Apus": "Ave del Paraíso",
    "Aquarius": "Acuario", "Aquila": "Águila", "Ara": "Altar", "Aries": "Aries",
    "Auriga": "Cochero", "Bootes": "Boyero", "Caelum": "Cincel",
    "Camelopardalis": "Jirafa", "Cancer": "Cáncer", "Canes Venatici": "Perros de Caza",
    "Canis Major": "Can Mayor", "Canis Minor": "Can Menor", "Capricornus": "Capricornio",
    "Carina": "Quilla", "Cassiopeia": "Casiopea", "Centaurus": "Centauro",
    "Cepheus": "Cefeo", "Cetus": "Ballena", "Chamaeleon": "Camaleón",
    "Circinus": "Compás", "Columba": "Paloma", "Coma Berenices": "Cabellera de Berenice",
    "Corona Australis": "Corona Austral", "Corona Borealis": "Corona Boreal",
    "Corvus": "Cuervo", "Crater": "Copa", "Crux": "Cruz del Sur", "Cygnus": "Cisne",
    "Delphinus": "Delfín", "Dorado": "Dorado", "Draco": "Dragón", "Equuleus": "Caballito",
    "Eridanus": "Erídano", "Fornax": "Horno", "Gemini": "Géminis", "Grus": "Grulla",
    "Hercules": "Hércules", "Horologium": "Reloj", "Hydra": "Hidra", "Hydrus": "Hidra Macho",
    "Indus": "Indio", "Lacerta": "Lagarto", "Leo": "Leo", "Leo Minor": "León Menor",
    "Lepus": "Liebre", "Libra": "Libra", "Lupus": "Lobo", "Lynx": "Lince",
    "Lyra": "Lira", "Mensa": "Mesa", "Microscopium": "Microscopio",
    "Monoceros": "Unicornio", "Musca": "Mosca", "Norma": "Escuadra", "Octans": "Octante",
    "Ophiuchus": "Ofiuco", "Orion": "Orión", "Pavo": "Pavo", "Pegasus": "Pegaso",
    "Perseus": "Perseo", "Phoenix": "Fénix", "Pictor": "Pintor", "Pisces": "Piscis",
    "Piscis Austrinus": "Pez Austral", "Puppis": "Popa", "Pyxis": "Brújula",
    "Reticulum": "Retículo", "Sagitta": "Flecha", "Sagittarius": "Sagitario",
    "Scorpius": "Escorpio", "Sculptor": "Escultor", "Scutum": "Escudo",
    "Serpens": "Serpiente", "Sextans": "Sextante", "Taurus": "Tauro",
    "Telescopium": "Telescopio", "Triangulum": "Triángulo",
    "Triangulum Australe": "Triángulo Austral", "Tucana": "Tucán",
    "Ursa Major": "Osa Mayor", "Ursa Minor": "Osa Menor", "Vela": "Vela",
    "Virgo": "Virgo", "Volans": "Pez Volador", "Vulpecula": "Zorrita",
}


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


def get_constellation_from_coords(ra_deg: float | None, dec_deg: float | None) -> dict[str, str | None]:
    """Calcula la constelación oficial IAU a partir de (RA, Dec) usando Astropy."""
    if ra_deg is None or dec_deg is None:
        return {"latin": None, "spanish": None, "display": None}
    try:
        from astropy.coordinates import SkyCoord  # type: ignore
        import astropy.units as u  # type: ignore

        coord = SkyCoord(ra=float(ra_deg) * u.deg, dec=float(dec_deg) * u.deg, frame="icrs")
        latin = str(coord.get_constellation())
        spanish = CONSTELLATION_ES.get(latin, latin)
        display = f"{spanish} ({latin})" if spanish != latin else latin
        return {"latin": latin, "spanish": spanish, "display": display}
    except Exception:
        return {"latin": None, "spanish": None, "display": None}


def classify_spectral_type(spectype: str | None, teff_k: float | None) -> dict[str, str]:
    """Devuelve el tipo espectral y una descripción divulgativa en español."""
    raw = (spectype or "").strip()
    letter = raw[0].upper() if raw and raw[0].upper() in {"O", "B", "A", "F", "G", "K", "M"} else ""
    if not letter and teff_k is not None:
        if teff_k >= 30000:
            letter = "O"
        elif teff_k >= 10000:
            letter = "B"
        elif teff_k >= 7500:
            letter = "A"
        elif teff_k >= 6000:
            letter = "F"
        elif teff_k >= 5200:
            letter = "G"
        elif teff_k >= 3700:
            letter = "K"
        else:
            letter = "M"

    descriptions = {
        "O": "Estrella azul muy caliente (tipo O)",
        "B": "Estrella blanco-azulada caliente (tipo B)",
        "A": "Estrella blanca (tipo A)",
        "F": "Estrella blanco-amarillenta (tipo F)",
        "G": "Estrella amarilla similar al Sol (tipo G)",
        "K": "Estrella enana naranja más fría que el Sol (tipo K)",
        "M": "Estrella enana roja fría y pequeña (tipo M)",
    }
    return {
        "spectral_type": raw or (f"~{letter} (estimado por Teff)" if letter else "Desconocido"),
        "spectral_class": letter or "—",
        "description": descriptions.get(letter, "Tipo espectral no clasificado"),
    }


def classify_exoplanet(
    rad_earth: float | None,
    orb_period_days: float | None,
    eq_temp_k: float | None,
) -> str:
    """Clasificación divulgativa orientativa del exoplaneta."""
    if rad_earth is None:
        return "Exoplaneta en tránsito"
    temp_tag = ""
    if (eq_temp_k is not None and eq_temp_k >= 1000) or (orb_period_days is not None and orb_period_days < 10):
        temp_tag = "caliente"
    elif eq_temp_k is not None and eq_temp_k >= 400:
        temp_tag = "templado"
    elif eq_temp_k is not None:
        temp_tag = "frío"

    if rad_earth >= 8.0:
        base = "Gigante gaseoso (tipo Júpiter)"
    elif rad_earth >= 4.0:
        base = "Gigante de hielo / tipo Neptuno"
    elif rad_earth >= 1.75:
        base = "Sub-Neptuno / Mini-Neptuno"
    elif rad_earth >= 1.25:
        base = "Supertierra"
    else:
        base = "Planeta terrestre (tamaño Tierra)"

    return f"{base} {temp_tag}".strip()


def _profile_cache_path(query_name: str) -> Path:
    ensure_runtime_dirs()
    cache_dir = DATA_DIR / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", query_name.lower()).strip("_")
    return cache_dir / f"nasa_profile_{safe}.json"


def lookup_science_profile(planet_name: str, use_cache: bool = True) -> dict[str, Any]:
    """Obtiene la ficha astrofísica completa del exoplaneta y de su estrella anfitriona."""
    query_name = _normalize_planet_query(planet_name)
    if not query_name:
        raise ValueError("El nombre del exoplaneta no puede estar vacío.")

    cache_file = _profile_cache_path(query_name)
    if use_cache and cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and cached.get("found"):
                return cached
        except Exception:
            pass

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
        "disc_year, discoverymethod, disc_facility, "
        "pl_orbper, pl_orbpererr1, pl_orbpererr2, "
        "pl_tranmid, pl_tranmiderr1, pl_tranmiderr2, "
        "pl_trandur, pl_trandep, "
        "pl_ratror, pl_ratrorerr1, pl_ratrorerr2, "
        "pl_ratdor, pl_orbincl, pl_orbeccen, pl_orbsmax, "
        "pl_rade, pl_radj, pl_bmasse, pl_bmassj, pl_dens, pl_eqt, pl_insol, "
        "st_spectype, st_teff, st_rad, st_mass, st_met, st_logg, st_age, "
        "sy_dist, sy_vmag, sy_gaiamag, sy_pnum "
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
        raise LookupError(f"No se encontró '{query_name}' en NASA Exoplanet Archive.")

    r = rows[0]

    def _f(key: str, ndigits: int | None = None) -> float | None:
        v = r.get(key)
        if v is None:
            return None
        try:
            fv = float(v)
            if not math.isfinite(fv):
                return None
            return round(fv, ndigits) if ndigits is not None else fv
        except (TypeError, ValueError):
            return None

    def _sym_err(k1: str, k2: str, ndigits: int = 6) -> float | None:
        vals = [abs(v) for v in (_f(k1), _f(k2)) if v is not None]
        return round(max(vals), ndigits) if vals else None

    pl_name = r.get("pl_name") or query_name
    host_name = r.get("hostname") or re.sub(r"\s+[b-z]$", "", pl_name, flags=re.IGNORECASE).strip()
    ra_deg = _f("ra")
    dec_deg = _f("dec")
    constellation = get_constellation_from_coords(ra_deg, dec_deg)

    st_teff = _f("st_teff", 0)
    spec_info = classify_spectral_type(r.get("st_spectype"), st_teff)

    sy_dist_pc = _f("sy_dist", 2)
    sy_dist_ly = round(sy_dist_pc * 3.26156, 1) if sy_dist_pc is not None else None

    pl_eqt_k = _f("pl_eqt", 0)
    pl_eqt_c = round(pl_eqt_k - 273.15, 0) if pl_eqt_k is not None else None
    pl_rade = _f("pl_rade", 2)
    pl_orbper = _f("pl_orbper", 6)
    pl_ratror = _f("pl_ratror", 5)
    expected_depth = round(pl_ratror ** 2, 5) if pl_ratror is not None else None

    profile: dict[str, Any] = {
        "found": True,
        "planet_name": pl_name,
        "host_star": host_name,
        "planet": {
            "name": pl_name,
            "classification": classify_exoplanet(pl_rade, pl_orbper, pl_eqt_k),
            "disc_year": r.get("disc_year"),
            "discovery_method": r.get("discoverymethod"),
            "discovery_facility": r.get("disc_facility"),
            "orbital_period_days": pl_orbper,
            "orbital_period_err": _sym_err("pl_orbpererr1", "pl_orbpererr2", 7),
            "tranmid_bjd": _f("pl_tranmid", 6),
            "tranmid_err": _sym_err("pl_tranmiderr1", "pl_tranmiderr2", 6),
            "transit_duration_hours": _f("pl_trandur", 2),
            "transit_depth_pct": _f("pl_trandep", 3),
            "expected_depth": expected_depth,
            "rp_rs": pl_ratror,
            "rp_rs_err": _sym_err("pl_ratrorerr1", "pl_ratrorerr2", 5),
            "a_rs": _f("pl_ratdor", 2),
            "inclination_deg": _f("pl_orbincl", 2),
            "eccentricity": _f("pl_orbeccen", 4),
            "semi_major_axis_au": _f("pl_orbsmax", 4),
            "radius_earth": pl_rade,
            "radius_jupiter": _f("pl_radj", 3),
            "mass_earth": _f("pl_bmasse", 2),
            "mass_jupiter": _f("pl_bmassj", 3),
            "density_g_cm3": _f("pl_dens", 2),
            "eq_temp_k": pl_eqt_k,
            "eq_temp_c": pl_eqt_c,
            "insolation_earth": _f("pl_insol", 1),
        },
        "star": {
            "name": host_name,
            "ra_str": r.get("rastr"),
            "dec_str": r.get("decstr"),
            "ra_deg": round(ra_deg, 5) if ra_deg is not None else None,
            "dec_deg": round(dec_deg, 5) if dec_deg is not None else None,
            "constellation": constellation["display"],
            "constellation_latin": constellation["latin"],
            "constellation_spanish": constellation["spanish"],
            "spectral_type": spec_info["spectral_type"],
            "spectral_class": spec_info["spectral_class"],
            "spectral_description": spec_info["description"],
            "teff_k": st_teff,
            "radius_solar": _f("st_rad", 3),
            "mass_solar": _f("st_mass", 3),
            "metallicity_feh": _f("st_met", 3),
            "logg": _f("st_logg", 3),
            "age_gyr": _f("st_age", 2),
            "distance_pc": sy_dist_pc,
            "distance_ly": sy_dist_ly,
            "vmag": _f("sy_vmag", 2),
            "gaiamag": _f("sy_gaiamag", 2),
            "num_planets": r.get("sy_pnum"),
        },
        "links": {
            "nasa_exoplanet_archive": f"https://exoplanetarchive.ipac.caltech.edu/overview/{quote_plus(host_name)}",
            "simbad": f"https://simbad.u-strasbg.fr/simbad/sim-basic?Ident={quote_plus(host_name)}",
            "aavso_vsx": f"https://www.aavso.org/vsx/index.php?view=results.submit1&ql=1&ident={quote_plus(host_name)}",
        },
    }

    try:
        cache_file.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    return profile
