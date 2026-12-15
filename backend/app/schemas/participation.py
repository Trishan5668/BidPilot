from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ParticipationCreate(BaseModel):
    tender_id: str
    eligibility_check_id: str | None = None
    generated_document_id: str | None = None


class ParticipationChecklistUpdate(BaseModel):
    legal_compliance_confirmed: bool | None = None
    eligibility_reviewed: bool | None = None
    documents_reviewed: bool | None = None
    commercial_terms_reviewed: bool | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_null_values(cls, value: object) -> object:
        if isinstance(value, dict) and any(item is None for item in value.values()):
            raise ValueError("Checklist values must be true or false")
        return value


class ParticipationReviewDecision(BaseModel):
    status: Literal["approved", "rejected"]
    review_note: str | None = Field(default=None, max_length=2000)

    @field_validator("review_note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def require_rejection_note(self) -> "ParticipationReviewDecision":
        if self.status == "rejected" and not self.review_note:
            raise ValueError("A review note is required when rejecting participation")
        return self


class HumanSubmissionRecord(BaseModel):
    external_reference: str = Field(min_length=1, max_length=255)
    human_submitted: Literal[True]

    @field_validator("external_reference")
    @classmethod
    def normalize_reference(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Submission reference cannot be blank")
        return normalized


class ParticipationRead(BaseModel):
    id: str
    company_id: str
    tender_id: str
    status: Literal[
        "draft",
        "preparing",
        "awaiting_human_review",
        "ready_for_submission",
        "recorded_as_submitted",
        "withdrawn",
    ]
    eligibility_check_id: str | None
    generated_document_id: str | None
    checklist: dict[str, bool]
    created_by: str | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_note: str | None
    external_reference: str | None
    submitted_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ParticipationEventRead(BaseModel):
    id: str
    participation_id: str
    actor_id: str | None
    action: str
    details: dict[str, Any]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
