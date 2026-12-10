from pathlib import Path
from app import graph

def test_chain_crosses_languages():
    g, _, errors = graph.build(Path(__file__).parents[2] / "samples/shop")
    assert not errors
    r = graph.impact(g, "legacy/INTEREST.cbl::INTEREST")
    assert "services/Billing.java::charge" in r["upstream"]
    assert "api/orders.py::create_order" in r["upstream"]
    assert "db/schema.sql::ACCOUNTS" in r["downstream"]
