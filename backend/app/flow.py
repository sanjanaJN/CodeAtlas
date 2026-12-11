"""Statement-level control-flow graph. Items: [kind, line, label, body, else_body]."""
import ast, re
import tree_sitter_java
from tree_sitter import Language, Parser

def py_items(body, lines):
    out = []
    for s in body:
        kind = "if" if isinstance(s, ast.If) else "loop" if isinstance(s, (ast.For, ast.While, ast.AsyncFor)) else "return" if isinstance(s, (ast.Return, ast.Raise)) else "stmt"
        item = [kind, s.lineno, lines[s.lineno - 1].strip(), [], []]
        if kind in ("if", "loop"): item[3], item[4] = py_items(s.body, lines), py_items(s.orelse, lines)
        out.append(item)
        if isinstance(s, (ast.With, ast.Try)): out += py_items(s.body, lines)
    return out

def java_items(t):
    if t is None: return []
    if t.type == "block": return [i for c in t.named_children if "comment" not in c.type for i in java_items(c)]
    line, text = t.start_point[0] + 1, t.text.decode().split("\n")[0].strip()
    field = t.child_by_field_name
    if t.type == "if_statement":
        return [["if", line, text, java_items(field("consequence")), java_items(field("alternative"))]]
    if t.type in ("for_statement", "enhanced_for_statement", "while_statement", "do_statement"):
        return [["loop", line, text, java_items(field("body")), []]]
    if t.type == "try_statement": return java_items(field("body"))
    return [["return" if t.type in ("return_statement", "throw_statement") else "stmt", line, text, [], []]]

def legacy_items(lines, first):
    root, stack = [], []  # stack: [item, in_else, chained]
    for n, raw in enumerate(lines, first):
        s = raw.strip()
        u = s.upper()
        if not s or (len(raw) > 6 and raw[6] == "*") or s.startswith("!") or re.fullmatch(r"[\w-]+\.", u) and not u.startswith("END") or re.match(r"(SUBROUTINE|FUNCTION|PROGRAM|END$|END (SUB|FUN|PRO))", u):
            continue
        target = (stack[-1][0][4] if stack[-1][1] else stack[-1][0][3]) if stack else root
        if re.match(r"END[- ]?(IF|PERFORM|DO)", u):
            while stack and stack.pop()[2]: pass
        elif u.startswith("ELSE") and stack:
            stack[-1][1] = True
            if u.startswith("ELSE IF"):
                item = ["if", n, s[5:], [], []]
                stack[-1][0][4].append(item); stack.append([item, False, True])
        elif (u.startswith("IF ") and (not u.startswith("IF (") or u.endswith("THEN"))) or re.match(r"DO\b|PERFORM (UNTIL|VARYING)", u):
            item = ["if" if u.startswith("IF") else "loop", n, s, [], []]
            target.append(item); stack.append([item, False, False])
        else:
            target.append(["return" if re.match(r"(RETURN|STOP|GOBACK)", u) else "stmt", n, s, [], []])
        if u.endswith(".") and not u.startswith("IF "): stack.clear()
    return root

IO = re.compile(r"\b(print|input|DISPLAY|ACCEPT|READ|WRITE|OPEN|System\.out|console\.log)\b", re.I)

def cfg(node, text):
    lines = text.splitlines()
    if node["lang"] == "python":
        found = next((x for x in ast.walk(ast.parse(text)) if getattr(x, "lineno", 0) == node["line"] and hasattr(x, "body")), None)
        items = py_items(found.body, lines) if found else []
    elif node["lang"] == "java":
        todo = [Parser(Language(tree_sitter_java.language())).parse(text.encode()).root_node]
        items = []
        while todo:
            t = todo.pop()
            if t.type == "method_declaration" and t.start_point[0] + 1 == node["line"]:
                items = java_items(t.child_by_field_name("body"))
            todo += t.children
    else:
        items = legacy_items(lines[node["line"] - 1:node["end"]], node["line"])
    nodes, edges = [{"id": "start", "name": "start " + node["name"], "line": node["line"], "kind": "start"}], []
    ends, unreachable = [], []
    def add(item, preds):
        i = f"s{len(nodes)}"
        kind = "io" if item[0] == "stmt" and IO.search(item[2]) else item[0]
        nodes.append({"id": i, "name": f"{item[1]}: {item[2][:60]}", "line": item[1], "kind": kind})
        edges.extend({"source": a, "target": i, "type": label} for a, label in preds)
        return i
    def seq(items, preds):
        for k, item in enumerate(items):
            if not preds: unreachable.extend(x[1] for x in items[k:]); break
            i = add(item, preds)
            if item[0] == "if": preds = seq(item[3], [(i, "yes")]) + seq(item[4], [(i, "no")])
            elif item[0] == "loop":
                edges.extend({"source": a, "target": i, "type": "repeat"} for a, _ in seq(item[3], [(i, "loop")]))
                preds = [(i, "done")]
            elif item[0] == "return": ends.append((i, "")); preds = []
            else: preds = [(i, "")]
        return preds
    ends += seq(items, [("start", "")])
    add(["end", node["end"], "end", [], []], ends)
    return {"nodes": nodes, "edges": edges, "unreachable": unreachable}
