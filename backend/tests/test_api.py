import io, zipfile
from fastapi.testclient import TestClient
from app.main import app

c = TestClient(app)

def test_features():
    assert c.get("/api/sample").json()["errors"] == []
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
    c.get("/api/sample")
    assert len(c.get("/api/flow", params={"id": "api/orders.py::bill"}).json()["nodes"]) == 3
    assert "Billing" not in c.get("/api/summary", params={"id": "legacy/INTEREST.cbl::CALC-PARA"}).json()["answer"]
    assert c.get("/api/doc").text.startswith("# Architecture")

def test_branches():
    from app.flow import cfg
    text = "subroutine s(x)\n if (x > 0) then\n  call a\n else\n  call b\n end if\nend subroutine\n"
    r = cfg({"lang": "fortran", "name": "s", "line": 1, "end": 7}, text)
    assert {"yes", "no"} <= {e["type"] for e in r["edges"]}
