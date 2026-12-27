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

$UseUv = $false
if (Get-Command uv -ErrorAction SilentlyContinue) {
    $UseUv = $true
} else {
    Write-Host "`n'uv' no está instalado. Intentando instalarlo automáticamente..." -ForegroundColor Yellow
    try {
        irm https://astral.sh/uv/install.ps1 | iex
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    } catch {
        Write-Host "No se pudo descargar 'uv' con irm. Intentando continuar con Python + pip estándar..." -ForegroundColor DarkYellow
    }
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        $UseUv = $true
    } elseif (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host "Intentando instalar 'uv' con winget..." -ForegroundColor Yellow
        winget install --id=astral-sh.uv -e --silent --accept-source-agreements --accept-package-agreements | Out-Null
        $env:Path = "$env:USERPROFILE\.local\bin;$env:LOCALAPPDATA\Microsoft\WinGet\Links;$env:Path"
        if (Get-Command uv -ErrorAction SilentlyContinue) { $UseUv = $true }
    }
}

if ($UseUv) {
    Write-Host "Usando gestor de paquetes: uv" -ForegroundColor Green
} else {
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        Write-Error "No se encontró ni 'uv' ni 'python'. Instala Python 3.12+ desde https://www.python.org/downloads/ y vuelve a ejecutar."
        exit 1
    }
    Write-Host "Usando gestor de paquetes de respaldo: python + pip" -ForegroundColor Yellow
}

# 1. Entorno de la aplicación web (.venv)
Write-Host "`n[1/3] Creando/actualizando entorno de la aplicación (.venv)..." -ForegroundColor Yellow
if (-not (Test-Path ".venv")) {
    if ($UseUv) {
        uv venv .venv --python 3.12
    } else {
        python -m venv .venv
    }
}
if ($UseUv) {
    uv pip install --python .venv\Scripts\python.exe -r requirements.txt
} else {
    & .venv\Scripts\python.exe -m pip install --upgrade pip
    & .venv\Scripts\python.exe -m pip install -r requirements.txt
}

if ($InstallPlaywrightBrowser) {
    Write-Host "`nInstalando Chromium para subida asistida a AAVSO ExoSite..." -ForegroundColor Yellow
    & .venv\Scripts\python.exe -m playwright install chromium
}

# 2. Entorno científico EXOTIC (.venv-exotic, Python 3.12)
if (-not $SkipExotic) {
    # Comprobar Microsoft C++ Build Tools (requerido en Windows para compilar ultranest)
    Write-Host "`n[2/3] Comprobando Microsoft C++ Build Tools (necesario para ultranest)..." -ForegroundColor Yellow
    $HasCppTools = $false
    if (Get-Command cl.exe -ErrorAction SilentlyContinue) {
        $HasCppTools = $true
    } else {
        $VsWhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
        if (Test-Path $VsWhere) {
            $FoundVC = & $VsWhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
            if ($FoundVC) { $HasCppTools = $true }
        }
    }

    if ($HasCppTools) {
        Write-Host "Microsoft C++ Build Tools detectado." -ForegroundColor Green
    } else {
        Write-Host "No se detectó Microsoft C++ Build Tools. Intentando instalarlo automáticamente con winget..." -ForegroundColor Yellow
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            Write-Host "Instalando Visual Studio BuildTools 2022 (se abrirá una barra de progreso)..." -ForegroundColor Yellow
            winget install --id Microsoft.VisualStudio.2022.BuildTools -e --accept-source-agreements --accept-package-agreements --override "--passive --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
            if ($LASTEXITCODE -ne 0) {
                Write-Host "Reintentando con Visual Studio BuildTools (Microsoft.VisualStudio.BuildTools)..." -ForegroundColor Yellow
                winget install --id Microsoft.VisualStudio.BuildTools -e --accept-source-agreements --accept-package-agreements --override "--passive --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
            }
            if ($LASTEXITCODE -eq 0) {
                Write-Host "Microsoft C++ Build Tools instalado correctamente." -ForegroundColor Green
            } else {
                Write-Host "AVISO: winget no pudo completar la instalación de C++ Build Tools (código $LASTEXITCODE)." -ForegroundColor DarkYellow
                Write-Host "Instálalo manualmente desde https://visualstudio.microsoft.com/visual-cpp-build-tools/ marcando 'Desarrollo para el escritorio con C++'." -ForegroundColor DarkYellow
            }
        } else {
            Write-Host "AVISO: No se encontró 'winget'. Instala Microsoft C++ Build Tools manualmente desde:" -ForegroundColor DarkYellow
            Write-Host "https://visualstudio.microsoft.com/visual-cpp-build-tools/ (marca 'Desarrollo para el escritorio con C++')." -ForegroundColor DarkYellow
        }
    }

    Write-Host "Creando/actualizando entorno científico EXOTIC (.venv-exotic, Python 3.12)..." -ForegroundColor Yellow
    if (-not (Test-Path ".venv-exotic")) {
        if ($UseUv) {
            uv venv .venv-exotic --python 3.12
        } else {
            python -m venv .venv-exotic
        }
    }
    $ExoticSpec = "git+https://github.com/rzellem/EXOTIC.git@$ExoticBranch"
    Write-Host "Instalando $ExoticSpec ..." -ForegroundColor Cyan
    if ($UseUv) {
        uv pip install --python .venv-exotic\Scripts\python.exe --upgrade setuptools wheel
        uv pip install --python .venv-exotic\Scripts\python.exe --upgrade $ExoticSpec
    } else {
        & .venv-exotic\Scripts\python.exe -m ensurepip --upgrade
        & .venv-exotic\Scripts\python.exe -m pip install --upgrade pip setuptools wheel
        & .venv-exotic\Scripts\python.exe -m pip install --upgrade $ExoticSpec
    }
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
