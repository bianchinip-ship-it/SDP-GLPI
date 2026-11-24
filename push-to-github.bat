@echo off
cd /d "%~dp0"
echo =======================================================
echo Subiendo manifiestos de Kubernetes a GitHub:
echo https://github.com/bianchinip-ship-it/SDP-GLPI
echo =======================================================
git push -u origin main
if %errorlevel% equ 0 (
    echo.
    echo [OK] Manifiestos subidos exitosamente a GitHub.
) else (
    echo.
    echo [ERROR] No se pudo subir. Si te pide credenciales, recorda que GitHub requiere
    echo un Token de Acceso Personal (PAT) o autenticar mediante navegador.
)
pause
