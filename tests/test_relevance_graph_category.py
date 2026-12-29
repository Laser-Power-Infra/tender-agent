"""Puja, 29-Dec-26: works tenders were judged by the cable/conductor rules. The category step runs before analysis again."""
from agents.relevance.graph import build_relevance_graph
from agents.relevance.nodes import category as cat


def test_graph_runs_category_before_analysis():
    g = build_relevance_graph().get_graph()
    assert "category" in g.nodes
    edges = {(e.source, e.target) for e in g.edges}
    assert ("__start__", "category") in edges and ("category", "search") in edges and ("search", "analysis") in edges


def test_works_tender_sent_as_cable_gets_its_own_category(monkeypatch):
    monkeypatch.setattr(cat, "_feedback_hits", lambda *a, **k: [])
    state = {"company": "laser", "category": "cables_conductors", "reference_no": "T1",
             "extra": {"tenderbrief": "SITC of 33 kV underground cable in distribution network"}}
    assert cat.categorise(state) == {"category": "power_distribution"}
    state["extra"] = {"tenderbrief": "Supply of 1.1 kV XLPE armoured cable"}
    assert cat.categorise(state) == {"category": "cables_conductors"}


def test_feedback_counts_only_inside_its_category():
    from agents.relevance.nodes.search import in_category
    assert in_category({"category": "cables_conductors"}, "cable_conductor")
    assert not in_category({"category": "solar"}, "cables_conductors")
    # older feedback without a stored category is placed by its brief
    assert in_category({"brief": "Supply of ACSR Zebra conductor"}, "cables_conductors", "laser")
    assert not in_category({"brief": "EPC of 5 MW ground mounted solar plant"}, "cables_conductors", "laser")
    assert not in_category({"brief": "construction of community hall"}, "solar", "laser")
    # GMD has only the valve category: its older feedback stays valve feedback
    assert in_category({"brief": "supply of sluice valves for water supply scheme"}, "valve", "gmd")


def test_feedback_category_of_a_works_tender_sent_as_cable():
    assert cat.feedback_category("SITC of 132 kV line", "cables_conductors") == "power_transmission"
    assert cat.feedback_category("construction works of boundary wall", "cables_conductors") is None
    assert cat.feedback_category("misc stores", "cables_conductors") == "cables_conductors"
