from datetime import datetime
from enum import Enum
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.eligibility import EvaluationRule


class TenderStatus(str, Enum):
    open = "open"
    closed = "closed"
    cancelled = "cancelled"
    awarded = "awarded"


class TenderDocumentType(str, Enum):
    notice = "notice"
    eligibility = "eligibility"
    technical = "technical"
    financial = "financial"
    corrigendum = "corrigendum"
    other = "other"


class RequirementKind(str, Enum):
    eligibility = "eligibility"
    technical = "technical"
    financial = "financial"
    bid_security = "bid_security"
    delivery = "delivery"
    warranty = "warranty"
    preference = "preference"
    other = "other"


def _validate_source_url(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    parsed = urlsplit(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Source URL must be an absolute HTTP or HTTPS URL")
    return normalized


class TenderCreate(BaseModel):
    external_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=500)
    buyer: str | None = Field(default=None, max_length=250)
    category: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=20_000)
    status: TenderStatus = TenderStatus.open
    source_url: str | None = Field(default=None, max_length=2048)
    published_at: datetime | None = None
    closing_at: datetime | None = None

    @field_validator("external_id", "title", "buyer", "category", "description")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("external_id", "title")
    @classmethod
    def reject_blank_required_text(cls, value: str) -> str:
        if not value:
            raise ValueError("This field cannot be blank")
        return value

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str | None) -> str | None:
        return _validate_source_url(value)


class TenderUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    buyer: str | None = Field(default=None, max_length=250)
    category: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=20_000)
    status: TenderStatus | None = None
    source_url: str | None = Field(default=None, max_length=2048)
    published_at: datetime | None = None
    closing_at: datetime | None = None

    @field_validator("title", "buyer", "category", "description")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("title")
    @classmethod
    def reject_blank_title(cls, value: str | None) -> str | None:
        if value is not None and not value:
            raise ValueError("Title cannot be blank")
        return value

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str | None) -> str | None:
        return _validate_source_url(value)

    @model_validator(mode="before")
    @classmethod
    def reject_null_required_updates(cls, value: object) -> object:
        if isinstance(value, dict):
            for name in ("title", "status"):
                if name in value and value[name] is None:
                    raise ValueError(f"{name} cannot be null")
        return value


class TenderRead(BaseModel):
    id: str
    company_id: str
    external_id: str
    title: str
    buyer: str | None
    category: str | None
    description: str | None
    status: TenderStatus
    source_url: str | None
    published_at: datetime | None
    closing_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TenderDocumentRead(BaseModel):
    id: str
    tender_id: str
    filename: str
    document_type: TenderDocumentType
    content_type: str
    size_bytes: int
    sha256: str
    version_number: int
    extraction_status: str
    extraction_method: str
    character_count: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TenderExtractionRead(BaseModel):
    document_id: str
    extraction_status: str
    extraction_method: str
    extracted_text: str
    source_map: list[dict[str, Any]]
    character_count: int


class RequirementCreate(BaseModel):
    kind: RequirementKind
    description: str = Field(min_length=1, max_length=5000)
    source_document_id: str | None = None
    source_evidence: dict[str, Any] = Field(default_factory=dict)
    is_mandatory: bool = True
    evaluation_rule: EvaluationRule | None = None

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Requirement description cannot be blank")
        return normalized


class RequirementRead(BaseModel):
    id: str
    tender_id: str
    kind: RequirementKind
    description: str
    source_document_id: str | None
    source_evidence: dict[str, Any]
    is_mandatory: bool
    evaluation_rule: EvaluationRule | None

    model_config = ConfigDict(from_attributes=True)


class CorrigendumCreate(BaseModel):
    external_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=500)
    summary: str = Field(min_length=1, max_length=5000)
    published_at: datetime | None = None
    revised_closing_at: datetime | None = None
    source_url: str | None = Field(default=None, max_length=2048)
    source_document_id: str | None = None
    content_hash: str | None = Field(default=None, min_length=64, max_length=64)

    @field_validator("external_id", "title", "summary")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be blank")
        return normalized

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str | None) -> str | None:
        return _validate_source_url(value)

    @field_validator("content_hash")
    @classmethod
    def validate_content_hash(cls, value: str | None) -> str | None:
        if value is not None and any(character not in "0123456789abcdefABCDEF" for character in value):
            raise ValueError("Content hash must be hexadecimal")
        return value.lower() if value is not None else None


class CorrigendumRead(BaseModel):
    id: str
    tender_id: str
    external_id: str
    title: str
    summary: str
    published_at: datetime | None
    revised_closing_at: datetime | None
    source_url: str | None
    source_document_id: str | None
    content_hash: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AnalysisCandidate(BaseModel):
    kind: RequirementKind
    description: str
    source_document_id: str
    source_filename: str
    source_locator: str | None
    page_number: int | None
    evidence_quote: str


class TenderAnalysis(BaseModel):
    tender: TenderRead
    document_count: int
    extracted_document_count: int
    documents_requiring_ocr: list[str]
    requirement_count: int
    corrigendum_count: int
    candidate_requirements: list[AnalysisCandidate]
    source_gaps: list[str]
    analysis_method: str
    review_required: bool = True
    limitations: list[str]


class AIAnalysisRequest(BaseModel):
    tender_document_id: str
    confirm_external_processing: Literal[True]


class AIAnalysisRead(BaseModel):
    model_id: str
    candidate_requirements: list[AnalysisCandidate]
    source_gaps: list[str]
    input_tokens: int
    output_tokens: int
    estimated_cost_microusd: int | None
    human_review_required: Literal[True] = True
    external_processing_confirmed: Literal[True] = True
