"""Problem finder. Each problem: file, line, severity, rule, message, fix. Checks come from regex rules,
compilers/linters (when installed), the dependency graph and the flowcharts."""
import ast, re, shutil, subprocess, tempfile
from pathlib import Path
from . import graph
from .flow import cfg

def rule_hits(file, text):
    out, lang = [], Path(file).suffix.lower()
    def hit(m, sev, rule, msg, fix):
        out.append({"file": file, "line": text[:m.start()].count("\n") + 1, "severity": sev, "rule": rule, "message": msg, "fix": fix})
    if lang == ".py":
        for m in re.finditer(r"^\s*except\s*:", text, re.M): hit(m, "warning", "bare-except", "Bare except catches everything, even Ctrl+C", "Catch Exception (or a narrower type)")
        for m in re.finditer(r"except[^\n]*:\s*\n\s*pass\b", text): hit(m, "error", "empty-catch", "Error is swallowed silently", "Re-raise or log the error")
        for m in re.finditer(r"subprocess\.run\((?![^)]*check=)", text): hit(m, "warning", "unchecked-result", "Exit code of subprocess.run is never checked", "Pass check=True")
        for m in re.finditer(r"^(\s*)while\s+True\s*:\s*\n((?:\1\s+.*\n?)*)", text, re.M):
            if not re.search(r"\b(break|return|raise|exit)\b", m[2]): hit(m, "error", "infinite-loop", "Loop has no exit path", "Add an exit condition or break")
    if lang in (".java", ".js", ".ts", ".cs", ".kt", ".cpp"):
        for m in re.finditer(r"catch\s*\([^)]*\)\s*\{\s*\}", text): hit(m, "error", "empty-catch", "Empty catch block hides failures", "Log or rethrow the exception")
    if lang in (".cbl", ".cob"):
        for m in re.finditer(r"\bGO\s+TO\b", text, re.I): hit(m, "info", "goto", "GO TO makes control flow hard to follow", "Use PERFORM and structured blocks")
    for m in re.finditer(r"\b(TODO|FIXME|HACK)\b", text): hit(m, "info", "todo", f"{m[1]} left in code", "Resolve or track it")
    return out

def cobol_fallthrough(g, src):
    out = []
    for i, d in g.nodes(data=True):
        if d["kind"] != "program": continue
        paras = sorted((x for x, n in g.nodes(data=True) if n["kind"] == "paragraph" and n["file"] == d["file"]), key=lambda x: g.nodes[x]["line"])
        if len(paras) > 1:
            p = g.nodes[paras[0]]; body = "\n".join(src[d["file"]].splitlines()[p["line"] - 1:p["end"]]).upper()
            if not re.search(r"STOP\s+RUN|GOBACK|EXIT\s+PROGRAM", body):
                out.append({"file": d["file"], "line": p["end"], "severity": "error", "rule": "cobol-fallthrough",
                            "message": f"{p['name']} falls through into {g.nodes[paras[1]]['name']}", "fix": "Add GOBACK. at the end of the paragraph"})
    return out

def pic_vs_column(src):
    """Cross-file: COBOL PIC 9(n)V99 field vs SQL DECIMAL(p,s) column with a matching name."""
    pics = {m[1].split("-")[-1].upper(): (f, s.count("\n", 0, m.start()) + 1, int(m[3]) + len(m[4]))
            for f, s in src.items() if f.endswith((".cpy", ".cbl", ".cob"))
            for m in re.finditer(r"\d\d\s+([\w-]+)\s+PIC\s+S?(9)\((\d+)\)V?(9*)", s, re.I)}
    out = []
    for f, s in src.items():
        if not f.endswith(".sql"): continue
        for m in re.finditer(r"\b(\w+)\s+DECIMAL\((\d+),\s*(\d+)\)", s, re.I):
            if m[1].upper() in pics:
                cf, line, digits = pics[m[1].upper()]
                if digits > int(m[2]): out.append({"file": cf, "line": line, "severity": "error", "rule": "pic-mismatch",
                    "message": f"COBOL field holds {digits} digits but column {m[1]} in {f} is DECIMAL({m[2]},{m[3]})", "fix": "Widen the column or shrink the PIC"})
    return out

CHECKERS = {".py": [["ruff", "check", "--isolated", "--select=E4,E7,E9,F", "--output-format=concise"]], ".cbl": [["cobc", "-fsyntax-only"]], ".cob": [["cobc", "-fsyntax-only"]],
            ".f90": [["gfortran", "-fsyntax-only"]], ".f": [["gfortran", "-fsyntax-only"]], ".java": [["javac", "-d", "{tmp}"]],
            ".c": [["gcc", "-fsyntax-only"]], ".cpp": [["g++", "-fsyntax-only"]], ".js": [["node", "--check"]], ".ts": [["tsc", "--noEmit"]],
            ".go": [["gofmt", "-e"]], ".rs": [["rustc", "--edition=2021", "--emit=metadata", "-o", "{tmp}/x"]], ".pas": [["fpc", "-s"]],
            ".sql": [["sqlfluff", "lint", "--dialect", "ansi"]], ".kt": [["kotlinc"]], ".cs": [["mcs", "-target:library"]]}

def check_text(file, text):
    """Compile/lint one file in isolation. Returns (ok, problems, log, tool). ok is None when no checker is installed."""
    ext, name, probs, log = Path(file).suffix.lower(), Path(file).name, [], ""
    if ext == ".py":
        try: ast.parse(text)
        except SyntaxError as e:
            return False, [{"file": file, "line": e.lineno or 1, "severity": "error", "rule": "syntax", "message": e.msg, "fix": "Fix the syntax"}], str(e), "python"
    cmd = next((c for c in CHECKERS.get(ext, []) if shutil.which(c[0])), None)
    if not cmd: return (True if ext == ".py" else None), probs, "No checker installed for " + ext, "python" if ext == ".py" else None
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp, name); p.write_text(text, encoding="utf-8")
        try: r = subprocess.run([a.replace("{tmp}", tmp) for a in cmd] + [str(p)], capture_output=True, text=True, timeout=60, cwd=tmp)
        except subprocess.TimeoutExpired: return None, probs, "checker timed out", cmd[0]
        log = (r.stdout + r.stderr).replace(str(p), file).replace(tmp + "/", "")
    for m in re.finditer(rf"{re.escape(file)}:(\d+):(?:\d+:)?\s*(.*)", log):
        probs.append({"file": file, "line": int(m[1]), "severity": "error" if r.returncode else "warning", "rule": cmd[0], "message": m[2][:200], "fix": "See checker message"})
    return r.returncode == 0, probs, log[-4000:], cmd[0]

def find(g, src, compilers=True):
    out = [p for f, t in src.items() for p in rule_hits(f, t)] + cobol_fallthrough(g, src) + pic_vs_column(src)
    if compilers: out += [p for f, t in src.items() for p in check_text(f, t)[1]]
    rep = graph.report(g)
    for c in rep["cycles"]:
        n = g.nodes[c[0]]; out.append({"file": n["file"], "line": n["line"], "severity": "warning", "rule": "cycle",
                                        "message": "Dependency cycle: " + " > ".join(g.nodes[x]["name"] for x in c), "fix": "Break the cycle with an interface or by moving shared code"})
    for i in rep["uncalled"]:
        n = g.nodes[i]
        is_test = bool(re.search(r"(^|/)(tests?/|test_)|_test\.|\.spec\.|Tests?\.", n["file"])) or re.match(r"test|Test", n["name"])
        is_dunder = n["name"].startswith("__") and n["name"].endswith("__")   # __init__, __str__: called by the language itself
        if n["name"].lower() not in ("main",) and not (is_test or is_dunder) and not n.get("route") and not n["name"].endswith("-PARA"):
            out.append({"file": n["file"], "line": n["line"], "severity": "info", "rule": "dead-code", "message": f"No caller found for {n['name']} (may be an entry point)", "fix": "Delete it if it is really unused"})
    for i, n in g.nodes(data=True):
        if n["kind"] in ("function", "paragraph") and n["lang"] in ("python", "java", "cobol", "fortran"):
            try: chart = cfg(n, src[n["file"]])
            except Exception: continue
            un, leaving = chart["unreachable"], {e["source"] for e in chart["edges"]}
            out += [{"file": n["file"], "line": x["line"], "severity": "warning", "rule": "dead-end", "message": f"A step in {n['name']} leads nowhere", "fix": "Connect it to the next step"}
                    for x in chart["nodes"] if x["id"] not in leaving and x["kind"] not in ("end", "return")]
            out += [{"file": n["file"], "line": l, "severity": "warning", "rule": "unreachable", "message": f"Statement in {n['name']} can never run", "fix": "Delete it or fix the missing branch"} for l in un]
    everything = "\n".join(src.values()).upper()
    for f, t in src.items():
        if f.lower().endswith((".cbl", ".cob", ".cpy")):
            for m in re.finditer(r"^.{0,7}\s*(?:0[1-9]|[1-4]\d|77)\s+([\w-]+)\s+PIC", t, re.M | re.I):
                if m[1].upper() != "FILLER" and len(re.findall(rf"(?<![\w-]){re.escape(m[1].upper())}(?![\w-])", everything)) == 1:
                    out.append({"file": f, "line": t[:m.start(1)].count("\n") + 1, "severity": "info", "rule": "unused-data", "message": f"{m[1]} is declared but never used", "fix": "Remove it if no external program needs it"})
        if f.endswith((".java", ".js", ".ts", ".cs", ".cpp", ".c")):
            for m in re.finditer(r"while\s*\(\s*true\s*\)|for\s*\(\s*;\s*;\s*\)", t):
                if not re.search(r"\b(break|return|throw|exit)\b", t[m.end():m.end() + 600]):
                    out.append({"file": f, "line": t[:m.start()].count("\n") + 1, "severity": "warning", "rule": "infinite-loop", "message": "Loop may have no exit", "fix": "Add an exit condition"})
    for i, n in g.nodes(data=True):
        if n["kind"] in ("function", "paragraph") and n["lang"] in ("python", "java", "cobol", "fortran"):
            try: score = 1 + sum(x["kind"] in ("if", "loop") for x in cfg(n, src[n["file"]])["nodes"])
            except Exception: continue
            if score > 10: out.append({"file": n["file"], "line": n["line"], "severity": "warning", "rule": "complexity", "message": f"{n['name']} has complexity {score}", "fix": "Split it into smaller blocks"})
    for f, t in src.items():
        for pat, ok in ((r"(?s)\bEVALUATE\b.*?END-EVALUATE", r"WHEN\s+OTHER"), (r"\bswitch\s*\([^)]*\)\s*\{[^}]*\}", r"\bdefault\b")):
            for m in re.finditer(pat, t):
                if not re.search(ok, m[0]): out.append({"file": f, "line": t[:m.start()].count("\n") + 1, "severity": "warning", "rule": "one-sided", "message": "Decision has no fallback branch", "fix": "Add WHEN OTHER or default"})
    seen, order = set(), {"error": 0, "warning": 1, "info": 2}
    out = [p for p in out if (k := (p["file"], p["line"], p["rule"])) not in seen and not seen.add(k)]
    return sorted(out, key=lambda p: (order[p["severity"]], p["file"], p["line"]))

def quick_fix(text, p):
    """Deterministic fixes for common rules; returns None when the AI must propose one."""
    lines, i = text.splitlines(keepends=True), p["line"] - 1
    if p["rule"] == "bare-except": lines[i] = re.sub(r"except\s*:", "except Exception:", lines[i], 1)
    elif p["rule"] == "unchecked-result": lines[i] = lines[i].replace("subprocess.run(", "subprocess.run(check=True, args=", 1)
    elif p["rule"] == "empty-catch":
        rest = "".join(lines[i:])
        new = re.sub(r"(except[^\n]*:\s*\n(\s*))pass\b", r"\1raise", rest, 1) if p["file"].endswith(".py") else \
              re.sub(r"catch\s*\(\s*([\w.]+)\s+(\w+)\s*\)\s*\{\s*\}", r"catch (\1 \2) { throw new RuntimeException(\2); }", rest, 1)
        lines[i:] = [new]
    elif p["rule"] == "cobol-fallthrough": lines.insert(i + 1, "           GOBACK.\n")
    else: return None
    return "".join(lines)
