@echo off
setlocal
cd /d "%~dp0.."

if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else (
    set "PY=python"
)

echo Iniciando Plataforma de Deteccion de Exoplanetas (EXOTIC + AAVSO)...
echo Abre tu navegador en: http://127.0.0.1:8000
"%PY%" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
endlocal
