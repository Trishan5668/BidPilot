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


class AgentDraftSaveRequest(BaseModel):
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


class BidExecutionTransitionRequest(BaseModel):
    to_stage: str = Field(min_length=1, max_length=80)
    current_operation: str | None = Field(default=None, max_length=160)
    package_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    package_version: str | None = Field(default=None, max_length=80)
    technical_bid_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    commercial_bid_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    attachment_manifest_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    portal_snapshot_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    error_code: str | None = Field(default=None, max_length=80)
    error_message: str | None = Field(default=None, max_length=2_000)

    model_config = ConfigDict(extra="forbid")


class GeminiOrchestrationRequest(BaseModel):
    execution_id: str = Field(min_length=1, max_length=36)
    goal: str = Field(min_length=1, max_length=2_000)
    external_ai_consent: Literal[True]
    model_config = ConfigDict(extra="forbid")


class GeminiSmokeTestRequest(BaseModel):
    execution_id: str = Field(min_length=1, max_length=36)
    external_ai_consent: Literal[True]

    model_config = ConfigDict(extra="forbid")


class CommercialBidItemRequest(BaseModel):
    item_id: str | None = Field(default=None, max_length=80)
    description: str = Field(min_length=1, max_length=500)
    quantity: str = Field(min_length=1, max_length=40)
    unit: str = Field(default="", max_length=40)
    unit_price: str = Field(min_length=1, max_length=40)
    tax_rate: str = Field(default="0", max_length=20)
    freight: str = Field(default="0", max_length=40)
    additional_charges: str = Field(default="0", max_length=40)
    source: str | None = Field(default=None, max_length=255)
    approved: Literal[True]

    model_config = ConfigDict(extra="forbid")


class CommercialBidBuildRequest(BaseModel):
    execution_id: str = Field(min_length=1, max_length=36)
    currency: str = Field(default="INR", min_length=3, max_length=12)
    items: list[CommercialBidItemRequest] = Field(min_length=1, max_length=10_000)

    model_config = ConfigDict(extra="forbid")


class BidExecutionOperationRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=2_000)
    model_config = ConfigDict(extra="forbid")


class BidExecutionRead(BaseModel):
    id: str
    company_id: str
    tender_id: str
    created_by: str
    stage: str
    previous_stage: str | None
    current_operation: str | None
    status: str
    package_sha256: str | None
    package_version: str | None
    technical_bid_hash: str | None
    commercial_bid_hash: str | None
    attachment_manifest_hash: str | None
    portal_snapshot_sha256: str | None
    checkpoints: list[dict[str, Any]]
    error_code: str | None
    error_message: str | None
    retry_count: int
    paused_at: datetime | None
    cancelled_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AttachmentVerificationRead(BaseModel):
    id: str
    company_id: str
    tender_id: str
    document_id: str
    document_version_id: str | None
    automation_job_id: str
    expected_slot: str
    actual_slot: str | None
    filename: str
    sha256: str
    mime_type: str
    size_bytes: int
    upload_result: str
    portal_readback_result: dict[str, Any]
    status: str
    verified_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PortalReconciliationRead(BaseModel):
    id: str
    company_id: str
    tender_id: str
    execution_id: str | None
    inspection_job_id: str
    intended_values_hash: str
    actual_values_hash: str
    results: list[dict[str, Any]]
    status: str
    blocking_mismatches: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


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

    @field_validator("checkpoint", mode="before")
    @classmethod
    def hide_private_browser_storage_key(cls, value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):
            return {}
        return {
            key: item
            for key, item in value.items()
            if not str(key).startswith("browser_screenshot_")
        }

    model_config = ConfigDict(from_attributes=True)
