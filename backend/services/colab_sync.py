"""Inspector y sincronizador de actualizaciones desde notebooks Google Colab (.ipynb)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from backend.config import BASE_DIR, load_settings, resolve_exotic_executables, save_settings

EXOTIC_GIT_PATTERN = re.compile(
    r"git\+(https://github\.com/[A-Za-z0-9_.-]+/EXOTIC\.git)(?:@([A-Za-z0-9_./-]+))?"
)
EXOTIC_CLI_PATTERN = re.compile(r"exotic\s+-red\s+[^\n\"']+")
UPDATED_DATE_PATTERN = re.compile(r"last updated:\s*([^\n<]+)", re.IGNORECASE)


def inspect_colab_notebook(notebook_path: str | Path | None = None) -> dict[str, Any]:
    """Lee un cuaderno .ipynb y extrae la rama de EXOTIC, comando CLI y subdirectorios."""
    settings = load_settings()
    if notebook_path:
        path = Path(notebook_path)
        if not path.is_absolute():
            path = BASE_DIR / path
    else:
        configured = settings.get("exotic", {}).get("colab_notebook_path", "EXOTIC_Standard (2).ipynb")
        path = BASE_DIR / configured

    if not path.is_file():
        raise FileNotFoundError(f"No se encontró el notebook Colab: {path}")

    with path.open("r", encoding="utf-8") as fh:
        nb = json.load(fh)

    cells = nb.get("cells", [])
    last_updated = None
    git_matches: list[tuple[str, str]] = []
    cli_commands: list[str] = []
    uses_nextfinder = False
    output_subdirs = dict(settings.get("exotic", {}).get("output_subdirs", {}))

    for cell in cells:
        src = "".join(cell.get("source", []))
        if last_updated is None:
            date_m = UPDATED_DATE_PATTERN.search(src)
            if date_m:
                last_updated = date_m.group(1).strip()

        for m in EXOTIC_GIT_PATTERN.finditer(src):
            repo_url = m.group(1)
            branch = m.group(2) or "main"
            pair = (repo_url, branch)
            if pair not in git_matches:
                git_matches.append(pair)

        for m in EXOTIC_CLI_PATTERN.finditer(src):
            cmd = m.group(0).strip()
            if cmd not in cli_commands:
                cli_commands.append(cmd)

        if "arbiter.nextastro.org/toolkit/star-chart" in src:
            uses_nextfinder = True
        if '"AAVSO_Files"' in src:
            output_subdirs["aavso"] = "AAVSO_Files"
        if '"working_artifacts"' in src:
            output_subdirs["working"] = "working_artifacts"
        if '"Diagnostics"' in src:
            output_subdirs["diagnostics"] = "Diagnostics"

    primary_repo, primary_branch = (
        git_matches[0]
        if git_matches
        else (
            settings.get("exotic", {}).get("repo_url", "https://github.com/rzellem/EXOTIC.git"),
            settings.get("exotic", {}).get("branch", "main"),
        )
    )

    current_exotic = settings.get("exotic", {})
    branch_changed = primary_branch != current_exotic.get("branch")
    repo_changed = primary_repo != current_exotic.get("repo_url")

    return {
        "notebook_path": str(path),
        "notebook_name": path.name,
        "last_updated_label": last_updated,
        "cell_count": len(cells),
        "detected_repo_url": primary_repo,
        "detected_branch": primary_branch,
        "all_git_refs": [{"repo_url": r, "branch": b} for r, b in git_matches],
        "detected_cli_commands": cli_commands,
        "uses_nextfinder": uses_nextfinder,
        "output_subdirs": output_subdirs,
        "current_config_repo": current_exotic.get("repo_url"),
        "current_config_branch": current_exotic.get("branch"),
        "has_changes": branch_changed or repo_changed,
    }


def apply_colab_settings(inspection: dict[str, Any]) -> dict[str, Any]:
    """Guarda en config/settings.json la configuración detectada desde el notebook."""
    updated = save_settings(
        {
            "exotic": {
                "repo_url": inspection["detected_repo_url"],
                "branch": inspection["detected_branch"],
                "colab_notebook_path": inspection["notebook_name"],
                "output_subdirs": inspection["output_subdirs"],
            }
        }
    )
    return updated


def get_installed_exotic_status() -> dict[str, Any]:
    """Comprueba si el motor EXOTIC (.venv-exotic) está instalado y qué versión tiene."""
    execs = resolve_exotic_executables()
    version = None
    if execs["python_path"]:
        try:
            proc = subprocess.run(
                [execs["python_path"], "-c", "import importlib.metadata as m; print(m.version('exotic'))"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode == 0:
                version = proc.stdout.strip()
        except Exception:
            pass
    return {
        **execs,
        "exotic_version": version,
        "commit_sha": get_installed_commit_sha() if version else None,
        "ready": bool(execs["cli_path"] or (execs["python_path"] and version)),
    }


def get_installed_commit_sha() -> str | None:
    """Obtiene el commit SHA instalado de EXOTIC desde direct_url.json en .venv-exotic."""
    execs = resolve_exotic_executables()
    if not execs["python_path"]:
        return None
    script = (
        "import importlib.metadata as m, json; "
        "d = m.distribution('exotic'); "
        "u = d.read_text('direct_url.json'); "
        "print(json.loads(u).get('vcs_info', {}).get('commit_id', '') if u else '')"
    )
    try:
        proc = subprocess.run([execs["python_path"], "-c", script], capture_output=True, text=True, timeout=15)
        if proc.returncode == 0:
            sha = proc.stdout.strip()
            return sha or None
    except Exception:
        pass
    return None


def check_github_updates() -> dict[str, Any]:
    """Consulta la API pública de GitHub para comprobar si hay nuevos commits en la rama de EXOTIC."""
    import httpx

    settings = load_settings()
    exotic_cfg = settings.get("exotic", {})
    repo_url = exotic_cfg.get("repo_url", "https://github.com/rzellem/EXOTIC.git")
    branch = exotic_cfg.get("branch", "main")

    # Extraer owner/repo de https://github.com/owner/repo.git
    m = re.search(r"github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$", repo_url)
    if not m:
        return {"ok": False, "message": f"URL de repositorio no reconocida: {repo_url}"}
    owner, repo = m.group(1), m.group(2)

    api_url = f"https://api.github.com/repos/{owner}/{repo}/branches/{branch}"
    installed_sha = get_installed_commit_sha()

    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(api_url, headers={"Accept": "application/vnd.github+json"})
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        return {
            "ok": False,
            "repo": f"{owner}/{repo}",
            "branch": branch,
            "installed_commit": installed_sha,
            "message": f"No se pudo consultar GitHub: {exc}",
        }

    commit = data.get("commit", {})
    latest_sha = commit.get("sha", "")
    commit_info = commit.get("commit", {})
    latest_date = (commit_info.get("committer") or {}).get("date", "")
    latest_msg = (commit_info.get("message") or "").splitlines()[0] if commit_info.get("message") else ""

    update_available = bool(latest_sha and installed_sha and latest_sha != installed_sha)
    if not installed_sha:
        summary = "EXOTIC no está instalado todavía en .venv-exotic."
    elif update_available:
        summary = f"🔔 Hay una nueva versión disponible en GitHub ({installed_sha[:8]} → {latest_sha[:8]})."
    else:
        summary = f"✅ Estás al día con la última versión de GitHub ({latest_sha[:8]})."

    return {
        "ok": True,
        "repo": f"{owner}/{repo}",
        "branch": branch,
        "installed_commit": installed_sha,
        "latest_commit": latest_sha,
        "latest_commit_date": latest_date,
        "latest_commit_message": latest_msg,
        "update_available": update_available,
        "message": summary,
    }


def install_or_update_exotic(repo_url: str, branch: str) -> dict[str, Any]:
    """Actualiza EXOTIC dentro de .venv-exotic usando uv pip install."""
    execs = resolve_exotic_executables()
    if not execs["python_path"]:
        return {
            "ok": False,
            "message": (
                "No se encontró el entorno aislado .venv-exotic (Python 3.10). "
                "Ejecuta primero: powershell -ExecutionPolicy Bypass -File scripts/setup_environments.ps1"
            ),
            "stdout": "",
            "stderr": "",
        }

    spec = f"git+{repo_url}@{branch}"
    import shutil

    if shutil.which("uv"):
        cmd = ["uv", "pip", "install", "--python", execs["python_path"], "--upgrade", spec]
    else:
        cmd = [execs["python_path"], "-m", "pip", "install", "--upgrade", spec]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    patch_note = ""
    if proc.returncode == 0:
        patch_script = BASE_DIR / "scripts" / "patch_exotic_wcs.py"
        if patch_script.is_file():
            try:
                p_res = subprocess.run(
                    [execs["python_path"], str(patch_script), str(BASE_DIR / ".venv-exotic")],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                patch_note = f"\n{p_res.stdout.strip()}" if p_res.stdout.strip() else ""
            except Exception:
                pass
    return {
        "ok": proc.returncode == 0,
        "command": " ".join(cmd),
        "message": (
            f"EXOTIC actualizado correctamente desde {spec}"
            if proc.returncode == 0
            else "Error al actualizar EXOTIC en .venv-exotic."
        ),
        "stdout": (proc.stdout + patch_note)[-4000:],
        "stderr": proc.stderr[-4000:],
    }
