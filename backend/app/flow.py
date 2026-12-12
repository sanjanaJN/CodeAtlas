"""Statement-level control-flow graph. Items: [kind, line, label, body, else_body]."""
import ast, re
import tree_sitter_java
from tree_sitter import Language, Parser

def py_items(body, lines):
    out = []
    for s in body:
        if isinstance(s, ast.Try):
            chain = py_items(s.body + s.orelse, lines)
            for h in reversed(s.handlers): chain = [["if", h.lineno, lines[h.lineno - 1].strip() + " raised?", py_items(h.body, lines), chain]]
            out += chain + py_items(s.finalbody, lines); continue
        if hasattr(ast, "Match") and isinstance(s, ast.Match):
            chain = []
            for c in reversed(s.cases): chain = [["if", c.pattern.lineno, lines[c.pattern.lineno - 1].strip(), py_items(c.body, lines), chain]]
            out += chain; continue
        kind = "if" if isinstance(s, ast.If) else "loop" if isinstance(s, (ast.For, ast.While, ast.AsyncFor)) else "return" if isinstance(s, (ast.Return, ast.Raise)) else "stmt"
        item = [kind, s.lineno, lines[s.lineno - 1].strip(), [], []]
        if kind in ("if", "loop"): item[3], item[4] = py_items(s.body, lines), py_items(s.orelse, lines)
        out.append(item)
        if isinstance(s, ast.With): out += py_items(s.body, lines)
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
    if t.type == "try_statement":
        chain = java_items(field("body"))
        for c in reversed([c for c in t.named_children if c.type == "catch_clause"]):
            chain = [["if", c.start_point[0] + 1, c.text.decode().split("{")[0].strip() + " thrown?", java_items(c.child_by_field_name("body")), chain]]
        return chain + [i for c in t.named_children if c.type == "finally_clause" for b in c.named_children for i in java_items(b)]
    if t.type in ("switch_expression", "switch_statement"):
        chain = []
        for g in reversed(field("body").named_children):
            if not g.named_children: continue
            label, rest = g.named_children[0], g.named_children[1:]
            body = [i for c in rest if c.type != "break_statement" for i in java_items(c)]
            chain = body if label.text.decode().startswith("default") else [["if", g.start_point[0] + 1, label.text.decode(), body, chain]]
        return chain
    return [["return" if t.type in ("return_statement", "throw_statement") else "stmt", line, text, [], []]]

def legacy_items(lines, first):
    root, stack, ev = [], [], []  # stack: [item, in_else, chained]
    for n, raw in enumerate(lines, first):
        s = raw.strip()
        u = s.upper()
        if not s or (len(raw) > 6 and raw[6] == "*") or s.startswith("!") or re.fullmatch(r"[\w-]+\.", u) and not u.startswith("END") or re.match(r"(SUBROUTINE|FUNCTION|PROGRAM|END$|END (SUB|FUN|PRO))", u):
            continue
        target = (stack[-1][0][4] if stack[-1][1] else stack[-1][0][3]) if stack else root
        if u.startswith("EVALUATE "): ev.append([s[9:], False]); continue
        if u.startswith("WHEN ") and ev:
            if u.startswith("WHEN OTHER") and ev[-1][1]: stack[-1][1] = True; continue
            item = ["if", n, f"{ev[-1][0]} = {s[5:]}", [], []]
            if ev[-1][1]: stack[-1][1] = True; stack[-1][0][4].append(item)
            else: target.append(item)
            stack.append([item, False, ev[-1][1]]); ev[-1][1] = True; continue
        if u.startswith("END-EVALUATE") and ev:
            if ev.pop()[1]:
                while stack and stack.pop()[2]: pass
        elif re.match(r"END[- ]?(IF|PERFORM|DO)", u):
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
            target.append(["return" if re.match(r"(RETURN|STOP|GOBACK|GO TO)", u) else "stmt", n, s, [], []])
        if u.endswith(".") and not u.startswith("IF "): stack.clear()
    return root

IO = re.compile(r"\b(print|input|DISPLAY|ACCEPT|READ|WRITE|OPEN|System\.out|console\.log)\b", re.I)

TRANSFORM = re.compile(r"^(COMPUTE|MOVE|ADD|SUBTRACT|MULTIPLY|DIVIDE)\b|(?<![=!<>])=(?!=)", re.I)
BUSINESS = re.compile(r"\b(CALL|PERFORM|COMPUTE|EXEC SQL)\b|\w+\(", re.I)

def simplify(items, level):
    out = []
    for kind, line, label, a, b in items:
        if level == "business" and kind == "stmt" and not (IO.search(label) or BUSINESS.search(label)): continue
        if level == "logic" and kind == "stmt" and out and out[-1][0] == "stmt":
            out[-1][2] += "; " + label; continue
        out.append([kind, line, label, simplify(a, level), simplify(b, level)])
    return out

def cfg(node, text, level="statement"):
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
    if level != "statement": items = simplify(items, level)
    nodes, edges = [{"id": "start", "name": "start " + node["name"], "line": node["line"], "kind": "start"}], []
    ends, unreachable = [], []
    def add(item, preds):
        i = f"s{len(nodes)}"
        kind = "io" if item[0] == "stmt" and IO.search(item[2]) else "transform" if item[0] == "stmt" and TRANSFORM.search(item[2]) else item[0]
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
