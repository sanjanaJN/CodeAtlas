"""Accuracy against hand-checked dependency edges. Run with -s to print precision and recall."""
import json
from pathlib import Path
from app import graph

def score(project, golden):
    g, _, _ = graph.build(project)
    found = {(a, b) for a, b, d in g.edges(data=True) if d["type"] not in ("contains", "possible", "cochange")
             and g.nodes[b]["kind"] not in ("dataset", "env", "config")}
    truth = {tuple(e) for e in json.loads(Path(golden).read_text())["edges"]}
    tp = len(found & truth)
    return tp / max(len(found), 1), tp / len(truth), found ^ truth

def test_shop_precision_recall():
    root = Path(__file__).parents[2]
    p, r, diff = score(Path(__file__).parent / "fixtures/shop", Path(__file__).parent / "golden/shop.json")
    print(f"\nshop sample: precision {p:.2f}, recall {r:.2f}, mismatches {sorted(diff)}")
    assert p >= 0.9 and r >= 0.9, diff
