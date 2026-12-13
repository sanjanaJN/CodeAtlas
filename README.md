# CodeAtlas

### Understand. Visualize. Analyze. Transform.

CodeAtlas is an intelligent codebase analysis and visualization platform designed to make large and complex software projects easier to understand. It helps developers explore project architecture, visualize connections between files, identify potential problems, fix code, and convert legacy code into modern programming languages.

## Live Demo

https://codeatlas-r5x7.onrender.com/

## Key Features

### 1. Codebase Visualization
- Generate interactive visual maps of project architecture.
- Explore connections between files, functions, and symbols.
- Generate flowcharts using standard flowchart shapes.
- Export architecture diagrams using Mermaid and PlantUML.

### 2. Multi-Language Support
Supports deep parsing for:
- Python
- Java
- COBOL
- Fortran
- SQL

Also supports structural analysis for JavaScript, TypeScript, Go, Rust, Kotlin, C#, C, C++, Pascal, Classic BASIC, VB6, PL/I, and Modula-2.

### 3. Connection Analysis
- Identify relationships between files and functions.
- Display the reason behind every connection.
- Show source file, line number, code snippet, and confidence level.
- Detect hidden dependencies using Git history.
- Link tests to the code they test.

### 4. Problem Detection
Identify potential code issues, including:
- Empty catch blocks and bare except statements.
- Unchecked subprocess results.
- Infinite loops.
- Dead code and unreachable statements.
- Circular dependencies.
- COBOL-specific issues.
- Compiler and linter errors when supported tools are installed.

### 5. AI-Assisted Code Correction
- Detect and suggest code corrections.
- Recheck fixes using available compilers and linters.
- Display changes as a diff.
- Accept or reject suggested corrections.
- Download the corrected project.

### 6. Legacy Code Conversion
- Convert code between supported programming languages.
- Generate AI-assisted conversion drafts.
- Preserve source-line mapping.
- Include conversion notes and compile checks.
- Apply legacy-safe conversion rules.

### 7. Additional Capabilities
- Architecture comparison using saved baselines.
- Change-impact simulation.
- Transaction trace visualization.
- Business rule extraction from COBOL.
- Text-to-flowchart and flowchart-to-code.
- Documentation drift detection.
- PDF and diagram exports.
- Saved views and shareable links.
- Comments on architecture nodes.
- Dark and light themes.
- Incremental analysis with SQLite caching.

## Technology Stack

- **Frontend:** JavaScript, HTML, CSS
- **Backend:** Python, FastAPI
- **Database / Caching:** SQLite
- **Visualization:** Sigma.js, Graphology
- **AI Integration:** Ollama, Gemini, Groq, Claude
- **Testing:** Pytest

## Getting Started

### Requirements
- Python 3.10 or later
- Internet connection
- Node.js (only required for frontend development)

### Windows
Double-click:

`start.bat`

### macOS / Linux
Run:

`sh start.sh`

Then open:

http://localhost:8000

If the browser opens before the application is ready, refresh the page.

## AI Configuration

AI features are required for code conversion and certain code fixes.

Supported providers:
- Google Gemini
- Groq
- Anthropic Claude
- Local Ollama

Open the Convert code step and use the AI configuration box to provide your API key or select local Ollama.

API keys entered through the interface are tested when saved and kept in memory only.

Environment variables are also supported:

- `ANTHROPIC_API_KEY`
- `GEMINI_API_KEY`
- `GROQ_API_KEY`

For local Ollama, the recommended model is:

`ollama pull qwen2.5-coder:7b`

## Development

### Frontend

```bash
cd frontend
npm install
npm run build
```

### Backend Tests

```bash
cd backend
python -m pytest
```

For the golden accuracy test:

```bash
pytest -s tests/test_golden.py
```

## How to Use CodeAtlas

1. Open the application.
2. Select a local project folder or paste a public GitHub repository link.
3. Once the project is loaded, the remaining analysis steps become available.
4. Follow the steps in the right-hand panel or navigate directly to a required step.
5. Explore architecture maps, connections, problems, impact analysis, and conversion features.

## Project Limitations

- Connections are matched by name.
- Control flow currently treats `switch` and `EVALUATE` as plain statements.
- Exception paths are not drawn in flowcharts.
- Compiler and linter checks depend on the corresponding tools being installed.

## Team

**Team Name:** Phantom Forks

**Project:** CodeAtlas

**Event:** CODERED'26

---

CodeAtlas aims to simplify the understanding of complex software systems and make legacy codebases easier for developers to explore, maintain, and improve.
