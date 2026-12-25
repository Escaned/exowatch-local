<#
.SYNOPSIS
    Prepara los dos entornos aislados para la Plataforma de Detección de Exoplanetas:
    1. .venv        -> Aplicación Web Local (FastAPI + FITS + Playwright + cliente AAVSO)
    2. .venv-exotic -> Motor científico EXOTIC (Python 3.10 aislado ante actualizaciones del Colab)
#>

param(
    [string]$ExoticBranch = "michael_fitzgeralds_wonderful_branch_of_magic",
    [switch]$SkipExotic,
    [switch]$InstallPlaywrightBrowser
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host "=== Plataforma de Detección de Exoplanetas (EXOTIC + AAVSO) ===" -ForegroundColor Cyan

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "`n'uv' no está instalado. Instalándolo automáticamente..." -ForegroundColor Yellow
    irm https://astral.sh/uv/install.ps1 | iex
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Error "No se pudo encontrar 'uv' tras instalarlo. Reinicia la terminal o instálalo desde https://docs.astral.sh/uv/."
        exit 1
    }
}

# 1. Entorno de la aplicación web (.venv)
Write-Host "`n[1/3] Creando/actualizando entorno de la aplicación (.venv)..." -ForegroundColor Yellow
if (-not (Test-Path ".venv")) {
    uv venv .venv --python 3.12
}
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

if ($InstallPlaywrightBrowser) {
    Write-Host "`nInstalando Chromium para subida asistida a AAVSO ExoSite..." -ForegroundColor Yellow
    & .venv\Scripts\python.exe -m playwright install chromium
}

# 2. Entorno científico EXOTIC (.venv-exotic, Python 3.12)
if (-not $SkipExotic) {
    Write-Host "`n[2/3] Creando/actualizando entorno científico EXOTIC (.venv-exotic, Python 3.12)..." -ForegroundColor Yellow
    if (-not (Test-Path ".venv-exotic")) {
        uv venv .venv-exotic --python 3.12
    }
    uv pip install --python .venv-exotic\Scripts\python.exe --upgrade setuptools wheel
    $ExoticSpec = "git+https://github.com/rzellem/EXOTIC.git@$ExoticBranch"
    Write-Host "Instalando $ExoticSpec ..." -ForegroundColor Cyan
    uv pip install --python .venv-exotic\Scripts\python.exe --upgrade $ExoticSpec
    Write-Host "Aplicando parche preventivo de cabeceras WCS (astropy 8.x)..." -ForegroundColor Yellow
    & .venv-exotic\Scripts\python.exe scripts\patch_exotic_wcs.py .venv-exotic
} else {
    Write-Host "`n[2/3] Omitida la instalación de .venv-exotic (-SkipExotic)." -ForegroundColor DarkGray
}

# 3. Archivo .env inicial si no existe
Write-Host "`n[3/3] Verificando configuración local (.env)..." -ForegroundColor Yellow
if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Creado .env a partir de .env.example. Edítalo o usa la pestaña Ajustes de la UI." -ForegroundColor Green
} else {
    Write-Host ".env ya existe." -ForegroundColor Green
}

Write-Host "`n=== Configuración completada. Ejecuta scripts\start_app.bat para iniciar. ===" -ForegroundColor Green
