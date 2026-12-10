import io, json, os, re, tempfile, urllib.request, zipfile
from pathlib import Path
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import graph
from .flow import cfg

app = FastAPI(title="CodeAtlas")
SAMPLE = Path(os.getenv("SAMPLE_DIR", Path(__file__).parents[2] / "samples/shop"))
state = {}

def load(root):
    state["g"], state["src"], errors = graph.build(root)
    return {**graph.to_json(state["g"]), "errors": errors, "report": graph.report(state["g"]),
            "files": len(state["src"]), "lines": sum(len(t.splitlines()) for t in state["src"].values())}

def current():
    if "g" not in state: load(SAMPLE)
    return state["g"]

@app.get("/api/sample")
def sample(): return load(SAMPLE)

def load_zip(stream):
    with tempfile.TemporaryDirectory() as tmp:
        try:
            with zipfile.ZipFile(stream) as z:
                if sum(i.file_size for i in z.infolist()) > 50_000_000:
                    raise HTTPException(413, "Project is larger than 50 MB unzipped")
                z.extractall(tmp)
        except zipfile.BadZipFile:
            raise HTTPException(400, "Upload a .zip of your project folder")
        return load(tmp)

@app.post("/api/upload")
def upload(file: UploadFile): return load_zip(file.file)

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
def flow(id: str):
    g = current()
    if id not in g or g.nodes[id]["kind"] not in ("function", "paragraph"):
        raise HTTPException(400, "Select a function or COBOL paragraph first")
    return cfg(g.nodes[id], state["src"][g.nodes[id]["file"]])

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
                return {"answer": "Flow:\n" + "\n".join(f"{g.nodes[i]['name']}  ({g.nodes[i]['file']}:{g.nodes[i]['line']})" for i in path), "highlight": path}
    hit = named[0][1] if named else q.node
    if hit not in g and not os.getenv("ANTHROPIC_API_KEY"): return {"answer": "Name a symbol or select a node first.", "highlight": []}
    facts = graph.impact(g, hit)
    ids = [x for x in [hit] if x in g] + [*facts["upstream"], *facts["downstream"]]
    answer = (f"{hit}\nDepends on it: {', '.join(facts['upstream']) or 'nothing found'}\n"
              f"It depends on: {', '.join(facts['downstream']) or 'nothing found'}")
    if os.getenv("ANTHROPIC_API_KEY"):
        try:
            answer, used = agent(g, q.question, hit)
            ids = used or ids
        except Exception as e:
            answer += f"\n(AI unavailable: {e})"
    return {"answer": answer, "highlight": ids}

@app.get("/api/export", response_class=HTMLResponse)
def export():
    data = graph.to_json(current())
    els = [{"data": x} for x in data["nodes"] + data["edges"]]
    blob = json.dumps(els).replace("<", "\\u003c")
    page = ('<!doctype html><meta charset="utf-8"><title>CodeAtlas map</title>'
            '<script src="https://cdnjs.cloudflare.com/ajax/libs/cytoscape/3.30.2/cytoscape.min.js"></script>'
            '<div id="c" style="height:95vh"></div><script>cytoscape({container:document.getElementById("c"),'
            f'elements:{blob},layout:{{name:"cose"}},style:[{{selector:"node",style:{{label:"data(name)"}}}},'
            '{selector:"edge",style:{"curve-style":"bezier","target-arrow-shape":"triangle"}}]})</script>')
    return HTMLResponse(page, headers={"Content-Disposition": "attachment; filename=codeatlas.html"})

DIST = Path(__file__).parents[2] / "frontend/dist"
if DIST.exists(): app.mount("/", StaticFiles(directory=DIST, html=True))
