@echo off
rem Creates two ORDINARY merchant accounts for local development, the same way the dashboard sign-up does.
rem Edit the domains to the addresses your two demo stores run on.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Not installed yet. Run install.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" scripts\seed_merchant.py --name "WearCap" --email owner@wearcap.test --password "wearcap-demo-123" --domain localhost:5173 --domain 127.0.0.1:5173 --demo-products headwear
".venv\Scripts\python.exe" scripts\seed_merchant.py --name "WearDress" --email owner@weardress.test --password "weardress-demo-123" --domain localhost:5174 --domain 127.0.0.1:5174 --demo-products clothing
echo.
echo Keep the keys printed above. Sign in at http://localhost:8000/app to manage products and models.
pause
