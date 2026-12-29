"""Puja, 29-Dec-26: works tenders were judged by the cable/conductor rules. The category step runs before analysis again."""
from agents.relevance.graph import build_relevance_graph
from agents.relevance.nodes import category as cat


def test_graph_runs_category_before_analysis():
    g = build_relevance_graph().get_graph()
    assert "category" in g.nodes
    edges = {(e.source, e.target) for e in g.edges}
    assert ("search", "category") in edges and ("category", "analysis") in edges
    assert ("search", "analysis") not in edges


def test_works_tender_sent_as_cable_gets_its_own_category(monkeypatch):
    monkeypatch.setattr(cat, "_feedback_hits", lambda *a, **k: [])
    state = {"company": "laser", "category": "cables_conductors", "reference_no": "T1",
             "extra": {"tenderbrief": "SITC of 33 kV underground cable in distribution network"}}
    assert cat.categorise(state) == {"category": "power_distribution"}
    state["extra"] = {"tenderbrief": "Supply of 1.1 kV XLPE armoured cable"}
    assert cat.categorise(state) == {"category": "cables_conductors"}
