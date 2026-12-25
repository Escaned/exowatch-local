"""Plate-solving geométrico local contra el catálogo oficial Gaia DR3 (ESA TAP).

Compara las estrellas detectadas en la imagen FITS del telescopio con el campo
real de Gaia DR3 (el mismo catálogo base que utiliza NextFinder) para calcular
las coordenadas de píxel exactas (x, y) de la estrella objetivo y las estrellas
de comparación de AAVSO VSP / Gaia.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from scipy.spatial import cKDTree  # type: ignore

from backend.config import DATA_DIR, ensure_runtime_dirs
from backend.services.fits_service import _detect_local_stars, _open_fits_data_and_header, compute_star_centroid

GAIA_TAP_URL = "https://gea.esac.esa.int/tap-server/tap/sync"


def _gaia_cache_path(ra_deg: float, dec_deg: float, radius_deg: float, max_mag: float) -> Path:
    ensure_runtime_dirs()
    cache_dir = DATA_DIR / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = f"gaia_{ra_deg:.2f}_{dec_deg:.2f}_{radius_deg:.2f}_{max_mag:.1f}".replace("-", "m").replace(".", "p")
    return cache_dir / f"{key}.json"


def fetch_gaia_dr3_stars(
    ra_deg: float,
    dec_deg: float,
    radius_deg: float = 0.75,
    max_mag: float = 13.5,
    limit: int = 90,
) -> list[dict[str, float]]:
    """Consulta las estrellas más brillantes de Gaia DR3 con caché local y reintentos."""
    cache_file = _gaia_cache_path(ra_deg, dec_deg, radius_deg, max_mag)
    if cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, list) and len(cached) >= 6:
                return cached
        except Exception:
            pass

    adql = (
        f"SELECT TOP {int(limit)} ra, dec, phot_g_mean_mag "
        "FROM gaiadr3.gaia_source "
        f"WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {float(ra_deg):.6f}, {float(dec_deg):.6f}, {float(radius_deg):.4f})) = 1 "
        f"AND phot_g_mean_mag < {float(max_mag):.2f} "
        "ORDER BY phot_g_mean_mag ASC"
    )
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.get(
                    GAIA_TAP_URL,
                    params={"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "json", "QUERY": adql},
                )
                if resp.status_code in {429, 502, 503, 504} and attempt < 2:
                    time.sleep(1.2 * (attempt + 1))
                    continue
                resp.raise_for_status()
                payload = resp.json()
            stars: list[dict[str, float]] = []
            for row in payload.get("data", []):
                if len(row) >= 3 and row[0] is not None and row[1] is not None:
                    stars.append({"ra": float(row[0]), "dec": float(row[1]), "mag": float(row[2])})
            if stars:
                try:
                    cache_file.write_text(json.dumps(stars), encoding="utf-8")
                except Exception:
                    pass
            return stars
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"No se pudo consultar Gaia DR3 (ESA TAP): {last_exc}")


def radec_to_tangent_arcsec(
    ra_arr: np.ndarray,
    dec_arr: np.ndarray,
    ra0_deg: float,
    dec0_deg: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Proyección gnomónica (plano tangente) en segundos de arco respecto a (ra0, dec0)."""
    ra = np.deg2rad(ra_arr)
    dec = np.deg2rad(dec_arr)
    ra0 = math.radians(ra0_deg)
    dec0 = math.radians(dec0_deg)
    dra = ra - ra0
    denom = math.sin(dec0) * np.sin(dec) + math.cos(dec0) * np.cos(dec) * np.cos(dra)
    xi = (np.cos(dec) * np.sin(dra)) / denom
    eta = (math.cos(dec0) * np.sin(dec) - np.sin(dec0) * np.cos(dec) * np.cos(dra)) / denom
    rad_to_arcsec = 180.0 * 3600.0 / math.pi
    return xi * rad_to_arcsec, eta * rad_to_arcsec


def _fit_similarity(src_xy: np.ndarray, dst_xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Ajusta una transformación rígida con escala (similarity transform): dst ≈ s * R @ src + t."""
    mu_s = src_xy.mean(axis=0)
    mu_d = dst_xy.mean(axis=0)
    s_c = src_xy - mu_s
    d_c = dst_xy - mu_d
    # Resolver con SVD (Umeyama)
    cov = (d_c.T @ s_c) / max(len(src_xy), 1)
    U, S, Vt = np.linalg.svd(cov)
    R = U @ Vt
    var_s = float(np.sum(s_c ** 2)) / max(len(src_xy), 1)
    scale = float(np.sum(S)) / max(var_s, 1e-12)
    M = scale * R
    t = mu_d - M @ mu_s
    return M, t


def solve_field_against_gaia(
    fits_path: str | Path,
    ra0_deg: float,
    dec0_deg: float,
    nominal_scale_arcsec: float = 5.0,
    aavso_comps: list[dict[str, Any]] | None = None,
    num_comps: int = 5,
    margin: int = 18,
) -> dict[str, Any]:
    """Resuelve la placa (plate solve) de la imagen FITS contra Gaia DR3."""
    path = Path(fits_path)
    data, _ = _open_fits_data_and_header(path)
    height, width = data.shape

    fov_w_deg = width * nominal_scale_arcsec / 3600.0
    fov_h_deg = height * nominal_scale_arcsec / 3600.0
    radius_deg = max(0.55, math.hypot(fov_w_deg, fov_h_deg) * 0.65)

    # 1. Estrellas detectadas en la imagen FITS (top 32 más brillantes)
    img_stars = _detect_local_stars(data, min_sep=10.0, margin=8, max_stars=32)
    if len(img_stars) < 5:
        return {"solved": False, "reason": "Muy pocas estrellas detectadas en la imagen FITS."}

    img_pts = np.array([[s["x"], s["y"]] for s in img_stars], dtype=np.float64)

    # 2. Catálogo Gaia DR3 en el campo (top 80 más brillantes)
    gaia_stars = fetch_gaia_dr3_stars(ra0_deg, dec0_deg, radius_deg=radius_deg, max_mag=13.5, limit=80)
    if len(gaia_stars) < 6:
        return {"solved": False, "reason": "Muy pocas estrellas obtenidas de Gaia DR3."}

    g_ra = np.array([s["ra"] for s in gaia_stars], dtype=np.float64)
    g_dec = np.array([s["dec"] for s in gaia_stars], dtype=np.float64)
    g_mag = np.array([s["mag"] for s in gaia_stars], dtype=np.float64)
    xi, eta = radec_to_tangent_arcsec(g_ra, g_dec, ra0_deg, dec0_deg)
    # Coordenadas del catálogo en escala nominal de píxeles
    cat_pts = np.column_stack([xi, eta]) / nominal_scale_arcsec

    # 3. Emparejamiento de pares de estrellas (invariant a rotación/espejo, tolerancia de escala ±15%)
    img_dists = np.linalg.norm(img_pts[:, None, :] - img_pts[None, :, :], axis=2)
    cat_dists = np.linalg.norm(cat_pts[:, None, :] - cat_pts[None, :, :], axis=2)

    # Indexar pares de catálogo ordenados por distancia para búsqueda rápida
    n_cat = len(cat_pts)
    n_img = len(img_pts)
    cat_pair_list: list[tuple[float, int, int]] = []
    for i in range(min(n_cat, 45)):
        for j in range(i + 1, min(n_cat, 45)):
            d = float(cat_dists[i, j])
            if 60.0 <= d <= 520.0:
                cat_pair_list.append((d, i, j))
    cat_pair_list.sort(key=lambda x: x[0])
    cat_pair_d = np.array([p[0] for p in cat_pair_list], dtype=np.float64)

    img_pair_list: list[tuple[float, int, int]] = []
    for i in range(min(n_img, 20)):
        for j in range(i + 1, min(n_img, 20)):
            d = float(img_dists[i, j])
            if 60.0 <= d <= 520.0:
                img_pair_list.append((d, i, j))
    img_pair_list.sort(key=lambda x: x[0], reverse=True)

    best_inliers: list[tuple[int, int]] = []
    best_M: np.ndarray | None = None
    best_t: np.ndarray | None = None
    best_rms = 999.0

    cat_tree = cKDTree(cat_pts)
    img_tree = cKDTree(img_pts)

    # Probar pares más largos de la imagen primero (mayor precisión angular)
    for d_img, i1, i2 in img_pair_list[:80]:
        lo = int(np.searchsorted(cat_pair_d, d_img * 0.85))
        hi = int(np.searchsorted(cat_pair_d, d_img * 1.15))
        v_img = img_pts[i2] - img_pts[i1]

        for k in range(lo, min(hi, len(cat_pair_list))):
            d_cat, c1, c2 = cat_pair_list[k]
            scale_est = d_img / max(d_cat, 1e-9)
            v_cat = cat_pts[c2] - cat_pts[c1]

            # Dos orientaciones posibles de par (c1->c2 o c2->c1) x (directa o espejo)
            for flip in (1.0, -1.0):
                vc = np.array([flip * v_cat[0], v_cat[1]], dtype=np.float64)
                ang = math.atan2(v_img[1], v_img[0]) - math.atan2(vc[1], vc[0])
                ca, sa = math.cos(ang), math.sin(ang)
                R = np.array([[ca, -sa], [sa, ca]], dtype=np.float64)
                F = np.array([[flip, 0.0], [0.0, 1.0]], dtype=np.float64)
                M = scale_est * (R @ F)

                for (ca_idx, cb_idx) in ((c1, c2), (c2, c1)):
                    t = img_pts[i1] - M @ cat_pts[ca_idx]
                    projected = (cat_pts @ M.T) + t
                    # Comprobar cuántos puntos proyectados caen cerca de estrellas de la imagen
                    dists, idxs = img_tree.query(projected, distance_upper_bound=6.0)
                    valid = np.isfinite(dists)
                    count = int(valid.sum())
                    if count > len(best_inliers) and count >= 6:
                        matched_cat = np.where(valid)[0]
                        matched_img = idxs[valid]
                        # Verificar que el objetivo (0, 0) caiga razonablemente dentro o cerca
                        tx, ty = float(t[0]), float(t[1])
                        if -60 <= tx <= width + 60 and -60 <= ty <= height + 60:
                            rms = float(np.sqrt(np.mean(dists[valid] ** 2)))
                            best_inliers = list(zip(matched_cat.tolist(), matched_img.tolist()))
                            best_M = M
                            best_t = t
                            best_rms = rms
                            if count >= 14 and rms < 2.2:
                                break
                if len(best_inliers) >= 14 and best_rms < 2.2:
                    break
            if len(best_inliers) >= 14 and best_rms < 2.2:
                break
        if len(best_inliers) >= 14 and best_rms < 2.2:
            break

    if best_M is None or best_t is None or len(best_inliers) < 6:
        return {
            "solved": False,
            "reason": "No se encontró coincidencia geométrica fiable entre la imagen y Gaia DR3.",
            "img_stars_count": len(img_stars),
            "gaia_stars_count": len(gaia_stars),
        }

    # 4. Refinar transformación usando todos los inliers + tolerancia más estricta
    for tol in (5.0, 3.0):
        src = np.array([cat_pts[ci] for ci, _ in best_inliers], dtype=np.float64)
        dst = np.array([img_pts[ii] for _, ii in best_inliers], dtype=np.float64)
        M_ref, t_ref = _fit_similarity(src, dst)
        projected = (cat_pts @ M_ref.T) + t_ref
        dists, idxs = img_tree.query(projected, distance_upper_bound=tol)
        valid = np.isfinite(dists)
        if int(valid.sum()) >= 6:
            matched_cat = np.where(valid)[0]
            matched_img = idxs[valid]
            best_inliers = list(zip(matched_cat.tolist(), matched_img.tolist()))
            best_M, best_t = M_ref, t_ref
            best_rms = float(np.sqrt(np.mean(dists[valid] ** 2)))

    # 5. Proyectar estrella objetivo (0, 0) a píxeles
    tx, ty = float(best_t[0]), float(best_t[1])
    target_in_bounds = 0 <= tx < width and 0 <= ty < height
    target_coords: list[int] | None = None
    if target_in_bounds:
        cent = compute_star_centroid(path, tx, ty, box_radius=10)
        target_coords = [cent["x"], cent["y"]]
    else:
        return {
            "solved": False,
            "reason": f"La solución encontrada sitúa el objetivo fuera de la imagen ({tx:.1f}, {ty:.1f}).",
        }

    # Escala real y ángulo de rotación calculados
    det = float(np.linalg.det(best_M))
    scale_factor = math.sqrt(abs(det))
    solved_scale = nominal_scale_arcsec / max(scale_factor, 1e-6)
    rotation_deg = math.degrees(math.atan2(float(best_M[1, 0]), float(best_M[0, 0])))

    # 6. Proyectar hasta num_comps estrellas de comparación (priorizar AAVSO VSP, luego Gaia DR3)
    comp_coords: list[list[int]] = []
    comp_details: list[dict[str, Any]] = []
    blocked = [(float(target_coords[0]), float(target_coords[1]))]
    min_sep = 20.0

    def _try_add_sky_star(s_ra: float, s_dec: float, source: str, label: str = "") -> None:
        if len(comp_coords) >= num_comps:
            return
        xi_s, eta_s = radec_to_tangent_arcsec(np.array([s_ra]), np.array([s_dec]), ra0_deg, dec0_deg)
        pt = np.array([xi_s[0], eta_s[0]], dtype=np.float64) / nominal_scale_arcsec
        px, py = best_M @ pt + best_t
        if not (margin <= px < width - margin and margin <= py < height - margin):
            return
        if any(math.hypot(px - bx, py - by) < min_sep for bx, by in blocked):
            return
        cent = compute_star_centroid(path, float(px), float(py), box_radius=10)
        if cent["snr_approx"] < 5.0:
            return
        coords = [cent["x"], cent["y"]]
        comp_coords.append(coords)
        blocked.append((float(coords[0]), float(coords[1])))
        comp_details.append({
            "coords": coords,
            "source": source,
            "label": label,
            "snr": float(cent["snr_approx"]),
            "ra": round(float(s_ra), 6),
            "dec": round(float(s_dec), 6),
        })

    if aavso_comps:
        from astropy.coordinates import Angle  # type: ignore

        for star in aavso_comps:
            try:
                raw_ra, raw_dec = star.get("ra"), star.get("dec")
                if raw_ra is None or raw_dec is None:
                    continue
                s_ra = Angle(str(raw_ra), unit="hourangle").degree if (":" in str(raw_ra) or " " in str(raw_ra)) else float(raw_ra)
                s_dec = Angle(str(raw_dec), unit="degree").degree if (":" in str(raw_dec) or " " in str(raw_dec)) else float(raw_dec)
                _try_add_sky_star(s_ra, s_dec, "aavso_vsp_solved", str(star.get("auid", star.get("label", ""))))
            except Exception:
                continue

    # Completar con estrellas Gaia DR3 confirmadas dentro del campo (evitando las demasiado brillantes/saturadas)
    if len(comp_coords) < num_comps:
        gaia_by_mag = sorted(gaia_stars, key=lambda s: abs(s["mag"] - 11.8))
        for gs in gaia_by_mag:
            if len(comp_coords) >= num_comps:
                break
            _try_add_sky_star(gs["ra"], gs["dec"], "gaia_dr3_solved", f"G={gs['mag']:.2f}")

    return {
        "solved": True,
        "target_coords": target_coords,
        "target_source": "gaia_dr3_platesolve",
        "comp_coords": comp_coords,
        "comp_details": comp_details,
        "matched_stars": len(best_inliers),
        "rms_pixels": round(best_rms, 2),
        "pixel_scale_arcsec": round(solved_scale, 3),
        "rotation_deg": round(rotation_deg, 2),
        "flipped": det < 0,
        "wcs_used": True,
        "notes": [
            f"Plate-solving real contra Gaia DR3: {len(best_inliers)} estrellas coincidentes (error RMS {best_rms:.2f} px).",
            f"Escala: {solved_scale:.2f}\"/px · Rotación: {rotation_deg:.1f}°" + (" (espejo)" if det < 0 else "") + ".",
            f"Objetivo proyectado en píxeles: {target_coords}.",
            f"{len(comp_coords)} estrella(s) de comparación confirmadas contra Gaia DR3 / AAVSO VSP.",
        ],
    }
