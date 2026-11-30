@echo off
rem Creates / updates the TryOn tables in tryon_db (same as:  .venv\Scripts\python.exe -m alembic upgrade head)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Not installed yet. Run install.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m alembic upgrade head
if errorlevel 1 (echo. & echo Migration failed. Check TRYON_DATABASE_URL in .env and that tryon_db exists. & pause & exit /b 1)
echo Database is up to date.
