@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title HelioRise Hosted Docker Launcher

echo ============================================================
echo   HelioRise - Hosted Docker Launcher
echo ============================================================
echo.

where docker >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker CLI was not found on PATH.
    echo Install Docker Desktop for Windows and try again.
    pause
    exit /b 1
)

docker info >nul 2>&1
if errorlevel 1 (
    echo Docker engine is not running yet. Checking Docker Desktop...
    if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
        start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
        echo Waiting for Docker Desktop to become ready...
        for /l %%I in (1,1,30) do (
            timeout /t 2 /nobreak >nul
            docker info >nul 2>&1
            if not errorlevel 1 goto :docker_ready
        )
    )
    echo [ERROR] Docker Desktop is not running. Start Docker Desktop, wait until it is green, and double-click this file again.
    pause
    exit /b 1
)

:docker_ready
if not exist ".env" (
    if exist ".env.example" (
        copy /y ".env.example" ".env" >nul
        echo Created .env from .env.example.
    ) else (
        type nul > ".env"
    )
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$envPath = '.env'; " ^
  "$lines = if (Test-Path $envPath) { Get-Content $envPath } else { @() }; " ^
  "$map = @{}; foreach ($l in $lines) { if ($l -match '^\s*([^#=]+?)=(.*)$') { $map[$matches[1].Trim()] = $matches[2].Trim() } }; " ^
  "$changed = $false; " ^
  "if (-not $map['SOLARPV_API_TOKEN'] -or $map['SOLARPV_API_TOKEN'].Length -lt 32) { " ^
  "  $bytes = New-Object byte[] 24; [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes); " ^
  "  $tok = -join ($bytes | ForEach-Object { $_.ToString('x2') }); " ^
  "  $lines = @($lines | Where-Object { $_ -notmatch '^\s*SOLARPV_API_TOKEN=' }); " ^
  "  $lines = @('SOLARPV_API_TOKEN=' + $tok) + $lines; " ^
  "  $changed = $true; " ^
  "} " ^
  "if (-not $map['SOLARPV_ALLOWED_HOSTS']) { " ^
  "  $lines = @($lines | Where-Object { $_ -notmatch '^\s*SOLARPV_ALLOWED_HOSTS=' }); " ^
  "  $lines += 'SOLARPV_ALLOWED_HOSTS=localhost,127.0.0.1'; " ^
  "  $changed = $true; " ^
  "} " ^
  "if ($changed) { [System.IO.File]::WriteAllLines((Join-Path (Get-Location).Path $envPath), [string[]]$lines, [System.Text.UTF8Encoding]::new($false)) }"

for /f "tokens=1,* delims==" %%A in ('findstr /b /c:"SOLARPV_API_TOKEN=" ".env"') do set "APP_TOKEN=%%B"
set "APP_PORT=8000"
for /f "tokens=1,* delims==" %%A in ('findstr /b /c:"PORT=" ".env"') do if not "%%B"=="" set "APP_PORT=%%B"

set "COMPOSE_ARGS=-f docker-compose.yml"
nvidia-smi >nul 2>&1
if not errorlevel 1 (
    docker info --format "{{.Runtimes}}" 2>nul | findstr /i "nvidia" >nul 2>&1
    if not errorlevel 1 (
        if exist "docker-compose.gpu.yml" (
            echo NVIDIA GPU runtime detected - enabling GPU compose profile.
            set "COMPOSE_ARGS=-f docker-compose.yml -f docker-compose.gpu.yml"
        )
    )
)

echo.
echo Building and starting HelioRise hosted container...
echo (First build may take several minutes; subsequent starts are fast.)
echo.
docker compose %COMPOSE_ARGS% up -d --build
if errorlevel 1 (
    echo.
    echo [ERROR] docker compose up failed. Check the messages above.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo   HelioRise Hosted Server is running!
echo   URL   : http://127.0.0.1:%APP_PORT%
echo   Token : %APP_TOKEN%
echo ============================================================
echo.
echo Paste the Token above into the Hosted Login dialog when your browser opens.
echo Keep .env private. Double-click Stop_Hosted_Docker.bat to stop the container.
echo.
start "" "http://127.0.0.1:%APP_PORT%"
pause
