import difflib, io, json, os, re, shutil, subprocess, tempfile, urllib.request, zipfile
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import ai, behave, extras, graph, problems
from .convert import TARGETS, convert as convert_file
from .flow import cfg
from .parsers import PARSERS

app = FastAPI(title="CodeAtlas")
state = {}

@app.exception_handler(Exception)
async def explain_errors(request: Request, exc: Exception):
    """Show the real reason in the app instead of a generic "Is the backend running?"."""
    import traceback; traceback.print_exc()
    return JSONResponse({"detail": f"Server error in {request.url.path}: {type(exc).__name__}: {exc}"}, status_code=500)

def load(root):
    g, src, errors = graph.build(root)
    if not src:  # code may live only in build/dist/target folders: read those too before giving up
        g, src, errors = graph.build(root, graph.HARD_SKIP)
    if not src:
        seen = {}
        for f in Path(root).rglob("*"):
            if f.is_file() and not graph.HARD_SKIP & set(f.relative_to(root).parts): seen[f.suffix.lower() or "(none)"] = seen.get(f.suffix.lower() or "(none)", 0) + 1
        found = ", ".join(f"{e} x{n}" for e, n in sorted(seen.items(), key=lambda x: -x[1])[:10]) or "no files at all"
        raise HTTPException(400, f"0 supported files found. The folder contains: {found}. Supported types: {', '.join(sorted(PARSERS))}. "
                                 "Check that you picked the folder with the code (not an empty parent), and that the language is supported.")
    state["g"], state["src"] = g, src
    return {**graph.to_json(state["g"]), "errors": errors, "report": graph.report(state["g"]),
            "files": len(state["src"]), "lines": sum(len(t.splitlines()) for t in state["src"].values())}

def current():
    if "g" not in state: raise HTTPException(400, "No project is open yet. Choose a folder or paste a GitHub link first.")
    return state["g"]

def load_zip(stream):
    with tempfile.TemporaryDirectory() as tmp:
        try:
            with zipfile.ZipFile(stream) as z:
                if sum(i.file_size for i in z.infolist()) > 50_000_000:
                    raise HTTPException(413, "Project is larger than 50 MB unzipped")
                z.extractall(tmp)
        except zipfile.BadZipFile:
            raise HTTPException(400, "Upload a .zip of your project folder")
        git = next((p for p in Path(tmp).rglob(".git") if p.is_dir()), None)
        state.pop("git", None)
        if git:
            state["git"] = tempfile.mkdtemp()
            shutil.copytree(git, state["git"], dirs_exist_ok=True)
        return load(tmp)

@app.post("/api/upload")
def upload(file: UploadFile): return load_zip(file.file)

@app.post("/api/upload-folder")
async def upload_folder(request: Request):
    # the default limit of 1000 files is too low for real project folders
    files = (await request.form(max_files=20000)).getlist("files")
    return await run_in_threadpool(load_folder, files)

def load_folder(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for f in files: z.writestr(f.filename, f.file.read())
    return load_zip(b)

class Repo(BaseModel):
    url: str

@app.post("/api/github")
def github(repo: Repo):
    m = re.fullmatch(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?", repo.url.strip())
    if not m: raise HTTPException(400, "Use https://github.com/owner/repo")
    try:
        with urllib.request.urlopen(f"https://github.com/{m[1]}/{m[2]}/archive/HEAD.zip", timeout=30) as r:
            data = r.read(30_000_001)
    except OSError:
        raise HTTPException(502, "Could not download. Is the repository public?")
    if len(data) > 30_000_000: raise HTTPException(413, "Repository zip is over 30 MB")
    return load_zip(io.BytesIO(data))

@app.get("/api/flow")
def flow(id: str, level: str = "statement"):
    g = current()
    if id not in g or g.nodes[id]["kind"] not in ("function", "paragraph"):
        raise HTTPException(400, "Select a function or COBOL paragraph first")
    return cfg(g.nodes[id], state["src"][g.nodes[id]["file"]], level)

@app.get("/api/summary")
def summary(id: str):
    g = current()
    if id not in g: raise HTTPException(404, "Unknown node")
    n, d = g.nodes[id], graph.deps(g)
    names = lambda ids: ", ".join(g.nodes[i]["name"] for i in ids) or "nothing found"
    return {"answer": f"{n['name']} is a {n['lang']} {n['kind']} in {n['file']}, lines {n['line']}-{n['end']}. "
            f"Used by: {names(d.predecessors(id) if id in d else [])}. Uses: {names(d.successors(id) if id in d else [])}."}

@app.get("/api/doc", response_class=PlainTextResponse)
def doc():
    g = current()
    out = ["# Architecture"]
    for i, n in g.nodes(data=True):
        if n["kind"] != "file": out.append(f"- {summary(i)['answer']}")
    out.append("\n## Connections")
    out += [f"- {g.nodes[a]['name']} -> {g.nodes[b]['name']}: {d['reason']} ({d['file']}:{d['line']}, {d['confidence']}) `{d['snippet']}`"
            for a, b, d in g.edges(data=True) if d["type"] != "contains"]
    return PlainTextResponse("\n".join(out), headers={"Content-Disposition": "attachment; filename=architecture.md"})

@app.get("/api/source")
def source(file: str):
    current()
    if file not in state["src"]: raise HTTPException(404, "Unknown file")
    return {"text": state["src"][file]}

@app.get("/api/impact")
def impact(id: str): return graph.impact(current(), id)

def agent(g, question, selected):
    import anthropic
    client, used = anthropic.Anthropic(), []
    def tool(name, desc, *args):
        return {"name": name, "description": desc, "input_schema": {"type": "object", "properties": {a: {"type": "string"} for a in args}, "required": list(args)}}
    tools = [tool("search", "Find node ids by name", "text"), tool("get_impact", "Upstream and downstream of a node id", "id"),
             tool("find_path", "Shortest dependency path between node ids", "a", "b")]
    def run(name, x):
        if name == "search": return [i for i in g if x["text"].lower() in i.lower()][:30]
        if name == "get_impact":
            used.extend([x["id"], *sum(graph.impact(g, x["id"]).values(), [])]); return graph.impact(g, x["id"])
        d = graph.deps(g)
        path = graph.nx.shortest_path(d, x["a"], x["b"]); used.extend(path); return path
    messages = [{"role": "user", "content": f"{question}\nSelected node: {selected}"}]
    for _ in range(6):
        r = client.messages.create(model=os.getenv("MODEL", "claude-sonnet-5-5"), max_tokens=4000, tools=tools, messages=messages,
            system="Answer only from tool results about this code graph. Name files. Say if unknown.")
        if r.stop_reason != "tool_use":
            return "".join(b.text for b in r.content if b.type == "text"), [i for i in used if i in g]
        results = []
        for block in r.content:
            if block.type == "tool_use":
                try: out, bad = json.dumps(run(block.name, block.input)), False
                except Exception as e: out, bad = str(e), True
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": out, "is_error": bad})
        messages += [{"role": "assistant", "content": r.content}, {"role": "user", "content": results}]
    raise RuntimeError("too many tool calls")

class Question(BaseModel):
    question: str
    node: str | None = None

@app.post("/api/ask")
def ask(q: Question):
    g = current()
    words = q.question.lower()
    named = sorted((words.find(d["name"].lower()), i) for i, d in g.nodes(data=True)
                   if d["kind"] != "file" and re.search(rf"(?<![\w-]){re.escape(d['name'].lower())}(?![\w-])", words))
    if len(named) > 1:
        for a, b in ((named[0][1], named[-1][1]), (named[-1][1], named[0][1])):
            d = graph.deps(g)
            if a in d and b in d and graph.nx.has_path(d, a, b):
                path = graph.nx.shortest_path(d, a, b)
                return {"steps": extras.trace(g, a, b), "answer": "Flow:\n" + "\n".join(f"{g.nodes[i]['name']}  ({g.nodes[i]['file']}:{g.nodes[i]['line']})" for i in path), "highlight": path}
    hit = named[0][1] if named else q.node
    if hit not in g and os.getenv("NO_AI"): return {"answer": "Name a symbol or select a node first.", "highlight": []}
    facts = graph.impact(g, hit) if hit in g else {"upstream": [], "downstream": []}
    ids = [x for x in [hit] if x in g] + [*facts["upstream"], *facts["downstream"]]
    answer = (f"{hit}\nDepends on it: {', '.join(facts['upstream']) or 'nothing found'}\n"
              f"It depends on: {', '.join(facts['downstream']) or 'nothing found'}")
    try:
        if ai.provider() == "anthropic": answer, used = agent(g, q.question, hit); ids = used or ids
        else: answer = cited(g, q.question, ids) or answer
    except Exception as e:
        answer += f"\n(AI unavailable: {e})"
    return {"answer": answer, "highlight": ids}

@app.get("/api/export", response_class=HTMLResponse)
def export():
    data = graph.to_json(current())
    els = [{"data": x} for x in data["nodes"] + data["edges"]]
    blob = json.dumps(els).replace("<", "\\u003c")
    page = ('<!doctype html><meta charset="utf-8"><title>CodeAtlas map</title>'
            '<script>' + (Path(__file__).parent / 'cytoscape.min.js').read_text() + '</script>'
            '<div id="c" style="height:95vh"></div><script>cytoscape({container:document.getElementById("c"),'
            f'elements:{blob},layout:{{name:"cose"}},style:[{{selector:"node",style:{{label:"data(name)"}}}},'
            '{selector:"edge",style:{"curve-style":"bezier","target-arrow-shape":"triangle"}}]})</script>')
    return HTMLResponse(page, headers={"Content-Disposition": "attachment; filename=codeatlas.html"})

def cited(g, question, ids):
    """Retrieval for local models: send graph facts plus the source of the relevant nodes; demand file:line citations."""
    ids = ids or [i for i in g if any(w in i.lower() for w in re.findall(r"[a-z_][\w-]{3,}", question.lower()))][:8]
    ctx = []
    for i in ids[:12]:
        n = g.nodes[i]; lines = state["src"][n["file"]].splitlines()[n["line"] - 1:min(n["end"], n["line"] + 40)]
        links = [f"  {d['reason']} -> {b} ({d['file']}:{d['line']})" for _, b, d in g.out_edges(i, data=True) if d["type"] != "contains"]
        ctx.append(f"### {i} ({n['file']}:{n['line']})\n" + "\n".join(links) + "\n" + "\n".join(lines))
    if not ctx: return None
    return ai.complete("Answer only from the given code. Cite every claim as file:line. Say 'not found' if the code does not show it.",
                       question + "\n\n" + "\n\n".join(ctx))

@app.get("/api/problems")
def find_problems(compilers: bool = True):
    current()
    return extras.rule_violations(state["g"], state.get("rules", [])) + problems.find(state["g"], state["src"], compilers)

class Problem(BaseModel):
    file: str
    line: int
    rule: str
    message: str = ""

@app.post("/api/fix")
def fix(p: Problem):
    """Propose a fix, re-check it with the compiler/linter, return before/after. Nothing is applied here."""
    current()
    if p.file not in state["src"]: raise HTTPException(404, "Unknown file")
    before = state["src"][p.file]
    after = problems.quick_fix(before, p.model_dump())
    how = "rule"
    if after is None:
        try: after = ai.code_block(ai.complete("You fix one problem in a file. Return the whole corrected file in one code block. Change nothing else.",
                                               f"File {p.file}, line {p.line}: {p.message}\n```\n{before}\n```"))
        except Exception as e: raise HTTPException(503, f"AI request failed: {e}")
        how = "ai"
    ok, left, log, tool = problems.check_text(p.file, after)
    diff = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True), p.file, p.file))
    return {"file": p.file, "before": before, "after": after, "diff": diff, "verified": ok, "checker": tool, "log": log, "source": how}

class Accept(BaseModel):
    file: str
    text: str

def reload_sources():
    with tempfile.TemporaryDirectory() as tmp:
        for f, t in state["src"].items(): Path(tmp, f).parent.mkdir(parents=True, exist_ok=True); Path(tmp, f).write_text(t, encoding="utf-8")
        return load(tmp)

@app.post("/api/fix/accept")
def accept(a: Accept):
    current(); state["src"][a.file] = a.text
    return reload_sources()

class AiConfig(BaseModel):
    provider: str
    key: str = ""

@app.get("/api/ai")
def ai_status(): return ai.status()

@app.post("/api/ai")
def ai_setup(c: AiConfig):
    """Save the AI provider and key (memory only), then make one tiny request to prove it works."""
    if c.provider not in (*ai.HOSTED, "anthropic", "ollama"): raise HTTPException(400, "Unknown AI provider")
    if c.provider != "ollama" and not c.key.strip(): raise HTTPException(400, "Paste an API key")
    ai.CONFIG.clear(); ai.CONFIG.update(provider=c.provider, key=c.key.strip())
    try: ai.complete("Reply with the single word OK.", "ping")
    except Exception as e:
        ai.CONFIG.clear(); raise HTTPException(400, f"That did not work: {e}")
    return ai.status()

def need_ai():
    st = ai.status()
    if not st["ready"]: raise HTTPException(400, st["message"] + " Open the AI box, paste the key and press Save and test first.")

class Convert(BaseModel):
    file: str
    target: str

@app.get("/api/convert/targets")
def targets(): return {"targets": TARGETS, "order": graph.file_order(current())}

@app.post("/api/convert")
def convert(c: Convert):
    g = current()
    if c.file not in state["src"]: raise HTTPException(404, "Unknown file")
    lang = g.nodes[c.file]["lang"]
    if c.target not in TARGETS.get(lang, []): raise HTTPException(400, f"{lang} converts to: {', '.join(TARGETS.get(lang, [])) or 'nothing yet'}")
    need_ai()
    try: return convert_file(c.file, state["src"][c.file], lang, c.target)
    except Exception as e: raise HTTPException(503, f"AI request failed: {e}")

@app.get("/api/export/{fmt}", response_class=PlainTextResponse)
def export_text(fmt: str):
    if fmt not in ("mermaid", "plantuml"): raise HTTPException(404, "Use mermaid or plantuml")
    text = graph.mermaid(current()) if fmt == "mermaid" else graph.plantuml(current())
    return PlainTextResponse(text, headers={"Content-Disposition": f"attachment; filename=codeatlas.{'mmd' if fmt == 'mermaid' else 'puml'}"})

@app.get("/api/download")
def download():
    current(); b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for f, t in state["src"].items(): z.writestr(f, t)
    from fastapi.responses import Response
    return Response(b.getvalue(), media_type="application/zip", headers={"Content-Disposition": "attachment; filename=project-fixed.zip"})

class Target(BaseModel):
    target: str

@app.post("/api/convert-all")
def convert_all(c: Target):
    g, b, report = current(), io.BytesIO(), []
    files = [f for f in graph.file_order(g) if c.target in TARGETS.get(g.nodes[f]["lang"], [])][:30]
    if not files: raise HTTPException(400, f"No files can be converted to {c.target}")
    need_ai()
    with zipfile.ZipFile(b, "w") as z:
        for f in files:
            try: r = convert_file(f, state["src"][f], g.nodes[f]["lang"], c.target)
            except Exception as e: report.append(f"{f} -> FAILED: {e}"); continue
            z.writestr(str(Path(f).parent / r["file"]), r["code"]); report.append(f"{f} -> {r['file']}: {r['review']}")
        if not any("FAILED" not in r for r in report): raise HTTPException(503, "AI request failed for every file: " + "; ".join(report[:3]))
        z.writestr("REPORT.txt", "\n".join(report))
    return Response(b.getvalue(), media_type="application/zip")

class Behave(BaseModel):
    file: str
    name: str
    code: str
    stdin: str = ""

@app.post("/api/behave")
def behaviour(b: Behave):
    current()
    if b.file not in state["src"]: raise HTTPException(404, "Unknown file")
    return behave.compare(b.file, state["src"][b.file], b.name, b.code, b.stdin)

@app.get("/api/git-diff")
def git_diff(old: str, new: str = "HEAD"):
    if "git" not in state: raise HTTPException(400, "Upload a project folder that includes .git")
    def snapshot(rev):
        if not re.fullmatch(r"\w[\w./~^-]*", rev): raise HTTPException(400, "Invalid revision")
        r = subprocess.run(["git", "--git-dir", state["git"], "archive", "--format=zip", rev], capture_output=True, timeout=60)
        if r.returncode: raise HTTPException(400, f"Unknown revision {rev}")
        with tempfile.TemporaryDirectory() as tmp:
            zipfile.ZipFile(io.BytesIO(r.stdout)).extractall(tmp)
            return graph.to_json(graph.build(tmp)[0])
    return extras.arch_diff(snapshot(old), snapshot(new))

class Body(BaseModel):
    text: str = ""
    rules: list[str] = []
    name: str = "process"
    chart: dict | None = None

@app.post("/api/baseline")
def baseline(): state["baseline"] = graph.to_json(current()); return {"saved": len(state["baseline"]["nodes"])}

@app.get("/api/diff")
def diff():
    if "baseline" not in state: raise HTTPException(400, "Save a baseline first, then load the newer version")
    return extras.arch_diff(state["baseline"], graph.to_json(current()))

@app.post("/api/rules")
def rules(b: Body):
    current(); state["rules"] = [r for r in b.rules if r.strip()]
    return extras.rule_violations(state["g"], state["rules"])

@app.get("/api/simulate")
def simulate(id: str): return extras.simulate(current(), id)

@app.get("/api/business")
def business(id: str):
    g = current()
    if id not in g or g.nodes[id]["kind"] == "file": raise HTTPException(400, "Select a program, paragraph or function")
    return extras.business_rules(g, state["src"], id)

@app.get("/api/trace")
def trace(a: str, b: str):
    try: return extras.trace(current(), a, b)
    except Exception: raise HTTPException(404, "No dependency path between those nodes")

@app.post("/api/text-flow")
def text_flow(b: Body): return extras.text_flow(b.text)

@app.post("/api/flow-code")
def flow_code(b: Body): return {"code": extras.flow_code(b.chart, b.name)}

@app.post("/api/drift")
def drift(b: Body): return extras.drift(current(), b.text)

@app.get("/api/comments")
def comments(): return state.setdefault("comments", {})

class Comment(BaseModel):
    node: str
    text: str

@app.post("/api/comments")
def add_comment(c: Comment):
    state.setdefault("comments", {}).setdefault(c.node, []).append(c.text[:2000]); return state["comments"]

DIST = Path(__file__).parents[2] / "frontend/dist"
if DIST.exists(): app.mount("/", StaticFiles(directory=DIST, html=True))
