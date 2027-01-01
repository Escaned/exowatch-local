"""Endpoints de configuración/envío a AAVSO y sincronización con actualizaciones de Google Colab."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from backend.config import (
    NOTEBOOKS_DIR,
    ensure_runtime_dirs,
    get_aavso_runtime_config,
    save_settings,
    update_env_values,
)
from backend.models.schemas import AAVSOConfigUpdateRequest, AAVSOSubmitRequest, ColabSyncRequest
from backend.services.aavso_client import (
    build_exosite_package,
    launch_exosite_assisted_upload,
    submit_via_rest_api_v2,
    test_aavso_rest_api_connection,
)
from backend.services.colab_sync import (
    apply_colab_settings,
    check_github_updates,
    get_installed_exotic_status,
    inspect_colab_notebook,
    install_or_update_exotic,
)
from backend.services.session_store import get_session, save_session

router = APIRouter(prefix="/api", tags=["aavso-and-sync"])


def _public_aavso_config() -> dict:
    cfg = get_aavso_runtime_config()
    cfg.pop("api_token", None)
    cfg.pop("aavso_password", None)
    return cfg


@router.get("/aavso/config")
def api_get_aavso_config():
    return {"config": _public_aavso_config()}


@router.put("/aavso/config")
def api_update_aavso_config(body: AAVSOConfigUpdateRequest):
    settings_patch: dict = {}
    env_patch: dict[str, str] = {}

    if body.mode is not None:
        settings_patch["mode"] = body.mode
    if body.api_base_url is not None:
        settings_patch["api_base_url"] = body.api_base_url.rstrip("/")
        env_patch["AAVSO_API_BASE_URL"] = body.api_base_url.rstrip("/")
    if body.api_submit_path is not None:
        settings_patch["api_submit_path"] = body.api_submit_path
        env_patch["AAVSO_API_SUBMIT_PATH"] = body.api_submit_path
    if body.api_dry_run is not None:
        settings_patch["api_dry_run"] = body.api_dry_run
        env_patch["AAVSO_API_DRY_RUN"] = "true" if body.api_dry_run else "false"
    if body.exosite_submit_url is not None:
        settings_patch["exosite_submit_url"] = body.exosite_submit_url
        env_patch["AAVSO_EXOSITE_SUBMIT_URL"] = body.exosite_submit_url
    if body.exosite_login_url is not None:
        settings_patch["exosite_login_url"] = body.exosite_login_url
        env_patch["AAVSO_EXOSITE_LOGIN_URL"] = body.exosite_login_url
    if body.max_package_mb is not None:
        settings_patch["max_package_mb"] = body.max_package_mb
    if body.observer_name is not None:
        env_patch["AAVSO_OBSERVER_NAME"] = body.observer_name.strip()
    if body.primary_obscode is not None:
        env_patch["AAVSO_PRIMARY_OBSCODE"] = body.primary_obscode.strip()
    if body.secondary_obscodes is not None:
        env_patch["AAVSO_SECONDARY_OBSCODES"] = body.secondary_obscodes.strip()
    if body.api_token is not None:
        env_patch["AAVSO_API_TOKEN"] = body.api_token.strip()
    if body.aavso_username is not None:
        env_patch["AAVSO_USERNAME"] = body.aavso_username.strip()
    if body.aavso_password is not None:
        env_patch["AAVSO_PASSWORD"] = body.aavso_password.strip()

    if settings_patch:
        save_settings({"aavso": settings_patch})
    if env_patch:
        update_env_values(env_patch)

    return {"ok": True, "config": _public_aavso_config()}


@router.post("/aavso/test-api")
def api_test_aavso_api():
    return test_aavso_rest_api_connection()


@router.post("/sessions/{session_id}/aavso/package")
def api_build_aavso_package(session_id: str):
    try:
        session = get_session(session_id)
        pkg = build_exosite_package(session)
        return {"ok": True, "package": pkg}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sessions/{session_id}/aavso/open-external")
def api_open_exosite_external(session_id: str):
    """Abre AAVSO ExoSite en el navegador habitual del usuario y selecciona el ZIP generado."""
    import subprocess
    import webbrowser

    try:
        session = get_session(session_id)
        pkg = build_exosite_package(session)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    cfg = get_aavso_runtime_config()
    submit_url = cfg["exosite_submit_url"]
    zip_path = pkg.get("zip_path", "")
    try:
        webbrowser.open(submit_url)
    except Exception:
        pass
    try:
        if zip_path and Path(zip_path).is_file():
            subprocess.Popen(["explorer", f"/select,{zip_path}"])
    except Exception:
        pass
    return {
        "ok": True,
        "mode": "external_browser",
        "exosite_url": submit_url,
        "package": pkg,
        "message": "Abierto AAVSO ExoSite en tu navegador habitual y la carpeta con el paquete ZIP listo para subir.",
    }


@router.get("/sessions/{session_id}/aavso/package/download")
def api_download_aavso_package(session_id: str):
    try:
        session = get_session(session_id)
        pkg = build_exosite_package(session)
        return FileResponse(
            pkg["zip_path"],
            media_type="application/zip",
            filename=pkg["zip_name"],
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sessions/{session_id}/aavso/submit")
def api_submit_to_aavso(session_id: str, body: AAVSOSubmitRequest):
    try:
        session = get_session(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    cfg = get_aavso_runtime_config()
    mode = body.mode or cfg["mode"]

    try:
        if mode == "package_only":
            pkg = build_exosite_package(session)
            result = {
                "ok": True,
                "mode": "package_only",
                "package": pkg,
                "message": "Paquete validado para AAVSO ExoSite listo para descargar.",
            }
        elif mode == "rest_api_v2":
            result = submit_via_rest_api_v2(session, dry_run=body.dry_run)
        else:
            if body.launch_browser:
                result = launch_exosite_assisted_upload(session)
            else:
                pkg = build_exosite_package(session)
                result = {
                    "ok": True,
                    "mode": "exosite_assisted",
                    "package": pkg,
                    "exosite_url": cfg["exosite_submit_url"],
                    "message": "Paquete validado generado sin abrir el navegador.",
                }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    session.setdefault("submissions", []).append(result)
    if result.get("ok") and not result.get("dry_run") and mode != "package_only":
        session["status"] = "SUBMITTED"
    save_session(session)
    if result.get("ok") and not result.get("dry_run") and mode != "package_only":
        try:
            from backend.services.observations_db import upsert_from_session
            from backend.services.review_service import parse_aavso_report

            report = None
            aavso_txt = (session.get("outputs") or {}).get("aavso_txt")
            if aavso_txt and Path(aavso_txt).is_file():
                report = parse_aavso_report(aavso_txt, planetary_params=session.get("planetary_params"))
            upsert_from_session(session, report=report, event_type="observation.submitted", aavso_channel=mode)
        except Exception:
            pass
    return result


@router.get("/exotic/status")
def api_exotic_status():
    inspection = None
    error = None
    try:
        inspection = inspect_colab_notebook()
    except Exception as exc:
        error = str(exc)
    return {
        "environment": get_installed_exotic_status(),
        "notebook": inspection,
        "notebook_error": error,
    }


@router.get("/exotic/check-updates")
def api_exotic_check_updates():
    return check_github_updates()


@router.post("/exotic/sync")
def api_exotic_sync(body: ColabSyncRequest):
    try:
        inspection = inspect_colab_notebook(body.notebook_path or None)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"No se pudo analizar el notebook: {exc}")

    settings_updated = None
    if body.apply_settings:
        settings_updated = apply_colab_settings(inspection)

    install_result = None
    if body.install_update:
        install_result = install_or_update_exotic(
            inspection["detected_repo_url"],
            inspection["detected_branch"],
        )

    return {
        "inspection": inspection,
        "settings_updated": bool(settings_updated),
        "install_result": install_result,
    }


@router.post("/exotic/upload-notebook")
async def api_upload_colab_notebook(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".ipynb"):
        raise HTTPException(status_code=400, detail="Debes subir un archivo .ipynb de Google Colab.")
    ensure_runtime_dirs()
    safe_name = Path(file.filename).name
    dest = NOTEBOOKS_DIR / safe_name
    content = await file.read()
    dest.write_bytes(content)

    inspection = inspect_colab_notebook(dest)
    apply_colab_settings(inspection)
    return {"ok": True, "saved_to": str(dest), "inspection": inspection}
