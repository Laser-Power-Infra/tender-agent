"""The tender's exact words behind each qualification requirement, checked against the chunks the model was shown.

A quote is kept only when it stands in a chunk, letter for letter apart from spaces, quote marks and case; the file and page are
then the chunk's own, not the model's. A quote that is not found is emptied: a requirement without words is shown as such, a made-up
clause never is.
"""
import re

_BLOCK = re.compile(r"\[(?:source_file: )?(?P<file>[^\n]*?), page:? (?P<page>\d+|unspecified)(?:, id [^\]\n]*)?\]\n(?P<text>.*?)(?=\n+(?:---|\[[^\n]*?, page:? (?:\d+|unspecified))|\Z)", re.S)
_MIN = 15  # a shorter quote is found anywhere


def _flat(text: str) -> str:
    text = text.translate({0x201C: '"', 0x201D: '"', 0x2018: "'", 0x2019: "'", 0x2013: "-", 0x2014: "-", 0x00A0: " "})
    return re.sub(r"[\s|*#]+", " ", text).strip().lower()


def chunks_of(context: str) -> list[tuple[str, int, str]]:
    """(file, page, flat text) of every "[file, page N]" block, in the form v1's context and v2's search tool write them."""
    return [(m["file"].strip(), int(m["page"]) if m["page"].isdigit() else 0, _flat(m["text"])) for m in _BLOCK.finditer(context or "")]


def _with_joins(pages: list[tuple[str, int, str]]) -> list[tuple[str, int, str]]:
    """The pages, then each page's end with the start of the next one: a clause may run over the page. Its page is where it starts."""
    flat = [(file, page, _flat(text)) for file, page, text in pages]
    joins = [(f, p, f"{t[-1500:]} {t2[:1500]}") for (f, p, t), (f2, p2, t2) in zip(flat, flat[1:]) if f == f2 and p2 == p + 1]
    return flat + joins


def check_clauses(result: dict, context: str | list[tuple[str, int, str]]) -> dict:
    """result with every requirement's words, file and page checked; anything else untouched. context: the text the model was shown,
    or its (file, page, text) list when it was shown whole pages."""
    rows = result.get("requirements")
    if not isinstance(rows, list):
        return result
    chunks = chunks_of(context) if isinstance(context, str) else _with_joins(context)
    out = []
    for row in rows:
        if not (row.get("requirement") or "").strip():
            continue
        words = re.sub(r"[\s|]+", " ", row.get("exact_words") or "").strip().strip('"\u201c\u201d').strip()
        flat = _flat(words)
        hit = next(((f, p) for f, p, text in chunks if len(flat) >= _MIN and flat in text), None)
        if not hit:
            out.append({**row, "exact_words": "", "deciding_words": [], "source_file": "", "page": 0})
            continue
        deciding = [d.strip() for d in row.get("deciding_words") or [] if d.strip() and d.strip() in words]
        out.append({**row, "exact_words": words, "deciding_words": deciding, "source_file": hit[0], "page": hit[1]})
    return {**result, "requirements": out}
