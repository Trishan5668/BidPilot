import re
from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.vault import DocumentCategory


class EligibilityRuleType(str, Enum):
    manual_review = "manual_review"
    company_fact = "company_fact"
    document_category = "document_category"
    product_specification = "product_specification"


class ComparisonOperator(str, Enum):
    eq = "eq"
    gt = "gt"
    gte = "gte"
    lt = "lt"
    lte = "lte"
    contains = "contains"
    exists = "exists"


ScalarValue = str | int | float | bool


class EvaluationRule(BaseModel):
    type: EligibilityRuleType
    fact_key: str | None = Field(default=None, min_length=1, max_length=120)
    value_path: str | None = Field(default=None, max_length=255)
    operator: ComparisonOperator | None = None
    expected_value: ScalarValue | None = None
    document_category: DocumentCategory | None = None

    @field_validator("fact_key")
    @classmethod
    def normalize_fact_key(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("value_path")
    @classmethod
    def validate_value_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized or not re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*", normalized):
            raise ValueError("Value path must contain dot-separated object keys")
        return normalized

    @model_validator(mode="after")
    def validate_rule_fields(self) -> "EvaluationRule":
        if self.type == EligibilityRuleType.manual_review:
            return self
        if self.type == EligibilityRuleType.document_category:
            if self.document_category is None:
                raise ValueError("A document category is required for this rule")
            return self
        if self.type == EligibilityRuleType.company_fact and not self.fact_key:
            raise ValueError("A fact key is required for this rule")
        if not self.value_path:
            raise ValueError("A value path is required for this rule")
        if self.operator is None:
            raise ValueError("An operator is required for this rule")
        if self.operator != ComparisonOperator.exists and self.expected_value is None:
            raise ValueError("An expected value is required for this operator")
        return self


class RequirementUpdate(BaseModel):
    is_mandatory: bool | None = None
    evaluation_rule: EvaluationRule | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_null_mandatory(cls, value: object) -> object:
        if isinstance(value, dict) and "is_mandatory" in value and value["is_mandatory"] is None:
            raise ValueError("is_mandatory cannot be null")
        return value


class EligibilityCheckRead(BaseModel):
    id: str
    company_id: str
    tender_id: str
    status: Literal["NOT_READY", "REVIEW_REQUIRED", "READY_FOR_HUMAN_REVIEW"]
    results: dict[str, Any]
    created_by: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

