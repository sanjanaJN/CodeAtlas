#!/bin/sh
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt && .venv/bin/python -m uvicorn app.main:app --app-dir backend
