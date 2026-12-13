"""Each parser: (path, text) -> (nodes, refs). A ref is (source_id, target_name, edge_type)."""
import ast, re
from pathlib import Path
import sqlparse
import tree_sitter_java
from tree_sitter import Language, Parser

SQL_USE = re.compile(r"\b(?:FROM|JOIN|UPDATE|INTO)\s+([A-Za-z_]\w*)", re.I)

def node(path, name, kind, lang, start, end):
    return {"id": f"{path}::{name}", "name": name, "kind": kind, "lang": lang,
            "file": path, "line": start, "end": end}

def unique_id(n, taken):
    """Two classes in one file can both have `save`. The first keeps `file::save`; the next gets `file::Class.save`,
    so a call is never drawn to the wrong class. Overloads inside one class stay one node."""
    owner = n.pop("_owner", "")
    first = taken.setdefault(n["id"], owner)
    if first != owner:
        n["id"] = f'{n["file"]}::{owner.split("::")[-1]}.{n["name"]}'
        taken.setdefault(n["id"], owner)
    return n

def file_node(path, text, lang):
    n = node(path, Path(path).name, "file", lang, 1, len(text.splitlines()) or 1)
    n["id"] = path
    return n

def python(path, text):
    nodes, refs, taken = [file_node(path, text, "python")], [], {}
    def walk(item, owner):
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = "class" if isinstance(item, ast.ClassDef) else "function"
            n = node(path, item.name, kind, "python", item.lineno, item.end_lineno); n["_owner"] = owner
            unique_id(n, taken); nodes.append(n); refs.append((owner, n["id"], "contains")); owner = n["id"]
            refs.extend((owner, b.id, "inherits") for b in getattr(item, "bases", []) if isinstance(b, ast.Name))
            for d in item.decorator_list:
                if isinstance(d, ast.Call) and getattr(d.func, "attr", "") in ("get", "post", "put", "delete", "route") and d.args and isinstance(d.args[0], ast.Constant):
                    n["route"] = d.args[0].value
        elif isinstance(item, ast.Call):
            f = item.func
            if isinstance(f, ast.Name): refs.append((owner, f.id, "calls"))
            elif isinstance(f, ast.Attribute):  # keep who it is called on: "svc.find", "os.environ.get"
                try: recv = ast.unparse(f.value)
                except Exception: recv = ""
                refs.append((owner, f"{recv[:80]}.{f.attr}" if recv else f.attr, "method"))
        elif isinstance(item, ast.Import):
            for a in item.names: refs.append((owner, f"{a.asname or a.name.split('.')[0]}|{a.name if a.asname else a.name.split('.')[0]}|", "imports"))
        elif isinstance(item, ast.ImportFrom):
            for a in item.names: refs.append((owner, f"{a.asname or a.name}|{'.' * item.level}{item.module or ''}|{a.name}", "imports"))
        elif isinstance(item, ast.Constant) and isinstance(item.value, str):
            refs.append((owner, item.value, "string"))
            refs.extend((owner, t, "uses") for t in SQL_USE.findall(item.value))
        for child in ast.iter_child_nodes(item): walk(child, owner)
    walk(ast.parse(text), path)
    return nodes, refs

def java(path, text):
    nodes, refs, taken = [file_node(path, text, "java")], [], {}
    tree = Parser(Language(tree_sitter_java.language())).parse(text.encode())
    def walk(t, owner):
        if t.type in ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration", "method_declaration"):
            name = t.child_by_field_name("name").text.decode()
            kind = "class" if t.type != "method_declaration" else "function"
            n = node(path, name, kind, "java", t.start_point[0] + 1, t.end_point[0] + 1); n["_owner"] = owner
            unique_id(n, taken); nodes.append(n); refs.append((owner, n["id"], "contains")); owner = n["id"]
            for c in t.named_children:
                if c.type in ("superclass", "super_interfaces"):
                    refs.extend((owner, x, "inherits") for x in re.findall(r"[A-Z]\w*", c.text.decode()))
        elif t.type == "method_invocation":
            name, obj = t.child_by_field_name("name").text.decode(), t.child_by_field_name("object")
            refs.append((owner, f"{obj.text.decode()[:80]}.{name}", "method") if obj is not None else (owner, name, "calls"))
        elif t.type == "string_literal":
            s = t.text.decode()[1:-1]
            refs.append((owner, s, "string"))
            refs.extend((owner, x, "uses") for x in SQL_USE.findall(s))
        for c in t.children: walk(c, owner)
    walk(tree.root_node, path)
    return nodes, refs

def cobol(path, text):
    nodes, refs = [file_node(path, text, "cobol")], []
    owner, in_proc, in_sql, program, last = path, False, False, None, None
    lines = text.splitlines()
    for i, line in enumerate(lines, 1):
        if len(line) > 6 and line[6] in "*/": continue
        s = line.strip().upper()
        if m := re.match(r"PROGRAM-ID\.\s*([\w-]+)", s):
            n = node(path, m[1], "program", "cobol", i, len(lines))
            nodes.append(n); refs.append((path, n["id"], "contains")); owner = program = n["id"]
        if s.startswith("PROCEDURE DIVISION"): in_proc = True; continue
        if in_proc and (m := re.fullmatch(r"([A-Z0-9][\w-]*)\.", s)) and not s.startswith(("END-", "EXIT", "GOBACK")):
            n = node(path, m[1], "paragraph", "cobol", i, i)
            if last: last["end"] = i - 1
            elif program: refs.append((program, n["name"], "calls"))
            last = n; n["end"] = len(lines); nodes.append(n); owner = n["id"]
            refs.append((path, owner, "contains"))
        for pat, kind in ((r"\bPERFORM\s+([\w-]+)", "calls"), (r"\bCALL\s+['\"]([\w-]+)", "calls"),
                          (r"\bCOPY\s+['\"]?([\w-]+)", "includes")):
            refs.extend((owner, x, kind) for x in re.findall(pat, s))
        in_sql = in_sql or "EXEC SQL" in s
        if in_sql: refs.extend((owner, x, "uses") for x in SQL_USE.findall(s))
        if "END-EXEC" in s: in_sql = False
    return nodes, refs

def fortran(path, text):
    nodes, refs, owner = [file_node(path, text, "fortran")], [], path
    for i, line in enumerate(text.splitlines(), 1):
        if line[:1] in ("C", "c", "*") and line[1:2] in (" ", ""): continue
        s = line.split("!")[0].strip()
        if re.match(r"END\s*(SUBROUTINE|FUNCTION|PROGRAM)?(\s+\w+)?$", s, re.I):
            if len(nodes) > 1: nodes[-1]["end"] = i
            continue
        if m := re.match(r"(?:[\w*]+\s+)?(SUBROUTINE|FUNCTION|PROGRAM)\s+(\w+)", s, re.I):
            n = node(path, m[2], "function", "fortran", i, i)
            nodes.append(n); refs.append((path, n["id"], "contains")); owner = n["id"]
        refs.extend((owner, x, "calls") for x in re.findall(r"\bCALL\s+(\w+)", s, re.I))
        if m := re.match(r"INCLUDE\s+['\"]([^'\"]+)", s, re.I):
            refs.append((owner, Path(m[1]).stem, "includes"))
    return nodes, refs

def sql(path, text):
    nodes, refs = [file_node(path, text, "sql")], []
    for stmt in sqlparse.split(text):
        if m := re.search(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", stmt, re.I):
            line = text[:text.find(m[0])].count("\n") + 1
            n = node(path, m[1], "table", "sql", line, line + stmt.count("\n"))
            nodes.append(n); refs.append((path, n["id"], "contains"))
    return nodes, refs

PARSERS = {**{e: lambda p, t: ([file_node(p, t, "config")], []) for e in (".json", ".yml", ".yaml", ".properties", ".xml")},
           ".py": python, ".java": java, ".cbl": cobol, ".cob": cobol,
           ".f": fortran, ".f90": fortran, ".sql": sql,
           ".cpy": lambda p, t: ([file_node(p, t, "cobol")], []),
           ".inc": lambda p, t: ([file_node(p, t, "fortran")], [])}

# ---- Structural plugins: one small parser per language over the same node/ref shape. ----
CALL = r"\b([A-Za-z_]\w*)\s*\("
def structural(lang, defs, calls=CALL, inc=None, flags=re.M):
    def parse(path, text):
        nodes, refs, lines = [file_node(path, text, lang)], [], text.splitlines()
        found = [(text[:m.start()].count("\n") + 1, m[m.lastindex]) for m in re.finditer(defs, text, flags)]
        for k, (line, name) in enumerate(found):
            end = found[k + 1][0] - 1 if k + 1 < len(found) else len(lines)
            n = node(path, name, "function", lang, line, end)
            n["level"] = "structural"; nodes.append(n); refs.append((path, n["id"], "contains"))
            body = "\n".join(lines[line - 1:end])
            refs.extend((n["id"], c, "calls") for c in set(re.findall(calls, body, re.I)) if c.lower() != name.lower())
        if inc: refs.extend((path, Path(x).stem, "includes") for x in re.findall(inc, text, re.M | re.I))
        refs.extend((path, t, "uses") for t in SQL_USE.findall(text) if '"' in text or "'" in text)
        return nodes, refs
    return parse

def basic(path, text):
    """Classic BASIC: every GOSUB/GOTO target line becomes a node."""
    nodes, refs, lines = [file_node(path, text, "basic")], [], text.splitlines()
    nums = [(i, int(m[1])) for i, l in enumerate(lines, 1) if (m := re.match(r"\s*(\d+)\s", l))]
    targets = {int(x) for x in re.findall(r"\bGO\s*SUB\s+(\d+)", text, re.I)} | {nums[0][1]} if nums else set()
    starts = [(i, n) for i, n in nums if n in targets]
    for k, (i, n) in enumerate(starts):
        end = starts[k + 1][0] - 1 if k + 1 < len(starts) else len(lines)
        nd = node(path, f"L{n}", "function", "basic", i, end); nodes.append(nd); refs.append((path, nd["id"], "contains"))
        refs.extend((nd["id"], f"L{t}", "calls") for t in re.findall(r"\bGO\s*SUB\s+(\d+)", "\n".join(lines[i - 1:end]), re.I))
    return nodes, refs

JS_IMPORT = r"""(?:from\s+|require\()\s*['"]([^'"]+)['"]"""
PARSERS.update({
    ".js": structural("javascript", r"(?:function\s+(\w+)|(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>)", inc=JS_IMPORT),
    ".ts": structural("typescript", r"(?:function\s+(\w+)|(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>)", inc=JS_IMPORT),
    ".php": structural("php", r"^\s*(?:(?:public|private|protected|static)\s+)*function\s+(\w+)"),
    ".rb": structural("ruby", r"^\s*def\s+(?:self\.)?(\w+)", inc=r"^\s*require(?:_relative)?\s+['\"]([^'\"]+)['\"]"),
    ".swift": structural("swift", r"^\s*(?:\w+\s+)*func\s+(\w+)"),
    ".go": structural("go", r"^func\s+(?:\([^)]*\)\s*)?(\w+)"),
    ".rs": structural("rust", r"^\s*(?:pub\s+)?fn\s+(\w+)", inc=r"^\s*mod\s+(\w+);"),
    ".kt": structural("kotlin", r"^\s*(?:\w+\s+)*fun\s+(\w+)"),
    ".cs": structural("csharp", r"^\s*(?:public|private|protected|internal|static|\s)+[\w<>\[\]]+\s+(\w+)\s*\([^;]*$"),
    ".c": structural("c", r"^[\w\s\*]+?\b(\w+)\s*\([^;]*\)\s*\{", inc=r'#include\s+"([^"]+)"'),
    ".cpp": structural("cpp", r"^[\w\s\*:&<>]+?\b(\w+)\s*\([^;]*\)\s*(?:const\s*)?\{", inc=r'#include\s+"([^"]+)"'),
    ".pas": structural("pascal", r"^\s*(?:procedure|function)\s+(\w+)", calls=r"\b(\w+)\s*[;(]", inc=r"^\s*uses\s+(\w+)", flags=re.M | re.I),
    ".bas": basic,
    ".frm": structural("vb6", r"^\s*(?:Public\s+|Private\s+)?(?:Sub|Function)\s+(\w+)", calls=r"\bCall\s+(\w+)", flags=re.M | re.I),
    ".pli": structural("pli", r"^\s*(\w+)\s*:\s*PROC", calls=r"\bCALL\s+(\w+)", inc=r"%INCLUDE\s+(\w+)", flags=re.M | re.I),
    ".mod": structural("modula2", r"^\s*PROCEDURE\s+(\w+)", inc=r"^\s*FROM\s+(\w+)\s+IMPORT", flags=re.M),
})
PARSERS[".vb"] = PARSERS[".cls"] = PARSERS[".frm"]
PARSERS[".tsx"], PARSERS[".jsx"], PARSERS[".h"], PARSERS[".hpp"], PARSERS[".pl1"] = PARSERS[".ts"], PARSERS[".js"], PARSERS[".c"], PARSERS[".cpp"], PARSERS[".pli"]
LEVELS = {"cobol": "deep", "fortran": "deep", "python": "deep", "java": "deep", "sql": "deep", "basic": "structural"}

def jcl(path, text):
    """JCL: each EXEC PGM= step runs a program; DSN= datasets are linked by extras.link_shared."""
    nodes, refs, lines = [file_node(path, text, "jcl")], [], text.splitlines()
    for i, l in enumerate(lines, 1):
        if m := re.match(r"//(\w+)\s+EXEC\s+(?:PGM=)?(\w+)", l, re.I):
            n = node(path, m[1], "function", "jcl", i, i); nodes.append(n); refs += [(path, n["id"], "contains"), (n["id"], m[2], "runs")]
    for k, n in enumerate(nodes[1:], 1): n["end"] = nodes[k + 1]["line"] - 1 if k + 1 < len(nodes) else len(lines)
    return nodes, refs

def shell(path, text):
    """Shell/cron/CI steps: java X, python x.py, ./prog, cobcrun PROG."""
    nodes, refs = [file_node(path, text, "shell")], []
    for i, l in enumerate(text.splitlines(), 1):
        for m in re.finditer(r"\b(?:java(?:\s+-\S+)*|python3?|node|cobcrun|\./)\s*([\w./-]+)", l):
            refs.append((path, Path(m[1]).stem, "runs"))
    return nodes, refs

PARSERS.update({".jcl": jcl, ".sh": shell, ".bat": shell, ".yml": shell, ".yaml": shell, ".cron": shell})

PARSERS[".alg"] = structural("algol", r"\bprocedure\s+(\w+)", flags=re.I)
PARSERS[".sim"] = structural("simula", r"\b(?:procedure|class)\s+(\w+)", flags=re.I)
PARSERS[".st"] = structural("smalltalk", r"^(?:\w+>>)?(\w+)(?::[ \t]*\w+)*[ \t]*$", calls=r"\bself\s+(\w+)")
