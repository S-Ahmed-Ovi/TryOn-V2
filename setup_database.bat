@echo off
rem ---------------------------------------------------------------------------------------------
rem  Creates the tryon_db database (if missing) and brings its tables up to date. No Docker needed.
rem  Needs PostgreSQL 14+ for Windows (https://www.postgresql.org/download/windows/) and TRYON_DATABASE_URL in .env.
rem  Usage:  setup_database.bat            (uses psql from PATH or the default PostgreSQL install folder)
rem ---------------------------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Not installed yet. Run install.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" scripts\create_database.py
if errorlevel 1 (echo. & echo Could not create the database. See the message above. & pause & exit /b 1)
".venv\Scripts\python.exe" -m alembic upgrade head
if errorlevel 1 (echo. & echo Migration failed. Check TRYON_DATABASE_URL in .env. & pause & exit /b 1)
".venv\Scripts\python.exe" -m tryon doctor
echo.
echo Database ready. Optional: seed_demo_merchants.bat creates two example merchant accounts.
