# CodeAtlas
Needs Python 3.10+ and internet. Windows: double-click start.bat. Mac/Linux: sh start.sh. Open http://localhost:8000 (refresh if it opens early).
Optional AI: set ANTHROPIC_API_KEY first.
Editing the UI (needs Node): cd frontend && npm install && npm run build
Tests: cd backend && python -m pytest
Limits: links are matched by name; control flow treats switch/EVALUATE as plain statements and does not draw exception paths.
