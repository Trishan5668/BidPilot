from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_company_role
from app.db.models import (
    AuditLog,
    BidExecution,
    Company,
    CompanyRole,
    Tender,
    User,
    new_id,
    utc_now,
)
from app.db.session import get_db
from app.schemas.agent import (
    BidExecutionOperationRequest,
    BidExecutionRead,
    BidExecutionTransitionRequest,
)
from app.services.bid_execution import (
    BID_EXECUTION_STAGES,
    checkpoint_execution,
    transition_execution,
)

router = APIRouter(tags=["bid executions"])
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}
READ_ROLES = {*WRITE_ROLES, CompanyRole.viewer}


def _get_scoped_execution(
    db: Session,
    company_id: str,
    tender_id: str,
    execution_id: str,
) -> BidExecution:
    execution = (
        db.query(BidExecution)
        .filter_by(
            id=execution_id,
            company_id=company_id,
            tender_id=tender_id,
        )
        .one_or_none()
    )
    if execution is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bid execution not found")
    return execution


def _get_company_tender(
    db: Session,
    company_id: str,
    tender_id: str,
) -> Tender:
    tender = (
        db.query(Tender)
        .filter_by(id=tender_id, company_id=company_id)
        .one_or_none()
    )
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")
    return tender


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/executions",
    response_model=BidExecutionRead,
)
def start_execution(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BidExecution:
    require_company_role(db, company_id, user.id, WRITE_ROLES)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    tender = _get_company_tender(db, company_id, tender_id)

    active = (
        db.query(BidExecution)
        .filter_by(company_id=company_id, tender_id=tender_id)
        .filter(BidExecution.status.in_(("active", "paused")))
        .order_by(BidExecution.created_at.desc())
        .first()
    )
    if active is not None:
        return active

    execution = BidExecution(
        id=new_id(),
        company_id=company_id,
        tender_id=tender_id,
        created_by=user.id,
        stage="TENDER_SELECTED",
        status="active",
        current_operation="Tender selected",
        checkpoints=[],
    )
    db.add(execution)
    db.flush()
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="bid_execution.started",
            resource_type="bid_execution",
            resource_id=execution.id,
            details={"tender_id": tender.id, "stage": execution.stage},
        )
    )
    db.commit()
    db.refresh(execution)
    return execution


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/executions",
    response_model=list[BidExecutionRead],
)
def list_executions(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BidExecution]:
    require_company_role(db, company_id, user.id, READ_ROLES)
    _get_company_tender(db, company_id, tender_id)
    return (
        db.query(BidExecution)
        .filter_by(company_id=company_id, tender_id=tender_id)
        .order_by(BidExecution.created_at.desc())
        .all()
    )


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/executions/{execution_id}",
    response_model=BidExecutionRead,
)
def get_execution(
    company_id: str,
    tender_id: str,
    execution_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BidExecution:
    require_company_role(db, company_id, user.id, READ_ROLES)
    return _get_scoped_execution(db, company_id, tender_id, execution_id)


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/executions/{execution_id}/transition",
    response_model=BidExecutionRead,
)
def transition(
    company_id: str,
    tender_id: str,
    execution_id: str,
    payload: BidExecutionTransitionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BidExecution:
    require_company_role(db, company_id, user.id, WRITE_ROLES)
    tender = _get_company_tender(db, company_id, tender_id)
    execution = _get_scoped_execution(db, company_id, tender_id, execution_id)
    if execution.status == "paused" and payload.to_stage != "PAUSED":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Resume this execution before applying a stage transition.",
        )
    try:
        result = transition_execution(
            db,
            execution=execution,
            tender=tender,
            user=user,
            to_stage=payload.to_stage,
            current_operation=payload.current_operation,
            package_sha256=payload.package_sha256,
            package_version=payload.package_version,
            technical_bid_hash=payload.technical_bid_hash,
            commercial_bid_hash=payload.commercial_bid_hash,
            attachment_manifest_hash=payload.attachment_manifest_hash,
            portal_snapshot_sha256=payload.portal_snapshot_sha256,
            error_code=payload.error_code,
            error_message=payload.error_message,
        )
        return result.execution
    except ValueError as cause:
        raise HTTPException(status.HTTP_409_CONFLICT, str(cause)) from cause


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/executions/{execution_id}/pause",
    response_model=BidExecutionRead,
)
def pause_execution(
    company_id: str,
    tender_id: str,
    execution_id: str,
    payload: BidExecutionOperationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BidExecution:
    require_company_role(db, company_id, user.id, WRITE_ROLES)
    tender = _get_company_tender(db, company_id, tender_id)
    execution = _get_scoped_execution(db, company_id, tender_id, execution_id)
    if execution.status == "paused":
        return execution
    if execution.status in {"cancelled", "completed"}:
        raise HTTPException(status.HTTP_409_CONFLICT, "This execution cannot be paused.")
    try:
        previous = execution.stage
        execution.status = "paused"
        execution.previous_stage = previous
        execution.stage = "PAUSED"
        execution.paused_at = utc_now()
        execution.error_code = "EXECUTION_PAUSED"
        execution.error_message = payload.reason
        return checkpoint_execution(
            db,
            execution=execution,
            user=user,
            action="bid_execution.paused",
            checkpoint={
                "tender_id": tender.id,
                "paused_from_stage": previous,
                "reason": payload.reason,
            },
        )
    except ValueError as cause:
        raise HTTPException(status.HTTP_409_CONFLICT, str(cause)) from cause


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/executions/{execution_id}/resume",
    response_model=BidExecutionRead,
)
def resume_execution(
    company_id: str,
    tender_id: str,
    execution_id: str,
    payload: BidExecutionOperationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BidExecution:
    require_company_role(db, company_id, user.id, WRITE_ROLES)
    _get_company_tender(db, company_id, tender_id)
    execution = _get_scoped_execution(db, company_id, tender_id, execution_id)
    if execution.status != "paused":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only paused executions can resume.")
    resume_stage = execution.previous_stage or "TENDER_SELECTED"
    if resume_stage not in BID_EXECUTION_STAGES or resume_stage == "PAUSED":
        resume_stage = "TENDER_SELECTED"
    execution.status = "active"
    execution.stage = resume_stage
    execution.paused_at = None
    execution.error_code = None
    execution.error_message = None
    return checkpoint_execution(
        db,
        execution=execution,
        user=user,
        action="bid_execution.resumed",
        checkpoint={"resumed_to_stage": resume_stage, "reason": payload.reason},
    )


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/executions/{execution_id}/cancel",
    response_model=BidExecutionRead,
)
def cancel_execution(
    company_id: str,
    tender_id: str,
    execution_id: str,
    payload: BidExecutionOperationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BidExecution:
    require_company_role(db, company_id, user.id, WRITE_ROLES)
    _get_company_tender(db, company_id, tender_id)
    execution = _get_scoped_execution(db, company_id, tender_id, execution_id)
    if execution.status in {"cancelled", "completed"}:
        return execution
    now = utc_now()
    execution.previous_stage = execution.stage
    execution.stage = "CANCELLED"
    execution.status = "cancelled"
    execution.cancelled_at = now
    execution.error_code = "EXECUTION_CANCELLED"
    execution.error_message = payload.reason
    return checkpoint_execution(
        db,
        execution=execution,
        user=user,
        action="bid_execution.cancelled",
        checkpoint={"reason": payload.reason},
    )


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/executions/{execution_id}/retry",
    response_model=BidExecutionRead,
)
def retry_execution(
    company_id: str,
    tender_id: str,
    execution_id: str,
    payload: BidExecutionOperationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BidExecution:
    require_company_role(db, company_id, user.id, WRITE_ROLES)
    tender = _get_company_tender(db, company_id, tender_id)
    execution = _get_scoped_execution(db, company_id, tender_id, execution_id)
    if execution.status not in {"paused", "active"}:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Retry is allowed only for paused or active recoverable executions.",
        )
    if execution.status == "paused":
        execution.status = "active"
        execution.stage = execution.previous_stage or "TENDER_SELECTED"
        execution.paused_at = None
    execution.retry_count += 1
    execution.error_code = None
    execution.error_message = None
    return checkpoint_execution(
        db,
        execution=execution,
        user=user,
        action="bid_execution.retry",
        checkpoint={
            "tender_id": tender.id,
            "retry_count": execution.retry_count,
            "reason": payload.reason,
        },
    )
