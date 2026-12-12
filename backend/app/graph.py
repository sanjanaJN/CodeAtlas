import re
from pathlib import Path
from urllib.parse import urlparse
import networkx as nx
from .parsers import PARSERS
from . import extras

SKIP = {".git", "node_modules", "target", "venv", ".venv", "__pycache__", "dist", "build"}

def build(root):
    g, refs, sources, errors = nx.DiGraph(), [], {}, []
    root = Path(root)
    for f in sorted(root.rglob("*")):
        parse = PARSERS.get(f.suffix.lower())
        if not parse or not f.is_file() or SKIP & set(f.relative_to(root).parts) or f.name.endswith(".min.js"): continue
        path, text = f.relative_to(root).as_posix(), f.read_text(errors="replace")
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

def evidence(g, sources, src, needle):
    """Line and snippet inside the source node that mentions the target: the proof for the link."""
    n = g.nodes[src]; lines = sources.get(n["file"], "").splitlines()
    for k in range(max(n["line"] - 1, 0), min(n.get("end") or len(lines), len(lines))):
        if needle and needle.lower() in lines[k].lower(): return k + 1, lines[k].strip()[:160]
    return n["line"], ""

def add_link(g, sources, src, dst, kind, needle, confidence="high"):
    line, snippet = evidence(g, sources, src, needle)
    if not snippet and confidence == "high": confidence = "medium"
    g.add_edge(src, dst, type=kind, reason=REASONS.get(kind, kind), file=g.nodes[src]["file"],
               line=line, snippet=snippet, confidence=confidence)

def link_tests(g, sources):
    files = {Path(i).stem.lower(): i for i, d in g.nodes(data=True) if d["kind"] == "file"}
    for stem, i in list(files.items()):
        base = re.sub(r"^test_|_test$|tests?$|spec$", "", stem)
        if base != stem and base in files: add_link(g, sources, i, files[base], "tests", base)

def link(g, refs, sources):
    """Resolve names across languages. Same file wins; ambiguous names are skipped."""
    names = {}
    for i, d in g.nodes(data=True):
        key = Path(d["name"]).stem if d["kind"] == "file" else d["name"]
        names.setdefault(key.lower(), []).append(i)
    routes = {d["route"]: i for i, d in g.nodes(data=True) if d.get("route")}
    for src, target, kind in refs:
        if kind == "string" and "/" in target:
            hit = routes.get(urlparse(target).path)
            if hit and hit != src: add_link(g, sources, src, hit, "http", target, "medium")
        if kind == "contains":
            g.add_edge(src, target, type=kind); continue
        found = names.get(target.lower(), [])
        if kind == "includes": found = [i for i in found if g.nodes[i]["kind"] == "file"]
        elif kind == "runs": found = [i for i in found if g.nodes[i]["kind"] in ("program", "file", "class", "function")]
        elif kind == "uses": found = [i for i in found if g.nodes[i]["kind"] == "table"]
        else:
            found = [i for i in found if g.nodes[i]["kind"] not in ("file", "table")]
        local = [i for i in found if g.nodes[i]["file"] == g.nodes[src]["file"]]
        found = local or found
        if 1 < len(found) <= 3:  # ambiguous: keep as low-confidence links, never hide them
            for t in found:
                if t != src: add_link(g, sources, src, t, "possible", target, "low")
        if len(found) == 1 and found[0] != src:
            t = found[0]
            if g.nodes[t]["kind"] == "class" and kind != "inherits":  # running a class means running its main
                main = f"{g.nodes[t]['file']}::main"
                if main in g and main != src: t = main
            add_link(g, sources, src, t, "calls" if kind == "string" else kind, target, "medium" if kind == "string" else "high")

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
