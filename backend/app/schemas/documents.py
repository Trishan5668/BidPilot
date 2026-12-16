from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class DraftSection(BaseModel):
    heading: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    source_fact_ids: list[str] = Field(default_factory=list, max_length=100)
    source_document_ids: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("heading", "body")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Section heading and body cannot be blank")
        return normalized

    @model_validator(mode="after")
    def reject_duplicate_sources(self) -> "DraftSection":
        if len(set(self.source_fact_ids)) != len(self.source_fact_ids):
            raise ValueError("A source fact cannot be linked more than once in a section")
        if len(set(self.source_document_ids)) != len(self.source_document_ids):
            raise ValueError("A source document cannot be linked more than once in a section")
        return self


class GeneratedDocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    document_kind: str = Field(default="bid_response", min_length=1, max_length=80)
    tender_id: str | None = None
    sections: list[DraftSection] = Field(min_length=1, max_length=40)

    @field_validator("title", "document_kind")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be blank")
        return normalized

    @model_validator(mode="after")
    def bound_document_size(self) -> "GeneratedDocumentCreate":
        total_characters = sum(
            len(section.heading) + len(section.body) for section in self.sections
        )
        if total_characters > 100_000:
            raise ValueError("Generated document content must not exceed 100 KB")
        return self


class GeneratedDocumentRead(BaseModel):
    id: str
    company_id: str
    tender_id: str | None
    title: str
    document_kind: str
    status: str
    current_version: int
    content_hash: str
    sections: list[dict[str, Any]]
    source_snapshot: list[dict[str, Any]]
    created_by: str
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_note: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class GeneratedDocumentVersionRead(BaseModel):
    id: str
    generated_document_id: str
    version_number: int
    content_hash: str
    sections: list[dict[str, Any]]
    source_snapshot: list[dict[str, Any]]
    created_by: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BidPackageItem(BaseModel):
    key: str = Field(min_length=1, max_length=160)
    source_type: Literal["company_document", "generated_document"]
    source_id: str = Field(min_length=1, max_length=36)

    @field_validator("key")
    @classmethod
    def normalize_key(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Package item keys cannot be blank")
        return normalized


class BidPackageCreate(BaseModel):
    items: list[BidPackageItem] = Field(min_length=1, max_length=50)
    required_item_keys: list[str] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_package_selection(self) -> "BidPackageCreate":
        item_keys = [item.key for item in self.items]
        if len(set(item_keys)) != len(item_keys):
            raise ValueError("Package item keys must be unique")
        if len(set(self.required_item_keys)) != len(self.required_item_keys):
            raise ValueError("Required package item keys must be unique")
        if set(self.required_item_keys) != set(item_keys):
            raise ValueError("The package must contain exactly its declared required documents")
        return self

    @field_validator("required_item_keys")
    @classmethod
    def normalize_required_keys(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value for value in normalized):
            raise ValueError("Required package item keys cannot be blank")
        return normalized


class ApprovalDecision(BaseModel):
    status: str
    review_note: str | None = Field(default=None, max_length=2000)

    @field_validator("review_note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def validate_decision(self) -> "ApprovalDecision":
        if self.status not in {"approved", "rejected"}:
            raise ValueError("Approval status must be approved or rejected")
        if self.status == "rejected" and not self.review_note:
            raise ValueError("A review note is required when rejecting a draft")
        return self


class ApprovalRead(BaseModel):
    id: str
    company_id: str
    requested_by: str
    status: str
    payload: dict[str, Any]
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_note: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
