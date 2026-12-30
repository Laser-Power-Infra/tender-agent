"""Runs in the trial container: reads the newest GeM bid in full and prints counts only (this repository's logs are public).

No queue, no webhook: nothing is saved.
"""
import logging
import re

from sqlmodel import Session, select

from agents.intelligence.nodes import read_in_full as r
from lib.core.config import settings
from lib.database.connection import engine
from lib.database.models import Document

logging.disable(logging.CRITICAL)
with Session(engine) as s:
    doc = s.exec(select(Document).where(Document.reference_no.like("GEM/%")).order_by(Document.id.desc())).first()
    ref, total = doc.reference_no, doc.total_pages
pages = r.pages_of(ref)
print("version", settings.intelligence_version, "| pages in the file", total, "| pages stored", [p for _, p, _ in pages])
print("chars per page", [len(t) for _, _, t in pages], "| all", sum(len(t) for _, _, t in pages), "| limit", r.MAX_CHARS)
for agent in ("qualification_requirement_finder", "emd_agent", "technical_terms", "basic_details"):
    try:
        out = r.read_in_full({"reference_no": ref, "agent": agent, "task": {"task_id": agent, "agent": agent}})
    except Exception as e:
        print(agent, "error", type(e).__name__)
        continue
    if not out:
        print(agent, "not read in full")
        continue
    res = out["agent_results"][agent]["result"]
    rows = res.get("requirements") or res.get("items") or []
    print(agent, "| filled fields", sum(1 for v in res.values() if v), "of", len(res), "| rows", len(rows),
          "| kept with a page", sum(1 for x in rows if x.get("page")), "| rows with exact words", sum(1 for x in rows if x.get("exact_words")),
          "| schedules in EMD", len(re.findall(r"schedule", res.get("emdAmount", ""), re.I)), "| total in EMD", "total" in res.get("emdAmount", "").lower())
