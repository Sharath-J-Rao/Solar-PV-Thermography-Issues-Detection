@echo off
setlocal
cd /d "%~dp0"
title HelioRise Hosted Docker - Stop

echo Stopping HelioRise hosted Docker containers...
if exist "docker-compose.multi.yml" (
    docker compose -f docker-compose.multi.yml down --remove-orphans
)
if exist "docker-compose.gpu.yml" (
    docker compose -f docker-compose.yml -f docker-compose.gpu.yml down --remove-orphans
) else (
    docker compose down --remove-orphans
)
if errorlevel 1 (
    echo [ERROR] Could not stop containers. Is Docker Desktop running?
    pause
    exit /b 1
)
echo Done. Persistent data in the Docker volume is preserved.
pause
