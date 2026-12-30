@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title HelioRise Hosted Docker Minimal-Downtime Updater v2.13.0.30

echo ============================================================
echo   HelioRise - Hosted Docker Live Updater v2.13.0.30
echo ============================================================
echo.
where docker >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker CLI was not found on PATH.
    pause
    exit /b 1
)
docker info >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker engine is not running. Start Docker Desktop first.
    pause
    exit /b 1
)
if not exist ".env" (
    echo [ERROR] .env configuration file not found. Run Start_Hosted_Docker.bat once first to initialize .env and SOLARPV_API_TOKEN.
    pause
    exit /b 1
)
set "COMPOSE_ARGS=-f docker-compose.yml"
set "MULTI_ACTIVE="
for /f "delims=" %%C in ('docker compose -f docker-compose.multi.yml ps -q 2^>nul') do set "MULTI_ACTIVE=1"
if defined MULTI_ACTIVE (
    set "COMPOSE_ARGS=-f docker-compose.multi.yml"
) else (
    nvidia-smi >nul 2>&1
    if not errorlevel 1 (
        docker info --format "{{.Runtimes}}" 2>nul | findstr /i "nvidia" >nul 2>&1
        if not errorlevel 1 (
            if exist "docker-compose.gpu.yml" set "COMPOSE_ARGS=-f docker-compose.yml -f docker-compose.gpu.yml"
        )
    )
)
echo [1/2] Pre-building updated HelioRise image while current server stays online...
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
echo [OK] Hosted Docker server updated cleanly to v2.13.0.30!
pause
