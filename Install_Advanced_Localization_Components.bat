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
title Install HelioRise Advanced Localization Components v2.9.68.10
for %%I in ("%~dp0.") do set "APP_ROOT=%%~fI"
cd /d "%APP_ROOT%"
set "STATE_DIR=%LOCALAPPDATA%\SolarPV_Thermography_AI"
set "APP_VERSION=2.9.68.10"
set "VERSION_STATE_DIR=%STATE_DIR%\versions\%APP_VERSION%"
set "STATE_FILE=%VERSION_STATE_DIR%\installation_path.txt"
set "LEGACY_STATE_FILE=%STATE_DIR%\installation_path.txt"
if not exist "%VERSION_STATE_DIR%" mkdir "%VERSION_STATE_DIR%" >nul 2>nul
set "RESOLVED_PATH_FILE=%TEMP%\solarpv_localization_path_%RANDOM%_%RANDOM%.txt"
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
set "PYTHON=%INSTALL_DIR%\venv\Scripts\python.exe"
set "PYTHONPATH=%APP_DIR%"
set "PIP_CACHE_DIR=%INSTALL_DIR%\cache\pip"
if not exist "%PIP_CACHE_DIR%" mkdir "%PIP_CACHE_DIR%" >nul 2>nul
if not exist "%PIP_CACHE_DIR%" goto :pathfail
if not exist "%INSTALL_DIR%\logs" mkdir "%INSTALL_DIR%\logs" >nul 2>nul
cd /d "%APP_DIR%"
echo Installing optional LightGlue/ALIKED and PyCOLMAP localization support.
echo Existing base inference remains available; SIFT is still the first registration engine.
echo The installer preserves an existing PyTorch installation when present.
"%PYTHON%" -c "import torch,torchvision; assert torch.cuda.is_available(); assert torchvision.ops.nms(torch.tensor([[0.,0.,2.,2.]],device='cuda'),torch.tensor([0.9],device='cuda'),0.5).tolist()==[0]; assert torch.__version__.split('+')[0]=='2.14.1'; print('Using existing PyTorch',torch.__version__)" >nul 2>nul
if errorlevel 1 goto :install_torch

goto :install_pycolmap

:install_torch
echo Installing the pinned hardware-compatible PyTorch build.
"%PYTHON%" "%APP_DIR%\install_torch.py" --log "%INSTALL_DIR%\logs\localization_dependencies_install.log"
if errorlevel 1 goto :installfail

:install_pycolmap
"%PYTHON%" -m pip install --upgrade "%APP_DIR%[localization]" --disable-pip-version-check --no-input --progress-bar on --cache-dir "%PIP_CACHE_DIR%" --log "%INSTALL_DIR%\logs\localization_dependencies_install.log"
if errorlevel 1 goto :installfail
"%PYTHON%" -c "from lightglue import ALIKED,LightGlue" >nul 2>nul
if not errorlevel 1 goto :verify_localization
where git >nul 2>nul
if errorlevel 1 goto :gitmissing
"%PYTHON%" -m pip install "git+https://github.com/cvg/LightGlue.git@5a650c444718caffc2669dc0094cde908f42dd73" --disable-pip-version-check --no-input --progress-bar on --cache-dir "%PIP_CACHE_DIR%" --log "%INSTALL_DIR%\logs\localization_dependencies_install.log"
if errorlevel 1 goto :installfail
:verify_localization
"%PYTHON%" "%APP_DIR%\deployment_preflight.py" --app-root "%APP_DIR%" --pip-check-only --extras "raster,image,localization" --heal
if errorlevel 1 goto :installfail
"%PYTHON%" -c "import torch,torchvision; assert (not torch.cuda.is_available()) or torchvision.ops.nms(torch.tensor([[0.,0.,2.,2.]],device='cuda'),torch.tensor([0.9],device='cuda'),0.5).tolist()==[0]; import pycolmap; from lightglue import ALIKED,LightGlue; print('PyTorch',torch.__version__); print('PyCOLMAP',getattr(pycolmap,'__version__','installed')); print('LightGlue/ALIKED: installed')"
if errorlevel 1 goto :installfail
echo.
echo Advanced localization components are installed and verified.
echo SIFT remains the first-choice matcher; optional learned and COLMAP stages run only when available.
echo Details: %INSTALL_DIR%\logs\localization_dependencies_install.log
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 0

:pathfail
echo Could not resolve the permanent application folder. Check the path resolver log.
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1

:venvfail
echo Run Launch_Solar_PV_Thermography_Detection_App.bat first to create the private venv.
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1

:installfail
echo Optional localization installation failed. Base SIFT registration remains available.
echo Check: %INSTALL_DIR%\logs\localization_dependencies_install.log
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1

:gitmissing
echo Git for Windows is required to install the upstream LightGlue package.
echo Install Git, then rerun this script. Base SIFT localization remains available.
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1
