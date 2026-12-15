@echo off
rem Set a new password for any account (platform admin or merchant). Locked out? Use this.
rem   reset_password.bat                      lists the accounts
rem   reset_password.bat EMAIL                makes a strong random password and shows it
rem   reset_password.bat EMAIL "new-password" sets that password (at least 10 characters)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Not installed yet. Run setup.bat first.
  pause
  exit /b 1
)
if "%~1"=="" (
  ".venv\Scripts\python.exe" scripts\reset_password.py --list
) else if "%~2"=="" (
  ".venv\Scripts\python.exe" scripts\reset_password.py %1
) else (
  ".venv\Scripts\python.exe" scripts\reset_password.py %1 --password %2
)
pause
