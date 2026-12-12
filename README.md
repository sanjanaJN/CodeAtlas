# CodeAtlas
Needs Python 3.10+ and internet. Windows: double-click start.bat. Mac/Linux: sh start.sh. Open http://localhost:8000 (refresh if it opens early).
AI (needed for Convert and some Fixes): open the Convert code step and use the AI box. Paste a free Google Gemini or Groq key, a Claude key, or choose local Ollama. The key is tested on save and kept in memory only. Environment variables (ANTHROPIC_API_KEY, GEMINI_API_KEY, GROQ_API_KEY) still work.
Editing the UI (needs Node): cd frontend && npm install && npm run build
Tests: cd backend && python -m pytest
How to use: 1) Open project: pick a folder or paste a public GitHub link. Every other step stays greyed out until a project is open. 2) Follow the steps in the right-hand panel in order, or jump to any step.
Limits: links are matched by name; control flow treats switch/EVALUATE as plain statements and does not draw exception paths.

## New in this version

- **Connections with reasons**: every link stores reason, file, line, snippet and confidence (high, medium, low). Ambiguous names become dashed low-confidence links instead of being hidden. Tests are linked to the code they test. See the Connections tab.
- **Problem finder** (`GET /api/problems`): empty catch, bare except, unchecked subprocess results, infinite `while True`, GO TO, COBOL paragraph fall-through, COBOL PIC vs SQL DECIMAL mismatch, cycles, dead code, unreachable statements from the flowcharts, plus compiler/linter output (ruff, cobc, gfortran, javac, gcc, node, tsc, fpc, sqlfluff…) when installed.
- **Correction** (`POST /api/fix`, `/api/fix/accept`): a rule-based or AI fix is re-checked by the compiler/linter, shown as a diff with a pass/fail badge, and only applied on Accept. `GET /api/download` returns the fixed project.
- **Conversion** (`POST /api/convert`): AI draft with legacy-safe rules (COMP-3 → BigDecimal/Decimal, never float), `src:N` line mapping, notes, and a compile check. `GET /api/convert/targets` gives targets per language and the dependency order for folder conversion.
- **Languages**: deep parsers for Python, Java, COBOL, Fortran, SQL; structural plugins for JavaScript, TypeScript, Go, Rust, Kotlin, C#, C, C++, Pascal, Classic BASIC, VB6, PL/I, Modula-2 (`backend/app/parsers.py`, one function per language).
- **Flowcharts** use standard shapes: ovals for start/end, diamonds for decisions and loops, parallelograms for input/output.
- **Exports**: Mermaid (`/api/export/mermaid`), PlantUML (`/api/export/plantuml`); the Markdown document now lists every connection with its proof.
- **AI**: local and free by default through Ollama (`ollama pull qwen2.5-coder:7b`). Set `AI_PROVIDER=anthropic` with `ANTHROPIC_API_KEY` to use Claude. Answers cite `file:line`.

## Also added

- **All 13 connection reasons**: shared files and datasets (`ASSIGN TO`, `DSN=`, `open()`), environment variables, config keys, JCL job steps (`EXEC PGM=`), shell, cron and CI steps (`java X`, `python x.py`, `cobcrun`), and **hidden coupling from Git history**: files that changed together in 3 or more commits with no code link. Upload a zip that includes `.git` to get this.
- **Architecture diff**: click Save baseline, load the newer version, then click Compare with baseline. Added nodes and links are shown in green, and removed ones are listed.
- **Architecture rules**: in the Problems tab, enter rules like `ui -> db` (meaning ui must not use db). Violations appear as red links and as problems.
- **Change-impact simulator** (Impact tab): lists affected symbols ranked by risk (distance, fan-in, legacy code, tables), the tests to run, and a pull-request summary you can copy.
- **Transaction trace player**: ask for a flow such as "flow from create_order to ACCOUNTS", then click Play trace. It steps through each hop across languages and opens the source line that proves it.
- **Business rules from COBOL**: the Business rules button turns IF/EVALUATE plus COMPUTE/MOVE/UPDATE into "When X, then Y" lines.
- **Text to flowchart and flowchart to code**: describe a process one step per line (if/else/end, repeat/end) to get a flowchart, then turn the flowchart into a Python skeleton.
- **Documentation drift**: upload an old Mermaid diagram with Check old diagram. Code links that are missing from the diagram turn red.
- **PDF export** with jsPDF. **WebGL rendering** with Sigma.js and graphology for graphs over 1,500 nodes. **Level-of-detail** rendering (edges hidden while panning, labels hidden when zoomed out).
- **Incremental analysis**: parse results are cached in SQLite by file hash (`CACHE_DB`, default `~/.codeatlas-cache.sqlite`).
- **Saved views, shareable links** (`#view=…&node=…`), **comments on nodes**, and a **dark/light theme**.
- **Golden accuracy test**: `pytest -s tests/test_golden.py` prints precision and recall against hand-checked edges (the test fixture `backend/tests/fixtures/shop` scores 1.00 / 1.00). Add more projects under `tests/golden/`. This fixture is test data only; the app itself ships with no sample project.
