@echo off
rem Starts TryOn: the Docker database (if setup.bat made one) and the website, then opens your browser.
rem Close this window (or press Ctrl+C) to stop TryOn. The database keeps running in Docker.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Not installed yet. Run setup.bat first.
  pause
  exit /b 1
)
if exist ".tryon-docker" (
  set /p TRYON_DB_CONTAINER=<.tryon-docker
)
if defined TRYON_DB_CONTAINER (
  docker start %TRYON_DB_CONTAINER% >nul 2>nul
  if errorlevel 1 (
    echo Could not start the Docker container %TRYON_DB_CONTAINER%. Is Docker Desktop running?
    pause
    exit /b 1
  )
  echo Database container %TRYON_DB_CONTAINER% is running.
)
".venv\Scripts\python.exe" -m tryon run %*
if errorlevel 1 pause
