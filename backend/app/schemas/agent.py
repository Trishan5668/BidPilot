from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AgentDeviceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Device name cannot be blank")
        return normalized


class AgentDeviceRead(BaseModel):
    id: str
    name: str
    revoked_at: datetime | None
    last_seen_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AgentDeviceRegistered(AgentDeviceRead):
    access_token: str


class OpenTenderSourceRequest(BaseModel):
    tender_id: str


class AgentInspectPageRequest(BaseModel):
    tender_id: str


class AgentFieldMappingRequest(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    field_type: Literal["text", "textarea", "number", "date", "select", "checkbox", "radio"]
    source_fact_id: str = Field(min_length=1, max_length=36)
    source_value_key: str = Field(min_length=1, max_length=80)
    human_approved: Literal[True]

    model_config = ConfigDict(extra="forbid")

    @field_validator("label")
    @classmethod
    def normalize_label(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("A visible field label is required")
        return normalized

class AgentFillFieldsRequest(BaseModel):
    tender_id: str
    fields: list[AgentFieldMappingRequest] = Field(min_length=1, max_length=20)

    model_config = ConfigDict(extra="forbid")


class AgentUploadDocumentRequest(BaseModel):
    tender_id: str
    document_id: str
    target_label: str = Field(min_length=1, max_length=120)
    human_approved: Literal[True]

    model_config = ConfigDict(extra="forbid")

    @field_validator("target_label")
    @classmethod
    def normalize_target_label(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("A visible upload field label is required")
        return normalized


class FinalSubmissionAuthorizationRequest(BaseModel):
    tender_id: str = Field(min_length=1, max_length=36)
    package_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    inspection_job_id: str = Field(min_length=1, max_length=36)
    submit_button_label: str = Field(min_length=1, max_length=120)
    human_authorized: Literal[True]

    model_config = ConfigDict(extra="forbid")

    @field_validator("submit_button_label")
    @classmethod
    def normalize_submit_button_label(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("The inspected final submission control is required")
        return normalized


class SubmissionPreflightRequest(BaseModel):
    package_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    review_state_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    current_url: str = Field(min_length=1, max_length=2_048)

    model_config = ConfigDict(extra="forbid")


class AutomationJobRead(BaseModel):
    id: str
    company_id: str
    kind: str
    status: str
    checkpoint: dict[str, Any]
    payload: dict[str, Any]
    result: dict[str, Any] | None
    device_id: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)
