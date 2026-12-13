@echo off
rem Runs the automated tests. Database tests run only when TRYON_TEST_DATABASE_URL is set (see docs\TESTING_REPORT.md).
cd /d "%~dp0"
".venv\Scripts\python.exe" -m pip install -q pytest httpx >nul
".venv\Scripts\python.exe" -m pytest tests -q --ignore=tests\e2e
where node >nul 2>nul && node --test tests\js\tryon3d.test.mjs tests\js\engine.test.mjs tests\js\headpose.test.mjs tests\js\events.test.mjs
