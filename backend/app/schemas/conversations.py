from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ConversationCreate(BaseModel):
    title: str = Field(default="New conversation", min_length=1, max_length=160)
    model_config = ConfigDict(extra="forbid")

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Conversation title cannot be blank")
        return normalized


class ConversationUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    archived: bool | None = None
    model_config = ConfigDict(extra="forbid")

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Conversation title cannot be blank")
        return normalized


class ConversationRead(BaseModel):
    id: str
    company_id: str
    title: str
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime
    preview: str | None = None


class ConversationMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)
    attachment_ids: list[str] = Field(default_factory=list, max_length=10)
    external_ai_consent: Literal[True]
    browser_context_consent: bool = False
    model_config = ConfigDict(extra="forbid")

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Message cannot be blank")
        return normalized


class ConversationMessageRead(BaseModel):
    id: str
    conversation_id: str
    company_id: str
    role: str
    content: str
    attachments: list[dict[str, Any]]
    details: dict[str, Any]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AgentPlanStep(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    rationale: str = Field(default="", max_length=500)
    status: Literal["pending", "in_progress", "completed", "blocked"] = "pending"

    model_config = ConfigDict(extra="forbid")


class AgentUserQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=2_000)
    options: list[str] = Field(default_factory=list, max_length=8)

    model_config = ConfigDict(extra="forbid")


class AgentExecutionControlRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)
    response: str | None = Field(default=None, min_length=1, max_length=20_000)
    model_config = ConfigDict(extra="forbid")

    @field_validator("reason", "response")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Text cannot be blank")
        return normalized


class AgentExecutionEventRead(BaseModel):
    id: str
    sequence: int
    kind: str
    status: str
    detail: dict[str, Any]
    created_at: datetime


class AgentExecutionRead(BaseModel):
    id: str
    company_id: str
    conversation_id: str
    user_message_id: str
    status: Literal[
        "queued",
        "running",
        "paused",
        "awaiting_user",
        "interrupted",
        "failed",
        "completed",
        "cancelled",
    ]
    plan: list[AgentPlanStep]
    pending_question: AgentUserQuestion | None
    pause_requested: bool
    cancel_requested: bool
    attempt_count: int
    tool_call_count: int
    input_tokens: int
    output_tokens: int
    error_code: str | None
    error_message: str | None
    heartbeat_at: datetime | None
    started_at: datetime | None
    paused_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    events: list[AgentExecutionEventRead] = Field(default_factory=list)


class AgentExecutionStartRead(BaseModel):
    execution: AgentExecutionRead
    message: ConversationMessageRead
