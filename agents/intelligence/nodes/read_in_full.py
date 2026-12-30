"""A tender is read in full: each section gets every page instead of the best search hits.

Search showed a GeM bid's section only some of its pages, so a figure in a table (one schedule's EMD, the manufacturer's turnover)
went missing. The pages stand first in the request and are the same for every section, so only the first section pays for them in full.
Of a very long tender, the qualification section gets the pages that speak of qualification, whole; the other sections keep
the search.
"""
import html
import json
import logging
import re

from agents.intelligence.subagents.specialized.clauses import check_clauses
from agents.intelligence.subagents.specialized.schemas import AGENT_OUTPUT_MODELS
from agents.intelligence.v2.prompts import AGENT_PROMPTS
from lib.core.llm import get_llm

logger = logging.getLogger(__name__)

# about 50k tokens; the sections after the first read them from the cache
MAX_CHARS = 200000
_SOURCE_TEXT_CHARS = 500

# A longer tender: how much of it a section may read, and the words that make a page worth reading (weight, pattern)
_PAGES_OF_LONG = {
    "qualification_requirement_finder": (120000, [
        (5, r"qualif(?:ying|ication)|eligib|pre-?qualif|\bQR\b|\bPQR\b"),
        (4, r"turn ?over|net ?worth|solvency|working capital|liquid assets"),
        (4, r"similar (?:work|supply|suppl|nature|item|material|product|type|cable|conductor|goods)|past (?:experience|performance|suppl)"),
        (2, r"experience|performance certificate|end[- ]user|previous(?:ly)? suppl|executed (?:order|contract)"),
        (2, r"type test|test report|\bCPRI\b|\bERDA\b|\bNABL\b"),
        (2, r"\bBIS\b|\bISI\b|\bISO\b|licen[cs]e"),
        (2, r"black-?list|debar|banned|land border|joint venture|consortium"),
        (1, r"documents? (?:required|to be (?:submitted|uploaded|furnished))|registration certificate|manufacturer"),
    ]),
}

_RULES = """
How to work:
- You are given {given}, as "[file, page N]" blocks. Read them all to the end: tables, conditions
  in small print, and the buyer's added terms.
- A tender may have several schedules or items. When a value is set per schedule or item, give every one of them, none left out;
  for an amount also give the total.
- A value may stand in a table far from its heading, and a table may go on over the page. When a page says that a condition applies,
  look for its figure on the other pages before you leave it out.
- Leave a field empty when the tender does not state it. Never fill a typical tender default.
- evidence: from the page that answered the most fields. output is a paraphrase under 25 words, found_document is the file name in
  the block header, pageNo is its page.
"""

_EXTRA = {
    "qualification_requirement_finder": """- requirements: list every condition a bidder is checked on, each as its own entry: each turnover figure (the bidder's and the
  manufacturer's or OEM's are two entries), each past supply or experience condition with its quantity or percentage and its period,
  each certificate, licence, test report or document that must be shown. Keep "in any one year" and "in each year" apart: they are
  different requirements. Say in requirement the figure, the period and who it applies to.
- Leave out what is no test of the bidder: EMD, performance guarantee, delivery, payment, price, reverse auction, purchase
  preference, how to upload or who evaluates. Relaxations, explanations and definitions belong to the requirement they concern,
  not in an entry of their own. State the same requirement once, from its most complete sentence.
- Also list what gets a bidder or its offer rejected although every document is there: defaults, late or short supplies on earlier
  contracts, blacklisting, dues, and the least share of the items or quantity that must be quoted. These often stand far from the
  eligibility clause, among the general conditions. Also who may not quote, such as dealers or business associates.
- exact_words is copied letter for letter, spelling mistakes included. For a table row copy the label and its value.
""",
    "technical_terms": "- items: one entry for every schedule or BOQ line. Take the size from its own description; if no size is stated, say so.\n",
    "emd_agent": "- emdAmount: the EMD of every schedule in order, then the total of all schedules, e.g. \"Schedule 1: Rs 1,00,000; Schedule 2: ...; total Rs ...\".\n",
}


def compact(text: str) -> str:
    """The page without the padding of its tables: docling fills every cell with spaces to the widest one, many times the text itself."""
    text = re.sub(r"[ \t\u00a0]{2,}", " ", html.unescape(text))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"-{4,}", "---", text)).strip()


def pages_of(reference_no: str) -> list[tuple[str, int, str]]:
    """(file, page, markdown) of the tender's documents as last read; a file read twice counts once."""
    from sqlmodel import Session, select

    from lib.database.connection import engine
    from lib.database.models import Document, DocumentPage

    with Session(engine) as session:
        docs = session.exec(select(Document).where(Document.reference_no == reference_no).order_by(Document.id)).all()
        latest = {d.document_name or d.document_id: d.document_id for d in docs}
        names = {document_id: name for name, document_id in latest.items()}
        rows = session.exec(
            select(DocumentPage).where(DocumentPage.document_id.in_(list(names))).order_by(DocumentPage.document_id, DocumentPage.page_no)
        ).all()
        return [(names[r.document_id], r.page_no, compact(r.markdown or r.text)) for r in rows if (r.markdown or r.text or "").strip()]


def pages_about(pages: list[tuple[str, int, str]], limit: int, words: list[tuple[int, str]]) -> list[tuple[str, int, str]]:
    """The pages that say most about a section, up to limit characters, in the order of the document. The page after a strong one counts
    too: a list of conditions often goes on without repeating the heading."""
    own = [sum(weight for weight, pattern in words if re.search(pattern, text, re.I)) for _, _, text in pages]
    score = [s + (own[i - 1] // 3 if i and pages[i - 1][0] == pages[i][0] else 0) for i, s in enumerate(own)]
    kept, size = [], 0
    for i in sorted(range(len(pages)), key=lambda i: (-score[i], i)):
        if score[i] and size + len(pages[i][2]) <= limit:
            kept.append(i)
            size += len(pages[i][2])
    return [pages[i] for i in sorted(kept)]


def ask(OutputModel, instructions: str, context: str):
    """The section's answer. The documents come first and are marked for the cache, and the form of the answer stands in the last message:
    given as a schema it would come before the documents and every section would pay for them anew. An answer that does not fit the form,
    or a refused request, is asked again with the schema."""
    documents = {"type": "text", "text": context, "extras": {"prompt_cache_breakpoint": {"mode": "explicit"}}}
    form = json.dumps(OutputModel.model_json_schema(), ensure_ascii=False)
    try:
        out = get_llm().with_structured_output(OutputModel, method="json_mode").invoke([
            ("system", "You read the documents of one tender and answer the question that follows them, from the documents alone."),
            ("human", [documents]),
            ("human", f"{instructions}\nAnswer with one JSON object that fits this JSON schema, never with null:\n{form}"),
        ])
        if out:
            return out
    except Exception as e:
        logger.warning("read_in_full json answer failed, asking with the schema: %s: %s", type(e).__name__, str(e)[:300])
    return get_llm().with_structured_output(OutputModel).invoke([("system", instructions), ("human", context)])


def read_in_full(state: dict) -> dict | None:
    """The finished task, or None when the tender is long or not stored, the section has no such prompt, or the reading failed:
    then the search does it as before."""
    task = state.get("task") or {}
    agent = (state.get("agent") or task.get("agent") or "").strip()
    reference_no = (state.get("reference_no") or "").strip()
    task_id = task.get("task_id")
    if agent not in AGENT_PROMPTS or not reference_no:
        return None
    try:
        pages = pages_of(reference_no)
        size = sum(len(text) for _, _, text in pages)
        given = "every page of this tender's documents"
        if size > MAX_CHARS and agent in _PAGES_OF_LONG:
            pages = pages_about(pages, *_PAGES_OF_LONG[agent])
            given = "the pages of this tender's documents that bear on this section, whole; page numbers left out are other matters"
        elif size > MAX_CHARS:
            pages = []
        if not pages:
            logger.info("read_in_full no agent=%s ref=%s pages=%s chars=%s", agent, reference_no, len(pages), size)
            return None
        fields = AGENT_PROMPTS[agent].split("\nHow to work:")[0].format(reference_no=reference_no)
        context = "\n\n".join(f"[{file}, page {page}]\n{text}" for file, page, text in pages)
        out = ask(AGENT_OUTPUT_MODELS[agent], fields + "\n" + _RULES.replace("{given}", given) + _EXTRA.get(agent, ""), context)
        if not out:
            return None
        result = check_clauses(out.model_dump(), pages)
    except Exception as e:
        logger.error("read_in_full failed, using the search agent=%s ref=%s error=%s: %s", agent, reference_no, type(e).__name__, e, exc_info=True)
        return None
    sources = [
        {"chunk_id": None, "document": "", "text": text[:_SOURCE_TEXT_CHARS], "score": None, "source_file": file, "page": page}
        for file, page, text in pages
    ]
    logger.info("read_in_full done agent=%s ref=%s pages=%s chars=%s", agent, reference_no, len(pages), size)
    return {
        "checklist": [{**task, "status": "success", "error": None}],
        "agent_results": {task_id or agent: {"task_id": task_id, "agent": agent, "status": "success", "result": result, "sources": sources, "error": None}},
        "errors": [],
    }
