"""Features beyond the core graph: cache, shared-resource links, Git coupling, architecture diff and rules,
impact simulation, business rules, trace playback, text<->flowchart, documentation drift."""
import hashlib, json, os, re, sqlite3, subprocess
from collections import Counter
from itertools import combinations
from pathlib import Path
import networkx as nx
from . import graph

# ---------- incremental analysis cache (SQLite, keyed by file hash) ----------
DB = Path(os.getenv("CACHE_DB", Path.home() / ".codeatlas-cache.sqlite"))
def cached_parse(parse, path, text):
    key = hashlib.sha256(f"v3\0{path}\0{text}".encode()).hexdigest()
    with sqlite3.connect(DB) as db:
        db.execute("CREATE TABLE IF NOT EXISTS parse (k TEXT PRIMARY KEY, v TEXT)")
        if row := db.execute("SELECT v FROM parse WHERE k=?", (key,)).fetchone():
            nodes, refs = json.loads(row[0]); return nodes, [tuple(r) for r in refs]
        nodes, refs = parse(path, text)
        db.execute("INSERT OR REPLACE INTO parse VALUES (?,?)", (key, json.dumps([nodes, refs])))
        return nodes, refs

# ---------- shared datasets, env vars and config keys ----------
SHARED = [("dataset", "reads or writes the same file/dataset", r"""(?:ASSIGN\s+TO\s+['"]?|DSN=|open\(\s*['"]|new\s+File(?:Reader|Writer)?\(\s*")([\w./-]+\.[\w]+|[A-Z][\w.]+\.[A-Z][\w.]*)"""),
          ("env", "uses the same environment variable", r"""(?:getenv\(\s*['"]|environ\[['"]|environ\.get\(\s*['"]|process\.env\.|System\.getenv\(\s*")(\w+)"""),
          ("config", "uses the same config key", r"""(?:config|settings|props)(?:\.get\(\s*|\[)['"]([\w.]+)['"]""")]
def link_shared(g, src):
    for kind, reason, pat in SHARED:
        users = {}
        for i, n in list(g.nodes(data=True)):
            if n["kind"] in ("file", "table", "dataset", "env", "config") or n["file"] not in src: continue
            lines = src[n["file"]].splitlines()[n["line"] - 1:n["end"]]
            for k, l in enumerate(lines):
                for name in re.findall(pat, l, re.I): users.setdefault(name, []).append((i, n["line"] + k, l.strip()[:160]))
        for name, us in users.items():
            nid = f"{kind}:{name}"
            g.add_node(nid, id=nid, name=name, kind=kind, lang="config", file=us[0][0].split("::")[0], line=us[0][1], end=us[0][1])
            for i, line, snip in us:
                g.add_edge(i, nid, type="uses", reason=reason, file=g.nodes[i]["file"], line=line, snippet=snip, confidence="high")

# ---------- hidden coupling from Git history ----------
def git_coupling(g, root, min_together=3):
    if not Path(root, ".git").exists(): return 0
    try: log = subprocess.run(["git", "-C", str(root), "log", "--name-only", "--format=format:@@", "-n", "2000"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired): return 0
    files = {i for i, d in g.nodes(data=True) if d["kind"] == "file"}
    pairs = Counter(p for c in log.split("@@") for p in combinations(sorted({f for f in c.split() if f in files}), 2))
    linked = {(g.nodes[a]["file"], g.nodes[b]["file"]) for a, b in graph.deps(g).edges}
    added = 0
    for (a, b), n in pairs.items():
        if n >= min_together and (a, b) not in linked and (b, a) not in linked:
            g.add_edge(a, b, type="cochange", reason=f"changed together in {n} commits with no code link", file=a, line=1, snippet="", confidence="low"); added += 1
    return added

# ---------- architecture diff between two versions ----------
def arch_diff(old, new):
    key = lambda e: (e["source"], e["target"], e["type"])
    on, nn = {n["id"] for n in old["nodes"]}, {n["id"] for n in new["nodes"]}
    oe, ne = {key(e) for e in old["edges"]}, {key(e) for e in new["edges"]}
    return {"added_nodes": sorted(nn - on), "removed_nodes": sorted(on - nn),
            "added_edges": [list(e) for e in sorted(ne - oe) if e[2] != "contains"], "removed_edges": [list(e) for e in sorted(oe - ne) if e[2] != "contains"]}

# ---------- architecture rules: "ui -> db" means ui must not depend on db ----------
def rule_violations(g, rules):
    out = []
    for r in rules:
        m = re.fullmatch(r"\s*([\w./*-]+)\s*-/?>\s*([\w./*-]+)\s*", r)
        if not m: continue
        for a, b, d in g.edges(data=True):
            fa, fb = g.nodes[a]["file"], g.nodes[b]["file"]
            if d["type"] != "contains" and fa.startswith(m[1].rstrip("*")) and fb.startswith(m[2].rstrip("*")):
                out.append({"file": d.get("file", fa), "line": d.get("line", 1), "severity": "error", "rule": "architecture",
                            "message": f"Rule '{m[1]} must not use {m[2]}' broken: {g.nodes[a]['name']} -> {g.nodes[b]['name']}", "fix": "Go through the allowed layer instead", "edge": [a, b]})
    return out

# ---------- change-impact simulator ----------
def simulate(g, node_id):
    d = graph.deps(g)
    if node_id not in d: return {"items": [], "tests": [], "summary": "No dependencies found."}
    rev = d.reverse()
    dist = nx.single_source_shortest_path_length(rev, node_id)
    items = []
    for i, k in dist.items():
        if i == node_id: continue
        n = g.nodes[i]; fan = d.in_degree(i)
        risk = round(10 / k + 2 * fan + (3 if n["lang"] in ("cobol", "fortran", "pli") else 0) + (2 if n["kind"] in ("program", "table") else 0), 1)
        items.append({"id": i, "name": n["name"], "file": n["file"], "line": n["line"], "distance": k, "risk": risk})
    items.sort(key=lambda x: -x["risk"])
    tests = sorted({i for i in dist if re.search(r"(^|/)(test_|tests?/)|Test\.|_test\.|\.spec\.", g.nodes[i]["file"])} |
                   {a for a, b, e in g.edges(data=True) if e["type"] == "tests" and b in {g.nodes[x]["file"] for x in dist}})
    n = g.nodes[node_id]
    summary = "\n".join([f"## Change impact: {n['name']} ({n['file']}:{n['line']})", f"- {len(items)} affected symbols, highest risk first:"]
                        + [f"  - {x['name']} ({x['file']}:{x['line']}) risk {x['risk']}, {x['distance']} step(s) away" for x in items[:15]]
                        + ["- Tests to run: " + (", ".join(tests) or "none found; add one before changing this")])
    return {"items": items, "tests": tests, "summary": summary}

# ---------- business rules from COBOL ----------
def business_rules(g, src, node_id):
    n = g.nodes[node_id]; lines = src[n["file"]].splitlines()[n["line"] - 1:n["end"]]
    rules, cond = [], None
    for k, raw in enumerate(lines, n["line"]):
        s = " ".join(raw[7:72].split()) if n["lang"] == "cobol" and len(raw) > 7 else raw.strip()
        if m := re.match(r"(?:IF|WHEN|EVALUATE)\s+(.+?)(?:\s+THEN)?\.?$", s, re.I): cond = (k, m[1])
        elif m := re.match(r"(COMPUTE|MOVE|ADD|SUBTRACT|MULTIPLY|DIVIDE|UPDATE|SET|EXEC SQL)\b(.*)", s, re.I):
            rules.append({"line": k, "rule": (f"When {cond[1]}, " if cond else "Always ") + f"{m[1].upper()}{m[2]}".rstrip(". ")})
        elif re.match(r"END-IF|END-EVALUATE|[\w-]+\.$", s, re.I): cond = None
    return rules

# ---------- transaction trace ----------
def trace(g, a, b):
    d = graph.deps(g); path = nx.shortest_path(d, a, b)
    steps = [{"id": path[0], "name": g.nodes[path[0]]["name"], "file": g.nodes[path[0]]["file"], "line": g.nodes[path[0]]["line"], "lang": g.nodes[path[0]]["lang"], "reason": "start"}]
    for x, y in zip(path, path[1:]):
        e = g.edges[x, y]
        steps.append({"id": y, "name": g.nodes[y]["name"], "file": e.get("file", g.nodes[x]["file"]), "line": e.get("line", g.nodes[x]["line"]),
                      "lang": g.nodes[y]["lang"], "reason": e.get("reason", e["type"]), "snippet": e.get("snippet", "")})
    return steps

# ---------- text -> flowchart and flowchart -> code ----------
def text_flow(text):
    """One step per line. 'if X' opens a decision ('else' switches branch, 'end' closes); 'repeat/while/for X' opens a loop."""
    items, stack = [], []  # stack entries: [item, in_else]
    for k, raw in enumerate([l for l in text.splitlines() if l.strip()], 1):
        s = re.sub(r"^\s*(\d+[.)]|[-*])\s*", "", raw).strip(); u = s.lower()
        target = (stack[-1][0][4] if stack[-1][1] else stack[-1][0][3]) if stack else items
        if u.startswith(("if ", "when ")): it = ["if", k, s, [], []]; target.append(it); stack.append([it, False])
        elif u.startswith(("repeat", "while ", "for ", "loop")): it = ["loop", k, s, [], []]; target.append(it); stack.append([it, False])
        elif u in ("else", "otherwise") and stack: stack[-1][1] = True
        elif u in ("end", "end if", "end loop", "done") and stack: stack.pop()
        else: target.append(["return" if u.startswith(("stop", "end process", "return")) else "stmt", k, s, [], []])
    return chart_from_items(items, "process")

def chart_from_items(items, name):
    from . import flow
    nodes, edges, ends = [{"id": "start", "name": "start " + name, "line": 1, "kind": "start"}], [], []
    def add(item, preds):
        i = f"s{len(nodes)}"; kind = "io" if item[0] == "stmt" and flow.IO.search(item[2]) else item[0]
        nodes.append({"id": i, "name": item[2][:60], "line": item[1], "kind": kind, "text": item[2]})
        edges.extend({"source": a, "target": i, "type": t} for a, t in preds); return i
    def seq(its, preds):
        for item in its:
            if not preds: break
            i = add(item, preds)
            if item[0] == "if": preds = seq(item[3], [(i, "yes")]) + (seq(item[4], [(i, "no")]) if item[4] else [(i, "no")])
            elif item[0] == "loop": edges.extend({"source": a, "target": i, "type": "repeat"} for a, _ in seq(item[3], [(i, "loop")])); preds = [(i, "done")]
            elif item[0] == "return": ends.append((i, "")); preds = []
            else: preds = [(i, "")]
        return preds
    ends += seq(items, [("start", "")])
    nodes.append({"id": f"s{len(nodes)}", "name": "end", "line": 0, "kind": "end"})
    edges.extend({"source": a, "target": nodes[-1]["id"], "type": t} for a, t in ends)
    return {"nodes": nodes, "edges": edges, "unreachable": []}

def flow_code(chart, name="process"):
    """Python skeleton from a flowchart: decisions become if/else, loops become while, steps become TODOs."""
    by, nxt = {n["id"]: n for n in chart["nodes"]}, {}
    for e in chart["edges"]: nxt.setdefault(e["source"], []).append((e["type"], e["target"]))
    def reach(i, stop):
        order, todo = [], [i]
        while todo:
            x = todo.pop(0)
            if x and x not in order and x != stop: order.append(x); todo += [t for _, t in nxt.get(x, [])]
        return order
    fn = re.sub(r"\W+", "_", name).strip("_").lower() or "process"
    out = ["def decide(question):", "    raise NotImplementedError(question)", "", f"def {fn}():"]
    def text(n): return re.sub(r"^(if|when|while|repeat( for)?|for( each)?)\s+", "", n.get("text", n["name"]), flags=re.I)
    def emit(i, ind, stop=None):
        while i and i != stop:
            n = by[i]
            if n["kind"] == "end": return
            br = dict(nxt.get(i, []))
            if n["kind"] == "if":
                yes, no = reach(br.get("yes"), stop), reach(br.get("no"), stop)
                join = next((x for x in no if x in yes), None) if br.get("yes") != br.get("no") else br.get("no")
                out.append(f"{ind}if decide({text(n)!r}):"); emit(br.get("yes"), ind + "    ", join); out.append(f"{ind}    pass")
                if br.get("no") != join: out.append(f"{ind}else:"); emit(br.get("no"), ind + "    ", join); out.append(f"{ind}    pass")
                i = join; continue
            if n["kind"] == "loop":
                out.append(f"{ind}while decide({text(n)!r}):"); emit(br.get("loop"), ind + "    ", i); out.append(f"{ind}    pass")
                i = br.get("done"); continue
            if n["kind"] == "return": out.append(f"{ind}return  # {text(n)}"); return
            if n["kind"] != "start": out.append(f"{ind}# TODO: {text(n)}")
            i = (nxt.get(i) or [(None, None)])[0][1]
    emit("start", "    "); out.append("    return None")
    return "\n".join(out)

# ---------- documentation drift: old Mermaid diagram vs code now ----------
def drift(g, mermaid):
    label = {m[1]: m[2] for m in re.finditer(r'(\w+)\s*[\[\(\{]+"?([^"\]\)\}]+)"?[\]\)\}]+', mermaid)}
    doc = {(label.get(m[1], m[1]).lower(), label.get(m[2], m[2]).lower()) for m in re.finditer(r"(\w+)[^\n-]*?--[->.]*(?:\|[^|]*\|)?\s*(\w+)", mermaid)}
    code = {(g.nodes[a]["name"].lower(), g.nodes[b]["name"].lower()): (a, b) for a, b, d in g.edges(data=True) if d["type"] != "contains"}
    names = {d["name"].lower(): i for i, d in g.nodes(data=True)}
    return {"only_in_doc": sorted(f"{a} -> {b}" for a, b in doc - set(code)),
            "only_in_code": [list(code[k]) for k in sorted(set(code) - doc)],
            "missing_nodes": sorted({x for p in doc for x in p if x not in names})}

# ---------- build dependencies ----------
BUILD = {"requirements.txt": r"(?m)^([A-Za-z][\w.-]+)", "package.json": r'"([@\w./-]+)"\s*:\s*"[~^]?\d', "pom.xml": r"<artifactId>([^<]+)</artifactId>",
         "go.mod": r"(?m)^\s+([\w./-]+)\s+v\d", "build.gradle": r"""implementation\s*\(?\s*['"]([^'"]+)"""}
def link_build(g, root):
    for f in Path(root).rglob("*"):
        if f.name not in BUILD or graph.SKIP & set(f.relative_to(root).parts): continue
        path, text = f.relative_to(root).as_posix(), f.read_text(encoding="utf-8", errors="replace")
        if path not in g: g.add_node(path, id=path, name=f.name, kind="file", lang="config", file=path, line=1, end=text.count("\n") + 1)
        for m in re.finditer(BUILD[f.name], text):
            nid, line = f"pkg:{m[1]}", text[:m.start(1)].count("\n") + 1
            g.add_node(nid, id=nid, name=m[1], kind="package", lang="config", file=path, line=line, end=line)
            g.add_edge(path, nid, type="build", reason="build dependency", file=path, line=line, snippet=text.splitlines()[line - 1].strip()[:160], confidence="high")
