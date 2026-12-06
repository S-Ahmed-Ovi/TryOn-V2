@echo off
rem Optional: create a platform admin.   create_admin.bat you@example.com "a-long-password"
cd /d "%~dp0"
if "%~2"=="" (echo Usage: create_admin.bat EMAIL PASSWORD & exit /b 1)
".venv\Scripts\python.exe" scripts\create_admin.py --email %1 --password %2
