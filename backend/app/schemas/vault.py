import enum
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class DocumentCategory(str, enum.Enum):
    gst_certificate = "gst_certificate"
    pan = "pan"
    udyam_msme = "udyam_msme"
    itr = "itr"
    turnover_statement = "turnover_statement"
    audited_financial_statement = "audited_financial_statement"
    bank_details = "bank_details"
    cancelled_cheque = "cancelled_cheque"
    work_order = "work_order"
    experience_certificate = "experience_certificate"
    oem_authorization = "oem_authorization"
    manufacturer_certificate = "manufacturer_certificate"
    product_catalogue = "product_catalogue"
    product_datasheet = "product_datasheet"
    technical_certificate = "technical_certificate"
    other = "other"


class FactStatus(str, enum.Enum):
    unverified = "UNVERIFIED"
    ai_extracted = "AI_EXTRACTED"
    human_verified = "HUMAN_VERIFIED"
    expired = "EXPIRED"
    disputed = "DISPUTED"
    unknown = "UNKNOWN"


class FactReviewStatus(str, enum.Enum):
    unverified = "UNVERIFIED"
    human_verified = "HUMAN_VERIFIED"
    disputed = "DISPUTED"
    unknown = "UNKNOWN"


class DocumentRead(BaseModel):
    id: str
    company_id: str
    category: DocumentCategory
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    status: str
    expires_on: date | None
    uploaded_at: datetime
    updated_at: datetime
    versions_count: int
    extraction_status: str
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_note: str | None


class DocumentVersionRead(BaseModel):
    id: str
    version_number: int
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    expires_on: date | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentExtractionRead(BaseModel):
    status: str
    method: str
    extracted_text: str
    source_map: list[dict[str, Any]]
    character_count: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FactCreate(BaseModel):
    document_id: str
    fact_key: str = Field(min_length=1, max_length=120)
    fact_value: dict[str, Any] = Field(min_length=1)
    normalized_value: dict[str, Any] | None = None
    page_number: int | None = Field(default=None, ge=1)
    source_locator: str | None = Field(default=None, max_length=255)
    supporting_text: str = Field(min_length=1, max_length=5000)

    @field_validator("fact_key")
    @classmethod
    def normalize_fact_key(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Fact key cannot be blank")
        return normalized

    @field_validator("source_locator")
    @classmethod
    def normalize_source_locator(cls, value: str | None) -> str | None:
        normalized = value.strip() if value is not None else None
        return normalized or None


class FactUpdate(BaseModel):
    fact_value: dict[str, Any] | None = Field(default=None, min_length=1)
    normalized_value: dict[str, Any] | None = None
    page_number: int | None = Field(default=None, ge=1)
    source_locator: str | None = Field(default=None, max_length=255)
    supporting_text: str | None = Field(default=None, min_length=1, max_length=5000)
    verification_status: FactReviewStatus | None = None
    review_note: str | None = Field(default=None, max_length=2000)

    @field_validator("review_note")
    @classmethod
    def normalize_review_note(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("source_locator")
    @classmethod
    def normalize_source_locator(cls, value: str | None) -> str | None:
        normalized = value.strip() if value is not None else None
        return normalized or None

    @model_validator(mode="before")
    @classmethod
    def reject_null_required_updates(cls, value: object) -> object:
        if isinstance(value, dict):
            for name in ("fact_value", "supporting_text"):
                if name in value and value[name] is None:
                    raise ValueError(f"{name} cannot be null")
        return value


class VerifiedFactRead(BaseModel):
    id: str
    company_id: str
    document_id: str | None
    source_version_id: str | None
    fact_key: str
    fact_value: dict[str, Any]
    normalized_value: dict[str, Any] | None
    page_number: int | None
    source_locator: str | None
    supporting_text: str | None
    confidence: float | None
    verification_status: FactStatus
    verified_by: str | None
    verified_at: datetime | None
    review_note: str | None
    created_at: datetime
    updated_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class FactRevisionRead(BaseModel):
    id: str
    fact_id: str
    changed_by: str
    previous_source_version_id: str | None
    new_source_version_id: str | None
    previous_value: dict[str, Any]
    new_value: dict[str, Any]
    previous_normalized_value: dict[str, Any] | None
    new_normalized_value: dict[str, Any] | None
    previous_evidence: dict[str, Any]
    new_evidence: dict[str, Any]
    previous_status: FactStatus
    new_status: FactStatus
    previous_review_note: str | None
    new_review_note: str | None
    review_note: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentRequirementRead(BaseModel):
    category: DocumentCategory
    created_at: datetime


class VaultCompletenessRead(BaseModel):
    required_categories: list[DocumentCategory]
    satisfied_categories: list[DocumentCategory]
    missing_categories: list[DocumentCategory]
    unverified_categories: list[DocumentCategory]
    expired_categories: list[DocumentCategory]
    completeness_percent: float | None


class DuplicateDocumentRead(BaseModel):
    id: str
    category: DocumentCategory
    filename: str
    sha256: str
    uploaded_at: datetime


class DocumentReview(BaseModel):
    status: Literal["verified", "rejected"]
    review_note: str | None = Field(default=None, max_length=2000)

    @field_validator("review_note")
    @classmethod
    def normalize_review_note(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def validate_review(self) -> "DocumentReview":
        if self.status not in {"verified", "rejected"}:
            raise ValueError("Document status must be verified or rejected")
        if self.status == "rejected" and not self.review_note:
            raise ValueError("A review note is required when rejecting a document")
        return self


