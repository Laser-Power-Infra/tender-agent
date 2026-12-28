from pathlib import Path

from agents.performance_cert.nodes import details as mod
from agents.performance_cert.nodes.details import CertList, CertPart, details, entries_for


class FakeLLM:
    def __init__(self, res=None, boom=False):
        self.res, self.boom, self.seen = res, boom, []

    def with_structured_output(self, _):
        outer = self

        class S:
            def invoke(self, msgs):
                outer.seen.append(msgs[0].content)
                if outer.boom:
                    raise RuntimeError("boom")
                return outer.res

        return S()


def _files(tmp_path: Path):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 a")
    jpg = tmp_path / "b.jpg"
    jpg.write_bytes(b"\xff\xd8\xff\xe0 photo")
    return [
        {"certificate_id": "PERF-CERT-0001", "sha256": "h1", "file_name": "a.pdf", "file_path": str(pdf)},
        {"certificate_id": "PERF-CERT-0002", "sha256": "h2", "file_name": "b.jpg", "file_path": str(jpg)},
    ]


def test_single_certificate_keeps_old_shape(tmp_path, monkeypatch):
    llm = FakeLLM(CertList(certificates=[CertPart(certificate_type="PERFORMANCE", issuing_date="2024-01-01", party_name="WBSEDCL", page_from=1, page_to=2)]))
    monkeypatch.setattr(mod, "get_llm", lambda *a: llm)
    out = details({"job_id": "R1", "unique_files": _files(tmp_path)[:1]})["details"]
    assert out[0]["validation"]["status"] == "validated"
    assert len(out) == 1 and out[0]["certificate_type"] == "PERFORMANCE" and out[0]["page_to"] == 2 and "part" not in out[0]


def test_several_certificates_listed_with_pages(tmp_path):
    out = entries_for(_files(tmp_path)[0], [CertPart(certificate_type="COMPLETION", page_from=1, page_to=1), CertPart(certificate_type="PERFORMANCE", page_from=2, page_to=3)])
    assert [(e["part"], e["parts_total"], e["page_from"], e["page_to"], e["certificate_type"]) for e in out] == [(1, 2, 1, 1, "COMPLETION"), (2, 2, 2, 3, "PERFORMANCE")]


def test_image_goes_as_image_and_failure_is_nulls(tmp_path, monkeypatch):
    llm = FakeLLM(CertList(certificates=[]))
    monkeypatch.setattr(mod, "get_llm", lambda *a: llm)
    out = details({"job_id": "R2", "unique_files": _files(tmp_path)})["details"]
    assert len(out) == 2 and llm.seen[0][1]["type"] == "file" and llm.seen[2][1]["type"] == "image" and llm.seen[1][0]["text"] == mod.CHECK_PROMPT
    monkeypatch.setattr(mod, "get_llm", lambda *a: FakeLLM(boom=True))
    assert all(e["party_name"] is None for e in details({"job_id": "R3", "unique_files": _files(tmp_path)})["details"])


def test_second_read_disagreement_is_needs_review_with_both_values():
    a = [CertPart(issuing_date="01.04.2024", party_name="WBSEDCL", page_from=1, items=["LT ABC 3x50"])]
    same = [CertPart(issuing_date="01-04-2024", party_name="wbsedcl", page_from=1, page_to=1, items=["LT ABC 3X50"])]
    assert mod.validate(a, same)[0]["status"] == "validated"
    other = [CertPart(issuing_date="02.04.2024", party_name="WBSEDCL", page_from=1, items=["LT ABC 3x50"])]
    v = mod.validate(a, other)[0]
    assert v["status"] == "needs_review" and v["disagreements"]["issuing_date"] == {"first": "01.04.2024", "second": "02.04.2024"}
    assert mod.validate(a, [])[0]["status"] == "needs_review" and mod.validate(a, None)[0]["note"] == "second check failed"
