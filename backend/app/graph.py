from pathlib import Path
from urllib.parse import urlparse
import networkx as nx
from .parsers import PARSERS

SKIP = {".git", "node_modules", "target", "venv", "__pycache__"}

def build(root):
    g, refs, sources, errors = nx.DiGraph(), [], {}, []
    root = Path(root)
    for f in sorted(root.rglob("*")):
        parse = PARSERS.get(f.suffix.lower())
        if not parse or not f.is_file() or SKIP & set(f.relative_to(root).parts): continue
        path, text = f.relative_to(root).as_posix(), f.read_text(errors="replace")
        try: nodes, found = parse(path, text)
        except Exception as e: errors.append(f"{path}: {e}"); continue
        sources[path] = text; refs += found
        for n in nodes: g.add_node(n["id"], **n)
    link(g, refs)
    return g, sources, errors

def link(g, refs):
    """Resolve names across languages. Same file wins; ambiguous names are skipped."""
    names = {}
    for i, d in g.nodes(data=True):
        key = Path(d["name"]).stem if d["kind"] == "file" else d["name"]
        names.setdefault(key.lower(), []).append(i)
    routes = {d["route"]: i for i, d in g.nodes(data=True) if d.get("route")}
    for src, target, kind in refs:
        if kind == "string" and "/" in target:
            hit = routes.get(urlparse(target).path)
            if hit and hit != src: g.add_edge(src, hit, type="http")
        if kind == "contains":
            g.add_edge(src, target, type=kind); continue
        found = names.get(target.lower(), [])
        if kind == "includes": found = [i for i in found if g.nodes[i]["kind"] == "file"]
        elif kind == "uses": found = [i for i in found if g.nodes[i]["kind"] == "table"]
        else:
            found = [i for i in found if g.nodes[i]["kind"] not in ("file", "table")]
        local = [i for i in found if g.nodes[i]["file"] == g.nodes[src]["file"]]
        found = local or found
        # A program and its class/main share a name only once; skip real ambiguity.
        if len(found) == 1 and found[0] != src:
            t = found[0]
            if g.nodes[t]["kind"] == "class":  # running a class means running its main
                main = f"{g.nodes[t]['file']}::main"
                if main in g and main != src: t = main
            g.add_edge(src, t, type="calls" if kind == "string" else kind)

def deps(g):
    return nx.DiGraph((a, b) for a, b, d in g.edges(data=True) if d["type"] != "contains")

def impact(g, node_id):
    d = deps(g)
    if node_id not in d: return {"upstream": [], "downstream": []}
    return {"upstream": sorted(nx.ancestors(d, node_id)), "downstream": sorted(nx.descendants(d, node_id))}

def report(g):
    d = deps(g)
    return {"cycles": list(nx.simple_cycles(d))[:20],
            "uncalled": [i for i, n in g.nodes(data=True)
                         if n["kind"] in ("function", "paragraph") and not (i in d and d.in_degree(i))]}

def to_json(g):
    return {"nodes": list(dict(g.nodes[i]) for i in g),
            "edges": [{"id": f"e{k}", "source": a, "target": b, "type": d["type"]}
                      for k, (a, b, d) in enumerate(g.edges(data=True))]}
