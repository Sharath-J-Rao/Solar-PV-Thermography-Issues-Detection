@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Match UTF-8 path files emitted by the PowerShell helpers.
chcp 65001 >nul
if "%SOLARPV_INSTALL_LOCK_HELD%"=="1" goto :installer_locked
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Run_Installer_Locked.ps1" -Installer "%~f0"
set "LAUNCH_EXIT=%errorlevel%"
if not "%LAUNCH_EXIT%"=="0" (
    echo ERROR: HelioRise entrypoint failed with exit code %LAUNCH_EXIT%.
    pause
)
exit /b %LAUNCH_EXIT%
:installer_locked
set "SOLARPV_INSTALL_LOCK_HELD="
title HelioRise v2.13.0.41
for %%I in ("%~dp0.") do set "APP_ROOT=%%~fI"
cd /d "%APP_ROOT%"
set "APP_VERSION=2.13.0.41"
set "APP_CHECKPOINT=cp0129-picker-scheduler-guards"
set "RUNTIME_DEPS_REV=9"
set "INSTALL_DIR="

rem Resolve only a valid absolute saved folder; reject stale values such as "ECHO is off".
set "STATE_DIR=%LOCALAPPDATA%\SolarPV_Thermography_AI"
set "VERSION_STATE_DIR=%STATE_DIR%\versions\%APP_VERSION%"
set "STATE_FILE=%VERSION_STATE_DIR%\installation_path.txt"
set "LAST_STATE_FILE=%STATE_DIR%\last_installation_path.txt"
set "LEGACY_STATE_FILE=%STATE_DIR%\installation_path.txt"
set "PYTHON_FILE=%STATE_DIR%\python_executable.txt"
set "SOLARPV_VERSION=%APP_VERSION%"
set "SOLARPV_VERSION_STATE_FILE=%STATE_FILE%"
set "SOLARPV_SHARED_STATE_DIR=%STATE_DIR%"
if not exist "%VERSION_STATE_DIR%" mkdir "%VERSION_STATE_DIR%" >nul 2>nul

rem HR-109-STARTUP-SPEED: Pure CMD fast-path skips Resolve_Application_Folder.ps1 PowerShell startup (~1.5s) when this exact version+checkpoint is already installed and verified!
if exist "%STATE_FILE%" (
    set /p "FAST_CAND_DIR="<"%STATE_FILE%"
    if defined FAST_CAND_DIR (
        if exist "%FAST_CAND_DIR%\startup_ready_v%APP_VERSION%_%APP_CHECKPOINT%_rev%RUNTIME_DEPS_REV%.txt" if exist "%FAST_CAND_DIR%\app\%APP_VERSION%\run_api.py" if exist "%FAST_CAND_DIR%\venv\Scripts\python.exe" (
            set "INSTALL_DIR=%FAST_CAND_DIR%"
            set "FAST_APP_DIR=%FAST_CAND_DIR%\app\%APP_VERSION%"
            set "FAST_READY_MARKER=%FAST_CAND_DIR%\startup_ready_v%APP_VERSION%_%APP_CHECKPOINT%_rev%RUNTIME_DEPS_REV%.txt"
            set "RUNTIME_MARKER=%FAST_CAND_DIR%\runtime_dependencies_v%RUNTIME_DEPS_REV%.txt"
            set "OPTIONAL_MARKER=%FAST_CAND_DIR%\optional_components_checked_v%RUNTIME_DEPS_REV%.txt"
            goto :fast_start_hit
        )
    )
)
set "RESOLVED_PATH_FILE=%TEMP%\solarpv_path_%RANDOM%_%RANDOM%.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Resolve_Application_Folder.ps1" -StateDir "%STATE_DIR%" -VersionStateFile "%STATE_FILE%" -LegacyStateFile "%LEGACY_STATE_FILE%" -DefaultPath "%LOCALAPPDATA%\SolarPV_Thermography_AI" -AdjacentPath "%APP_ROOT%\..\SolarPV_Thermography_AI" -OutputFile "%RESOLVED_PATH_FILE%"
if errorlevel 1 goto :folderfail
if not exist "%RESOLVED_PATH_FILE%" goto :folderfail
set /p "INSTALL_DIR="<"%RESOLVED_PATH_FILE%"
del /q "%RESOLVED_PATH_FILE%" >nul 2>nul
if not defined INSTALL_DIR goto :folderfail

rem Persist the validated shared path (Resolve_Application_Folder.ps1 already verified existing directories; only check newly created ones).
if not exist "%INSTALL_DIR%" (
    mkdir "%INSTALL_DIR%" >nul 2>nul
    if not exist "%INSTALL_DIR%" goto :folderfail
    powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Check_Real_Directory.ps1" -Path "%INSTALL_DIR%"
    if errorlevel 1 goto :folderfail
)
>"%STATE_FILE%" echo(%INSTALL_DIR%
>"%LAST_STATE_FILE%" echo(%INSTALL_DIR%
rem Fast-path reuse ONLY when this exact version+checkpoint source tree and runtime marker are already verified.
set "FAST_APP_DIR=%INSTALL_DIR%\app\%APP_VERSION%"
set "FAST_READY_MARKER=%INSTALL_DIR%\startup_ready_v%APP_VERSION%_%APP_CHECKPOINT%_rev%RUNTIME_DEPS_REV%.txt"
set "RUNTIME_MARKER=%INSTALL_DIR%\runtime_dependencies_v%RUNTIME_DEPS_REV%.txt"
set "OPTIONAL_MARKER=%INSTALL_DIR%\optional_components_checked_v%RUNTIME_DEPS_REV%.txt"
if exist "%FAST_READY_MARKER%" if exist "%FAST_APP_DIR%\run_api.py" if exist "%INSTALL_DIR%\venv\Scripts\python.exe" (
:fast_start_hit
    set "APP_DIR=%FAST_APP_DIR%"
    set "PYTHON=%INSTALL_DIR%\venv\Scripts\python.exe"
    set "SOLARPV_HOME=%INSTALL_DIR%"
    set "DRONETHERMO_DATA=%INSTALL_DIR%\data"
    set "YOLO_CONFIG_DIR=%INSTALL_DIR%\.ultralytics"
    set "MPLCONFIGDIR=%INSTALL_DIR%\.matplotlib"
    set "PYTHONPATH=%FAST_APP_DIR%"
    set "PIP_CACHE_DIR=%INSTALL_DIR%\cache\pip"
    echo [Fast Start] Verified v%APP_VERSION% installation detected; launching server immediately...
    cd /d "%FAST_APP_DIR%"
    goto :fast_launch_server
)
rem Copy a versioned source tree into the permanent application folder; never run from ZIP extraction.
set "APP_SOURCE_OUTPUT=%TEMP%\solarpv_source_%RANDOM%_%RANDOM%.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Install_Application_Source.ps1" -SourceRoot "%APP_ROOT%" -AppHome "%INSTALL_DIR%" -AppVersion "%APP_VERSION%" -OutputFile "%APP_SOURCE_OUTPUT%"
if errorlevel 1 goto :folderfail
if not exist "%APP_SOURCE_OUTPUT%" goto :folderfail
set /p "APP_DIR="<"%APP_SOURCE_OUTPUT%"
del /q "%APP_SOURCE_OUTPUT%" >nul 2>nul
if not defined APP_DIR goto :folderfail
if not exist "%APP_DIR%\pyproject.toml" goto :folderfail
set "PYTHONPATH=%APP_DIR%"
echo [1/6] Using the validated permanent application folder:
echo       %INSTALL_DIR%
echo       No startup folder selection is required.

rem PowerShell handles paths containing parentheses without CMD CALL label parsing (skipped when core folders already exist).
set "DIRS_EXIST=0"
if exist "%INSTALL_DIR%\data" if exist "%INSTALL_DIR%\models" if exist "%INSTALL_DIR%\logs" if exist "%INSTALL_DIR%\cache" set "DIRS_EXIST=1"
if "%DIRS_EXIST%"=="0" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Ensure_Application_Directories.ps1" -Root "%INSTALL_DIR%"
    if errorlevel 1 goto :folderfail
)

rem Fast version-upgrade path: when runtime_dependencies_v<REV> and venv already exist, launch the new version immediately without multi-minute pip/CUDA scans.
if exist "%RUNTIME_MARKER%" if exist "%INSTALL_DIR%\venv\Scripts\python.exe" (
    set "PYTHON=%INSTALL_DIR%\venv\Scripts\python.exe"
    set "SOLARPV_HOME=%INSTALL_DIR%"
    set "DRONETHERMO_DATA=%INSTALL_DIR%\data"
    set "YOLO_CONFIG_DIR=%INSTALL_DIR%\.ultralytics"
    set "MPLCONFIGDIR=%INSTALL_DIR%\.matplotlib"
    set "PYTHONPATH=%APP_DIR%"
    set "PIP_CACHE_DIR=%INSTALL_DIR%\cache\pip"
    cd /d "%APP_DIR%"
    "%PYTHON%" "%APP_DIR%\deployment_preflight.py" --app-root "%APP_DIR%" --app-home "%INSTALL_DIR%" --skip-pip-check >nul 2>nul
    if not errorlevel 1 (
        >"%INSTALL_DIR%\installed_app_version.txt" echo %APP_VERSION%
        >"%FAST_READY_MARKER%" echo %APP_VERSION%
        echo [Fast Upgrade] Verified runtime rev%RUNTIME_DEPS_REV% and preflight passed; starting v%APP_VERSION% immediately...
        goto :fast_launch_server
    )
    echo [Fast Upgrade] Runtime preflight requested full verification; running standard checks...
    del /q "%RUNTIME_MARKER%" >nul 2>nul
)

rem Reuse the persistent private environment when it already runs Python 3.10 or newer.
echo [2/6] Checking the Python environment...
if exist "%INSTALL_DIR%\venv\Scripts\python.exe" goto :check_existing_venv

rem Discover the user's existing Python even when it is not on PATH; never install system Python.
set "PY_CREATE="
echo       Searching saved Python path, Python Launcher, Windows registry and common install folders...
for /f "usebackq delims=" %%P in (`powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Find_Python310.ps1" -SavedPathFile "%PYTHON_FILE%" -BrowseIfMissing`) do set "PY_CREATE=%%P"
if not defined PY_CREATE goto :pythonfail
echo       Found existing Python: "%PY_CREATE%"
echo       Creating the private environment with that interpreter...
"%PY_CREATE%" -m venv "%INSTALL_DIR%\venv"
if errorlevel 1 goto :fail
set "PYTHON=%INSTALL_DIR%\venv\Scripts\python.exe"
goto :venv_ready

:check_existing_venv
set "PYTHON=%INSTALL_DIR%\venv\Scripts\python.exe"
"%PYTHON%" -c "import sys; print('       Existing environment:',sys.version); raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 goto :oldpythonfail
echo       Reusing the existing private Python environment.
:venv_ready
"%PYTHON%" -c "import sys; print('       Using Python',sys.version); raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 goto :pythonfail

rem Set all app data/cache paths before importing the application.
set "SOLARPV_HOME=%INSTALL_DIR%"
set "DRONETHERMO_DATA=%INSTALL_DIR%\data"
set "YOLO_CONFIG_DIR=%INSTALL_DIR%\.ultralytics"
set "MPLCONFIGDIR=%INSTALL_DIR%\.matplotlib"
set "PYTHONPATH=%APP_DIR%"
rem Keep pip downloads and build wheels inside the permanent app folder across sessions.
set "PIP_CACHE_DIR=%INSTALL_DIR%\cache\pip"
if not exist "%PIP_CACHE_DIR%" mkdir "%PIP_CACHE_DIR%" >nul 2>nul
if not exist "%PIP_CACHE_DIR%" goto :folderfail

rem Check runtime dependencies and always display step 4, including the already-installed path.
echo [3/6] Checking application runtime dependency state...
set "RUNTIME_MARKER=%INSTALL_DIR%\runtime_dependencies_v%RUNTIME_DEPS_REV%.txt"
echo [4/6] Verifying application runtime dependencies...
"%PYTHON%" -c "from importlib.metadata import distributions; names={d.metadata['Name'].lower() for d in distributions() if d.metadata['Name']}; providers=names.intersection({'onnxruntime','onnxruntime-gpu','onnxruntime-directml'}); print('ONNX distributions:',sorted(providers)); raise SystemExit(1 if len(providers)>1 else 0)"
if errorlevel 1 goto :ortconflict
rem Preserve the installed accelerator distribution; all three share the onnxruntime namespace.
set "ORT_EXTRA=inference"
"%PYTHON%" -c "from importlib.metadata import version; version('onnxruntime-gpu')" >nul 2>nul
if not errorlevel 1 set "ORT_EXTRA=cuda"
"%PYTHON%" -c "from importlib.metadata import version; version('onnxruntime-directml')" >nul 2>nul
if not errorlevel 1 set "ORT_EXTRA=directml"
set "RUNTIME_EXTRAS=raster,image,%ORT_EXTRA%"
"%PYTHON%" -c "from importlib.metadata import version; version('mcp')" >nul 2>nul
if not errorlevel 1 set "RUNTIME_EXTRAS=%RUNTIME_EXTRAS%,mcp"
"%PYTHON%" -c "from importlib.metadata import version; version('fiona')" >nul 2>nul
if not errorlevel 1 set "RUNTIME_EXTRAS=%RUNTIME_EXTRAS%,vector"
if not exist "%RUNTIME_MARKER%" goto :install_runtime
rem Validate installed package requirements against the current source, not only the marker.
"%PYTHON%" -c "import sys,importlib; tomllib=importlib.import_module('tomllib' if sys.version_info >= (3,11) else 'tomli'); from importlib.metadata import version; from packaging.requirements import Requirement; from pathlib import Path; p=tomllib.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))['project']; reqs=list(p['dependencies']); [reqs.extend(p['optional-dependencies'][g]) for g in sys.argv[2].split(',') if g in p['optional-dependencies']]; rs=[Requirement(x) for x in reqs]; raise SystemExit(0 if all(r.specifier.contains(version(r.name),prereleases=True) for r in rs if not r.marker or r.marker.evaluate()) else 1)" "%APP_DIR%\pyproject.toml" "%RUNTIME_EXTRAS%" >nul 2>nul
if errorlevel 1 goto :install_runtime
"%PYTHON%" -c "import fastapi,uvicorn,yaml,numpy,shapely,pyproj,rasterio,PIL,cv2,onnxruntime" >nul 2>nul
if errorlevel 1 goto :install_runtime
echo       Runtime dependencies are already installed; installation skipped.
"%PYTHON%" "%APP_DIR%\deployment_preflight.py" --app-root "%APP_DIR%" --pip-check-only --extras "%RUNTIME_EXTRAS%" --heal
if errorlevel 1 goto :installfail
goto :dependencies_ready

:install_runtime
echo       Installing missing application runtime dependencies now.
echo       Progress is displayed below; additional components are checked automatically afterward.
"%PYTHON%" -m pip install --upgrade "%APP_DIR%[%RUNTIME_EXTRAS%]" --disable-pip-version-check --no-input --progress-bar on --log "%INSTALL_DIR%\logs\runtime_dependencies_install.log"
if errorlevel 1 goto :installfail
"%PYTHON%" "%APP_DIR%\deployment_preflight.py" --app-root "%APP_DIR%" --pip-check-only --extras "%RUNTIME_EXTRAS%" --heal
if errorlevel 1 goto :installfail
"%PYTHON%" -c "import fastapi,uvicorn,yaml,numpy,shapely,pyproj,rasterio,PIL,cv2,onnxruntime; print('       All runtime dependencies imported successfully.')"
if errorlevel 1 goto :installfail
>"%RUNTIME_MARKER%" echo %RUNTIME_DEPS_REV%

:dependencies_ready
if exist "%OPTIONAL_MARKER%" (
    echo       Optional component auto-check already completed for runtime rev%RUNTIME_DEPS_REV%; skipping slow probes.
    goto :skip_optional_probes
)
echo       Checking training, MCP, vector and localization components...
"%PYTHON%" -c "import shutil,subprocess,torch,torchvision,onnx,ultralytics; from packaging.version import Version; assert Version('2.14.1')<=Version(torch.__version__.split('+')[0])<Version('3.0.0') and Version('0.29.1')<=Version(torchvision.__version__.split('+')[0])<Version('1.0.0') and Version('8.4.231')<=Version(ultralytics.__version__)<Version('8.5.0'); has_nv=bool(shutil.which('nvidia-smi')) and subprocess.run(['nvidia-smi','-L'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0; assert (not has_nv) or torch.cuda.is_available(); d='cuda' if torch.cuda.is_available() else 'cpu'; assert torchvision.ops.nms(torch.tensor([[0.,0.,2.,2.]],device=d),torch.tensor([0.9],device=d),0.5).tolist()==[0]" >nul 2>nul
if not errorlevel 1 goto :auto_mcp
"%PYTHON%" "%APP_DIR%\install_torch.py" --log "%INSTALL_DIR%\logs\training_dependencies_install.log"
if errorlevel 1 goto :auto_training_warn
"%PYTHON%" -m pip install "%APP_DIR%[training]" --disable-pip-version-check --no-input --progress-bar on --log "%INSTALL_DIR%\logs\training_dependencies_install.log"
if not errorlevel 1 goto :auto_mcp
:auto_training_warn
echo WARNING: Training dependencies unavailable. See training_dependencies_install.log.
:auto_mcp
"%PYTHON%" -c "import mcp; from importlib.metadata import requires, version; from packaging.requirements import Requirement; from packaging.version import Version; assert Version('1.30.0') <= Version(version('mcp')) < Version('2'); from mcp.server.fastmcp import FastMCP; rs=[Requirement(r) for r in (requires('mcp') or [])]; assert all(r.specifier.contains(version(r.name),prereleases=True) for r in rs if not r.marker or r.marker.evaluate({'extra':''}))" >nul 2>nul
if not errorlevel 1 goto :auto_vector
"%PYTHON%" -m pip install --upgrade "%APP_DIR%[mcp]" --disable-pip-version-check --no-input --progress-bar on --log "%INSTALL_DIR%\logs\mcp_dependencies_install.log"
if errorlevel 1 goto :auto_mcp_warn
"%PYTHON%" -c "from mcp.server.fastmcp import FastMCP" >nul 2>nul
if not errorlevel 1 goto :auto_mcp_verify
"%PYTHON%" -m pip install --upgrade --force-reinstall "%APP_DIR%[mcp]" --disable-pip-version-check --no-input --log "%INSTALL_DIR%\logs\mcp_dependencies_install.log"
if errorlevel 1 goto :auto_mcp_warn
:auto_mcp_verify
"%PYTHON%" -c "from importlib.metadata import requires, version; from packaging.requirements import Requirement; from packaging.version import Version; assert Version('1.30.0') <= Version(version('mcp')) < Version('2'); from mcp.server.fastmcp import FastMCP; rs=[Requirement(r) for r in (requires('mcp') or [])]; assert all(r.specifier.contains(version(r.name),prereleases=True) for r in rs if not r.marker or r.marker.evaluate({'extra':''}))" >nul 2>nul
if not errorlevel 1 goto :auto_vector
:auto_mcp_warn
echo WARNING: MCP installation or verification failed; see mcp_dependencies_install.log.
:auto_vector
"%PYTHON%" -c "import fiona" >nul 2>nul
if not errorlevel 1 goto :auto_localization
"%PYTHON%" -m pip install "%APP_DIR%[vector]" --disable-pip-version-check --no-input --progress-bar on --log "%INSTALL_DIR%\logs\vector_dependencies_install.log"
if errorlevel 1 echo WARNING: Vector installation failed; see vector_dependencies_install.log.
:auto_localization
"%PYTHON%" -c "import torch" >nul 2>nul
if errorlevel 1 goto :auto_components_done
"%PYTHON%" -c "import pycolmap" >nul 2>nul
if not errorlevel 1 goto :auto_lightglue
"%PYTHON%" -m pip install "%APP_DIR%[localization]" --disable-pip-version-check --no-input --progress-bar on --log "%INSTALL_DIR%\logs\localization_dependencies_install.log"
if errorlevel 1 echo WARNING: PyCOLMAP installation failed; see localization_dependencies_install.log.
:auto_lightglue
"%PYTHON%" -c "from lightglue import ALIKED,LightGlue" >nul 2>nul
if not errorlevel 1 goto :auto_components_done
where git >nul 2>nul
if errorlevel 1 goto :auto_lightglue_warn
"%PYTHON%" -m pip install "git+https://github.com/cvg/LightGlue.git@5a650c444718caffc2669dc0094cde908f42dd73" --disable-pip-version-check --no-input --progress-bar on --log "%INSTALL_DIR%\logs\localization_dependencies_install.log"
if not errorlevel 1 goto :auto_components_done
:auto_lightglue_warn
echo WARNING: LightGlue unavailable; Git or compatible dependencies may be missing.
:auto_components_done
>"%OPTIONAL_MARKER%" echo %RUNTIME_DEPS_REV%
"%PYTHON%" "%APP_DIR%\deployment_preflight.py" --app-root "%APP_DIR%" --pip-check-only --extras "%RUNTIME_EXTRAS%" --heal
if errorlevel 1 goto :installfail
:skip_optional_probes

cd /d "%APP_DIR%"
echo [5/6] Running clean-install deployment preflight...
"%PYTHON%" "%APP_DIR%\deployment_preflight.py" --app-root "%APP_DIR%" --app-home "%INSTALL_DIR%" --skip-pip-check
if errorlevel 1 goto :preflightfail
>"%INSTALL_DIR%\installed_app_version.txt" echo %APP_VERSION%
>"%FAST_READY_MARKER%" echo %APP_VERSION%
echo       Application runtime and deployment preflight are ready.
:fast_launch_server
if not exist "%INSTALL_DIR%\logs" mkdir "%INSTALL_DIR%\logs" >nul 2>nul
echo [6/6] Starting HelioRise v%APP_VERSION%...
echo       Saved data folder: %INSTALL_DIR%
echo       Application log: %INSTALL_DIR%\logs\application.log
echo       The browser will open after the web server reports healthy startup.
echo       Keep this window open while the app is running.
rem Rotate the previous application log in 0ms pure CMD (avoids spawning an extra Python interpreter before run_api.py).
if exist "%INSTALL_DIR%\logs\application.log" (
    for %%L in ("%INSTALL_DIR%\logs\application.log") do (
        if %%~zL GEQ 10485760 move /y "%INSTALL_DIR%\logs\application.log" "%INSTALL_DIR%\logs\application.log.1" >nul 2>nul
    )
)
set "SOLARPV_BACKEND_RESTART_SUPERVISED=1"
:run_supervised_backend
"%PYTHON%" "%APP_DIR%\run_api.py" >> "%INSTALL_DIR%\logs\application.log" 2>&1
rem Only the graceful, verified backend-restart exit code triggers a new process.
if errorlevel 75 if not errorlevel 76 (
    echo       Restarting backend on the same local port...
    set "SOLARPV_BACKEND_RESTART_EXPECTED_PORT=8765"
    timeout /t 2 /nobreak >nul
    goto :run_supervised_backend
)
if errorlevel 1 (
    del /q "%FAST_READY_MARKER%" >nul 2>nul
    goto :fail
)
exit /b 0

:folderfail
echo.
echo ERROR: Could not resolve or create the permanent application folder.
echo Check the path resolver log under: %STATE_DIR%\path_resolution.log
echo Preferred location: %LOCALAPPDATA%\SolarPV_Thermography_AI
echo If unavailable, the installer uses a sibling SolarPV_Thermography_AI folder beside the extracted ZIP folder.
rem Outer launcher displays the error prompt after mutex release.
exit /b 1

:pythonfail
echo.
echo ERROR: A working Python 3.10+ interpreter was not found or selected.
echo The launcher did not install or change system Python.
rem Outer launcher displays the error prompt after mutex release.
exit /b 1

:oldpythonfail
echo.
echo ERROR: The saved private environment uses Python older than 3.10.
echo Rename only the venv folder to recreate it; data, models and runs are separate.
rem Outer launcher displays the error prompt after mutex release.
exit /b 1

:ortconflict
echo ERROR: Multiple ONNX Runtime distributions detected or package metadata could not be read.
echo Run the desired CUDA or DirectML component installer to replace conflicting packages.
rem Outer launcher displays the error prompt after mutex release.
exit /b 1

:installfail
echo.
echo ERROR: Application runtime dependency installation or verification failed.
echo Review: %INSTALL_DIR%\logs\runtime_dependencies_install.log
rem Outer launcher displays the error prompt after mutex release.
exit /b 1

:preflightfail
echo.
echo ERROR: Deployment preflight failed. Review: %INSTALL_DIR%\logs\deployment_preflight_v%APP_VERSION%.json
rem Outer launcher displays the error prompt after mutex release.
exit /b 1

:fail
echo.
echo ERROR: Startup failed. Saved application folder: %INSTALL_DIR%
echo Review logs under: %INSTALL_DIR%\logs
if exist "%INSTALL_DIR%\logs\application.log" powershell -NoProfile -ExecutionPolicy Bypass -Command "Write-Host '--- Recent application.log lines ---'; $lp = Join-Path $env:SOLARPV_HOME 'logs\application.log'; Get-Content -LiteralPath $lp -Tail 25 -ErrorAction SilentlyContinue"
rem Outer launcher displays the error prompt after mutex release.
exit /b 1
