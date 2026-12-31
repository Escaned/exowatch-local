"""Punto de entrada principal de la aplicación web local (FastAPI)."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.config import BASE_DIR, ensure_runtime_dirs
from backend.routers import aavso_and_sync, observations, reduction, review, sessions
from backend.services.observations_db import init_db

FRONTEND_DIR = BASE_DIR / "frontend"

ensure_runtime_dirs()
try:
    init_db()
except Exception:
    pass

app = FastAPI(
    title="ExoWatch Local — Detección de Exoplanetas (EXOTIC + AAVSO)",
    description=(
        "Aplicación web local basada en EXOTIC Standard con sincronización de Google Colab, "
        "valoración humana obligatoria y configuración preparada para AAVSO API v2 + ExoSite."
    ),
    version="1.0.0",
)

app.include_router(sessions.router)
app.include_router(reduction.router)
app.include_router(review.router)
app.include_router(observations.router)
app.include_router(aavso_and_sync.router)

if FRONTEND_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index():
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.is_file():
        return {"message": "Frontend no encontrado. Verifica la carpeta /frontend."}
    return FileResponse(str(index_path))


@app.get("/api/health")
def health_check():
    return {"status": "ok", "app": "ExoWatch Local"}
