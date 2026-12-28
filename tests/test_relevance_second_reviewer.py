# Second AI reviewer on tender relevance (Puja, 28-Dec-26): adds an opinion, flags disagreement, never changes the first verdict.
from types import SimpleNamespace

from agents.relevance.nodes.analyze import CHECK_RULE, second_opinion, with_second_opinion

FIRST = {"valid": True, "reason": "ACSR conductor supply", "category": "cables_conductors"}
MSGS = [("system", "rules"), ("human", "brief: ACSR Dog 100 km")]


def test_agreement_is_not_flagged():
    v = with_second_opinion(FIRST, {"valid": True, "reason": "conductor"})
    assert v["valid"] is True and v["reason"] == FIRST["reason"]
    assert v["reviewers_agree"] is True and v["needs_review"] is False


def test_disagreement_is_flagged_and_first_verdict_kept():
    v = with_second_opinion(FIRST, {"valid": False, "reason": "civil works only"})
    assert v["valid"] is True and v["reason"] == FIRST["reason"] and v["category"] == "cables_conductors"
    assert v["second_opinion"] == {"valid": False, "reason": "civil works only"}
    assert v["reviewers_agree"] is False and v["needs_review"] is True


def test_no_second_answer_leaves_first_alone():
    v = with_second_opinion(FIRST, None)
    assert v["valid"] is True and v["second_opinion"] is None and v["reviewers_agree"] is None and v["needs_review"] is False


def test_second_reviewer_reads_independently():
    seen = {}

    def invoke(msgs):
        seen["msgs"] = msgs
        return SimpleNamespace(valid=False, reason="not a cable tender")

    assert second_opinion(MSGS, invoke) == {"valid": False, "reason": "not a cable tender"}
    assert CHECK_RULE in seen["msgs"][0][1] and seen["msgs"][1][1] == MSGS[1][1]


def test_second_reviewer_failure_is_not_fatal():
    def boom(_):
        raise RuntimeError("api down")

    assert second_opinion(MSGS, boom) is None
