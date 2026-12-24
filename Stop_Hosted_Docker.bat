@echo off
setlocal
cd /d "%~dp0"
title HelioRise Hosted Docker - Stop

if not defined SOLARPV_API_TOKEN set "SOLARPV_API_TOKEN=stopping-placeholder-token-0000000000000000"
if not defined SOLARPV_DOMAIN set "SOLARPV_DOMAIN=localhost"

docker info >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker engine is not running. Start Docker Desktop if containers are still active.
    pause
    exit /b 1
)
echo Stopping HelioRise hosted Docker containers...
set "STOP_ERR=0"
docker compose -f docker-compose.multi.yml ps -q >nul 2>nul
if not errorlevel 1 (
    docker compose -f docker-compose.multi.yml down --remove-orphans >nul 2>nul
)
docker compose -f docker-compose.yml down --remove-orphans
if errorlevel 1 set "STOP_ERR=1"
if "%STOP_ERR%"=="1" (
    echo [ERROR] Could not stop containers. Is Docker Desktop running?
    pause
    exit /b 1
)
echo Done. Persistent data in the Docker volume is preserved.
pause
