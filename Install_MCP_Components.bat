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
title Install HelioRise MCP AI Advisor Components v2.9.68.10
for %%I in ("%~dp0.") do set "APP_ROOT=%%~fI"
cd /d "%APP_ROOT%"
set "STATE_DIR=%LOCALAPPDATA%\SolarPV_Thermography_AI"
set "APP_VERSION=2.9.68.10"
set "VERSION_STATE_DIR=%STATE_DIR%\versions\%APP_VERSION%"
set "STATE_FILE=%VERSION_STATE_DIR%\installation_path.txt"
set "LEGACY_STATE_FILE=%STATE_DIR%\installation_path.txt"
if not exist "%VERSION_STATE_DIR%" mkdir "%VERSION_STATE_DIR%" >nul 2>nul
set "RESOLVED_PATH_FILE=%TEMP%\solarpv_mcp_path_%RANDOM%_%RANDOM%.txt"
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
echo Installing the official MCP SDK into the permanent HelioRise environment:
echo %INSTALL_DIR%\venv
echo Pip download cache:
echo %PIP_CACHE_DIR%
"%PYTHON%" -c "import mcp; from importlib.metadata import requires, version; from packaging.requirements import Requirement; from packaging.version import Version; assert Version('1.30.0') <= Version(version('mcp')) < Version('2'); from mcp.server.fastmcp import FastMCP; rs=[Requirement(r) for r in (requires('mcp') or [])]; assert all(r.specifier.contains(version(r.name),prereleases=True) for r in rs if not r.marker or r.marker.evaluate({'extra':''}))" >nul 2>nul
if not errorlevel 1 goto :verify_mcp
"%PYTHON%" -m pip install --upgrade "%APP_DIR%[mcp]" --disable-pip-version-check --no-input --progress-bar on --cache-dir "%PIP_CACHE_DIR%" --log "%INSTALL_DIR%\logs\mcp_dependencies_install.log"
if errorlevel 1 goto :installfail
rem Repair damaged SDK files only when ordinary dependency resolution did not fix imports.
"%PYTHON%" -c "from mcp.server.fastmcp import FastMCP" >nul 2>nul
if not errorlevel 1 goto :verify_mcp
"%PYTHON%" -m pip install --upgrade --force-reinstall "%APP_DIR%[mcp]" --disable-pip-version-check --no-input --cache-dir "%PIP_CACHE_DIR%" --log "%INSTALL_DIR%\logs\mcp_dependencies_install.log"
if errorlevel 1 goto :installfail
:verify_mcp
"%PYTHON%" "%APP_DIR%\deployment_preflight.py" --app-root "%APP_DIR%" --pip-check-only --extras "raster,image,mcp" --heal
if errorlevel 1 goto :installfail
"%PYTHON%" -c "import mcp; from importlib.metadata import version; from packaging.version import Version; assert Version('1.30.0') <= Version(version('mcp')) < Version('2'); from mcp.server.fastmcp import FastMCP; print('MCP SDK verified:',version('mcp'))"
if errorlevel 1 goto :installfail
echo.
echo MCP SDK is installed in the same permanent venv used by HelioRise.
echo Configure your MCP host using the client configuration shown in the AI Advisor tab.
echo Restart the external MCP host after saving its configuration.
echo Log: %INSTALL_DIR%\logs\mcp_dependencies_install.log
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 0
:pathfail
echo Could not resolve or access the permanent application folder.
echo Check: %STATE_DIR%\path_resolution.log
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1
:venvfail
echo Run Launch_Solar_PV_Thermography_Detection_App.bat first to create the permanent private venv.
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1
:installfail
echo MCP SDK installation or verification failed. Review:
echo %INSTALL_DIR%\logs\mcp_dependencies_install.log
rem Pause is handled by the outer entrypoint after mutex release.
exit /b 1
