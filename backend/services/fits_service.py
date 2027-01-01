"""Servicio de lectura, limpieza visual, geometría WCS y centroide de imágenes FITS."""

from __future__ import annotations

import io
import math
import shutil
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

FITS_EXTENSIONS = (".fits", ".fits.gz", ".fit", ".fts")


def is_fits_file(path: Path) -> bool:
    name = path.name.lower()
    return path.is_file() and any(name.endswith(ext) for ext in FITS_EXTENSIONS)


def list_fits_files(fits_dir: str | Path) -> dict[str, Any]:
    """Lista archivos FITS activos y movidos a 'Bad Images'."""
    directory = Path(fits_dir)
    if not directory.is_dir():
        raise FileNotFoundError(f"La carpeta FITS no existe: {directory}")

    active = sorted(p.name for p in directory.iterdir() if is_fits_file(p))
    bad_dir = directory / "Bad Images"
    removed = sorted(p.name for p in bad_dir.iterdir() if is_fits_file(p)) if bad_dir.is_dir() else []
    inits_files = sorted(
        p.name for p in directory.iterdir() if p.is_file() and p.suffix.lower() == ".json"
    )

    return {
        "fits_dir": str(directory),
        "active": active,
        "removed": removed,
        "inits_files": inits_files,
        "total_active": len(active),
        "total_removed": len(removed),
        "first_image": str(directory / active[0]) if active else None,
    }


def _open_fits_data_and_header(path: Path) -> tuple[np.ndarray, dict[str, Any]]:
    from astropy.io import fits  # type: ignore

    with fits.open(path, memmap=False) as hdul:
        target_hdu = None
        for hdu in hdul:
            if hdu.data is not None and getattr(hdu.data, "ndim", 0) >= 2:
                target_hdu = hdu
                break
        if target_hdu is None:
            raise ValueError(f"El archivo FITS no contiene datos de imagen 2D: {path.name}")
        data = np.asarray(target_hdu.data, dtype=np.float64)
        if data.ndim > 2:
            data = data[0]
        header = dict(target_hdu.header)
    return data, header


def compute_zscale_png(
    fits_path: str | Path,
    max_size: int | None = None,
    colormap: str = "viridis",
) -> tuple[bytes, int, int]:
    """Renderiza una imagen FITS a PNG con estiramiento astronómico de alto contraste (asinh + percentiles)."""
    path = Path(fits_path)
    if not path.is_file():
        raise FileNotFoundError(f"No se encontró el archivo FITS: {path}")

    data, _ = _open_fits_data_and_header(path)
    height, width = data.shape

    finite = data[np.isfinite(data)]
    if finite.size == 0:
        norm = np.zeros_like(data, dtype=np.uint8)
    else:
        med = float(np.nanmedian(finite))
        p5, p99 = np.nanpercentile(finite, [5.0, 99.6])
        mad = float(np.nanmedian(np.abs(finite - med))) * 1.4826
        # Fijar el fondo del cielo cerca del negro para que las estrellas destaquen con claridad
        vmin = max(float(p5), med - 0.5 * mad) if mad > 0 else float(p5)
        vmax = float(p99)
        if not math.isfinite(vmin) or not math.isfinite(vmax) or vmax <= vmin:
            vmin, vmax = float(np.nanmin(finite)), float(np.nanmax(finite))
        if vmax <= vmin:
            vmax = vmin + 1.0

        scaled = np.clip((data - vmin) / (vmax - vmin), 0.0, 1.0)
        scaled = np.nan_to_num(scaled, nan=0.0)
        # Estiramiento no lineal asinh: realza estrellas débiles sin saturar ni lavar el fondo
        alpha = 10.0
        stretched = np.arcsinh(alpha * scaled) / math.asinh(alpha)
        norm = (np.clip(stretched, 0.0, 1.0) * 255.0).astype(np.uint8)

    if colormap == "viridis":
        import matplotlib as mpl  # type: ignore

        cmap = mpl.colormaps["viridis"]
        rgba = (cmap(norm / 255.0) * 255.0).astype(np.uint8)
        img = Image.fromarray(rgba[:, :, :3], mode="RGB")
    else:
        img = Image.fromarray(norm, mode="L").convert("RGB")

    # Mantener origen en esquina inferior izquierda para que coordenadas X,Y mostradas al usuario coincidan con EXOTIC
    img = img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)

    if max_size and max(width, height) > max_size:
        img.thumbnail((max_size, max_size), Image.Resampling.BILINEAR)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), width, height


def get_fits_geometry(fits_path: str | Path, telescope: str = "MicroObservatory") -> dict[str, Any]:
    """Replica y mejora telescope_field_geometry() del cuaderno EXOTIC Standard."""
    path = Path(fits_path)
    data, header = _open_fits_data_and_header(path)
    height, width = data.shape

    obs_date = str(header.get("DATE-OBS", header.get("DATE", ""))).strip()
    if "T" in obs_date:
        obs_date = obs_date.split("T", 1)[0]

    default_width_deg = (
        width * 5.0 / 3600.0 if telescope == "MicroObservatory" else 38.42 / 60.0
    )
    geometry: dict[str, Any] = {
        "width_pixels": int(width),
        "height_pixels": int(height),
        "width_deg": float(default_width_deg),
        "height_deg": float(default_width_deg * height / max(width, 1)),
        "source": (
            "MicroObservatory main camera, approximate 5 arcsec/pixel"
            if telescope == "MicroObservatory"
            else "Exoplanet Watch .4 Meter nominal field"
        ),
        "obs_date": obs_date,
        "filter": str(header.get("FILTER", "CV")).strip(),
        "exposure_sec": header.get("EXPTIME", header.get("EXPOSURE")),
    }

    try:
        from astropy.io import fits  # type: ignore
        from astropy.wcs import WCS  # type: ignore
        from astropy.wcs.utils import proj_plane_pixel_scales  # type: ignore

        with fits.open(path, memmap=False) as hdul:
            wcs_header = next(
                (h.header for h in hdul if h.header.get("NAXIS", 0) >= 2),
                hdul[0].header,
            )
        wcs = WCS(wcs_header)
        if wcs.has_celestial:
            sky = wcs.celestial
            scales = proj_plane_pixel_scales(sky)
            ra, dec = sky.pixel_to_world_values((width - 1) / 2.0, (height - 1) / 2.0)
            w_deg = float(abs(scales[0]) * width)
            h_deg = float(abs(scales[1]) * height)
            if all(math.isfinite(v) for v in (w_deg, h_deg, float(ra), float(dec))) and min(w_deg, h_deg) > 0:
                geometry.update(
                    {
                        "width_deg": w_deg,
                        "height_deg": h_deg,
                        "ra_deg": float(ra),
                        "dec_deg": float(dec),
                        "source": "Science image FITS WCS",
                    }
                )
        elif header.get("SECPIX", header.get("PIXSCALE")) is not None:
            scale = abs(float(header.get("SECPIX", header.get("PIXSCALE")))) / 3600.0
            if math.isfinite(scale) and scale > 0:
                geometry.update(
                    {
                        "width_deg": scale * width,
                        "height_deg": scale * height,
                        "source": "Science image FITS pixel scale",
                    }
                )
    except Exception:
        pass

    return geometry


def compute_star_centroid(
    fits_path: str | Path,
    click_x: float,
    click_y: float,
    box_radius: int = 10,
) -> dict[str, Any]:
    """Calcula el centroide ponderado por flujo alrededor de un clic (x, y) en coordenadas FITS."""
    data, _ = _open_fits_data_and_header(Path(fits_path))
    height, width = data.shape

    cx = int(round(click_x))
    cy = int(round(click_y))
    x0 = max(0, cx - box_radius)
    x1 = min(width, cx + box_radius + 1)
    y0 = max(0, cy - box_radius)
    y1 = min(height, cy + box_radius + 1)

    patch = data[y0:y1, x0:x1]
    if patch.size == 0 or not np.any(np.isfinite(patch)):
        return {
            "x": max(0, min(width - 1, cx)),
            "y": max(0, min(height - 1, cy)),
            "x_float": float(click_x),
            "y_float": float(click_y),
            "peak": 0.0,
            "snr_approx": 0.0,
        }

    clean = np.nan_to_num(patch, nan=float(np.nanmedian(patch)))
    bg = float(np.median(clean))
    std = float(np.std(clean)) or 1.0
    weights = np.clip(clean - bg, 0.0, None)
    total = float(weights.sum())

    if total <= 0:
        return {
            "x": max(0, min(width - 1, cx)),
            "y": max(0, min(height - 1, cy)),
            "x_float": float(click_x),
            "y_float": float(click_y),
            "peak": float(clean.max()),
            "snr_approx": 0.0,
        }

    yy, xx = np.mgrid[y0:y1, x0:x1]
    x_cent = float((xx * weights).sum() / total)
    y_cent = float((yy * weights).sum() / total)
    peak = float(clean.max())

    return {
        "x": int(round(x_cent)),
        "y": int(round(y_cent)),
        "x_float": round(x_cent, 2),
        "y_float": round(y_cent, 2),
        "peak": round(peak, 2),
        "snr_approx": round((peak - bg) / std, 2),
    }


def _detect_local_stars(
    data: np.ndarray,
    exclude_points: list[tuple[float, float]] | None = None,
    min_sep: float = 20.0,
    margin: int = 20,
    max_stars: int = 40,
) -> list[dict[str, float]]:
    """Detecta estrellas aisladas y no saturadas en la imagen usando picos locales."""
    from scipy.ndimage import maximum_filter  # type: ignore

    height, width = data.shape
    clean = np.nan_to_num(data, nan=float(np.nanmedian(data)))
    bg = float(np.median(clean))
    mad = float(np.median(np.abs(clean - bg))) * 1.4826
    sigma = mad if mad > 0 else (float(np.std(clean)) or 1.0)
    sat_limit = float(np.percentile(clean, 99.98)) * 0.95
    if sat_limit <= bg + 10 * sigma:
        sat_limit = float(np.max(clean)) * 0.95

    threshold = bg + 6.0 * sigma
    local_max = maximum_filter(clean, size=11) == clean
    mask = local_max & (clean > threshold) & (clean < sat_limit)

    ys, xs = np.where(mask)
    candidates: list[dict[str, float]] = []
    for y, x in zip(ys, xs):
        if x < margin or x >= width - margin or y < margin or y >= height - margin:
            continue
        candidates.append({"x": float(x), "y": float(y), "peak": float(clean[y, x]), "snr": float((clean[y, x] - bg) / sigma)})

    # Ordenar de más brillante a más débil
    candidates.sort(key=lambda s: s["peak"], reverse=True)

    selected: list[dict[str, float]] = []
    blocked = list(exclude_points or [])
    for cand in candidates:
        cx, cy = cand["x"], cand["y"]
        if any(math.hypot(cx - bx, cy - by) < min_sep for bx, by in blocked):
            continue
        if any(math.hypot(cx - s["x"], cy - s["y"]) < min_sep for s in selected):
            continue
        selected.append(cand)
        if len(selected) >= max_stars:
            break
    return selected


def auto_detect_target_and_comps(
    fits_path: str | Path,
    ra_deg: float | None = None,
    dec_deg: float | None = None,
    aavso_comps: list[dict[str, Any]] | None = None,
    num_comps: int = 5,
    margin: int = 20,
    min_sep: float = 22.0,
    exclude_coords: list[list[int]] | None = None,
) -> dict[str, Any]:
    """Selecciona automáticamente la estrella objetivo y hasta N estrellas de comparación.

    Usa WCS + coordenadas NASA (si están disponibles) para el objetivo, y prioriza
    estrellas de comparación oficiales de AAVSO VSP proyectadas con WCS; completa
    las restantes con estrellas locales aisladas de brillo similar.
    """
    path = Path(fits_path)
    data, _ = _open_fits_data_and_header(path)
    height, width = data.shape

    wcs_sky = None
    try:
        from astropy.io import fits  # type: ignore
        from astropy.wcs import WCS  # type: ignore

        with fits.open(path, memmap=False) as hdul:
            wcs_header = next(
                (h.header for h in hdul if h.header.get("NAXIS", 0) >= 2),
                hdul[0].header,
            )
        w = WCS(wcs_header)
        if w.has_celestial:
            wcs_sky = w.celestial
    except Exception:
        wcs_sky = None

    notes: list[str] = []
    target_coords: list[int] | None = None
    target_peak = 0.0
    target_source = "none"

    # 1. Estrella objetivo
    if wcs_sky is not None and ra_deg is not None and dec_deg is not None:
        try:
            px, py = wcs_sky.world_to_pixel_values(float(ra_deg), float(dec_deg))
            if math.isfinite(px) and math.isfinite(py) and margin <= px < width - margin and margin <= py < height - margin:
                cent = compute_star_centroid(path, float(px), float(py), box_radius=10)
                target_coords = [cent["x"], cent["y"]]
                target_peak = cent["peak"]
                target_source = "wcs_nasa"
                notes.append(f"Objetivo localizado por WCS + NASA en {target_coords}.")
            else:
                notes.append("Las coordenadas RA/Dec caen fuera de los márgenes de la imagen FITS.")
        except Exception as exc:
            notes.append(f"No se pudo proyectar RA/Dec con WCS: {exc}")

    if target_coords is None:
        # Respaldo: estrella aislada más cercana al centro de la imagen
        local_all = _detect_local_stars(data, min_sep=min_sep, margin=margin, max_stars=50)
        if not local_all:
            raise ValueError("No se detectaron estrellas suficientemente brillantes en la imagen FITS.")
        cx, cy = width / 2.0, height / 2.0
        best = min(local_all, key=lambda s: math.hypot(s["x"] - cx, s["y"] - cy))
        cent = compute_star_centroid(path, best["x"], best["y"], box_radius=10)
        target_coords = [cent["x"], cent["y"]]
        target_peak = cent["peak"]
        target_source = "local_center_fallback"
        notes.append("Sin WCS válido para proyectar el objetivo; se eligió la estrella más cercana al centro (verifícala visualmente).")

    # 2. Estrellas de comparación (priorizar AAVSO VSP proyectadas con WCS)
    comp_coords: list[list[int]] = []
    comp_details: list[dict[str, Any]] = []
    blocked: list[tuple[float, float]] = [(float(target_coords[0]), float(target_coords[1]))]
    for ex in exclude_coords or []:
        if len(ex) >= 2:
            blocked.append((float(ex[0]), float(ex[1])))

    if wcs_sky is not None and aavso_comps:
        from astropy.coordinates import Angle  # type: ignore

        for star in aavso_comps:
            if len(comp_coords) >= num_comps:
                break
            try:
                raw_ra = star.get("ra")
                raw_dec = star.get("dec")
                if raw_ra is None or raw_dec is None:
                    continue
                s_ra = Angle(str(raw_ra), unit="hourangle").degree if ":" in str(raw_ra) or " " in str(raw_ra) else float(raw_ra)
                s_dec = Angle(str(raw_dec), unit="degree").degree if ":" in str(raw_dec) or " " in str(raw_dec) else float(raw_dec)
                px, py = wcs_sky.world_to_pixel_values(s_ra, s_dec)
                if not (math.isfinite(px) and math.isfinite(py)):
                    continue
                if not (margin <= px < width - margin and margin <= py < height - margin):
                    continue
                if any(math.hypot(px - bx, py - by) < min_sep for bx, by in blocked):
                    continue
                cent = compute_star_centroid(path, float(px), float(py), box_radius=10)
                if cent["snr_approx"] < 5.0:
                    continue
                coords = [cent["x"], cent["y"]]
                comp_coords.append(coords)
                blocked.append((float(coords[0]), float(coords[1])))
                comp_details.append({"coords": coords, "source": "aavso_vsp", "label": star.get("auid", ""), "snr": cent["snr_approx"]})
            except Exception:
                continue
        if comp_coords:
            notes.append(f"{len(comp_coords)} comparación(es) obtenida(s) desde AAVSO VSP + WCS.")

    # 3. Completar hasta num_comps con estrellas locales de brillo similar/superior al objetivo
    if len(comp_coords) < num_comps:
        local_stars = _detect_local_stars(data, exclude_points=blocked, min_sep=min_sep, margin=margin, max_stars=60)
        # Preferir estrellas cercanas en brillo al objetivo (o ligeramente más brillantes)
        local_stars.sort(key=lambda s: abs(math.log10(max(s["peak"], 1.0) / max(target_peak, 1.0))))
        added_local = 0
        for star in local_stars:
            if len(comp_coords) >= num_comps:
                break
            cent = compute_star_centroid(path, star["x"], star["y"], box_radius=10)
            coords = [cent["x"], cent["y"]]
            if any(math.hypot(coords[0] - bx, coords[1] - by) < min_sep for bx, by in blocked):
                continue
            comp_coords.append(coords)
            blocked.append((float(coords[0]), float(coords[1])))
            comp_details.append({"coords": coords, "source": "local_detection", "snr": cent["snr_approx"]})
            added_local += 1
        if added_local:
            notes.append(f"{added_local} comparación(es) completada(s) por detección local de estrellas en el FITS.")

    return {
        "target_coords": target_coords,
        "target_source": target_source,
        "comp_coords": comp_coords,
        "comp_details": comp_details,
        "wcs_used": wcs_sky is not None,
        "notes": notes,
    }


def toggle_fits_image(
    fits_dir: str | Path,
    filename: str,
    action: str,
    mass_mode: bool = False,
) -> dict[str, Any]:
    """Mueve una imagen (o un bloque si mass_mode=True) a/desde 'Bad Images'."""
    directory = Path(fits_dir)
    bad_dir = directory / "Bad Images"
    bad_dir.mkdir(parents=True, exist_ok=True)

    # Evitar path traversal
    safe_name = Path(filename).name
    if safe_name != filename:
        raise ValueError("Nombre de archivo inválido.")

    all_active = sorted(p.name for p in directory.iterdir() if is_fits_file(p))
    all_removed = sorted(p.name for p in bad_dir.iterdir() if is_fits_file(p))
    all_sorted = sorted(set(all_active + all_removed))

    if safe_name not in all_sorted:
        raise FileNotFoundError(f"Imagen no encontrada: {safe_name}")

    idx = all_sorted.index(safe_name)
    affected: list[str] = []

    if action == "remove":
        targets = all_sorted[: idx + 1] if mass_mode else [safe_name]
        for name in targets:
            src = directory / name
            dst = bad_dir / name
            if src.is_file():
                shutil.move(str(src), str(dst))
                affected.append(name)
    elif action == "restore":
        targets = all_sorted[idx:] if mass_mode else [safe_name]
        for name in targets:
            src = bad_dir / name
            dst = directory / name
            if src.is_file():
                shutil.move(str(src), str(dst))
                affected.append(name)
    else:
        raise ValueError(f"Acción inválida: {action}")

    listing = list_fits_files(directory)
    listing["affected"] = affected
    return listing


def discard_fits_batch(fits_dir: str | Path, filenames: list[str]) -> dict[str, Any]:
    """Mueve un lote explícito de imágenes activas a 'Bad Images'."""
    directory = Path(fits_dir)
    bad_dir = directory / "Bad Images"
    bad_dir.mkdir(parents=True, exist_ok=True)
    affected: list[str] = []
    for fname in filenames:
        safe_name = Path(fname).name
        if safe_name != fname:
            continue
        src = directory / safe_name
        dst = bad_dir / safe_name
        if src.is_file():
            shutil.move(str(src), str(dst))
            affected.append(safe_name)
    listing = list_fits_files(directory)
    listing["affected"] = affected
    return listing


def _parse_iso_to_utc(raw: Any):
    """Parsea una fecha ISO-8601 (con o sin zona horaria tipo '-0700') a datetime UTC."""
    from datetime import datetime, timezone

    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # Normalizar '-0700' -> '-07:00' para compatibilidad total con fromisoformat
    if len(s) >= 5 and s[-5] in {"+", "-"} and s[-4:].isdigit():
        s = f"{s[:-2]}:{s[-2:]}"
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _header_float(header: dict[str, Any], keys: list[str]) -> float | None:
    for k in keys:
        v = header.get(k)
        if v is None:
            continue
        try:
            f = float(v)
            if math.isfinite(f):
                return f
        except (TypeError, ValueError):
            continue
    return None


def get_observation_telemetry(
    fits_dir: str | Path,
    fallback_ra_deg: float | None = None,
    fallback_dec_deg: float | None = None,
) -> dict[str, Any]:
    """Lee solo cabeceras FITS y calcula hora UT, duración, altura (°), airmass y WEATHER."""
    from datetime import timedelta

    from astropy.coordinates import AltAz, Angle, EarthLocation, SkyCoord  # type: ignore
    from astropy.io import fits  # type: ignore
    from astropy.time import Time  # type: ignore
    import astropy.units as u  # type: ignore

    directory = Path(fits_dir)
    if not directory.is_dir():
        raise FileNotFoundError(f"La carpeta FITS no existe: {directory}")

    listing = list_fits_files(directory)
    bad_dir = directory / "Bad Images"
    all_entries: list[tuple[str, str, Path]] = []
    for f in listing["active"]:
        all_entries.append((f, "active", directory / f))
    for f in listing["removed"]:
        all_entries.append((f, "removed", bad_dir / f))

    frames: list[dict[str, Any]] = []
    observatory = None
    weather_score = None
    exposure_sec = None
    site_lat = None
    site_lon = None
    site_height = 0.0

    for fname, bucket, fpath in all_entries:
        try:
            with fits.open(fpath, memmap=True) as hdul:
                hdr = dict(
                    next(
                        (h.header for h in hdul if h.header.get("NAXIS", 0) >= 2),
                        hdul[0].header,
                    )
                )
        except Exception:
            continue

        dt_start = _parse_iso_to_utc(hdr.get("DATE-OBS") or hdr.get("DATE"))
        dt_end = _parse_iso_to_utc(hdr.get("DATE-END"))
        exp = _header_float(hdr, ["EXPTIME", "EXPOSURE"])
        if exp is not None and exposure_sec is None:
            exposure_sec = round(exp, 1)
        if dt_start is not None and dt_end is None and exp is not None:
            dt_end = dt_start + timedelta(seconds=exp)

        if observatory is None and hdr.get("OBSERVAT"):
            observatory = str(hdr.get("OBSERVAT")).strip()
        w_val = _header_float(hdr, ["WEATHER"])
        if w_val is not None and weather_score is None and w_val >= 0:
            weather_score = int(round(w_val))

        lat = _header_float(hdr, ["LATITUDE", "SITELAT"])
        lon = _header_float(hdr, ["LONGITUD", "SITELONG", "LONG"])
        hgt = _header_float(hdr, ["HEIGHT", "SITEELEV", "ELEVATIO"])
        if lat is not None and site_lat is None:
            site_lat = lat
        if lon is not None and site_lon is None:
            site_lon = lon
        if hgt is not None and site_height == 0.0:
            site_height = hgt

        raw_ra = hdr.get("RA", hdr.get("OBJCTRA"))
        raw_dec = hdr.get("DEC", hdr.get("OBJCTDEC"))
        ra_deg = None
        dec_deg = None
        try:
            if raw_ra is not None:
                ra_deg = (
                    float(Angle(str(raw_ra), unit="hourangle").degree)
                    if (":" in str(raw_ra) or " " in str(raw_ra))
                    else float(raw_ra)
                )
            if raw_dec is not None:
                dec_deg = (
                    float(Angle(str(raw_dec), unit="degree").degree)
                    if (":" in str(raw_dec) or " " in str(raw_dec))
                    else float(raw_dec)
                )
        except Exception:
            ra_deg, dec_deg = None, None

        if ra_deg is None:
            ra_deg = fallback_ra_deg
        if dec_deg is None:
            dec_deg = fallback_dec_deg

        hdr_alt = _header_float(hdr, ["OBJCTALT", "ALT", "EL", "ALTITUDE"])
        hdr_az = _header_float(hdr, ["OBJCTAZ", "AZ", "AZIMUTH"])
        hdr_airmass = _header_float(hdr, ["AIRMASS"])

        frames.append({
            "filename": fname,
            "bucket": bucket,
            "dt_start": dt_start,
            "dt_end": dt_end,
            "time_utc": dt_start.strftime("%H:%M:%S") if dt_start else None,
            "date_utc": dt_start.strftime("%Y-%m-%d") if dt_start else None,
            "timestamp_epoch": dt_start.timestamp() if dt_start else None,
            "exposure_sec": round(exp, 1) if exp is not None else None,
            "alt_deg": round(hdr_alt, 1) if hdr_alt is not None else None,
            "az_deg": round(hdr_az, 1) if hdr_az is not None else None,
            "airmass": round(hdr_airmass, 2) if hdr_airmass is not None else None,
            "ra_deg": ra_deg,
            "dec_deg": dec_deg,
            "quality_flag": "unknown",
        })

    # Calcular AltAz / airmass en una sola llamada vectorizada de Astropy para las tomas que no lo traen
    to_compute = [
        idx
        for idx, fr in enumerate(frames)
        if fr["alt_deg"] is None
        and fr["dt_start"] is not None
        and fr["ra_deg"] is not None
        and fr["dec_deg"] is not None
        and site_lat is not None
        and site_lon is not None
    ]
    if to_compute:
        try:
            location = EarthLocation(
                lat=site_lat * u.deg,
                lon=site_lon * u.deg,
                height=site_height * u.m,
            )
            times = Time([frames[i]["dt_start"] for i in to_compute], scale="utc")
            coords = SkyCoord(
                ra=[frames[i]["ra_deg"] for i in to_compute] * u.deg,
                dec=[frames[i]["dec_deg"] for i in to_compute] * u.deg,
                frame="icrs",
            )
            altaz = coords.transform_to(AltAz(obstime=times, location=location))
            for pos, frame_idx in enumerate(to_compute):
                alt_val = float(altaz.alt[pos].deg)
                az_val = float(altaz.az[pos].deg)
                frames[frame_idx]["alt_deg"] = round(alt_val, 1)
                frames[frame_idx]["az_deg"] = round(az_val, 1)
                if alt_val > 0:
                    secz = float(altaz.secz[pos])
                    if math.isfinite(secz) and secz > 0:
                        frames[frame_idx]["airmass"] = round(secz, 2)
        except Exception:
            pass

    # Clasificar cada toma según altura / airmass
    for fr in frames:
        alt = fr["alt_deg"]
        am = fr["airmass"]
        if alt is not None:
            if alt >= 30.0:
                fr["quality_flag"] = "good"
            elif alt >= 20.0:
                fr["quality_flag"] = "warn"
            else:
                fr["quality_flag"] = "low"
        elif am is not None:
            if am <= 2.0:
                fr["quality_flag"] = "good"
            elif am <= 2.9:
                fr["quality_flag"] = "warn"
            else:
                fr["quality_flag"] = "low"

    # Ordenar cronológicamente
    frames.sort(key=lambda f: (f["timestamp_epoch"] or 0.0, f["filename"]))

    active_frames = [f for f in frames if f["bucket"] == "active"]
    timed_active = [f for f in active_frames if f["dt_start"] is not None]
    start_dt = timed_active[0]["dt_start"] if timed_active else None
    end_dt = (timed_active[-1]["dt_end"] or timed_active[-1]["dt_start"]) if timed_active else None
    duration_hours = (
        round((end_dt - start_dt).total_seconds() / 3600.0, 2)
        if (start_dt is not None and end_dt is not None)
        else None
    )

    alts = [f["alt_deg"] for f in active_frames if f["alt_deg"] is not None]
    ams = [f["airmass"] for f in active_frames if f["airmass"] is not None]
    low_alt_files = [f["filename"] for f in active_frames if f["quality_flag"] == "low"]

    # Limpiar objetos datetime antes de serializar a JSON
    public_frames = []
    for f in frames:
        public_frames.append({
            "filename": f["filename"],
            "bucket": f["bucket"],
            "time_utc": f["time_utc"],
            "date_utc": f["date_utc"],
            "timestamp_epoch": f["timestamp_epoch"],
            "exposure_sec": f["exposure_sec"],
            "alt_deg": f["alt_deg"],
            "az_deg": f["az_deg"],
            "airmass": f["airmass"],
            "quality_flag": f["quality_flag"],
        })

    summary = {
        "obs_date_utc": start_dt.strftime("%Y-%m-%d") if start_dt else None,
        "start_utc": start_dt.strftime("%H:%M:%S") if start_dt else None,
        "end_utc": end_dt.strftime("%H:%M:%S") if end_dt else None,
        "duration_hours": duration_hours,
        "exposure_sec": exposure_sec,
        "observatory": observatory,
        "weather_score": weather_score,
        "start_alt_deg": active_frames[0]["alt_deg"] if active_frames else None,
        "end_alt_deg": active_frames[-1]["alt_deg"] if active_frames else None,
        "min_alt_deg": min(alts) if alts else None,
        "max_alt_deg": max(alts) if alts else None,
        "start_airmass": active_frames[0]["airmass"] if active_frames else None,
        "end_airmass": active_frames[-1]["airmass"] if active_frames else None,
        "max_airmass": max(ams) if ams else None,
        "low_alt_count": len(low_alt_files),
        "low_alt_files": low_alt_files,
        "total_active": len(active_frames),
        "total_removed": len(frames) - len(active_frames),
    }

    return {"summary": summary, "frames": public_frames}
