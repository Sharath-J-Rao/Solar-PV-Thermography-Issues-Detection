@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Match UTF-8 path files emitted by the PowerShell helpers.
chcp 65001 >nul
if "%SOLARPV_INSTALL_LOCK_HELD%"=="1" goto :installer_locked
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Run_Installer_Locked.ps1" -Installer "%~f0"
set "LAUNCH_EXIT=%errorlevel%"
if not "%LAUNCH_EXIT%"=="0" (
    echo ERROR: HelioRise entrypoint failed with exit code %LAUNCH_EXIT%.
)
pause
exit /b %LAUNCH_EXIT%
:installer_locked
set "SOLARPV_INSTALL_LOCK_HELD="
title Install HelioRise Training Components v2.9.68.10
for %%I in ("%~dp0.") do set "APP_ROOT=%%~fI"
cd /d "%APP_ROOT%"
set "STATE_DIR=%LOCALAPPDATA%\SolarPV_Thermography_AI"
set "APP_VERSION=2.9.68.10"
set "VERSION_STATE_DIR=%STATE_DIR%\versions\%APP_VERSION%"
set "STATE_FILE=%VERSION_STATE_DIR%\installation_path.txt"
set "LEGACY_STATE_FILE=%STATE_DIR%\installation_path.txt"
set "INSTALL_DIR="
if not exist "%VERSION_STATE_DIR%" mkdir "%VERSION_STATE_DIR%" >nul 2>nul

rem Use the same validated path resolver as the application launcher.
set "RESOLVED_PATH_FILE=%TEMP%\solarpv_training_path_%RANDOM%_%RANDOM%.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Resolve_Application_Folder.ps1" -StateDir "%STATE_DIR%" -VersionStateFile "%STATE_FILE%" -LegacyStateFile "%LEGACY_STATE_FILE%" -DefaultPath "%LOCALAPPDATA%\SolarPV_Thermography_AI" -AdjacentPath "%APP_ROOT%\..\SolarPV_Thermography_AI" -OutputFile "%RESOLVED_PATH_FILE%"
if errorlevel 1 goto :pathresolvefail
if not exist "%RESOLVED_PATH_FILE%" goto :pathresolvefail
set /p "INSTALL_DIR="<"%RESOLVED_PATH_FILE%"
del /q "%RESOLVED_PATH_FILE%" >nul 2>nul
if not defined INSTALL_DIR goto :pathresolvefail
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%" >nul 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Check_Real_Directory.ps1" -Path "%INSTALL_DIR%"
if errorlevel 1 goto :pathresolvefail

rem Persist the exact same location used by the main launcher.
>"%STATE_FILE%" echo(%INSTALL_DIR%
>"%STATE_DIR%\last_installation_path.txt" echo(%INSTALL_DIR%
rem Copy a versioned source tree into the permanent application folder; never run from ZIP extraction.
set "APP_SOURCE_OUTPUT=%TEMP%\solarpv_source_%RANDOM%_%RANDOM%.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Install_Application_Source.ps1" -SourceRoot "%APP_ROOT%" -AppHome "%INSTALL_DIR%" -AppVersion "%APP_VERSION%" -OutputFile "%APP_SOURCE_OUTPUT%"
if errorlevel 1 goto :pathresolvefail
if not exist "%APP_SOURCE_OUTPUT%" goto :pathresolvefail
set /p "APP_DIR="<"%APP_SOURCE_OUTPUT%"
del /q "%APP_SOURCE_OUTPUT%" >nul 2>nul
if not defined APP_DIR goto :pathresolvefail
if not exist "%APP_DIR%\pyproject.toml" goto :pathresolvefail
set "PYTHONPATH=%APP_DIR%"

if exist "%INSTALL_DIR%\venv\Scripts\python.exe" goto :venv_ready
echo The configured application folder does not contain its private Python environment:
echo %INSTALL_DIR%
echo Run Launch_Solar_PV_Thermography_Detection_App.bat first, then run this installer again.
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1

:venv_ready
set "PYTHON=%INSTALL_DIR%\venv\Scripts\python.exe"
set "PIP_CACHE_DIR=%INSTALL_DIR%\cache\pip"
if not exist "%PIP_CACHE_DIR%" mkdir "%PIP_CACHE_DIR%" >nul 2>nul
if not exist "%PIP_CACHE_DIR%" goto :pathresolvefail
if not exist "%INSTALL_DIR%\logs" mkdir "%INSTALL_DIR%\logs" >nul 2>nul
cd /d "%APP_DIR%"
echo Installing training components into:
echo %INSTALL_DIR%\venv
echo This installs ONNX and pinned Ultralytics plus exactly one PyTorch build: CUDA only; healthy existing packages are retained.
echo The install can take time because PyTorch is large; keep this window open.
"%PYTHON%" "%APP_DIR%\install_torch.py" --log "%INSTALL_DIR%\logs\training_dependencies_install.log"
if errorlevel 1 goto :installfail
"%PYTHON%" -m pip install --upgrade "%APP_DIR%[training]" --disable-pip-version-check --no-input --progress-bar on --cache-dir "%PIP_CACHE_DIR%" --log "%INSTALL_DIR%\logs\training_dependencies_install.log"
if errorlevel 1 goto :installfail
"%PYTHON%" "%APP_DIR%\deployment_preflight.py" --app-root "%APP_DIR%" --pip-check-only --extras "raster,image,training" --heal
if errorlevel 1 goto :installfail
"%PYTHON%" -c "import torch,torchvision; assert torch.cuda.is_available(); assert torchvision.ops.nms(torch.tensor([[0.,0.,2.,2.]],device='cuda'),torch.tensor([0.9],device='cuda'),0.5).tolist()==[0]; import onnx,ultralytics; print('PyTorch',torch.__version__,'CUDA runtime',torch.version.cuda,'CUDA available',torch.cuda.is_available()); print('ONNX',onnx.__version__); print('Ultralytics',ultralytics.__version__); from packaging.version import Version; raise SystemExit(0 if Version('8.4.231') <= Version(ultralytics.__version__) < Version('8.5.0') else 1)"
if errorlevel 1 goto :installfail
echo Pre-caching official YOLO26m-OBB pretrained backbone weights for fast fresh-run convergence...
"%PYTHON%" -c "from pathlib import Path; import sys; from ultralytics.utils.downloads import attempt_download_asset; d=Path(sys.argv[1])/'cache'/'pretrained'; d.mkdir(parents=True,exist_ok=True); t=d/'yolo26m-obb.pt'; p=Path(attempt_download_asset(str(t))) if not t.is_file() else t; print('Pretrained OBB backbone ready:', p) if p.is_file() else None" "%INSTALL_DIR%" 2>nul

echo.
echo Training components are installed and verified in the app environment.
echo Restart HelioRise before starting training.
echo Details: %INSTALL_DIR%\logs\training_dependencies_install.log
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 0

:pathresolvefail
echo Could not resolve the permanent application folder.
echo Check: %STATE_DIR%\path_resolution.log
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1

:installfail
echo Training dependency installation failed. Check:
echo %INSTALL_DIR%\logs\training_dependencies_install.log
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1
