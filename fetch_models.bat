@echo off
rem Downloads the MediaPipe Pose Landmarker model used for clothing try-on.  Usage: fetch_models.bat [lite|full|heavy]
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Not installed yet. Run install.bat first.
  pause
  exit /b 1
)
set "VARIANT=%~1"
if "%VARIANT%"=="" set "VARIANT=full"
".venv\Scripts\python.exe" scripts\fetch_models.py %VARIANT%
if errorlevel 1 pause
