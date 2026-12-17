from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import (
    AuditLog,
    BidExecution,
    Tender,
    User,
    new_id,
    utc_now,
)

BID_EXECUTION_STAGES = (
    "TENDER_SELECTED",
    "TENDER_ANALYSIS_PENDING",
    "TENDER_ANALYZED",
    "ELIGIBILITY_CHECK_PENDING",
    "ELIGIBILITY_REVIEW_REQUIRED",
    "ELIGIBILITY_CONFIRMED",
    "DOCUMENT_RECONCILIATION_PENDING",
    "DOCUMENTS_READY",
    "ANNEXURES_GENERATION_PENDING",
    "ANNEXURES_READY",
    "TECHNICAL_BID_PREPARATION",
    "TECHNICAL_BID_READY",
    "COMMERCIAL_BID_PREPARATION",
    "COMMERCIAL_BID_READY",
    "PACKAGE_VALIDATION_PENDING",
    "PACKAGE_READY",
    "BROWSER_SESSION_REQUIRED",
    "GEM_BID_OPENED",
    "GEM_TECHNICAL_SECTION",
    "GEM_COMMERCIAL_SECTION",
    "GEM_DOCUMENT_UPLOAD",
    "GEM_PORTAL_VALIDATION",
    "GEM_DRAFT_SAVED",
    "FINAL_REVIEW_REQUIRED",
    "FINAL_AUTHORIZATION_REQUIRED",
    "SUBMISSION_IN_PROGRESS",
    "WAITING_FOR_USER_SECURITY_ACTION",
    "SUBMITTED_AND_VERIFIED",
    "SUBMISSION_ATTEMPTED_UNVERIFIED",
    "SUBMISSION_FAILED",
    "PAUSED",
    "CANCELLED",
)


ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "TENDER_SELECTED": {"TENDER_ANALYSIS_PENDING", "CANCELLED", "PAUSED"},
    "TENDER_ANALYSIS_PENDING": {"TENDER_ANALYZED", "PAUSED", "CANCELLED"},
    "TENDER_ANALYZED": {"ELIGIBILITY_CHECK_PENDING", "PAUSED", "CANCELLED"},
    "ELIGIBILITY_CHECK_PENDING": {
        "ELIGIBILITY_REVIEW_REQUIRED",
        "ELIGIBILITY_CONFIRMED",
        "PAUSED",
        "CANCELLED",
    },
    "ELIGIBILITY_REVIEW_REQUIRED": {"ELIGIBILITY_CONFIRMED", "PAUSED", "CANCELLED"},
    "ELIGIBILITY_CONFIRMED": {
        "DOCUMENT_RECONCILIATION_PENDING",
        "PAUSED",
        "CANCELLED",
    },
    "DOCUMENT_RECONCILIATION_PENDING": {"DOCUMENTS_READY", "PAUSED", "CANCELLED"},
    "DOCUMENTS_READY": {"ANNEXURES_GENERATION_PENDING", "PAUSED", "CANCELLED"},
    "ANNEXURES_GENERATION_PENDING": {"ANNEXURES_READY", "PAUSED", "CANCELLED"},
    "ANNEXURES_READY": {"TECHNICAL_BID_PREPARATION", "PAUSED", "CANCELLED"},
    "TECHNICAL_BID_PREPARATION": {"TECHNICAL_BID_READY", "PAUSED", "CANCELLED"},
    "TECHNICAL_BID_READY": {"COMMERCIAL_BID_PREPARATION", "PAUSED", "CANCELLED"},
    "COMMERCIAL_BID_PREPARATION": {"COMMERCIAL_BID_READY", "PAUSED", "CANCELLED"},
    "COMMERCIAL_BID_READY": {"PACKAGE_VALIDATION_PENDING", "PAUSED", "CANCELLED"},
    "PACKAGE_VALIDATION_PENDING": {"PACKAGE_READY", "PAUSED", "CANCELLED"},
    "PACKAGE_READY": {"BROWSER_SESSION_REQUIRED", "PAUSED", "CANCELLED"},
    "BROWSER_SESSION_REQUIRED": {"GEM_BID_OPENED", "PAUSED", "CANCELLED"},
    "GEM_BID_OPENED": {
        "GEM_TECHNICAL_SECTION",
        "GEM_COMMERCIAL_SECTION",
        "GEM_DOCUMENT_UPLOAD",
        "GEM_PORTAL_VALIDATION",
        "PAUSED",
        "CANCELLED",
    },
    "GEM_TECHNICAL_SECTION": {
        "GEM_COMMERCIAL_SECTION",
        "GEM_PORTAL_VALIDATION",
        "GEM_DRAFT_SAVED",
        "PAUSED",
        "CANCELLED",
    },
    "GEM_COMMERCIAL_SECTION": {
        "GEM_DOCUMENT_UPLOAD",
        "GEM_PORTAL_VALIDATION",
        "GEM_DRAFT_SAVED",
        "PAUSED",
        "CANCELLED",
    },
    "GEM_DOCUMENT_UPLOAD": {
        "GEM_PORTAL_VALIDATION",
        "GEM_DRAFT_SAVED",
        "PAUSED",
        "CANCELLED",
    },
    "GEM_PORTAL_VALIDATION": {
        "GEM_DRAFT_SAVED",
        "FINAL_REVIEW_REQUIRED",
        "PAUSED",
        "CANCELLED",
    },
    "GEM_DRAFT_SAVED": {"FINAL_REVIEW_REQUIRED", "PAUSED", "CANCELLED"},
    "FINAL_REVIEW_REQUIRED": {"FINAL_AUTHORIZATION_REQUIRED", "PAUSED", "CANCELLED"},
    "FINAL_AUTHORIZATION_REQUIRED": {
        "SUBMISSION_IN_PROGRESS",
        "PAUSED",
        "CANCELLED",
    },
    "SUBMISSION_IN_PROGRESS": {
        "WAITING_FOR_USER_SECURITY_ACTION",
        "SUBMITTED_AND_VERIFIED",
        "SUBMISSION_ATTEMPTED_UNVERIFIED",
        "SUBMISSION_FAILED",
        "PAUSED",
        "CANCELLED",
    },
    "WAITING_FOR_USER_SECURITY_ACTION": {
        "SUBMISSION_IN_PROGRESS",
        "SUBMITTED_AND_VERIFIED",
        "SUBMISSION_ATTEMPTED_UNVERIFIED",
        "SUBMISSION_FAILED",
        "PAUSED",
        "CANCELLED",
    },
    "SUBMITTED_AND_VERIFIED": set(),
    "SUBMISSION_ATTEMPTED_UNVERIFIED": {"SUBMISSION_IN_PROGRESS", "PAUSED", "CANCELLED"},
    "SUBMISSION_FAILED": {"SUBMISSION_IN_PROGRESS", "PAUSED", "CANCELLED"},
    "PAUSED": set(),
    "CANCELLED": set(),
}


@dataclass(frozen=True)
class ExecutionTransition:
    execution: BidExecution
    from_stage: str
    to_stage: str


def utc_string() -> str:
    return utc_now().isoformat()


def validate_stage(stage: str) -> None:
    if stage not in BID_EXECUTION_STAGES:
        raise ValueError(f"Unknown bid execution stage: {stage}")


def checkpoint_execution(
    db: Session,
    *,
    execution: BidExecution,
    user: User,
    action: str,
    checkpoint: dict[str, Any],
) -> BidExecution:
    now = utc_now()
    checkpoints = list(execution.checkpoints or [])
    checkpoints.append(
        {
            "id": new_id(),
            "action": action,
            "created_at": now.isoformat(),
            "data": checkpoint,
        }
    )
    execution.checkpoints = checkpoints[-100:]
    execution.updated_at = now
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=execution.company_id,
            action=action,
            resource_type="bid_execution",
            resource_id=execution.id,
            details={
                "tender_id": execution.tender_id,
                "stage": execution.stage,
                "checkpoint": checkpoint,
            },
        )
    )
    db.commit()
    db.refresh(execution)
    return execution


def transition_execution(
    db: Session,
    *,
    execution: BidExecution,
    tender: Tender,
    user: User,
    to_stage: str,
    current_operation: str | None = None,
    package_sha256: str | None = None,
    package_version: str | None = None,
    technical_bid_hash: str | None = None,
    commercial_bid_hash: str | None = None,
    attachment_manifest_hash: str | None = None,
    portal_snapshot_sha256: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> ExecutionTransition:
    validate_stage(to_stage)
    if execution.status == "cancelled":
        raise ValueError("A cancelled execution cannot transition")
    if execution.status == "completed":
        raise ValueError("A completed execution cannot transition")
    if to_stage not in ALLOWED_TRANSITIONS.get(execution.stage, set()):
        raise ValueError(
            f"Invalid bid execution transition: {execution.stage} -> {to_stage}"
        )

    now = utc_now()
    from_stage = execution.stage
    execution.previous_stage = from_stage
    execution.stage = to_stage
    execution.current_operation = current_operation
    execution.updated_at = now
    if package_sha256 is not None:
        execution.package_sha256 = package_sha256
    if package_version is not None:
        execution.package_version = package_version
    if technical_bid_hash is not None:
        execution.technical_bid_hash = technical_bid_hash
    if commercial_bid_hash is not None:
        execution.commercial_bid_hash = commercial_bid_hash
    if attachment_manifest_hash is not None:
        execution.attachment_manifest_hash = attachment_manifest_hash
    if portal_snapshot_sha256 is not None:
        execution.portal_snapshot_sha256 = portal_snapshot_sha256
    execution.error_code = error_code
    execution.error_message = error_message
    if to_stage in {"SUBMITTED_AND_VERIFIED", "SUBMISSION_ATTEMPTED_UNVERIFIED", "SUBMISSION_FAILED"}:
        execution.status = "completed"
        execution.completed_at = now

    checkpoint = {
        "from_stage": from_stage,
        "to_stage": to_stage,
        "operation": current_operation,
        "package_sha256": execution.package_sha256,
        "package_version": execution.package_version,
    }
    db.add(execution)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=execution.company_id,
            action="bid_execution.stage_transition",
            resource_type="bid_execution",
            resource_id=execution.id,
            details={
                "tender_id": tender.id,
                "from_stage": from_stage,
                "to_stage": to_stage,
                "operation": current_operation,
                "error_code": error_code,
            },
        )
    )
    checkpoints = list(execution.checkpoints or [])
    checkpoints.append(
        {
            "id": new_id(),
            "action": "stage_transition",
            "created_at": now.isoformat(),
            "data": checkpoint,
        }
    )
    execution.checkpoints = checkpoints[-100:]
    db.commit()
    db.refresh(execution)
    return ExecutionTransition(execution, from_stage, to_stage)
