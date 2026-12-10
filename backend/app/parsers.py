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

def file_node(path, text, lang):
    n = node(path, Path(path).name, "file", lang, 1, len(text.splitlines()) or 1)
    n["id"] = path
    return n

def python(path, text):
    nodes, refs = [file_node(path, text, "python")], []
    def walk(item, owner):
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = "class" if isinstance(item, ast.ClassDef) else "function"
            n = node(path, item.name, kind, "python", item.lineno, item.end_lineno)
            nodes.append(n); refs.append((owner, n["id"], "contains")); owner = n["id"]
            for d in item.decorator_list:
                if isinstance(d, ast.Call) and getattr(d.func, "attr", "") in ("get", "post", "put", "delete", "route") and d.args and isinstance(d.args[0], ast.Constant):
                    n["route"] = d.args[0].value
        elif isinstance(item, ast.Call):
            name = getattr(item.func, "id", getattr(item.func, "attr", None))
            if name: refs.append((owner, name, "calls"))
        elif isinstance(item, ast.Constant) and isinstance(item.value, str):
            refs.append((owner, item.value, "string"))
            refs.extend((owner, t, "uses") for t in SQL_USE.findall(item.value))
        for child in ast.iter_child_nodes(item): walk(child, owner)
    walk(ast.parse(text), path)
    return nodes, refs

def java(path, text):
    nodes, refs = [file_node(path, text, "java")], []
    tree = Parser(Language(tree_sitter_java.language())).parse(text.encode())
    def walk(t, owner):
        if t.type in ("class_declaration", "method_declaration"):
            name = t.child_by_field_name("name").text.decode()
            kind = "class" if t.type.startswith("class") else "function"
            n = node(path, name, kind, "java", t.start_point[0] + 1, t.end_point[0] + 1)
            nodes.append(n); refs.append((owner, n["id"], "contains")); owner = n["id"]
        elif t.type == "method_invocation":
            refs.append((owner, t.child_by_field_name("name").text.decode(), "calls"))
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
