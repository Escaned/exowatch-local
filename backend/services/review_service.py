"""Parseo de reportes AAVSO_*.txt y control obligatorio de valoración humana."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from backend.services.session_store import now_iso


def _percentile(sorted_vals: list[float], pct: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def _extract_exotic_fit_metrics(headers: dict[str, str]) -> dict[str, Any]:
    """Extrae parámetros del ajuste de EXOTIC si están presentes en #RESULTS=..."""
    raw = headers.get("RESULTS", "")
    fit: dict[str, Any] = {}
    if not raw:
        return fit
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            def _num(keys: list[str]) -> float | None:
                for k in keys:
                    v = parsed.get(k)
                    if v is not None:
                        try:
                            f = float(v)
                            if math.isfinite(f):
                                return f
                        except (TypeError, ValueError):
                            continue
                return None

            rp = _num(["Rp/R*", "rp_rs", "rprs", "Rp/Rs"])
            rp_err = _num(["Rp/R* Uncertainty", "rp_rs_err", "rprs_err"])
            tmid = _num(["Tc (BJD_TDB)", "Tmid", "tmid", "tc"])
            tmid_err = _num(["Tc Uncertainty", "tmid_err", "tc_err"])
            chi2 = _num(["Reduced Chi-squared", "chi2_red", "red_chi2"])
            rms = _num(["Residual RMS", "rms", "scatter"])
            if rp is not None:
                fit["rp_rs"] = round(rp, 5)
                fit["fitted_depth"] = round(rp ** 2, 5)
            if rp_err is not None:
                fit["rp_rs_err"] = round(abs(rp_err), 5)
            if tmid is not None:
                fit["tmid"] = round(tmid, 6)
            if tmid_err is not None:
                fit["tmid_err"] = round(abs(tmid_err), 6)
            if chi2 is not None:
                fit["chi2_red"] = round(chi2, 3)
            if rms is not None:
                fit["rms"] = round(rms, 5)
    except Exception:
        pass
    return fit


def _compute_quality_summary(
    *,
    point_count: int,
    duration_hours: float | None,
    has_valid_obscode: bool,
    snr_per_point: float | None,
    snr_vs_rms: float | None,
    depth_ratio_vs_nasa: float | None,
    chi2_red: float | None,
) -> dict[str, Any]:
    """Calcula un semáforo orientativo de calidad (nunca bloquea la decisión humana)."""
    issues: list[str] = []
    positives: list[str] = []
    score = 0  # Mayor = mejor

    if not has_valid_obscode:
        issues.append("Falta #OBSCODE válido para enviar a AAVSO.")

    if point_count >= 40:
        positives.append(f"Buen número de puntos ({point_count}).")
        score += 2
    elif point_count >= 25:
        positives.append(f"Número aceptable de puntos ({point_count}).")
        score += 1
    else:
        issues.append(f"Pocos puntos ({point_count}); ideal ≥ 40 repartidos antes, durante y después.")
        score -= 1

    if duration_hours is not None:
        if duration_hours >= 2.5:
            positives.append(f"Cobertura temporal amplia ({duration_hours:.2f} h).")
            score += 1
        elif duration_hours < 1.5:
            issues.append(f"Cobertura temporal corta ({duration_hours:.2f} h); puede faltar baseline.")
            score -= 1

    best_snr = snr_vs_rms if snr_vs_rms is not None else snr_per_point
    if best_snr is not None:
        if best_snr >= 2.0:
            positives.append(f"Buena relación señal/ruido (SNR ≈ {best_snr:.2f}).")
            score += 2
        elif best_snr >= 1.0:
            positives.append(f"Señal moderada frente al ruido (SNR ≈ {best_snr:.2f}).")
            score += 1
        else:
            issues.append(f"Ruido elevado frente a la caída (SNR ≈ {best_snr:.2f} < 1.0).")
            score -= 2

    if depth_ratio_vs_nasa is not None:
        if 0.6 <= depth_ratio_vs_nasa <= 1.5:
            positives.append(f"Profundidad coherente con NASA ({depth_ratio_vs_nasa:.2f}×).")
            score += 1
        else:
            issues.append(f"Profundidad alejada del valor NASA ({depth_ratio_vs_nasa:.2f}×); revisa outliers o comparaciones.")
            score -= 1

    if chi2_red is not None:
        if 0.5 <= chi2_red <= 1.8:
            positives.append(f"χ² reducido razonable ({chi2_red:.2f}).")
            score += 1
        else:
            issues.append(f"χ² reducido fuera del rango típico ({chi2_red:.2f}).")
            score -= 1

    if not has_valid_obscode or score <= -1:
        level = "BAJA"
        label = "Calidad baja / Ruidosa — revisar con mucho cuidado"
    elif score >= 4:
        level = "ALTA"
        label = "Calidad alta — datos prometedores para validar"
    else:
        level = "REVISAR"
        label = "Calidad media — inspeccionar curvas y Triangle antes de aprobar"

    return {
        "level": level,
        "label": label,
        "positives": positives,
        "issues": issues,
    }


def parse_aavso_report(
    file_path: str | Path,
    planetary_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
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

    time_values = [r["time"] for r in rows]
    flux_values = [r["flux"] for r in rows]
    err_values = [r["error"] for r in rows if r["error"] is not None]
    sorted_flux = sorted(flux_values)
    min_flux = sorted_flux[0] if sorted_flux else None
    max_flux = sorted_flux[-1] if sorted_flux else None
    median_flux = _percentile(sorted_flux, 50.0)
    p10_flux = _percentile(sorted_flux, 10.0)
    p90_flux = _percentile(sorted_flux, 90.0)

    estimated_depth = (
        round((median_flux - min_flux), 5)
        if (median_flux is not None and min_flux is not None)
        else None
    )
    robust_depth = (
        round(max(0.0, p90_flux - p10_flux), 5)
        if (p90_flux is not None and p10_flux is not None)
        else None
    )
    mean_err = round(sum(err_values) / len(err_values), 5) if err_values else None
    duration_hours = (
        round((max(time_values) - min(time_values)) * 24.0, 2)
        if len(time_values) >= 2
        else None
    )

    # Estimación de dispersión real fuera de tránsito (MAD sobre la mitad superior del flujo)
    rms_approx: float | None = None
    if len(sorted_flux) >= 6:
        upper_half = sorted_flux[len(sorted_flux) // 2 :]
        u_med = _percentile(upper_half, 50.0)
        if u_med is not None:
            abs_devs = sorted(abs(v - u_med) for v in upper_half)
            mad = _percentile(abs_devs, 50.0)
            if mad is not None and mad > 0:
                rms_approx = round(mad * 1.4826, 5)

    # Parámetros del ajuste de EXOTIC (si están en #RESULTS=)
    exotic_fit = _extract_exotic_fit_metrics(headers)
    effective_depth = exotic_fit.get("fitted_depth") or robust_depth or estimated_depth
    effective_rms = exotic_fit.get("rms") or rms_approx

    # Comparación con NASA Exoplanet Archive (profundidad teórica = (Rp/R*)^2)
    expected_depth: float | None = None
    nasa_rp_rs: float | None = None
    if planetary_params:
        raw_rprs = planetary_params.get("Ratio of Planet to Stellar Radius (Rp/Rs)")
        try:
            if raw_rprs is not None:
                f_rp = float(raw_rprs)
                if math.isfinite(f_rp) and f_rp > 0:
                    nasa_rp_rs = round(f_rp, 5)
                    expected_depth = round(f_rp ** 2, 5)
        except (TypeError, ValueError):
            pass

    snr_per_point = (
        round(effective_depth / mean_err, 2)
        if (effective_depth is not None and mean_err is not None and mean_err > 0)
        else None
    )
    snr_vs_rms = (
        round(effective_depth / effective_rms, 2)
        if (effective_depth is not None and effective_rms is not None and effective_rms > 0)
        else None
    )
    depth_ratio_vs_nasa = (
        round(effective_depth / expected_depth, 2)
        if (effective_depth is not None and expected_depth is not None and expected_depth > 0)
        else None
    )

    obscode = headers.get("OBSCODE", "")
    has_valid_obscode = bool(obscode) and obscode.upper() not in {"N/A", "NONE", "PENDING", ""}

    quality_summary = _compute_quality_summary(
        point_count=len(rows),
        duration_hours=duration_hours,
        has_valid_obscode=has_valid_obscode,
        snr_per_point=snr_per_point,
        snr_vs_rms=snr_vs_rms,
        depth_ratio_vs_nasa=depth_ratio_vs_nasa,
        chi2_red=exotic_fit.get("chi2_red"),
    )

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
            "robust_depth": robust_depth,
            "mean_error": mean_err,
            "duration_hours": duration_hours,
            "rms_approx": rms_approx,
            "snr_per_point": snr_per_point,
            "snr_vs_rms": snr_vs_rms,
            "nasa_rp_rs": nasa_rp_rs,
            "expected_depth": expected_depth,
            "depth_ratio_vs_nasa": depth_ratio_vs_nasa,
            "exotic_fit": exotic_fit,
            "results_raw": headers.get("RESULTS", headers.get("PRIORS", "")),
        },
        "quality_summary": quality_summary,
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


def build_science_comparison(
    report: dict[str, Any] | None,
    science_profile: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Construye la tabla comparativa 'Tu observación vs. Datos conocidos (NASA)'."""
    if not science_profile:
        return []

    planet = science_profile.get("planet") or {}
    star = science_profile.get("star") or {}
    metrics = (report or {}).get("metrics") or {}
    fit = metrics.get("exotic_fit") or {}
    points = (report or {}).get("lightcurve_points") or []

    rows: list[dict[str, Any]] = []

    # 1. Profundidad del tránsito
    obs_depth = fit.get("fitted_depth") or metrics.get("robust_depth") or metrics.get("estimated_depth")
    obs_depth_src = "ajuste EXOTIC" if fit.get("fitted_depth") else ("robusta p90-p10" if metrics.get("robust_depth") else "aprox.")
    nasa_depth = planet.get("expected_depth")
    if obs_depth is not None or nasa_depth is not None:
        status = "neutral"
        diag = "Sin datos suficientes para comparar."
        if obs_depth is not None and nasa_depth:
            ratio = obs_depth / nasa_depth
            if 0.6 <= ratio <= 1.5:
                status = "good"
                diag = f"Coherente ({ratio:.2f}× del valor NASA)."
            elif 0.35 <= ratio <= 2.2:
                status = "warn"
                diag = f"Desviación moderada ({ratio:.2f}× del valor NASA)."
            else:
                status = "bad"
                diag = f"Muy alejada ({ratio:.2f}×); revisar ruido o comparaciones."
        rows.append({
            "parameter": "Profundidad del tránsito",
            "observed": f"{obs_depth * 100:.2f}% ({obs_depth:.5f}, {obs_depth_src})" if obs_depth is not None else "—",
            "known": f"{nasa_depth * 100:.2f}% ({nasa_depth:.5f})" if nasa_depth is not None else "—",
            "status": status,
            "diagnosis": diag,
        })

    # 2. Relación de radios Rp/R*
    obs_rprs = fit.get("rp_rs")
    if obs_rprs is None and obs_depth is not None and obs_depth > 0:
        obs_rprs = round(math.sqrt(obs_depth), 4)
        obs_rprs_label = f"~{obs_rprs} (desde √prof.)"
    elif obs_rprs is not None:
        obs_rprs_label = f"{obs_rprs}" + (f" ± {fit['rp_rs_err']}" if fit.get("rp_rs_err") else "")
    else:
        obs_rprs_label = "—"

    nasa_rprs = planet.get("rp_rs")
    nasa_rprs_err = planet.get("rp_rs_err")
    if obs_rprs is not None or nasa_rprs is not None:
        status = "neutral"
        diag = "Sin referencia NASA."
        if obs_rprs is not None and nasa_rprs:
            diff_pct = ((obs_rprs - nasa_rprs) / nasa_rprs) * 100.0
            status = "good" if abs(diff_pct) <= 20 else ("warn" if abs(diff_pct) <= 45 else "bad")
            diag = f"Diferencia de {diff_pct:+.1f}% respecto a NASA."
        rows.append({
            "parameter": "Relación de radios (Rp/R*)",
            "observed": obs_rprs_label,
            "known": f"{nasa_rprs}" + (f" ± {nasa_rprs_err}" if nasa_rprs_err else "") if nasa_rprs is not None else "—",
            "status": status,
            "diagnosis": diag,
        })

    # 3. Radio físico estimado del planeta (Rp = Rp/R* * R_star)
    st_rad_solar = star.get("radius_solar")
    est_rad_j = None
    est_rad_e = None
    if obs_rprs is not None and st_rad_solar is not None:
        # 1 R_sun = 9.73116 R_jup = 109.076 R_earth
        est_rad_j = round(obs_rprs * st_rad_solar * 9.73116, 2)
        est_rad_e = round(obs_rprs * st_rad_solar * 109.076, 1)

    known_rad_j = planet.get("radius_jupiter")
    known_rad_e = planet.get("radius_earth")
    if est_rad_j is not None or known_rad_j is not None:
        status = "neutral"
        diag = "Estimado multiplicando tu Rp/R* por el radio de la estrella."
        if est_rad_j is not None and known_rad_j:
            ratio_r = est_rad_j / known_rad_j
            status = "good" if 0.8 <= ratio_r <= 1.25 else ("warn" if 0.6 <= ratio_r <= 1.5 else "bad")
            diag = f"{ratio_r:.2f}× del radio publicado."
        rows.append({
            "parameter": "Radio del planeta (Rp)",
            "observed": f"{est_rad_j} R_J ({est_rad_e} R⊕)" if est_rad_j is not None else "—",
            "known": f"{known_rad_j} R_J ({known_rad_e} R⊕)" if known_rad_j is not None else "—",
            "status": status,
            "diagnosis": diag,
        })

    # 4. Instante central del tránsito (T0) y O-C en minutos
    obs_tmid = fit.get("tmid")
    obs_tmid_src = "EXOTIC"
    if obs_tmid is None and points:
        # Estimar T0 como la media temporal del 20% de puntos más bajos
        low_n = max(1, len(points) // 5)
        lowest = sorted(points, key=lambda p: p["flux"])[:low_n]
        obs_tmid = round(sum(p["time"] for p in lowest) / len(lowest), 5)
        obs_tmid_src = "mínimo aprox."

    nasa_t0 = planet.get("tranmid_bjd")
    nasa_per = planet.get("orbital_period_days")
    if obs_tmid is not None and nasa_t0 is not None and nasa_per and nasa_per > 0:
        epoch = round((obs_tmid - nasa_t0) / nasa_per)
        predicted_t0 = nasa_t0 + epoch * nasa_per
        oc_minutes = round((obs_tmid - predicted_t0) * 24.0 * 60.0, 1)
        abs_oc = abs(oc_minutes)
        status = "good" if abs_oc <= 15 else ("warn" if abs_oc <= 40 else "bad")
        diag = f"O-C = {oc_minutes:+.1f} min (época N={epoch})."
        rows.append({
            "parameter": "Centro del tránsito (T₀) y O-C",
            "observed": f"BJD {obs_tmid:.5f} ({obs_tmid_src})",
            "known": f"Predicho BJD {predicted_t0:.5f}",
            "status": status,
            "diagnosis": diag,
        })

    # 5. Cobertura temporal vs duración esperada del tránsito
    obs_dur = metrics.get("duration_hours")
    known_dur = planet.get("transit_duration_hours")
    if obs_dur is not None or known_dur is not None:
        status = "neutral"
        diag = "Compara tus horas observadas con la duración del tránsito."
        if obs_dur is not None and known_dur:
            extra_h = round(obs_dur - known_dur, 2)
            if extra_h >= 0.8:
                status = "good"
                diag = f"Cubre el tránsito + {extra_h:.2f} h de baseline."
            elif extra_h >= 0:
                status = "warn"
                diag = f"Cobertura justa (+{extra_h:.2f} h de baseline)."
            else:
                status = "bad"
                diag = f"Tránsito parcial ({abs(extra_h):.2f} h menos que la duración completa)."
        rows.append({
            "parameter": "Cobertura vs. Duración",
            "observed": f"{obs_dur:.2f} h observadas" if obs_dur is not None else "—",
            "known": f"{known_dur:.2f} h de tránsito" if known_dur is not None else "—",
            "status": status,
            "diagnosis": diag,
        })

    return rows
