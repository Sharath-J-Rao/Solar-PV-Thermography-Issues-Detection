@echo off
setlocal
cd /d "%~dp0"
title SolarPV Hosted Docker - Stop

echo Stopping SolarPV hosted Docker containers...
docker compose down
if errorlevel 1 (
    echo [ERROR] Could not stop containers. Is Docker Desktop running?
    pause
    exit /b 1
)
echo Done. Persistent data in the Docker volume is preserved.
pause
