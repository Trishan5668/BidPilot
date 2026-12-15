from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.models import CompanyRole


class CompanyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    legal_name: str | None = Field(default=None, max_length=250)
    registration_number: str | None = Field(default=None, max_length=100)
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    address: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Company name cannot be blank")
        return normalized


class CompanyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    legal_name: str | None = Field(default=None, max_length=250)
    registration_number: str | None = Field(default=None, max_length=100)
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    address: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="before")
    @classmethod
    def reject_null_name(cls, value: object) -> object:
        if isinstance(value, dict) and "name" in value and value["name"] is None:
            raise ValueError("Company name cannot be null")
        return value

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Company name cannot be blank")
        return normalized


class CompanyRead(BaseModel):
    id: str
    name: str
    legal_name: str | None
    registration_number: str | None
    gstin: str | None
    address: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CompanyMemberCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: Literal[CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if "@" not in normalized or normalized.startswith("@") or normalized.endswith("@"):
            raise ValueError("Enter a valid account email address")
        return normalized


class CompanyMemberRead(BaseModel):
    id: str
    user_id: str
    email: str
    full_name: str
    role: CompanyRole
    created_at: datetime


class DashboardSummary(BaseModel):
    company_count: int
    document_count: int
    pending_document_verification_count: int
    active_tender_count: int | None
    matching_tender_count: int | None
    tenders_requiring_attention_count: int | None
    missing_document_count: int | None
    pending_approval_count: int | None
    recent_automation_activity_count: int | None
    participation_count: int | None
