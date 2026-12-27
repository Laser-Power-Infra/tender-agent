# Cable/conductor relevance rule of 27 Dec 2026 (Puja): naming an eligible product is enough, "supply" need not appear; tender document
# text sent beside the brief is read too.
import agents.relevance.nodes.category as ca
from agents.relevance.nodes.analyze import doc_text
from agents.relevance.prompts import CABLE_CONDUCTOR


def test_prompt_takes_a_named_product_without_supply():
    assert "even if the words \"supply\"" in CABLE_CONDUCTOR
    assert "Quantity does not decide relevance" in CABLE_CONDUCTOR
    assert "Optical Fibre Cables" in CABLE_CONDUCTOR  # exclusions kept


def test_product_only_briefs_go_to_the_cable_prompt():
    assert ca.decide("acsr dog conductor 1200 km") == "cables_conductors"
    assert ca.decide("al59 conductor for 33 kv line - 500 km") == "cables_conductors"
    assert ca.decide("htls conductor") == "cables_conductors"


def test_document_text_is_read_and_cut():
    assert doc_text({"tenderbrief": "x", "BOQ": "ACSR Dog 100 km"}) == "BOQ: ACSR Dog 100 km"
    assert len(doc_text({"items": "a" * 9000})) == len("items: ") + 6000
    assert doc_text({"tenderbrief": "x"}) == ""
