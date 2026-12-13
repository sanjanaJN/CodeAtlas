import re
from pathlib import Path
from urllib.parse import urlparse
import networkx as nx
from .parsers import PARSERS
from . import extras

SKIP = {".git", "node_modules", "target", "venv", ".venv", "__pycache__", "dist", "build"}
HARD_SKIP = {".git", "node_modules", "venv", ".venv", "__pycache__"}  # dependencies and caches: never read

def build(root, skip=None):
    g, refs, sources, errors = nx.DiGraph(), [], {}, []
    root = Path(root)
    skip = skip or SKIP
    for f in sorted(root.rglob("*")):
        parse = PARSERS.get(f.suffix.lower())
        if not parse or not f.is_file() or skip & set(f.relative_to(root).parts) or f.name.endswith(".min.js"): continue
        path, text = f.relative_to(root).as_posix(), f.read_text(encoding="utf-8", errors="replace")
        try: nodes, found = extras.cached_parse(parse, path, text)
        except Exception as e: errors.append(f"{path}: {e}"); continue
        sources[path] = text; refs += found
        for n in nodes: g.add_node(n["id"], **n)
    link(g, refs, sources)
    link_tests(g, sources)
    extras.link_shared(g, sources)
    extras.git_coupling(g, root)
    extras.link_build(g, root)
    return g, sources, errors

REASONS = {"calls": "calls it", "inherits": "inherits or implements it", "includes": "includes / imports / COPY", "uses": "reads or writes this table",
           "http": "calls this HTTP route", "tests": "test for this code", "possible": "name matches several symbols (unresolved)", "runs": "job or script step runs this program"}

def evidence(g, sources, src, needle, kind="calls"):
    """Line and snippet inside the source node that mentions the target: the proof for the link."""
    n = g.nodes[src]; lines = sources.get(n["file"], "").splitlines()
    span = range(max(n["line"] - 1, 0), min(n.get("end") or len(lines), len(lines)))
    # prefer the whole word (a call `create(`) over a part of another name (`test_create`), and skip the definition line itself
    tail = (needle or "").rsplit(".", 1)[-1]
    for pat in dict.fromkeys(p for p in ((rf"(?<![\w-]){re.escape(needle)}(?![\w-])" if needle else None), (rf"(?<![\w-]){re.escape(tail)}(?![\w-])" if tail else None), re.escape(tail)) if p):
        for k in span:
            text = lines[k]
            if kind in ("calls", "possible") and k == n["line"] - 1 and n["kind"] in ("function", "class", "paragraph"):
                text = re.sub(rf"(?<![\w-]){re.escape(n['name'])}(?![\w-])", "", text, count=1, flags=re.I)  # the definition's own name is not a call
            if re.search(pat, text, re.I): return k + 1, lines[k].strip()[:160]
    return n["line"], ""

def add_link(g, sources, src, dst, kind, needle, confidence="high"):
    line, snippet = evidence(g, sources, src, needle, kind)
    if not snippet and confidence == "high": confidence = "medium"
    rank = {"high": 3, "medium": 2, "low": 1}
    if g.has_edge(src, dst) and g.edges[src, dst].get("type") != "contains" and kind == "possible" or \
       g.has_edge(src, dst) and rank.get(g.edges[src, dst].get("confidence"), 0) > rank[confidence] and g.edges[src, dst].get("type") != "possible": return
    g.add_edge(src, dst, type=kind, reason=REASONS.get(kind, kind), file=g.nodes[src]["file"],
               line=line, snippet=snippet, confidence=confidence)

def link_tests(g, sources):
    files = {Path(i).stem.lower(): i for i, d in g.nodes(data=True) if d["kind"] == "file"}
    for stem, i in list(files.items()):
        base = re.sub(r"^test_|_test$|tests?$|spec$", "", stem)
        if base != stem and base in files: add_link(g, sources, i, files[base], "tests", base)

FAMILY = {"typescript": "javascript"}
CROSS_LANGUAGE = {"runs", "string", "uses", "includes"}  # these may legitimately cross languages; plain calls may not

def family(lang): return FAMILY.get(lang, lang)

def resolve_module(frm, module, files):
    """Python import path -> project file, or None when it is a library (os, json, requests...)."""
    dots = len(module) - len(module.lstrip("."))
    rest = module[dots:].replace(".", "/")
    if dots:
        base = Path(frm).parent
        for _ in range(dots - 1): base = base.parent
        stem = "" if base.as_posix() == "." else base.as_posix()
        cands = [rest + ".py", rest + "/__init__.py"] if rest else ["__init__.py"]
        cands = [f"{stem}/{c}" if stem else c for c in cands]
        return next((c for c in cands if c in files), None)
    if not rest: return None
    hits = [f for f in files if f.endswith(".py") and (f[:-3] == rest or f[:-3].endswith("/" + rest) or f == rest + "/__init__.py" or f.endswith("/" + rest + "/__init__.py"))]
    return min(hits, key=len) if hits else None

def receiver_class(recv, body, whole, classes):
    """Best guess at the class of the object a method is called on: `svc = UserService()`, `UserService svc`, `new Foo().bar()`, `Foo.bar()`."""
    if m := re.match(r"(?:new\s+)?([A-Z]\w*)\s*\(", recv):
        if m[1].lower() in classes: return m[1].lower()
    last = recv.split(".")[-1].strip()
    if not re.fullmatch(r"\w+", last): return None
    if last[0].isupper() and last.lower() in classes: return last.lower()
    v = re.escape(last)
    pats = [rf"\b{v}\s*(?::\s*[\w.\[\]]*?)?=\s*(?:new\s+)?([A-Z]\w*)\s*[(\[]", rf"\b{v}\s*:\s*(?:Optional\[)?([A-Z]\w*)", rf"\b([A-Z]\w*)(?:<[^>()]*>)?\s+{v}\b\s*[=;,)]"]
    for text in (body, whole):
        for pat in pats:
            for m in re.finditer(pat, text):
                if m[1].lower() in classes: return m[1].lower()
    return None

def link(g, refs, sources):
    """Resolve names across files. A call only links when the language, the import, the receiver's class or the
    file makes the target unambiguous; otherwise it becomes a dashed low-confidence 'possible' link or is dropped."""
    names, files = {}, set(sources)
    for i, d in g.nodes(data=True):
        key = Path(d["name"]).stem if d["kind"] == "file" else d["name"]
        names.setdefault(key.lower(), []).append(i)
    classes = {k: [i for i in v if g.nodes[i]["kind"] == "class"] for k, v in names.items()}
    classes = {k: v for k, v in classes.items() if v}
    parent = {t: s for s, t, k in refs if k == "contains" and s in g}
    methods = {t for t, s in parent.items() if g.nodes[s]["kind"] == "class" and g.nodes[t]["kind"] == "function"}
    routes = {d["route"]: i for i, d in g.nodes(data=True) if d.get("route")}
    bases = {}
    for s_, t_, k_ in refs:
        if k_ == "inherits" and s_ in g: bases.setdefault(g.nodes[s_]["name"].lower(), set()).add(t_.lower())
    def lineage(c):
        seen, todo = set(), [c]
        while todo:
            x = todo.pop()
            if x not in seen: seen.add(x); todo += bases.get(x, ())
        return seen
    # what each file imported: alias -> ("module", file|None) or ("name", file|None, original name)
    bind = {}
    for src, target, kind in refs:
        if kind != "imports" or src not in g: continue
        alias, module, name = target.split("|")
        f = g.nodes[src]["file"]
        as_module = resolve_module(f, module + ("." if name and not module.endswith(".") else "") + name, files) if name else None
        mod_file = as_module or resolve_module(f, module, files)
        if as_module: bind.setdefault(f, {})[alias] = ("module", as_module)
        elif name: bind.setdefault(f, {})[alias] = ("name", mod_file, name)
        else: bind.setdefault(f, {})[alias] = ("module", mod_file)
        if mod_file and mod_file != f: add_link(g, sources, f, mod_file, "includes", (name or module).lstrip(".").split(".")[-1])
    for src, target, kind in refs:
        if kind == "imports": continue
        if kind == "string" and "/" in target:
            hit = routes.get(urlparse(target).path)
            if hit and hit != src: add_link(g, sources, src, hit, "http", target, "medium")
        if kind == "contains":
            g.add_edge(src, target, type=kind); continue
        sn = g.nodes[src]; sfile, sfam = sn["file"], family(sn["lang"])
        recv, conf, skip = "", "high", set()
        if kind == "method":
            recv, _, target = target.rpartition("."); kind = "calls"
        found = names.get(target.lower(), [])
        if kind == "includes": found = [i for i in found if g.nodes[i]["kind"] == "file"]
        elif kind == "runs": found = [i for i in found if g.nodes[i]["kind"] in ("program", "file", "class", "function")]
        elif kind == "uses": found = [i for i in found if g.nodes[i]["kind"] == "table"]
        else: found = [i for i in found if g.nodes[i]["kind"] not in ("file", "table")]
        if kind not in CROSS_LANGUAGE: found = [i for i in found if family(g.nodes[i]["lang"]) == sfam]
        if kind == "calls" and recv:
            root = re.split(r"[.(\[]", recv, maxsplit=1)[0]
            b = bind.get(sfile, {}).get(root)
            if b and b[0] == "module": found = [i for i in found if g.nodes[i]["file"] == b[1]] if b[1] else []     # json.loads, db.save
            elif b and b[0] == "name" and not b[1]: found = []                                                       # an object from a library
            else:
                body = "\n".join(sources.get(sfile, "").splitlines()[max(sn["line"] - 1, 0):sn.get("end") or None])
                own = g.nodes[parent[src]]["name"].lower() if parent.get(src) in g and g.nodes[parent[src]]["kind"] == "class" else None
                if recv in ("self", "this", "cls") and own: cls = own                       # self.save(): this class or a parent
                elif recv in ("super()", "super") and own: cls, skip = own, {own}           # super().save(): parents only
                else: cls = receiver_class(recv, body, sources.get(sfile, ""), classes)     # self.repo.save(): what is `repo`?
                if cls: found = [i for i in found if i in methods and g.nodes[parent[i]]["name"].lower() in lineage(cls) - (skip if recv.startswith("super") else set())]
                else:
                    found = [i for i in found if i in methods]      # unknown object: only methods can match, never plain functions
                    conf = "medium"
        elif kind == "calls":
            if b := bind.get(sfile, {}).get(target):               # `from app.db import save` decides which save
                found = [i for i in found if g.nodes[i]["file"] == b[1] and g.nodes[i]["name"].lower() == (b[2] or target).lower()] if b[0] == "name" and b[1] else []
            else:
                if sn["lang"] == "python": found = [i for i in found if i not in methods]   # a bare call in Python cannot reach a method
                found = [i for i in found if g.nodes[i]["file"] == sfile] or found
        found = [i for i in found if i != src]
        if 1 < len(found) <= 3:  # ambiguous: keep as low-confidence links, never hide them
            for t in found: add_link(g, sources, src, t, "possible", f"{recv}.{target}" if recv else target, "low")
        elif len(found) == 1:
            t = found[0]
            if g.nodes[t]["kind"] == "class" and kind != "inherits":  # running a class means running its main
                main = f"{g.nodes[t]['file']}::main"
                if main in g and main != src: t = main
            add_link(g, sources, src, t, "calls" if kind == "string" else kind, f"{recv}.{target}" if recv else target, "medium" if kind == "string" else conf)

def deps(g):
    return nx.DiGraph((a, b) for a, b, d in g.edges(data=True) if d["type"] not in ("contains", "possible"))

def impact(g, node_id):
    d = deps(g)
    if node_id not in d: return {"upstream": [], "downstream": []}
    return {"upstream": sorted(nx.ancestors(d, node_id)), "downstream": sorted(nx.descendants(d, node_id))}

def report(g):
    d = deps(g)
    return {"cycles": list(nx.simple_cycles(d))[:20],
            "uncalled": [i for i, n in g.nodes(data=True)
                         if n["kind"] in ("function", "paragraph") and not (i in d and d.in_degree(i))]}

def level(lang):
    return "Deep" if lang in ("cobol", "fortran", "python", "java", "sql") else "Inferred" if lang in ("algol", "simula", "smalltalk", "modula2") else "Structural"

def to_json(g):
    groups = nx.community.louvain_communities(nx.Graph(deps(g)), seed=1)
    cluster = {i: k for k, c in enumerate(groups, 1) for i in c}
    return {"nodes": [{**g.nodes[i], "level": level(g.nodes[i]["lang"]), "cluster": cluster.get(i, 0)} for i in g],
            "edges": [{**d, "id": f"e{k}", "source": a, "target": b}
                      for k, (a, b, d) in enumerate(g.edges(data=True))]}

def file_order(g):
    """Files in dependency order (dependencies first) for folder conversion."""
    f = nx.DiGraph(); f.add_nodes_from(i for i, d in g.nodes(data=True) if d["kind"] == "file")
    f.add_edges_from((g.nodes[a]["file"], g.nodes[b]["file"]) for a, b in deps(g).edges if g.nodes[a]["file"] != g.nodes[b]["file"])
    f = nx.condensation(f)
    return [x for c in reversed(list(nx.topological_sort(f))) for x in sorted(f.nodes[c]["members"])]

def mermaid(g):
    ids = {i: f"n{k}" for k, i in enumerate(g)}
    out = ["flowchart LR"] + [f'  {ids[i]}["{d["name"]}"]' for i, d in g.nodes(data=True) if d["kind"] != "file"]
    out += [f"  {ids[a]} -->|{d['type']}| {ids[b]}" for a, b, d in g.edges(data=True) if d["type"] != "contains"]
    return "\n".join(out)

def plantuml(g):
    out = ["@startuml"] + [f'component "{d["name"]}" as n{k}' for k, (i, d) in enumerate(g.nodes(data=True)) if d["kind"] != "file"]
    ids = {i: f"n{k}" for k, i in enumerate(g)}
    out += [f"{ids[a]} --> {ids[b]} : {d['type']}" for a, b, d in g.edges(data=True) if d["type"] != "contains" and g.nodes[a]["kind"] != "file"]
    return "\n".join(out + ["@enduml"])
