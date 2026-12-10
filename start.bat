@echo off
cd /d "%~dp0"
if not exist .venv python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt || (pause & exit /b 1)
start "" http://localhost:8000
.venv\Scripts\python -m uvicorn app.main:app --app-dir backend
pause
