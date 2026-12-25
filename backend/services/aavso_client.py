"""Integración dual con AAVSO:
1. AAVSORestApiAdapter: preparado para AAVSO REST API v2 (Authorization: Token <KEY>).
2. AAVSOExoSiteAdapter: empaquetado validado (< 2 MB, <= 10 archivos) y subida asistida vía Playwright.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from backend.config import EXPORTS_DIR, ensure_runtime_dirs, get_aavso_runtime_config
from backend.services.review_service import assert_session_approved, parse_aavso_report
from backend.services.session_store import now_iso


def test_aavso_rest_api_connection(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Prueba conectividad y autenticación Token contra AAVSO REST API v2."""
    cfg = config or get_aavso_runtime_config()
    base_url = cfg["api_base_url"].rstrip("/")
    token = cfg["api_token"]

    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Token {token}"

    probe_url = f"{base_url}/observations/photometry/"
    probe_params = {"observer": cfg["primary_obscode"], "limit": 1} if cfg.get("primary_obscode") else {"target": "SS Cyg", "limit": 1}
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(probe_url, headers=headers, params=probe_params)
        return {
            "ok": resp.status_code == 200,
            "status_code": resp.status_code,
            "probe_url": probe_url,
            "token_sent": bool(token),
            "message": (
                "Conexión y Token aceptados por AAVSO API v2."
                if resp.status_code == 200
                else (
                    "Endpoint accesible, pero AAVSO requiere un Token válido o permisos específicos."
                    if resp.status_code in {401, 403}
                    else f"Respuesta inesperada de AAVSO API v2 (HTTP {resp.status_code})."
                )
            ),
        }
    except Exception as exc:
        return {
            "ok": False,
            "status_code": None,
            "probe_url": probe_url,
            "token_sent": bool(token),
            "message": f"No se pudo conectar con AAVSO API v2: {exc}",
        }


def _compress_image_to_fit(image_path: Path, max_bytes: int) -> tuple[str, bytes]:
    """Comprime una imagen a PNG/JPEG optimizado para cumplir el límite de 2 MB de ExoSite."""
    raw = image_path.read_bytes()
    if len(raw) <= max_bytes:
        return image_path.name, raw

    img = Image.open(image_path).convert("RGB")
    quality = 85
    for _ in range(5):
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        data = buf.getvalue()
        if len(data) <= max_bytes:
            return image_path.with_suffix(".jpg").name, data
        quality = max(45, quality - 15)
        img = img.resize((max(400, int(img.width * 0.8)), max(300, int(img.height * 0.8))), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=50, optimize=True)
    return image_path.with_suffix(".jpg").name, buf.getvalue()


def build_exosite_package(session: dict[str, Any]) -> dict[str, Any]:
    """Valida reglas de AAVSO ExoSite y genera un paquete ZIP (< 2 MB, <= 10 archivos)."""
    assert_session_approved(session)
    ensure_runtime_dirs()
    cfg = get_aavso_runtime_config()

    outputs = session.get("outputs") or {}
    aavso_txt_str = outputs.get("aavso_txt")
    if not aavso_txt_str or not Path(aavso_txt_str).is_file():
        raise FileNotFoundError("No se encontró el archivo AAVSO_*.txt de esta sesión.")

    report = parse_aavso_report(aavso_txt_str)
    max_total_bytes = int(cfg["max_package_mb"] * 1024 * 1024)
    txt_path = Path(aavso_txt_str)
    txt_bytes = txt_path.read_bytes()

    package_entries: list[tuple[str, bytes]] = [(txt_path.name, txt_bytes)]
    remaining_bytes = max(100_000, max_total_bytes - len(txt_bytes) - 32_768)

    image_keys = ["fov_png", "lightcurve_png", "triangle_png"]
    image_paths = [
        Path(outputs[k]) for k in image_keys if outputs.get(k) and Path(outputs[k]).is_file()
    ]
    per_image_budget = remaining_bytes // max(len(image_paths), 1)

    for img_path in image_paths[: cfg["max_files"] - 1]:
        entry_name, entry_bytes = _compress_image_to_fit(img_path, per_image_budget)
        package_entries.append((entry_name, entry_bytes))

    zip_path = EXPORTS_DIR / f"AAVSO_ExoSite_{session['id']}.zip"
    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in package_entries:
            zf.writestr(name, content)

    zip_size = zip_path.stat().st_size
    warnings = list(report["warnings"])
    if not any(k for k in image_keys if outputs.get(k) and Path(outputs[k]).is_file()):
        warnings.append("AAVSO ExoSite suele exigir al menos una imagen del campo estelar (FOV).")
    if zip_size > max_total_bytes:
        warnings.append(
            f"El paquete ({zip_size / (1024 * 1024):.2f} MB) supera el límite recomendado de {cfg['max_package_mb']} MB."
        )

    return {
        "zip_path": str(zip_path),
        "zip_name": zip_path.name,
        "zip_size_bytes": zip_size,
        "zip_size_mb": round(zip_size / (1024 * 1024), 3),
        "file_count": len(package_entries),
        "files": [name for name, _ in package_entries],
        "report_obscode": report["obscode"],
        "has_valid_obscode": report["has_valid_obscode"],
        "warnings": warnings,
        "within_limits": zip_size <= max_total_bytes and len(package_entries) <= cfg["max_files"],
    }


def build_rest_api_payload(session: dict[str, Any]) -> dict[str, Any]:
    """Mapea un reporte aprobado de EXOTIC al esquema JSON preparado para AAVSO REST API v2."""
    cfg = get_aavso_runtime_config()
    outputs = session.get("outputs") or {}
    aavso_txt = outputs.get("aavso_txt")
    if not aavso_txt or not Path(aavso_txt).is_file():
        raise FileNotFoundError("No se encontró el archivo AAVSO_*.txt.")

    report = parse_aavso_report(aavso_txt)
    review = session.get("review") or {}

    return {
        "observer_code": cfg["primary_obscode"] or session.get("primary_obscode") or report["obscode"],
        "secondary_observer_codes": cfg["secondary_obscodes"] or session.get("secondary_obscodes", ""),
        "target_name": session.get("planet_name") or report["target_name"],
        "telescope": session.get("telescope", "MicroObservatory"),
        "filter_name": report["filter_name"] or "CV",
        "source_report_file": report["file_name"],
        "metadata": report["headers"],
        "metrics": report["metrics"],
        "human_review": {
            "decision": review.get("decision"),
            "reviewer_name": review.get("reviewer_name"),
            "reviewed_at": review.get("reviewed_at"),
            "notes": review.get("notes", ""),
        },
        "observations": report["lightcurve_points"],
    }


def submit_via_rest_api_v2(session: dict[str, Any], dry_run: bool | None = None) -> dict[str, Any]:
    """Envía (o simula en dry_run) una observación aprobada a la AAVSO REST API v2 configurable."""
    assert_session_approved(session)
    cfg = get_aavso_runtime_config()
    use_dry_run = cfg["api_dry_run"] if dry_run is None else dry_run

    payload = build_rest_api_payload(session)
    endpoint = f"{cfg['api_base_url'].rstrip('/')}/{cfg['api_submit_path'].lstrip('/')}"
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if cfg["api_token"]:
        headers["Authorization"] = f"Token {cfg['api_token']}"

    if use_dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "mode": "rest_api_v2",
            "endpoint": endpoint,
            "token_configured": cfg["api_token_configured"],
            "payload_preview": {
                k: v for k, v in payload.items() if k != "observations"
            } | {"observation_count": len(payload["observations"])},
            "message": (
                "Simulación REST API v2 completada (dry_run=true). "
                "No se enviaron datos reales porque AAVSO aún no expone un POST público abierto para exoplanetas."
            ),
            "timestamp": now_iso(),
        }

    if not cfg["api_token"]:
        return {
            "ok": False,
            "dry_run": False,
            "mode": "rest_api_v2",
            "endpoint": endpoint,
            "message": "Falta AAVSO_API_TOKEN en la configuración (.env) para ejecutar un envío real por REST API.",
            "timestamp": now_iso(),
        }

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(endpoint, headers=headers, json=payload)
        return {
            "ok": 200 <= resp.status_code < 300,
            "dry_run": False,
            "mode": "rest_api_v2",
            "endpoint": endpoint,
            "status_code": resp.status_code,
            "response_excerpt": resp.text[:1000],
            "message": (
                "Envío aceptado por el endpoint REST configurado."
                if 200 <= resp.status_code < 300
                else f"El endpoint devolvió HTTP {resp.status_code}. Verifica si AAVSO habilitó POST en esta ruta."
            ),
            "timestamp": now_iso(),
        }
    except Exception as exc:
        return {
            "ok": False,
            "dry_run": False,
            "mode": "rest_api_v2",
            "endpoint": endpoint,
            "message": f"Error de red al enviar por REST API v2: {exc}",
            "timestamp": now_iso(),
        }


def launch_exosite_assisted_upload(session: dict[str, Any]) -> dict[str, Any]:
    """Abre un navegador visible en AAVSO ExoSite con los archivos validados preparados."""
    assert_session_approved(session)
    cfg = get_aavso_runtime_config()
    pkg = build_exosite_package(session)
    outputs = session.get("outputs") or {}
    report_path = outputs.get("aavso_txt")

    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError:
        return {
            "ok": False,
            "mode": "exosite_assisted",
            "package": pkg,
            "exosite_url": cfg["exosite_submit_url"],
            "message": (
                "Playwright no está instalado en este entorno. "
                "Descarga el paquete ZIP generado y súbelo manualmente a "
                f"{cfg['exosite_submit_url']} (o instala Playwright con setup_environments.ps1)."
            ),
            "timestamp": now_iso(),
        }

    # Lanzamiento en navegador visible para que el usuario inicie sesión y pulse Confirmar/Enviar.
    try:
        import threading

        def _open_browser() -> None:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=False)
                context = browser.new_context()
                page = context.new_page()
                page.goto(cfg["exosite_submit_url"], wait_until="domcontentloaded", timeout=30_000)
                # Si el usuario ya está autenticado y existe un input file, pre-cargar el reporte.
                try:
                    file_inputs = page.locator("input[type='file']")
                    if report_path and file_inputs.count() > 0:
                        file_inputs.first.set_input_files(report_path)
                except Exception:
                    pass
                # Mantener el navegador abierto hasta que el usuario lo cierre manualmente.
                try:
                    page.wait_for_event("close", timeout=0)
                except Exception:
                    pass
                browser.close()

        threading.Thread(target=_open_browser, daemon=True).start()
        return {
            "ok": True,
            "mode": "exosite_assisted",
            "package": pkg,
            "exosite_url": cfg["exosite_submit_url"],
            "message": (
                "Navegador abierto en AAVSO ExoSite. Inicia sesión si se te solicita, "
                "verifica los archivos adjuntos (reporte + FOV) y pulsa Enviar manualmente."
            ),
            "timestamp": now_iso(),
        }
    except Exception as exc:
        return {
            "ok": False,
            "mode": "exosite_assisted",
            "package": pkg,
            "exosite_url": cfg["exosite_submit_url"],
            "message": f"No se pudo abrir Playwright: {exc}. Usa el paquete ZIP generado.",
            "timestamp": now_iso(),
        }
