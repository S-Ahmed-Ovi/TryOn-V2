@echo off
rem Checks that TryOn can reach its own database (same as:  .venv\Scripts\python.exe -m tryon doctor)
cd /d "%~dp0"
".venv\Scripts\python.exe" -m tryon doctor
