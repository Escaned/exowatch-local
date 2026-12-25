@echo off
setlocal
cd /d "%~dp0.."

echo ========================================================
echo  Instalador automatico - ExoWatch Local (EXOTIC + AAVSO)
echo ========================================================
echo.

powershell -ExecutionPolicy Bypass -File "scripts\setup_environments.ps1" -InstallPlaywrightBrowser

echo.
if %ERRORLEVEL% EQU 0 (
    echo Instalacion finalizada. Ya puedes ejecutar scripts\start_app.bat
) else (
    echo Hubo un error durante la instalacion. Revisa los mensajes anteriores.
)
pause
endlocal
