"""LLM extraction of type, dates, party reference, issuer and items from each unique certificate file.

The raw file goes to the model as-is (not the docling markdown): the certificate layout
carries the dates and the reference number, and re-rendering it as text can lose them.
PDFs go as a file; JPG / PNG / WEBP / GIF go as an image, so the model reads scans and photos
(OCR by the model); TIFF / BMP are turned into a PDF first (one page per frame).

One file may hold several certificates (Puja, 28-Dec-26): the model lists each one with its
page range, so the dashboard can cut the file into one row per certificate. Each certificate is
typed PERFORMANCE or COMPLETION from its own title/wording (null when unclear). A single
certificate keeps the old shape. One file, one call; any per-file failure degrades to nulls
so the job never dies here.

Double AI validation (Puja, 28-Dec-26): a second, independent call (another prompt, and the
model in PERF_CERT_CHECK_MODEL when set) re-reads the same file without seeing the first answer.
Each field where both reads agree is validated; any disagreement keeps both values and marks
the certificate needs_review. Nothing is silently picked: the first read's value is kept only
as the proposal, beside the second read's value. A different count of certificates puts every
entry of that file in needs_review.
"""

import base64
import io
import logging
import os
import re
from pathlib import Path
from typing import Literal

from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from lib.core.llm import get_llm

logger = logging.getLogger(__name__)

PROMPT = (
    "Read the attached certificate file. It may hold ONE certificate or SEVERAL certificates "
    "(different letters, each with its own letterhead/reference/date/signature); a single certificate can run over "
    "more than one page. Return one entry per certificate, in page order, with exactly these fields:\n"
    "- page_from, page_to: the first and last page (1-based) of that certificate in the file; for an image file use 1\n"
    "- certificate_type: PERFORMANCE if the document itself is a performance / satisfactory performance certificate; "
    "COMPLETION if it is a completion / supply completion / work completion certificate; null if its own title and "
    "wording do not say which\n"
    "- issuing_date: the date the certificate was issued\n"
    "- signing_date: the date it was signed\n"
    "- party_reference_no: the party/vendor reference number (e.g. LC/WBSEDCL/... or a PO/reference no)\n"
    "- party_name: the organisation that issued the certificate (letterhead or signatory's organisation)\n"
    "- utility_or_client: UTILITY if that organisation is a government department, state electricity board, "
    "discom/transco/genco, PSU, railways, municipal or other public body; CLIENT if it is a private company or contractor\n"
    "- letter_no: the certificate's own letter / reference number printed on it (not the PO number)\n"
    "- performance_period: the period of satisfactory performance it states, as written (e.g. '2 years', "
    "'01.04.2019 to 31.03.2024')\n"
    "- order_no, order_date, order_value: the purchase order / LOA it refers to, its date and value as written\n"
    "- items: each supplied item description exactly as written in the certificate\n"
    "- item_lines: for each item, description, quantity and unit as written (quantity null if not stated)\n"
    "Pages that only continue the previous certificate (annexure, item list, second page) belong to it, not a new entry. "
    "Return null for any field that is not present in the document. Never guess or infer a value."
)

CHECK_PROMPT = (
    "You are checking a certificate file independently. Read every page yourself. For each separate certificate "
    "letter in the file (own letterhead, date and signature; continuation pages and annexures belong to the letter "
    "before them), give its first and last page (1-based; 1 for an image) and copy exactly what is printed: type "
    "(PERFORMANCE for a performance or satisfactory-performance certificate, COMPLETION for a completion certificate, "
    "else null), issue date, signing date, the vendor/party reference or PO number, the issuing organisation, whether "
    "that organisation is a public UTILITY (department, board, discom, PSU, railways, municipal body) or a private "
    "CLIENT, the certificate's own letter number, the performance period stated, the order number, date and value, "
    "and every item with its quantity and unit. Use null when something is not printed. Do not guess."
)

IMAGE_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}
TO_PDF = {".tif", ".tiff", ".bmp"}


class ItemLine(BaseModel):
    description: str | None = None
    quantity: str | None = None
    unit: str | None = None


class CertDetails(BaseModel):
    certificate_type: Literal["PERFORMANCE", "COMPLETION"] | None = None
    issuing_date: str | None = None
    signing_date: str | None = None
    party_reference_no: str | None = None
    party_name: str | None = None
    utility_or_client: Literal["UTILITY", "CLIENT"] | None = None
    letter_no: str | None = None
    performance_period: str | None = None
    order_no: str | None = None
    order_date: str | None = None
    order_value: str | None = None
    items: list[str] = []
    item_lines: list[ItemLine] = []


class CertPart(CertDetails):
    page_from: int | None = None
    page_to: int | None = None


class CertList(BaseModel):
    certificates: list[CertPart] = []


def _empty(uf: dict) -> dict:
    return {
        "certificate_id": uf.get("certificate_id"),
        "sha256": uf.get("sha256"),
        "certificate_type": None,
        "issuing_date": None,
        "signing_date": None,
        "party_reference_no": None,
        "party_name": None,
        "utility_or_client": None,
        "letter_no": None,
        "performance_period": None,
        "order_no": None,
        "order_date": None,
        "order_value": None,
        "items": [],
        "item_lines": [],
        "validation": {"status": "needs_review", "disagreements": {}, "note": "not read"},
    }


def _kind(path: Path, data: bytes) -> str:
    """pdf | image | to_pdf, by magic bytes first, then extension."""
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[:4] == b"GIF8" or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        return "image"
    if data[:4] in (b"II*\x00", b"MM\x00*") or data[:2] == b"BM":
        return "to_pdf"
    ext = path.suffix.lower()
    return "image" if ext in IMAGE_MIME else "to_pdf" if ext in TO_PDF else "pdf"


def _image_mime(data: bytes, path: Path) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"GIF8":
        return "image/gif"
    if data[:4] == b"RIFF":
        return "image/webp"
    return IMAGE_MIME.get(path.suffix.lower(), "image/jpeg")


def _frames_to_pdf(data: bytes) -> bytes:
    """A TIFF/BMP (multi-frame too) as a PDF, one page per frame, so page ranges still mean frames."""
    from PIL import Image, ImageSequence

    img = Image.open(io.BytesIO(data))
    frames = [f.convert("RGB") for f in ImageSequence.Iterator(img)]
    out = io.BytesIO()
    frames[0].save(out, format="PDF", save_all=True, append_images=frames[1:])
    return out.getvalue()


def _content(uf: dict, prompt: str = PROMPT) -> list[dict]:
    path = Path(uf["file_path"])
    data = path.read_bytes()
    kind = _kind(path, data)
    name = uf.get("file_name") or path.name
    if kind == "image":
        return [{"type": "text", "text": prompt}, {"type": "image", "base64": base64.b64encode(data).decode(), "mime_type": _image_mime(data, path)}]
    if kind == "to_pdf":
        data, name = _frames_to_pdf(data), f"{Path(name).stem}.pdf"
    return [{"type": "text", "text": prompt}, {"type": "file", "base64": base64.b64encode(data).decode(), "mime_type": "application/pdf", "filename": name}]


def _fill(entry: dict, c: CertDetails) -> dict:
    entry["certificate_type"] = c.certificate_type
    entry["issuing_date"] = c.issuing_date
    entry["signing_date"] = c.signing_date
    entry["party_reference_no"] = c.party_reference_no
    entry["party_name"] = c.party_name
    entry["utility_or_client"] = c.utility_or_client
    entry["letter_no"] = c.letter_no
    entry["performance_period"] = c.performance_period
    entry["order_no"] = c.order_no
    entry["order_date"] = c.order_date
    entry["order_value"] = c.order_value
    entry["items"] = c.items
    entry["item_lines"] = [l.model_dump() for l in c.item_lines]
    return entry


CHECKED = ("certificate_type", "issuing_date", "signing_date", "party_reference_no", "party_name", "utility_or_client",
           "letter_no", "performance_period", "order_no", "order_date", "order_value", "page_from", "page_to")


def _norm(v) -> str:
    """Compare as printed text: case, spaces and punctuation do not count; dates compare by their digits."""
    if v is None:
        return ""
    s = str(v).strip().lower()
    return re.sub(r"[^0-9a-z]", "", s)


def _items_key(c: CertDetails) -> list[str]:
    return sorted(_norm(i) for i in c.items if _norm(i))


def validate(first: list[CertPart], second: list[CertPart] | None) -> list[dict]:
    """One validation record per first-read certificate. Agreement on every checked field and on the items
    = validated; else needs_review with both values per field."""
    if second is None:
        return [{"status": "needs_review", "disagreements": {}, "note": "second check failed"} for _ in first]
    if len(second) != len(first):
        note = f"first read found {len(first)} certificate(s), second read {len(second)}"
        return [{"status": "needs_review", "disagreements": {}, "note": note} for _ in first]
    out = []
    for a, b in zip(first, second):
        diff = {}
        for f in CHECKED:
            va, vb = getattr(a, f), getattr(b, f)
            if f == "page_to":
                va, vb = va or a.page_from, vb or b.page_from
            if _norm(va) != _norm(vb):
                diff[f] = {"first": va, "second": vb}
        if _items_key(a) != _items_key(b):
            diff["items"] = {"first": a.items, "second": b.items}
        out.append({"status": "validated" if not diff else "needs_review", "disagreements": diff, "note": None})
    return out


def entries_for(uf: dict, certs: list[CertPart], checks: list[dict] | None = None) -> list[dict]:
    """One entry per certificate. A single certificate keeps the old shape (plus its pages); several get
    part / parts_total / page_from / page_to so the dashboard can cut the file. Same certificate_id on all."""
    if not certs:
        return [_empty(uf)]
    if len(certs) == 1:
        e = _fill(_empty(uf), certs[0])
        if checks:
            e["validation"] = checks[0]
        if certs[0].page_from:
            e["page_from"], e["page_to"] = certs[0].page_from, certs[0].page_to or certs[0].page_from
        return [e]
    out = []
    for i, c in enumerate(certs, start=1):
        e = _fill(_empty(uf), c)
        if checks:
            e["validation"] = checks[i - 1]
        e.update({"part": i, "parts_total": len(certs), "page_from": c.page_from, "page_to": c.page_to or c.page_from})
        out.append(e)
    return out


def details(state: dict) -> dict:
    """LangGraph node: one LLM call per unique file, extracting each certificate's fields."""
    ref = (state.get("job_id") or "").strip() or None
    unique_files = state.get("unique_files") or []
    out: list[dict] = []

    for uf in unique_files:
        try:
            res = get_llm().with_structured_output(CertList).invoke([HumanMessage(content=_content(uf))])
            first = list(res.certificates) if res else []
            second = None
            try:
                model = (os.environ.get("PERF_CERT_CHECK_MODEL") or "").strip()
                llm = get_llm(model) if model else get_llm()
                chk = llm.with_structured_output(CertList).invoke([HumanMessage(content=_content(uf, CHECK_PROMPT))])
                second = list(chk.certificates) if chk else []
            except Exception as e:
                logger.error("details check ref=%s file=%s error=%s", ref, uf.get("file_path"), f"{type(e).__name__}: {e}", exc_info=True)
            out.extend(entries_for(uf, first, validate(first, second)))
        except Exception as e:
            logger.error("details ref=%s file=%s error=%s", ref, uf.get("file_path"), f"{type(e).__name__}: {e}", exc_info=True)
            out.append(_empty(uf))

    logger.info("details ref=%s files=%d certificates=%d", ref, len(unique_files), len(out))
    return {"details": out}
