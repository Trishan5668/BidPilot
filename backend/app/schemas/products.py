import json
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _validate_specifications(value: dict[str, Any]) -> dict[str, Any]:
    try:
        serialized = json.dumps(value, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Specifications must contain JSON-safe values") from exc
    if len(serialized) > 50_000:
        raise ValueError("Specifications must not exceed 50 KB")
    pending: list[tuple[Any, int]] = [(value, 0)]
    nodes = 0
    while pending:
        current, depth = pending.pop()
        nodes += 1
        if nodes > 5_000 or depth > 8:
            raise ValueError("Specifications exceed supported nesting or item limits")
        if isinstance(current, dict):
            if any(not isinstance(key, str) or len(key) > 120 for key in current):
                raise ValueError("Specification keys must be text no longer than 120 characters")
            pending.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, list):
            pending.extend((child, depth + 1) for child in current)
    return value


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    sku: str | None = Field(default=None, max_length=100)
    specifications: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name", "sku")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("name")
    @classmethod
    def reject_blank_name(cls, value: str) -> str:
        if not value:
            raise ValueError("Product name cannot be blank")
        return value

    @field_validator("specifications")
    @classmethod
    def bound_specifications(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _validate_specifications(value)


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    sku: str | None = Field(default=None, max_length=100)
    specifications: dict[str, Any] | None = None

    @field_validator("name", "sku")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("name")
    @classmethod
    def reject_blank_name(cls, value: str | None) -> str | None:
        if value is not None and not value:
            raise ValueError("Product name cannot be blank")
        return value

    @field_validator("specifications")
    @classmethod
    def bound_specifications(
        cls, value: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        return _validate_specifications(value) if value is not None else None

    @model_validator(mode="before")
    @classmethod
    def reject_null_required_updates(cls, value: object) -> object:
        if isinstance(value, dict):
            for name in ("name", "specifications"):
                if name in value and value[name] is None:
                    raise ValueError(f"{name} cannot be null")
        return value


class ProductReview(BaseModel):
    status: Literal["HUMAN_VERIFIED", "DISPUTED"]
    review_note: str | None = Field(default=None, max_length=2000)

    @field_validator("review_note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def require_rejection_note(self) -> "ProductReview":
        if self.status == "DISPUTED" and not self.review_note:
            raise ValueError("A review note is required when disputing product data")
        return self


class ProductRead(BaseModel):
    id: str
    company_id: str
    name: str
    sku: str | None
    specifications: dict[str, Any]
    review_status: Literal["UNVERIFIED", "HUMAN_VERIFIED", "DISPUTED"]
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_note: str | None
    linked_document_count: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ProductDocumentLinkCreate(BaseModel):
    document_id: str


class ProductDocumentRead(BaseModel):
    link_id: str
    document_id: str
    category: str
    filename: str
    status: str
    expires_on: date | None
    sha256: str


class ProductReadWithDocuments(ProductRead):
    source_documents: list[ProductDocumentRead]
