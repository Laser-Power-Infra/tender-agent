"""Bid and technical terms agents (Puja, 27-Dec-26): registered everywhere the intelligence flow looks."""
from agents.intelligence.nodes.create_checklist import AVAILABLE_AGENTS
from agents.intelligence.predefined_checklist import get_predefined_checklist
from agents.intelligence.subagents.specialized.prompts import AGENT_PROMPTS as V1_PROMPTS, SYNTHESIS_PROMPT
from agents.intelligence.subagents.specialized.schemas import AGENT_OUTPUT_MODELS, BidTermsOutput, TechnicalTermsOutput
from agents.intelligence.v2.agent import V2_AGENTS
from agents.intelligence.v2.prompts import AGENT_PROMPTS as V2_PROMPTS

NEW = ["bid_terms", "technical_terms"]


def test_registered():
    agents = [t["agent"] for t in get_predefined_checklist("non_gem")]
    for a in NEW:
        assert a in agents and a in AVAILABLE_AGENTS and a in AGENT_OUTPUT_MODELS
        assert a in V1_PROMPTS and a in SYNTHESIS_PROMPT and a in V2_AGENTS


def test_v2_prompt_formats():
    for a in NEW:
        assert "T-1" in V2_PROMPTS[a].format(reference_no="T-1")


def test_defaults_are_empty():
    b, t = BidTermsOutput(), TechnicalTermsOutput()
    assert b.price_basis == "" and b.corrigenda == [] and t.items == []


def test_emd_on_part_quantity():
    """MD, 29-Dec-26: may the EMD / BG be in proportion when only part of the quantity is quoted. Asked in both flows, empty until found."""
    assert BidTermsOutput().emd_on_part_quantity == ""
    assert "EMD on Part Quantity" in V1_PROMPTS["bid_terms"]
    for p in (SYNTHESIS_PROMPT["bid_terms"], V2_PROMPTS["bid_terms"]):
        assert "emd_on_part_quantity" in p and "Not allowed" in p
