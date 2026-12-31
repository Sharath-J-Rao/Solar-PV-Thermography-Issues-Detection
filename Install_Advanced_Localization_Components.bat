@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem REM-01a thin wrapper delegating to single-source Install_Component.ps1.
chcp 65001 >nul
if "%SOLARPV_INSTALL_LOCK_HELD%"=="1" goto :installer_locked
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Run_Installer_Locked.ps1" -Installer "%~f0"
set "LAUNCH_EXIT=%errorlevel%"
if not "%LAUNCH_EXIT%"=="0" (
    echo ERROR: HelioRise component installer failed with exit code %LAUNCH_EXIT%.
)
pause
exit /b %LAUNCH_EXIT%
:installer_locked
set "SOLARPV_INSTALL_LOCK_HELD="
title Install HelioRise Advanced Localization Components v2.13.0.40
set "APP_VERSION=2.13.0.40"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install_Component.ps1" -Component "AdvancedLocalization" -SourceRoot "%~dp0." -AppVersion "%APP_VERSION%" -SkipLock
exit /b %errorlevel%
