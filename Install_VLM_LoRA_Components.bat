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
title Install HelioRise Qwen3-VL LoRA Fine-Tuning Components v2.9.67.88
for %%I in ("%~dp0.") do set "APP_ROOT=%%~fI"
cd /d "%APP_ROOT%"
set "STATE_DIR=%LOCALAPPDATA%\SolarPV_Thermography_AI"
set "APP_VERSION=2.9.67.88"
set "VERSION_STATE_DIR=%STATE_DIR%\versions\%APP_VERSION%"
set "STATE_FILE=%VERSION_STATE_DIR%\installation_path.txt"
set "LEGACY_STATE_FILE=%STATE_DIR%\installation_path.txt"
if not exist "%VERSION_STATE_DIR%" mkdir "%VERSION_STATE_DIR%" >nul 2>nul
set "RESOLVED_PATH_FILE=%TEMP%\solarpv_vlm_path_%RANDOM%_%RANDOM%.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Resolve_Application_Folder.ps1" -StateDir "%STATE_DIR%" -VersionStateFile "%STATE_FILE%" -LegacyStateFile "%LEGACY_STATE_FILE%" -DefaultPath "%LOCALAPPDATA%\SolarPV_Thermography_AI" -AdjacentPath "%APP_ROOT%\..\SolarPV_Thermography_AI" -OutputFile "%RESOLVED_PATH_FILE%"
if errorlevel 1 goto :pathfail
if not exist "%RESOLVED_PATH_FILE%" goto :pathfail
set /p "INSTALL_DIR="<"%RESOLVED_PATH_FILE%"
del /q "%RESOLVED_PATH_FILE%" >nul 2>nul
if not defined INSTALL_DIR goto :pathfail
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Check_Real_Directory.ps1" -Path "%INSTALL_DIR%"
if errorlevel 1 goto :pathfail
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Ensure_Application_Directories.ps1" -Root "%INSTALL_DIR%"
if errorlevel 1 goto :pathfail
if not exist "%INSTALL_DIR%\venv\Scripts\python.exe" goto :venvfail
set "PYTHON=%INSTALL_DIR%\venv\Scripts\python.exe"
set "PIP_CACHE_DIR=%INSTALL_DIR%\cache\pip"
if not exist "%PIP_CACHE_DIR%" mkdir "%PIP_CACHE_DIR%" >nul 2>nul
if not exist "%PIP_CACHE_DIR%" goto :pathfail
if not exist "%INSTALL_DIR%\logs" mkdir "%INSTALL_DIR%\logs" >nul 2>nul
rem Keep the release's shared path record aligned with the main application launcher.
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
cd /d "%APP_DIR%"
set "VLM_VENV=%INSTALL_DIR%\venv_vlm_lora"
set "VLM_PYTHON=%VLM_VENV%\Scripts\python.exe"
if not exist "%VLM_PYTHON%" (
    echo Creating isolated VLM LoRA environment so LLaMA-Factory/Gradio pins never downgrade HelioRise numpy/Pillow...
    "%PYTHON%" -m venv "%VLM_VENV%"
    if errorlevel 1 goto :installfail
)
echo Installing Qwen3-VL LoRA Fine-Tuning components (PyTorch, LLaMA-Factory, qwen-vl-utils>=0.0.14, PEFT, Accelerate) into:
echo %VLM_VENV%
echo Pip download cache:
echo %PIP_CACHE_DIR%
"%VLM_PYTHON%" "%APP_DIR%\install_torch.py" --log "%INSTALL_DIR%\logs\vlm_lora_dependencies_install.log"
if errorlevel 1 goto :installfail
"%VLM_PYTHON%" -m pip install --upgrade --cache-dir "%PIP_CACHE_DIR%" "qwen-vl-utils>=0.0.14" peft accelerate llamafactory --log "%INSTALL_DIR%\logs\vlm_lora_dependencies_install.log"
if errorlevel 1 goto :installfail
"%VLM_PYTHON%" -m pip install --upgrade --cache-dir "%PIP_CACHE_DIR%" bitsandbytes --log "%INSTALL_DIR%\logs\vlm_lora_dependencies_install.log" >nul 2>nul
"%VLM_PYTHON%" -c "import qwen_vl_utils, peft, accelerate, llamafactory; print('Qwen3-VL LoRA isolated environment verified.')"
if errorlevel 1 goto :installfail
echo.
echo Qwen3-VL LoRA Fine-Tuning components are installed in the isolated HelioRise VLM environment (%VLM_VENV%).
echo Optional high-speed Unsloth engine: "%VLM_PYTHON%" -m pip install --upgrade unsloth
echo Log: %INSTALL_DIR%\logs\vlm_lora_dependencies_install.log
exit /b 0
:pathfail
echo Could not resolve or access the permanent application folder.
echo Check: %STATE_DIR%\path_resolution.log
exit /b 1
:venvfail
echo Run Launch_Solar_PV_Thermography_Detection_App.bat first to create the permanent private venv.
exit /b 1
:installfail
echo VLM LoRA component installation or verification failed. Review:
echo %INSTALL_DIR%\logs\vlm_lora_dependencies_install.log
exit /b 1
