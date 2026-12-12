from app import graph, parsers
from app.flow import cfg

def chart(lang, text):
    return cfg({"lang": lang, "name": "p", "line": 1, "end": len(text.splitlines())}, text)

def test_branches_for_evaluate_try_switch():
    cob = "       P.\n           EVALUATE X\n           WHEN 1\n             MOVE 1 TO A\n           WHEN OTHER\n             MOVE 2 TO A\n           END-EVALUATE\n           DISPLAY A.\n"
    py = "def p():\n    try:\n        return 1\n    except ValueError:\n        return 2\n"
    java = "class A { void p(int x) {\n switch (x) { case 1: a(); break; default: b(); } } }\n"
    assert chart("cobol", cob)["unreachable"] == []
    for lang, text in (("cobol", cob), ("python", py)):
        assert {"yes", "no"} <= {e["type"] for e in chart(lang, text)["edges"]}
    r = cfg({"lang": "java", "name": "p", "line": 1, "end": 2}, java)
    assert "yes" in {e["type"] for e in r["edges"]}

def test_inheritance(tmp_path):
    (tmp_path / "a.py").write_text("class Base: pass\nclass Child(Base): pass\n")
    g, _, _ = graph.build(tmp_path)
    assert g.edges["a.py::Child", "a.py::Base"]["type"] == "inherits"

def test_levels_build_and_behaviour(tmp_path):
    from app import behave
    text = "def p(x):\n    a = 1\n    b = 2\n    return a\n"
    full = cfg({"lang": "python", "name": "p", "line": 1, "end": 4}, text)
    logic = cfg({"lang": "python", "name": "p", "line": 1, "end": 4}, text, "logic")
    assert len(logic["nodes"]) < len(full["nodes"])
    (tmp_path / "requirements.txt").write_text("fastapi\n")
    assert "pkg:fastapi" in graph.build(tmp_path)[0]
    assert behave.compare("a.py", "print(1)", "b.py", "print( 1 )")["match"] is True
    assert behave.compare("a.py", "print(1)", "b.py", "print(2)")["match"] is False

def test_git_diff(tmp_path):
    import io, subprocess, zipfile
    from fastapi.testclient import TestClient
    from app.main import app
    git = lambda *a: subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
    git("init")
    for body in ("def a(): pass\n", "def a(): pass\ndef b(): pass\n"):
        (tmp_path / "m.py").write_text(body); git("add", "."); git("commit", "-m", "x")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in tmp_path.rglob("*"):
            if f.is_file(): z.write(f, f.relative_to(tmp_path))
    c = TestClient(app); c.post("/api/upload", files={"file": ("p.zip", buf.getvalue())})
    assert c.get("/api/git-diff", params={"old": "HEAD~1"}).json()["added_nodes"] == ["m.py::b"]
