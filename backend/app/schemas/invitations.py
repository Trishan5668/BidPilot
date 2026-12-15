from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.db.models import CompanyRole


class CompanyInvitationCreate(BaseModel):
    email: EmailStr
    role: Literal[CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> EmailStr:
        return str(value).strip().lower()


class CompanyInvitationAccept(BaseModel):
    token: str = Field(min_length=32, max_length=256)


class CompanyInvitationRead(BaseModel):
    id: str
    company_id: str
    email: str
    role: CompanyRole
    status: Literal["pending", "delivery_failed", "accepted", "revoked", "expired"]
    expires_at: datetime
    accepted_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CompanyInvitationAccepted(BaseModel):
    company_id: str
    company_name: str
    role: CompanyRole
    status: Literal["accepted"]
