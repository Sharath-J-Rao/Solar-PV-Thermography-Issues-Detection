@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title SolarPV Hosted Docker Minimal-Downtime Updater v2.9.67.2

echo ============================================================
echo   SolarPV Thermography - Hosted Docker Live Updater v2.9.67.2
echo ============================================================
echo.
where docker >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker CLI was not found on PATH.
    pause
    exit /b 1
)
set "COMPOSE_ARGS=-f docker-compose.yml"
nvidia-smi >nul 2>&1
if not errorlevel 1 (
    docker info --format "{{.Runtimes}}" 2>nul | findstr /i "nvidia" >nul 2>&1
    if not errorlevel 1 (
        if exist "docker-compose.gpu.yml" set "COMPOSE_ARGS=-f docker-compose.yml -f docker-compose.gpu.yml"
    )
)
echo [1/2] Pre-building updated SolarPV image while current server stays online...
docker compose %COMPOSE_ARGS% build
if errorlevel 1 (
    echo [ERROR] Image build failed. Running container was left untouched.
    pause
    exit /b 1
)
echo [2/2] Swapping container to updated image (preserving solarpv_data volume and .env token)...
docker compose %COMPOSE_ARGS% up -d --force-recreate --remove-orphans
if errorlevel 1 (
    echo [ERROR] Container swap failed.
    pause
    exit /b 1
)
echo.
echo [OK] Hosted Docker server updated cleanly to v2.9.67.2!
pause
