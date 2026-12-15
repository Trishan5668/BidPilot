from datetime import datetime
from typing import Any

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
