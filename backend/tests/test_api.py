import io, zipfile
from fastapi.testclient import TestClient
from app.main import app
from conftest import open_shop

c = TestClient(app)

def test_features():
    assert open_shop(c)["errors"] == []
    flow = c.post("/api/ask", json={"question": "flow from create_order to ACCOUNTS"}).json()
    assert flow["highlight"][-1] == "db/schema.sql::ACCOUNTS"
    assert c.get("/api/flow", params={"id": "legacy/INTEREST.cbl::MAIN-PARA"}).json()["nodes"]
    assert "cytoscape" in c.get("/api/export").text
    assert c.post("/api/github", json={"url": "http://x"}).status_code == 400

def test_upload_rest_and_fortran():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("s.py", "@app.get('/rates')\ndef rates(): pass\n")
        z.writestr("c.py", "def load(): get('http://h/rates')\n")
        z.writestr("m.f90", "program m\n call sub1()\nend program\nsubroutine sub1()\nend subroutine\n")
    r = c.post("/api/upload", files={"file": ("p.zip", b.getvalue())}).json()
    pairs = {(e["source"], e["target"]) for e in r["edges"]}
    assert ("c.py::load", "s.py::rates") in pairs and ("m.f90::m", "m.f90::sub1") in pairs

def test_flow_summary_doc():
    open_shop(c)
    assert len(c.get("/api/flow", params={"id": "api/orders.py::bill"}).json()["nodes"]) == 3
    assert "Billing" not in c.get("/api/summary", params={"id": "legacy/INTEREST.cbl::CALC-PARA"}).json()["answer"]
    assert c.get("/api/doc").text.startswith("# Architecture")

def test_branches():
    from app.flow import cfg
    text = "subroutine s(x)\n if (x > 0) then\n  call a\n else\n  call b\n end if\nend subroutine\n"
    r = cfg({"lang": "fortran", "name": "s", "line": 1, "end": 7}, text)
    assert {"yes", "no"} <= {e["type"] for e in r["edges"]}

def test_evidence_problems_fix():
    open_shop(c)
    e = [x for x in open_shop(c)["edges"] if x["type"] == "uses"][0]
    assert e["line"] and e["snippet"] and e["confidence"] in ("high", "medium", "low")
    probs = c.get("/api/problems", params={"compilers": False}).json()
    rules = {p["rule"] for p in probs}
    assert {"unchecked-result", "empty-catch"} <= rules
    p = next(p for p in probs if p["rule"] == "unchecked-result")
    r = c.post("/api/fix", json=p).json()
    assert r["verified"] and "check=True" in r["after"]
    assert c.post("/api/fix/accept", json={"file": p["file"], "text": r["after"]}).json()["nodes"]
    assert c.get("/api/export/mermaid").text.startswith("flowchart")

def test_more_languages_and_unreachable():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("a.js", "import x from './b'\nfunction go() { helper(); }\n")
        z.writestr("b.js", "function helper() { return 1; }\n")
        z.writestr("u.py", "def f():\n    return 1\n    print('never')\n")
    r = c.post("/api/upload", files={"file": ("p.zip", b.getvalue())}).json()
    pairs = {(e["source"], e["target"]) for e in r["edges"]}
    assert ("a.js::go", "b.js::helper") in pairs and ("a.js", "b.js") in pairs
    assert any(p["rule"] == "unreachable" for p in c.get("/api/problems", params={"compilers": False}).json())

def test_extra_features():
    open_shop(c)
    c.post("/api/baseline")
    assert c.get("/api/diff").json()["added_nodes"] == []
    v = c.post("/api/rules", json={"rules": ["api -> services"]}).json()
    assert v and v[0]["rule"] == "architecture"
    sim = c.get("/api/simulate", params={"id": "db/schema.sql::ACCOUNTS"}).json()
    assert sim["items"][0]["risk"] > 0 and "Change impact" in sim["summary"]
    assert c.get("/api/business", params={"id": "legacy/INTEREST.cbl::CALC-PARA"}).json()
    steps = c.get("/api/trace", params={"a": "api/orders.py::create_order", "b": "db/schema.sql::ACCOUNTS"}).json()
    assert [s["lang"] for s in steps][-1] == "sql" and len(steps) >= 5
    chart = c.post("/api/text-flow", json={"text": "read\nif ok\nsave\nend"}).json()
    assert "decide" in c.post("/api/flow-code", json={"chart": chart}).json()["code"]
    d = c.post("/api/drift", json={"text": 'flowchart LR\n a["create_order"] --> b["ghost"]'}).json()
    assert "ghost" in d["missing_nodes"]
    c.post("/api/rules", json={"rules": []})

def test_shared_and_jcl():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("w.py", "import os\ndef w():\n    open('out.dat','w')\n    os.getenv('RATE')\n")
        z.writestr("r.py", "import os\ndef r():\n    open('out.dat')\n    os.getenv('RATE')\n")
        z.writestr("job.jcl", "//NIGHTLY JOB\n//STEP1 EXEC PGM=PAYROLL\n")
        z.writestr("PAYROLL.cbl", "       IDENTIFICATION DIVISION.\n       PROGRAM-ID. PAYROLL.\n")
    r = c.post("/api/upload", files={"file": ("p.zip", b.getvalue())}).json()
    pairs = {(e["source"], e["target"]) for e in r["edges"]}
    assert ("w.py::w", "dataset:out.dat") in pairs and ("r.py::r", "env:RATE") in pairs
    assert ("job.jcl::STEP1", "PAYROLL.cbl::PAYROLL") in pairs

def test_nothing_is_preloaded():
    from app.main import state
    state.clear()
    assert c.get("/api/problems").status_code == 400
    assert c.get("/api/source", params={"file": "x"}).status_code == 400
