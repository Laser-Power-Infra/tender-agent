"""Exact words of each qualification requirement: kept only when the document has them."""
from agents.intelligence.subagents.specialized.clauses import check_clauses, chunks_of
from agents.intelligence.subagents.specialized.nodes.synthesize import _build_context
from agents.intelligence.subagents.specialized.schemas import QualificationRequirementOutput

AGENT = "qualification_requirement_finder"
TEXT = "5. Past Performance: The bidder should have supplied same or  similar Category\nProducts for 70% of bid quantity, in at least one of the last three Financial years."
WORDS = "should have supplied same or similar Category Products for 70% of bid quantity"


def _hit(text, page):
    return {"document": "", "query": "Technical Requirement", "hit": {"text": text, "payload": {"document_name": "bid [1], final.pdf", "page_no": page}}}


def _row(words, deciding=()):
    return {"requirements": [{"requirement": "70% in one year", "exact_words": words, "deciding_words": list(deciding), "source_file": "x", "page": 99}]}


def test_v1_quote_gets_the_page_of_its_chunk():
    context = _build_context(AGENT, [_hit("Turnover of Rs 16.70 crore is needed", 3), _hit(TEXT, 6)])
    row = check_clauses(_row(WORDS, ["70% of bid quantity", "not in it"]), context)["requirements"][0]
    assert row["exact_words"] == WORDS and row["page"] == 6 and row["source_file"].endswith("final.pdf")
    assert row["deciding_words"] == ["70% of bid quantity"]


def test_v2_blocks():
    tool = f"[a.pdf, page 2, id 7]\nEMD Rs 5 lakh\n---\n[b.pdf, page 6]\n{TEXT}"
    assert [(f, p) for f, p, _ in chunks_of(tool)] == [("a.pdf", 2), ("b.pdf", 6)]
    assert check_clauses(_row(WORDS), tool)["requirements"][0]["page"] == 6


def test_a_quote_not_in_the_document_is_emptied():
    context = _build_context(AGENT, [_hit(TEXT, 6)])
    for words in ("should have supplied 80% of bid quantity in every year", "", "70%"):
        row = check_clauses(_row(words, ["80%"]), context)["requirements"][0]
        assert (row["requirement"], row["exact_words"], row["deciding_words"], row["page"]) == ("70% in one year", "", [], 0)


def test_other_sections_and_old_results_untouched():
    assert check_clauses({"emdAmount": "5"}, "") == {"emdAmount": "5"}
    assert QualificationRequirementOutput().requirements == []


def test_the_section_sees_whole_chunks():
    long = "word " * 220
    assert len(_build_context(AGENT, [_hit(long, i) for i in range(5)])) > 5 * 1000
    assert _build_context("emd_agent", [_hit(long, i) for i in range(5)]).count("page:") == 2
