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
title Install HelioRise ONNX CUDA Runtime v2.9.67.88
for %%I in ("%~dp0.") do set "APP_ROOT=%%~fI"
cd /d "%APP_ROOT%"
set "STATE_DIR=%LOCALAPPDATA%\SolarPV_Thermography_AI"
set "APP_VERSION=2.9.67.88"
set "VERSION_STATE_DIR=%STATE_DIR%\versions\%APP_VERSION%"
set "STATE_FILE=%VERSION_STATE_DIR%\installation_path.txt"
set "LEGACY_STATE_FILE=%STATE_DIR%\installation_path.txt"
if not exist "%VERSION_STATE_DIR%" mkdir "%VERSION_STATE_DIR%" >nul 2>nul
set "RESOLVED_PATH_FILE=%TEMP%\solarpv_cuda_path_%RANDOM%_%RANDOM%.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Resolve_Application_Folder.ps1" -StateDir "%STATE_DIR%" -VersionStateFile "%STATE_FILE%" -LegacyStateFile "%LEGACY_STATE_FILE%" -DefaultPath "%LOCALAPPDATA%\SolarPV_Thermography_AI" -AdjacentPath "%APP_ROOT%\..\SolarPV_Thermography_AI" -OutputFile "%RESOLVED_PATH_FILE%"
if errorlevel 1 goto :pathfail
if not exist "%RESOLVED_PATH_FILE%" goto :pathfail
set /p "INSTALL_DIR="<"%RESOLVED_PATH_FILE%"
del /q "%RESOLVED_PATH_FILE%" >nul 2>nul
if not defined INSTALL_DIR goto :pathfail
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Check_Real_Directory.ps1" -Path "%INSTALL_DIR%"
if errorlevel 1 goto :pathfail
>"%STATE_FILE%" echo(%INSTALL_DIR%
>"%STATE_DIR%\last_installation_path.txt" echo(%INSTALL_DIR%
rem Copy a versioned source tree into the permanent application folder; never run from ZIP extraction.
set "APP_SOURCE_OUTPUT=%TEMP%\solarpv_source_%RANDOM%_%RANDOM%.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Install_Application_Source.ps1" -SourceRoot "%APP_ROOT%" -AppHome "%INSTALL_DIR%" -AppVersion "%APP_VERSION%" -OutputFile "%APP_SOURCE_OUTPUT%"
if errorlevel 1 goto :pathfail
if not exist "%APP_SOURCE_OUTPUT%" goto :pathfail
set /p "APP_DIR="<"%APP_SOURCE_OUTPUT%"
del /q "%APP_SOURCE_OUTPUT%" >nul 2>nul
if not defined APP_DIR goto :pathfail
if not exist "%APP_DIR%\pyproject.toml" goto :pathfail
set "PYTHONPATH=%APP_DIR%"
if not exist "%INSTALL_DIR%\venv\Scripts\python.exe" goto :venvfail
if not exist "%INSTALL_DIR%\logs" mkdir "%INSTALL_DIR%\logs" >nul 2>nul
set "PYTHON=%INSTALL_DIR%\venv\Scripts\python.exe"
set "PYTHONPATH=%APP_DIR%"
set "PIP_CACHE_DIR=%INSTALL_DIR%\cache\pip"
if not exist "%PIP_CACHE_DIR%" mkdir "%PIP_CACHE_DIR%" >nul 2>nul
if not exist "%PIP_CACHE_DIR%" goto :pathfail
echo This optional profile replaces CPU/DirectML ONNX Runtime with the NVIDIA CUDA build.
echo TensorRT is NOT installed by this script and remains a separate optional future integration.
echo Confirm a compatible NVIDIA driver and CUDA/cuDNN runtime environment is present.
choice /C YN /M "Install NVIDIA CUDA ONNX Runtime"
if errorlevel 2 exit /b 0
rem Download the compatible replacement wheel before changing the environment.
set "ORT_WHEEL_DIR=%PIP_CACHE_DIR%\onnxruntime-gpu-staging"
if not exist "%ORT_WHEEL_DIR%" mkdir "%ORT_WHEEL_DIR%"
"%PYTHON%" -m pip download --only-binary=:all: --no-deps --dest "%ORT_WHEEL_DIR%" "onnxruntime-gpu>=1.17" --disable-pip-version-check --no-input
if errorlevel 1 goto :installfail
rem Cache exact installed provider versions for rollback before uninstall.
set "ORT_ROLLBACK_DIR=%ORT_WHEEL_DIR%\rollback"
if not exist "%ORT_ROLLBACK_DIR%" mkdir "%ORT_ROLLBACK_DIR%"
"%PYTHON%" -c "import importlib.metadata as m; print('\n'.join(d.metadata['Name']+'=='+d.version for d in m.distributions() if d.metadata['Name'].lower() in ('onnxruntime','onnxruntime-gpu','onnxruntime-directml')))" > "%ORT_ROLLBACK_DIR%\providers.txt"
if errorlevel 1 goto :installfail
for /f "usebackq delims=" %%P in ("%ORT_ROLLBACK_DIR%\providers.txt") do (
    "%PYTHON%" -m pip download --only-binary=:all: --no-deps --dest "%ORT_ROLLBACK_DIR%" "%%P"
    if errorlevel 1 goto :installfail
)
"%PYTHON%" -m pip uninstall -y onnxruntime onnxruntime-gpu onnxruntime-directml
if errorlevel 1 goto :ort_rollback
"%PYTHON%" -m pip install --no-index --find-links "%ORT_WHEEL_DIR%" --no-deps "onnxruntime-gpu>=1.17"
if errorlevel 1 goto :ort_rollback
"%PYTHON%" -m pip install "%APP_DIR%[cuda]" --disable-pip-version-check --no-input --progress-bar on --cache-dir "%PIP_CACHE_DIR%" --log "%INSTALL_DIR%\logs\cuda_install.log"
if errorlevel 1 goto :ort_rollback
"%PYTHON%" "%APP_DIR%\deployment_preflight.py" --app-root "%APP_DIR%" --pip-check-only --extras "raster,image,cuda" --heal
if errorlevel 1 goto :ort_rollback
"%PYTHON%" -c "import onnxruntime as ort; p=ort.get_available_providers(); print('Available ONNX providers:',p); raise SystemExit(0 if 'CUDAExecutionProvider' in p and 'CPUExecutionProvider' in p else 1)"
if errorlevel 1 goto :ort_rollback
echo.
echo CUDAExecutionProvider detected. Select CUDAExecutionProvider under Global Settings.
echo Validate CPU/CUDA numerical parity on representative images and the target GPU before production use.
echo TensorRT remains optional and has not been installed.
echo Log: %INSTALL_DIR%\logs\cuda_install.log
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 0
:pathfail
echo Could not resolve the permanent application folder.
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1
:venvfail
echo Launch the application once to create its private Python environment.
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1
:ort_rollback
echo WARNING: Restoring previous ONNX provider packages.
"%PYTHON%" -m pip uninstall -y onnxruntime onnxruntime-gpu onnxruntime-directml
set "ORT_RESTORED_EXTRA=inference"
for /f "usebackq delims=" %%P in ("%ORT_ROLLBACK_DIR%\providers.txt") do (
    echo %%P | findstr /i "onnxruntime-gpu" >nul && set "ORT_RESTORED_EXTRA=cuda"
    echo %%P | findstr /i "onnxruntime-directml" >nul && set "ORT_RESTORED_EXTRA=directml"
    "%PYTHON%" -m pip install --no-index --find-links "%ORT_ROLLBACK_DIR%" --no-deps "%%P"
    if errorlevel 1 echo ERROR: ONNX rollback failed for %%P.
)
"%PYTHON%" "%APP_DIR%\deployment_preflight.py" --app-root "%APP_DIR%" --pip-check-only --extras "raster,image,%ORT_RESTORED_EXTRA%" --heal
goto :installfail

:installfail
echo CUDA ONNX Runtime installation or dependency verification failed.
echo Review: %INSTALL_DIR%\logs\cuda_install.log
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1
