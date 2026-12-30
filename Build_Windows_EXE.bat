@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
title Build HelioRise Windows EXE v2.13.0.30
for %%I in ("%~dp0.") do set "APP_ROOT=%%~fI"
cd /d "%APP_ROOT%"

echo ============================================================
echo   HelioRise Detection App v2.13.0.30 - EXE Builder
echo ============================================================
echo.

set "STATE_DIR=%LOCALAPPDATA%\SolarPV_Thermography_AI"
set "PYTHON="
if exist "%STATE_DIR%\last_installation_path.txt" (
    set /p "SAVED_HOME="<"%STATE_DIR%\last_installation_path.txt"
)
if defined SAVED_HOME if exist "%SAVED_HOME%\venv\Scripts\python.exe" (
    set "PYTHON=%SAVED_HOME%\venv\Scripts\python.exe"
)
if not defined PYTHON if exist "%LOCALAPPDATA%\SolarPV_Thermography_AI\venv\Scripts\python.exe" (
    set "PYTHON=%LOCALAPPDATA%\SolarPV_Thermography_AI\venv\Scripts\python.exe"
)
if not defined PYTHON (
    for /f "usebackq delims=" %%P in (`powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%\Find_Python310.ps1" -SavedPathFile "%STATE_DIR%\python_executable.txt"`) do set "PYTHON=%%P"
)
if not defined PYTHON (
    echo [ERROR] Could not locate the HelioRise venv or Python 3.10+ interpreter.
    echo Run Launch_Solar_PV_Thermography_Detection_App.bat once first to install all runtime packages, then run Build_Windows_EXE.bat.
    pause
    exit /b 1
)

echo Using Python environment:
echo   %PYTHON%
echo.

"%PYTHON%" -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo Installing PyInstaller into the selected environment...
    "%PYTHON%" -m pip install "pyinstaller>=6.0" --disable-pip-version-check --no-input
    if errorlevel 1 (
        echo [ERROR] Failed to install PyInstaller.
        pause
        exit /b 1
    )
)

echo Building standalone Windows executable from SolarPV.spec...
"%PYTHON%" -m PyInstaller --noconfirm --clean "%APP_ROOT%\SolarPV.spec"
if errorlevel 1 (
    echo.
    echo [ERROR] PyInstaller build failed. Review messages above.
    pause
    exit /b 1
)

set "BUILT_EXE=%APP_ROOT%\dist\SolarPV_Thermography_App\SolarPV_Thermography_App.exe"
if not exist "%BUILT_EXE%" (
    echo [ERROR] Expected executable was not produced: "%BUILT_EXE%"
    pause
    exit /b 1
)

echo.
echo Running post-build frozen executable preflight check...
"%BUILT_EXE%" --internal-preflight
if errorlevel 1 (
    echo [WARNING] Frozen preflight reported missing optional runtime packages in the build Python environment.
    echo Build the EXE after running Launch_Solar_PV_Thermography_Detection_App.bat so all runtime packages are bundled.
) else (
    echo [OK] Frozen executable preflight passed!
)

echo.
echo ============================================================
echo   EXE build complete!
echo   Output folder : %APP_ROOT%\dist\SolarPV_Thermography_App
echo   Executable    : %BUILT_EXE%
echo ============================================================
pause
exit /b 0
