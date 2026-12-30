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


def test_whole_pages_a_table_row_and_a_clause_over_the_page():
    pages = [("a.pdf", 5, "| Turnover of the OEM | 13357 Lakh |\nThe bidder should have supplied"), ("a.pdf", 6, "cable in each of the last three years.")]
    row = check_clauses(_row("Turnover of the OEM | 13357 Lakh", ["13357 Lakh"]), pages)["requirements"][0]
    assert (row["exact_words"], row["deciding_words"], row["page"]) == ("Turnover of the OEM 13357 Lakh", ["13357 Lakh"], 5)
    assert check_clauses(_row("bidder should have supplied cable in each of the last three years."), pages)["requirements"][0]["page"] == 5


def test_a_short_tender_is_read_in_full(monkeypatch):
    from agents.intelligence.nodes import read_in_full as r

    seen = []

    class LLM:
        def with_structured_output(self, model, method=None):
            self.model = model
            return self

        def invoke(self, messages):
            seen.append(messages)
            return self.model.model_validate(_row(WORDS)) if "requirements" in self.model.model_fields else self.model()

    monkeypatch.setattr(r, "get_llm", LLM)
    monkeypatch.setattr(r, "pages_of", lambda ref: [("a.pdf", 1, "EMD"), ("a.pdf", 6, TEXT)])
    for agent in ("qualification_requirement_finder", "emd_agent", "technical_terms", "bid_terms", "basic_details", "reverse_auction"):
        out = r.read_in_full({"reference_no": "T/1", "agent": agent, "task": {"task_id": agent, "agent": agent}})
        assert out["agent_results"][agent]["status"] == "success" and "search_tender" not in seen[-1][2][1] and "T/1" in seen[-1][2][1]
        assert "[a.pdf, page 6]" in seen[-1][1][1][0]["text"]
    assert all(m[:2] == seen[0][:2] for m in seen)  # the same start for every section, or the cache is of no use
    done = r.read_in_full({"reference_no": "T/1", "agent": AGENT, "task": {"task_id": AGENT}})
    assert done["agent_results"][AGENT]["result"]["requirements"][0]["page"] == 6
    # a long tender, one with no stored page and the document lists go to the search
    assert r.read_in_full({"reference_no": "T/1", "agent": "gem_document_agent", "task": {}}) is None
    for pages in ([], [("a.pdf", 1, "x" * (r.MAX_CHARS + 1))]):
        monkeypatch.setattr(r, "pages_of", lambda ref, p=pages: p)
        assert r.read_in_full({"reference_no": "T/1", "agent": AGENT, "task": {}}) is None


def test_table_padding_does_not_count():
    from agents.intelligence.nodes.read_in_full import compact

    assert compact("| EMD" + " " * 900 + "| 5 lakh |\n|" + "-" * 900 + "|---|\n\n\n\nend") == "| EMD | 5 lakh |\n|---|---|\n\nend"


def test_a_long_tender_gives_its_qualification_pages(monkeypatch):
    from agents.intelligence.nodes import read_in_full as r

    limit, words = r._PAGES_OF_LONG[AGENT]
    filler = "price schedule and packing " * 200
    pages = [("a.pdf", n, filler) for n in range(1, 41)]
    pages[6] = ("a.pdf", 7, "Eligibility criteria: turnover of Rs 5 crore. " + filler)
    pages[7] = ("a.pdf", 8, "(c) the plant must be in India. " + filler)
    assert [p for _, p, _ in r.pages_about(pages, limit, words)] == [7, 8]
    many = [("a.pdf", n, "similar supply, turnover " + filler) for n in range(1, 41)]
    assert 0 < sum(len(t) for _, _, t in r.pages_about(many, limit, words)) <= limit


def test_an_answer_that_does_not_fit_is_asked_again_with_the_schema(monkeypatch):
    from agents.intelligence.nodes import read_in_full as r

    class LLM:
        def with_structured_output(self, model, method=None):
            self.model, self.method = model, method
            return self

        def invoke(self, messages):
            if self.method == "json_mode":
                raise ValueError("null")
            return self.model(emdAmount="Rs 5 lakh")

    monkeypatch.setattr(r, "get_llm", LLM)
    assert r.ask(r.AGENT_OUTPUT_MODELS["emd_agent"], "q", "pages").emdAmount == "Rs 5 lakh"


def test_the_request_marks_the_documents_for_the_cache():
    from langchain_core.messages import HumanMessage
    from langchain_openai.chat_models.base import _convert_message_to_dict

    from agents.intelligence.nodes.read_in_full import compact

    block = {"type": "text", "text": "pages", "extras": {"prompt_cache_breakpoint": {"mode": "explicit"}}}
    assert _convert_message_to_dict(HumanMessage([block]))["content"] == [{"type": "text", "text": "pages", "prompt_cache_breakpoint": {"mode": "explicit"}}]
    assert compact("Terms &amp; Conditions") == "Terms & Conditions"
