from typing import Literal

from pydantic import BaseModel, Field


class DocumentItem(BaseModel):
    name: str = Field(description="document name")
    required: bool = Field(description="true if mandatory")
    evidence: str = Field(description="supporting snippet or clause")


class SynthesisResult(BaseModel):
    summary: str = Field(default="", description="concise answer for task")
    findings: list[str] = Field(default_factory=list, description="key findings")
    evidence: list[str] = Field(default_factory=list, description="supporting evidence snippets")
    documents: list[DocumentItem] = Field(default_factory=list, description="accumulated documents with required flag")


# ponytail: base synthesize document structure per schema {document, required enum, found, evidence, confidence}, extended by company
class BaseSynthesizeDocumentItem(BaseModel):
    document: str = Field(description="exact checklist name")
    required: Literal["Required", "Not Required", "Conditional", "Unclear"] = Field(description="requirement status")
    found: str = Field(description="source_file, page <n> or Not found")
    evidence: str = Field(description="short paraphrase <25 words")
    confidence: Literal["High", "Medium", "Low"] = Field(description="how directly text addresses doc")
    model_config = {"extra": "forbid"}


class BaseSynthesizeDocumentOutput(BaseModel):
    results: list[BaseSynthesizeDocumentItem] = Field(default_factory=list, description="array of synthesize document items")


class CompanyComplianceOutput(BaseSynthesizeDocumentOutput):
    pass


class DocumentFinderOutput(CompanyComplianceOutput):
    pass


# ponytail: per-param evidence base — 1 evidence per agent, not per field. Upgrade to per-param EvidenceField if field-level audit needed
class Evidence(BaseModel):
    output: str = Field(default="", description="extracted output snippet")
    found_document: str = Field(default="", description="source file name")
    documentId: str = Field(default="", description="externalId from metadata")
    pageNo: int = Field(default=0, description="page number")


class ReverseAuctionOutput(BaseModel):
    # usable output
    applicable: bool = Field(default=False, description="reverse auction applicable")
    clauses: list[str] = Field(default_factory=list, description="extracted clauses")
    summary: str = Field(default="", description="concise summary")
    # base evidence
    evidence: Evidence = Field(default_factory=Evidence, description="grounding evidence")


class BasicDetailsOutput(BaseModel):
    organization: str = Field(default="", description="issuing organization")
    date_of_submission: str = Field(default="", description="last date/time for bid submission")
    tender_fees: str = Field(default="", description="fee to purchase/access tender document")
    document_fees: str = Field(default="", description="fee for hard copy if distinct from tender fee")
    delivery_location: str = Field(default="", description="delivery location for goods/services")
    delivery_period: str = Field(default="", description="delivery/completion timeline after award")
    inspection_required: str = Field(default="", description="what requires inspection and by whom")
    portal_payment_required: str = Field(default="", description="portal vs offline payment requirement")
    bid_validity_days: str = Field(default="", description="bid validity days from opening")
    exemptions: list[str] = Field(default_factory=list, description="exemptions to bidder categories")
    forms_annexures: list[str] = Field(default_factory=list, description="forms/annexures to submit")
    summary: str = Field(default="", description="concise summary")
    evidence: Evidence = Field(default_factory=Evidence, description="grounding evidence")


class EMDAgentOutput(BaseModel):
    emdAmount: str = Field(default="", description="EMD amount")
    emdPaymentMode: str = Field(default="", description="BG/online/draft")
    emdExemption: list[str] = Field(default_factory=list, description="exemption MSE/Startup/NSIC")
    emdValidity: str = Field(default="", description="EMD validity")
    summary: str = Field(default="", description="concise summary")
    evidence: Evidence = Field(default_factory=Evidence, description="grounding evidence")


class QualificationClause(BaseModel):
    """One requirement a bidder must meet, with the tender's own words. Words, file and page are checked in clauses.py."""
    requirement: str = Field(default="", description="one requirement in short: what must be shown, with its figure and period")
    exact_words: str = Field(default="", description="the sentence of the tender that sets it, copied letter for letter from one search result; empty if none")
    deciding_words: list[str] = Field(default_factory=list, description="1 to 4 short phrases inside exact_words that decide it: quantity, percentage, period, 'similar'")
    source_file: str = Field(default="", description="source_file of that search result")
    page: int = Field(default=0, description="page of that search result")


class QualificationRequirementOutput(BaseModel):
    qualification_criteria: str = Field(default="", description="the qualification/eligibility/qualification criteria statement")
    technical_requirements: str = Field(default="", description="technical qualification requirements")
    financial_requirements: str = Field(default="", description="financial qualification requirements")
    requirements: list[QualificationClause] = Field(default_factory=list, description="every separate requirement, each with the tender's exact words")
    joint_venture_clauses: str = Field(default="", description="joint venture / consortium clauses")
    summary: str = Field(default="", description="concise summary")
    evidence: Evidence = Field(default_factory=Evidence, description="grounding evidence")


class GemDocumentOutput(BaseModel):
    documents: list[str] = Field(default_factory=list, description="gem documents required")
    summary: str = Field(default="", description="concise summary")
    evidence: Evidence = Field(default_factory=Evidence, description="grounding evidence")


class NonGemDocumentOutput(BaseModel):
    documents: list[str] = Field(default_factory=list, description="non-gem documents required")
    summary: str = Field(default="", description="concise summary")
    evidence: Evidence = Field(default_factory=Evidence, description="grounding evidence")


class CommonDocumentOutput(BaseModel):
    documents: list[str] = Field(default_factory=list, description="common documents required")
    summary: str = Field(default="", description="concise summary")
    evidence: Evidence = Field(default_factory=Evidence, description="grounding evidence")


class BidTermsOutput(BaseModel):
    """Commercial bid terms a bid/no-bid decision needs (Puja, 27-Dec-26). Empty when the tender does not state it."""
    mii_local_content: str = Field(default="", description="Make in India / local content / MII purchase preference clause and minimum local content %")
    pbg_clause: str = Field(default="", description="performance bank guarantee clause: percentage, validity/duration, form")
    pbg_percentage: str = Field(default="", description="PBG percentage of contract value, e.g. '3%'")
    price_basis: str = Field(default="", description="FIRM or PV (price variation); empty if not stated")
    pv_formula: str = Field(default="", description="price variation formula or the IEEMA/index it follows")
    pv_base_date: str = Field(default="", description="base date for price variation")
    payment_terms: str = Field(default="", description="payment terms: advance, on delivery, after receipt, days")
    ld_clause: str = Field(default="", description="liquidated damages: rate per week and maximum")
    pre_bid_date: str = Field(default="", description="pre-bid meeting or pre-bid query last date")
    corrigenda: list[str] = Field(default_factory=list, description="corrigendum / amendment / addendum notices and what each changed")
    summary: str = Field(default="", description="concise summary")
    evidence: Evidence = Field(default_factory=Evidence, description="grounding evidence")


class ItemSpec(BaseModel):
    item: str = Field(default="", description="item name as in the BOQ")
    voltage: str = Field(default="", description="voltage grade, e.g. 1.1 kV, 11 kV, 33 kV")
    quantity: str = Field(default="", description="quantity with unit")
    delivery_period: str = Field(default="", description="delivery period for this item")


class TechnicalTermsOutput(BaseModel):
    """Technical bid terms (Puja, 27-Dec-26). Empty when the tender does not state it."""
    type_test: str = Field(default="", description="type test requirement: which tests, lab (CPRI/ERDA/NABL), validity years")
    maf_approved_vendor: str = Field(default="", description="manufacturer authorisation form or approved vendor list requirement")
    bis_requirement: str = Field(default="", description="BIS licence / ISI mark requirement and standard")
    make_restriction: str = Field(default="", description="restriction to specific makes or vendor registration with the utility")
    items: list[ItemSpec] = Field(default_factory=list, description="item-wise voltage, quantity and delivery period")
    summary: str = Field(default="", description="concise summary")
    evidence: Evidence = Field(default_factory=Evidence, description="grounding evidence")


# ponytail: every top-level field above is defaulted so synthesize_final_result can always
# produce the declared shape, even from a zero-hit or fallback result. Row-level fields in
# BaseSynthesizeDocumentItem stay required — the llm must fill those when it emits a row.

# ponytail: single source for output schema, agent -> model
AGENT_OUTPUT_MODELS: dict[str, type[BaseModel]] = {
    "document_finder": DocumentFinderOutput,
    "company_document_finder": CompanyComplianceOutput,  # alias — keep file, not in flow
    "reverse_auction": ReverseAuctionOutput,
    "basic_details": BasicDetailsOutput,
    "emd_agent": EMDAgentOutput,
    "qualification_requirement_finder": QualificationRequirementOutput,
    "gem_document_agent": GemDocumentOutput,
    "non_gem_document_agent": NonGemDocumentOutput,
    "common_document_agent": CommonDocumentOutput,
    "bid_terms": BidTermsOutput,
    "technical_terms": TechnicalTermsOutput,
}
