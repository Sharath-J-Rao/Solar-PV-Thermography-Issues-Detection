@echo off
setlocal EnableExtensions
title Install Solar PV Module Vector Support v2.1.10.61.1.15
for %%I in ("%~dp0.") do set "APP_ROOT=%%~fI"
cd /d "%APP_ROOT%"
set "STATE_DIR=%LOCALAPPDATA%\SolarPV_Thermography_AI"
set "APP_VERSION=2.1.10.61.1.15"
set "VERSION_STATE_DIR=%STATE_DIR%\versions\%APP_VERSION%"
set "STATE_FILE=%VERSION_STATE_DIR%\installation_path.txt"
set "LEGACY_STATE_FILE=%STATE_DIR%\installation_path.txt"
if not exist "%VERSION_STATE_DIR%" mkdir "%VERSION_STATE_DIR%" >nul 2>nul
set "RESOLVED_PATH_FILE=%TEMP%\solarpv_vector_path_%RANDOM%_%RANDOM%.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Resolve_Application_Folder.ps1" -StateDir "%STATE_DIR%" -VersionStateFile "%STATE_FILE%" -LegacyStateFile "%LEGACY_STATE_FILE%" -DefaultPath "D:\Sharath(DONT DELETE)\Solar PV Thermography Detection\Files" -AdjacentPath "%APP_ROOT%\..\SolarPV_Thermography_AI" -OutputFile "%RESOLVED_PATH_FILE%"
if errorlevel 1 goto :pathfail
if not exist "%RESOLVED_PATH_FILE%" goto :pathfail
set /p "INSTALL_DIR="<"%RESOLVED_PATH_FILE%"
del /q "%RESOLVED_PATH_FILE%" >nul 2>nul
if not defined INSTALL_DIR goto :pathfail
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Check_Real_Directory.ps1" -Path "%INSTALL_DIR%"
if errorlevel 1 goto :pathfail
if not exist "%INSTALL_DIR%\venv\Scripts\python.exe" goto :venvfail
set "PYTHON=%INSTALL_DIR%\venv\Scripts\python.exe"
set "PIP_CACHE_DIR=%INSTALL_DIR%\cache\pip"
if not exist "%PIP_CACHE_DIR%" mkdir "%PIP_CACHE_DIR%" >nul 2>nul
if not exist "%PIP_CACHE_DIR%" goto :pathfail
if not exist "%INSTALL_DIR%\logs" mkdir "%INSTALL_DIR%\logs" >nul 2>nul
echo Installing the optional Fiona vector reader for Shapefile and GeoPackage support.
echo GeoJSON module-footprint layers do not require this optional component.
"%PYTHON%" -m pip install -e "%APP_ROOT%[vector]" --disable-pip-version-check --no-input --progress-bar on --log "%INSTALL_DIR%\logs\module_vector_dependencies_install.log"
if errorlevel 1 goto :installfail
"%PYTHON%" -m pip check
if errorlevel 1 goto :installfail
"%PYTHON%" -c "import fiona; print('Fiona',fiona.__version__); print('GDAL',fiona.__gdal_version__)"
if errorlevel 1 goto :installfail
echo.
echo Shapefile and GeoPackage vector support is installed.
echo Log: %INSTALL_DIR%\logs\module_vector_dependencies_install.log
pause
exit /b 0
:pathfail
echo Could not resolve the permanent application folder.
pause
exit /b 1
:venvfail
echo Launch the application once to create its private Python environment.
pause
exit /b 1
:installfail
echo Optional vector support installation failed. GeoJSON remains available.
echo Check: %INSTALL_DIR%\logs\module_vector_dependencies_install.log
pause
exit /b 1
