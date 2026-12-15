@echo off
rem ----------------------------------------------------------------------------------------------
rem  TryOn one-click setup for Windows. Safe to run again at any time (it only does what is missing).
rem  It installs Python packages, sets up .env, starts a PostgreSQL database in Docker (or uses the one
rem  in .env), creates the tables and the first platform administrator, and writes FIRST-LOGIN.txt.
rem  Options:  setup.bat -NoDocker        use the database already set in .env (PostgreSQL for Windows)
rem            setup.bat -Container NAME  use / create this Docker container (default: tryon-db)
rem ----------------------------------------------------------------------------------------------
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %*
if errorlevel 1 (echo. & echo Setup did not finish. Read the message above. & pause & exit /b 1)
pause
