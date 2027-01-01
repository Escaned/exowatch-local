"""Gestión centralizada de configuración (.env + config/settings.json)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "config"
SETTINGS_PATH = CONFIG_DIR / "settings.json"
ENV_PATH = BASE_DIR / ".env"
DATA_DIR = BASE_DIR / "data"
SESSIONS_DIR = DATA_DIR / "sessions"
EXPORTS_DIR = DATA_DIR / "exports"
NOTEBOOKS_DIR = DATA_DIR / "notebooks"

# Carga .env si existe
load_dotenv(ENV_PATH, override=False)

DEFAULT_SETTINGS: dict[str, Any] = {
    "default_telescope": "MicroObservatory",
    "aavso": {
        "mode": "exosite_assisted",
        "max_package_mb": 2.0,
        "max_files": 10,
        "api_base_url": "https://api.aavso.org/v2/api",
        "api_submit_path": "/observations/exoplanets/",
        "api_dry_run": True,
        "exosite_submit_url": "https://app.aavso.org/exosite/submit",
        "exosite_login_url": "https://app.aavso.org/accounts/login/",
    },
    "exotic": {
        "repo_url": "https://github.com/rzellem/EXOTIC.git",
        "branch": "michael_fitzgeralds_wonderful_branch_of_magic",
        "colab_notebook_path": "EXOTIC_Standard (2).ipynb",
        "cli_template": "exotic -red {inits_file} -ov",
        "output_subdirs": {
            "aavso": "AAVSO_Files",
            "working": "working_artifacts",
            "diagnostics": "Diagnostics",
        },
    },
    "nasa_archive": {
        "tap_url": "https://exoplanetarchive.ipac.caltech.edu/TAP/sync",
    },
    "server": {
        "host": "127.0.0.1",
        "port": 8000,
    },
}


def ensure_runtime_dirs() -> None:
    """Crea los directorios de datos en tiempo de ejecución."""
    for d in (CONFIG_DIR, DATA_DIR, SESSIONS_DIR, EXPORTS_DIR, NOTEBOOKS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = json.loads(json.dumps(base))
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_settings() -> dict[str, Any]:
    ensure_runtime_dirs()
    if SETTINGS_PATH.exists():
        try:
            with SETTINGS_PATH.open("r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            return _deep_merge(DEFAULT_SETTINGS, loaded)
        except (OSError, json.JSONDecodeError):
            pass
    return json.loads(json.dumps(DEFAULT_SETTINGS))


def save_settings(settings: dict[str, Any]) -> dict[str, Any]:
    ensure_runtime_dirs()
    merged = _deep_merge(load_settings(), settings)
    with SETTINGS_PATH.open("w", encoding="utf-8") as fh:
        json.dump(merged, fh, indent=2, ensure_ascii=False)
    return merged


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "si", "sí", "on"}


def get_aavso_runtime_config() -> dict[str, Any]:
    """Combina settings.json con secretos de .env (nunca se exponen tokens completos al frontend)."""
    load_dotenv(ENV_PATH, override=True)
    settings = load_settings()
    aavso = settings.get("aavso", {})
    token = os.getenv("AAVSO_API_TOKEN", "").strip()
    aavso_username = os.getenv("AAVSO_USERNAME", "").strip()
    aavso_password = os.getenv("AAVSO_PASSWORD", "").strip()
    return {
        "mode": aavso.get("mode", "exosite_assisted"),
        "observer_name": os.getenv("AAVSO_OBSERVER_NAME", "").strip(),
        "primary_obscode": os.getenv("AAVSO_PRIMARY_OBSCODE", "").strip(),
        "secondary_obscodes": os.getenv("AAVSO_SECONDARY_OBSCODES", "").strip(),
        "api_base_url": os.getenv("AAVSO_API_BASE_URL", aavso.get("api_base_url", "https://api.aavso.org/v2/api")).rstrip("/"),
        "api_submit_path": os.getenv("AAVSO_API_SUBMIT_PATH", aavso.get("api_submit_path", "/observations/exoplanets/")),
        "api_token": token,
        "api_token_configured": bool(token),
        "api_token_masked": (f"{token[:4]}…{token[-4:]}" if len(token) > 8 else ("••••" if token else "")),
        "aavso_username": aavso_username,
        "aavso_password": aavso_password,
        "aavso_password_configured": bool(aavso_password),
        "api_dry_run": _parse_bool(os.getenv("AAVSO_API_DRY_RUN"), default=bool(aavso.get("api_dry_run", True))),
        "exosite_login_url": os.getenv("AAVSO_EXOSITE_LOGIN_URL", aavso.get("exosite_login_url", "https://app.aavso.org/accounts/login/")),
        "exosite_submit_url": os.getenv("AAVSO_EXOSITE_SUBMIT_URL", aavso.get("exosite_submit_url", "https://app.aavso.org/exosite/submit")),
        "max_package_mb": float(aavso.get("max_package_mb", 2.0)),
        "max_files": int(aavso.get("max_files", 10)),
    }


def update_env_values(updates: dict[str, str]) -> None:
    """Actualiza claves específicas en .env preservando comentarios y otras líneas."""
    ensure_runtime_dirs()
    lines: list[str] = []
    if ENV_PATH.exists():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    elif (BASE_DIR / ".env.example").exists():
        lines = (BASE_DIR / ".env.example").read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            key = line.split("=", 1)[0].strip()
            if key in remaining:
                new_lines.append(f"{key}={remaining.pop(key)}")
                continue
        new_lines.append(line)

    if remaining:
        if new_lines and new_lines[-1].strip() != "":
            new_lines.append("")
        for key, value in remaining.items():
            new_lines.append(f"{key}={value}")

    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    load_dotenv(ENV_PATH, override=True)


def resolve_exotic_executables() -> dict[str, str | None]:
    """Localiza el intérprete Python y el CLI de EXOTIC en .venv-exotic o en el sistema."""
    load_dotenv(ENV_PATH, override=True)
    env_python = os.getenv("EXOTIC_PYTHON_PATH", "").strip()
    env_cli = os.getenv("EXOTIC_CLI_PATH", "").strip()

    venv_exotic_py = BASE_DIR / ".venv-exotic" / "Scripts" / "python.exe"
    venv_exotic_cli = BASE_DIR / ".venv-exotic" / "Scripts" / "exotic.exe"

    # Soporte también si se ejecuta en Linux/macOS
    if not venv_exotic_py.exists():
        alt_py = BASE_DIR / ".venv-exotic" / "bin" / "python"
        if alt_py.exists():
            venv_exotic_py = alt_py
    if not venv_exotic_cli.exists():
        alt_cli = BASE_DIR / ".venv-exotic" / "bin" / "exotic"
        if alt_cli.exists():
            venv_exotic_cli = alt_cli

    python_path = env_python if env_python and Path(env_python).exists() else (str(venv_exotic_py) if venv_exotic_py.exists() else None)
    cli_path = env_cli if env_cli and Path(env_cli).exists() else (str(venv_exotic_cli) if venv_exotic_cli.exists() else None)

    return {
        "python_path": python_path,
        "cli_path": cli_path,
        "venv_exists": (BASE_DIR / ".venv-exotic").exists(),
    }


def get_observations_db_config() -> dict[str, Any]:
    """Configuración de la base de datos SQLite de observaciones y Webhook opcional."""
    load_dotenv(ENV_PATH, override=True)
    ensure_runtime_dirs()
    raw_path = os.getenv("OBSERVATIONS_DB_PATH", "").strip()
    db_path = Path(raw_path) if raw_path else (DATA_DIR / "observations.db")
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path
    webhook_url = os.getenv("OBSERVATIONS_WEBHOOK_URL", "").strip()
    webhook_secret = os.getenv("OBSERVATIONS_WEBHOOK_SECRET", "").strip()
    return {
        "db_path": str(db_path),
        "is_custom_path": bool(raw_path),
        "webhook_url": webhook_url,
        "webhook_secret": webhook_secret,
        "webhook_enabled": bool(webhook_url),
    }
