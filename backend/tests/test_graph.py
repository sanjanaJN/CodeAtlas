from pathlib import Path
from app import graph

def test_chain_crosses_languages():
    g, _, errors = graph.build(Path(__file__).parent / "fixtures/shop")
    assert not errors
    r = graph.impact(g, "legacy/INTEREST.cbl::INTEREST")
    assert "services/Billing.java::charge" in r["upstream"]
    assert "api/orders.py::create_order" in r["upstream"]
    assert "db/schema.sql::ACCOUNTS" in r["downstream"]


def _build(tmp_path, files):
    for name, text in files.items():
        p = tmp_path / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
    g, _, errors = graph.build(tmp_path)
    assert not errors
    return g, {(a, b): d for a, b, d in g.edges(data=True) if d["type"] != "contains"}

def test_method_goes_to_the_class_of_the_object(tmp_path):
    g, e = _build(tmp_path, {
        "users.py": "class UserService:\n    def find(self, i): return i\n",
        "orders.py": "from users import UserService\nclass OrderService:\n    def create(self):\n        svc = UserService()\n        return svc.find(1)\n    def find(self, i): return i\n"})
    assert e[("orders.py::create", "users.py::find")]["confidence"] == "high"
    assert ("orders.py::create", "orders.py::find") not in e          # not its own class's find

def test_library_calls_do_not_link_to_project_functions(tmp_path):
    g, e = _build(tmp_path, {"db.py": "def get(k): return k\n", "cfg.py": "import os\ndef mode():\n    return os.environ.get('M')\n"})
    assert not any(a == "cfg.py::mode" and b == "db.py::get" for a, b in e)

def test_import_decides_which_function_is_meant(tmp_path):
    g, e = _build(tmp_path, {"app/db.py": "def save(x): return x\n", "web/main.js": "function save(f) { return 1; }\n",
                             "app/svc.py": "from app.db import save\ndef go():\n    save(1)\n"})
    assert e[("app/svc.py::go", "app/db.py::save")]["confidence"] == "high"
    assert ("app/svc.py::go", "web/main.js::save") not in e           # a Python call never reaches JavaScript
    assert e[("app/svc.py", "app/db.py")]["type"] == "includes"

def test_same_method_name_in_two_classes_in_one_file(tmp_path):
    g, e = _build(tmp_path, {"a.py": "class Repo:\n    def save(self): pass\nclass Cache:\n    def save(self): pass\nclass S:\n    def __init__(self):\n        self.repo = Repo()\n        self.cache = Cache()\n    def go(self):\n        self.repo.save()\n        self.cache.save()\n"})
    assert len([1 for (a, b) in e if a == "a.py::go"]) == 2          # two different save methods, not one merged box
