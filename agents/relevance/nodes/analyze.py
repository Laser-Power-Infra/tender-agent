import json
import logging
import os
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from lib.core.config import settings
from lib.database.connection import get_session_context
from lib.database.models import AIRelevance
from lib.core.llm import get_llm
from agents.relevance.nodes.feedback import brief_of
from agents.relevance.prompts import DEFAULT, DEFAULT_CATEGORY, FEEDBACK_RULE, PROMPTS

logger = logging.getLogger(__name__)

# Tender document text the caller may send beside the brief (BOQ, item list, scope); read with it so a tender is not judged by its
# short brief alone (Puja, 27-Dec-26). Each is cut to keep the prompt small.
DOC_KEYS = ("boq", "items", "itemdescription", "item_description", "scope", "scopeofwork", "documents", "doctext", "doc_text")
DOC_CHARS = 6000


def doc_text(extra: dict[str, Any]) -> str:
    parts = [f"{k}: {str(extra[k]).strip()[:DOC_CHARS]}" for k in extra if k.replace(" ", "").lower() in DOC_KEYS and str(extra[k] or "").strip()]
    return "\n".join(parts)


class RelevanceVerdict(BaseModel):
    model_config = ConfigDict(extra="ignore")

    valid: bool = Field(description="whether the brief is a valid tender fit for the company")
    reason: str = Field(description="why the brief is or is not valid; name the human feedback when it decided the verdict")


# Second reviewer (Puja, 28-Dec-26): a second, independent AI read of the same tender. It never changes the first verdict and never hides
# or deletes a tender; it only adds a second opinion. When the two disagree the tender is flagged needs_review for a person to decide.
# Model: RELEVANCE_CHECK_MODEL when set (a different model is the better check), else the normal chat model.
CHECK_RULE = (
    "You are a second, independent reviewer. Another reviewer has already judged this tender, but you do not see that answer. "
    "Judge it yourself from the brief, the tender documents and the human feedback, by the same rules. Do not guess: when the text "
    "does not show the tender is a fit, say so."
)


def second_opinion(messages: list[tuple[str, str]], invoke=None) -> dict[str, Any] | None:
    """The second reviewer's {valid, reason}, or None when it could not answer (the first verdict then stands alone)."""
    try:
        if invoke is None:
            model = (os.environ.get("RELEVANCE_CHECK_MODEL") or "").strip()
            llm = get_llm(model) if model else get_llm()
            invoke = llm.with_structured_output(RelevanceVerdict).invoke
        sys_prompt, human = messages[0][1], messages[1][1]
        res = invoke([("system", f"{sys_prompt}\n\n{CHECK_RULE}"), ("human", human)])
        return {"valid": bool(res.valid), "reason": res.reason} if res else None
    except Exception as e:
        logger.error("relevance second reviewer failed error=%s", f"{type(e).__name__}: {e}", exc_info=True)
        return None


def with_second_opinion(verdict: dict[str, Any], second: dict[str, Any] | None) -> dict[str, Any]:
    """Pure: the verdict with the second opinion added. `valid` and `reason` (the first reviewer's) are never changed."""
    out = dict(verdict)
    out["second_opinion"] = second
    out["reviewers_agree"] = None if second is None else second["valid"] == verdict.get("valid")
    out["needs_review"] = second is not None and second["valid"] != verdict.get("valid")
    return out


def _format_hit(h: dict) -> str:
    payload = h.get("payload") or {}
    score = float(h.get("score") or 0)
    if h.get("same_tender"):
        tag = "[SAME TENDER]"
    elif score >= settings.relevance_override_score:
        tag = f"[NEAR-DUPLICATE TENDER, score {score:.2f}]"
    else:
        tag = f"[similar tender, score {score:.2f}]"
    if payload.get("brief"):  # new-format point: brief and human words stored apart
        return f"{tag}\nbrief: {payload['brief']}\nhuman feedback: {payload.get('feedback') or ''}"
    return f"{tag}\n{h.get('text') or ''}"  # old point: raw k: v chunk


def analyze(state: dict[str, Any]) -> dict[str, Any]:
    ref = (state.get("reference_no") or "").strip()
    extra = state.get("extra") or {}
    brief = brief_of(extra)
    itemcategory = (extra.get("itemcategory") or extra.get("itemCategory") or "").strip()
    hits = state.get("hits") or []

    if not brief:
        err = "tenderbrief missing in extra"
        logger.error("%s ref=%s", err, ref)
        return {"verdict": {}, "status": "failed", "error": err}

    feedback_text = "\n\n".join(_format_hit(h) for h in hits if h.get("text")) or "(no human feedback found)"
    logger.info(
        "analyze ref=%s feedback_hits=%s feedback_text=%r",
        ref, len(hits), feedback_text[:500],
    )

    tenderamount = str(state.get("tender_amount") or "").strip()
    company = str(state.get("company") or "").lower()
    category = str(state.get("category") or extra.get("category") or DEFAULT_CATEGORY.get(company) or "").strip().lower()
    prompt_key = f"{company}_{category}"
    system_prompt = (PROMPTS.get(prompt_key) or "").strip()
    if not system_prompt:
        logger.warning("no prompt for key=%s, falling back to default", prompt_key)
        system_prompt = DEFAULT
    system_prompt = f"{system_prompt}\n\n{FEEDBACK_RULE}"

    try:
        llm = get_llm()
        structured = llm.with_structured_output(RelevanceVerdict)
        messages = [
            ("system", system_prompt),
            ("human", f"item category: {itemcategory or 'unspecified'}\ntender amount: {tenderamount or 'unspecified'}\nbrief: {brief}"
             + (f"\n\ntender documents:\n{docs}" if (docs := doc_text(extra)) else "")
             + f"\n\nhuman feedback:\n{feedback_text}"),
        ]
        result = structured.invoke(messages)
        if not result:
            raise ValueError("empty structured output")
        verdict = with_second_opinion({"valid": result.valid, "reason": result.reason, "category": category}, second_opinion(messages))
        logger.info("analyze ref=%s valid=%s second=%s needs_review=%s", ref, result.valid, (verdict["second_opinion"] or {}).get("valid"), verdict["needs_review"])
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        logger.error("analyze failed ref=%s error=%s", ref, err, exc_info=True)
        return {"verdict": {}, "status": "failed", "error": err}

    # persist — ponytail: row stores verdict json + reason; a db failure fails the job (analysis is the point)
    try:
        with get_session_context() as session:
            session.add(
                AIRelevance(
                    reference_no=ref,
                    company=state.get("company"),
                    brief=brief,
                    ai_answer=json.dumps(verdict),
                    ai_reason=result.reason,
                )
            )
            session.commit()
        logger.info("ai_relevance row saved ref=%s", ref)
    except Exception as e:
        err = f"ai_relevance db save failed: {type(e).__name__}: {e}"
        logger.error(err, exc_info=True)
        return {"verdict": verdict, "status": "failed", "error": err}

    return {"verdict": verdict, "status": "analyzed", "error": None}