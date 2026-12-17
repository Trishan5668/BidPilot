from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_company_role
from app.core.config import get_settings
from app.db.models import (
    BidExecution,
    CommercialBid,
    Company,
    CompanyRole,
    TechnicalBid,
    Tender,
    User,
)
from app.db.session import get_db
from app.schemas.agent import (
    CommercialBidBuildRequest,
    GeminiOrchestrationRequest,
    GeminiSmokeTestRequest,
)
from app.services.bid_preparation import (
    build_commercial_bid,
    build_technical_bid,
    reconcile_annexure_requirements,
)
from app.services.gemini_orchestration import GeminiOrchestrator

router = APIRouter(tags=["bid preparation"])
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}


def _scope(
    db: Session,
    company_id: str,
    tender_id: str,
    execution_id: str | None,
    user: User,
) -> tuple[Company, Tender, BidExecution | None]:
    require_company_role(db, company_id, user.id, WRITE_ROLES)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    tender = (
        db.query(Tender)
        .filter_by(id=tender_id, company_id=company_id)
        .one_or_none()
    )
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")
    execution = None
    if execution_id:
        execution = (
            db.query(BidExecution)
            .filter_by(id=execution_id, company_id=company_id, tender_id=tender_id)
            .one_or_none()
        )
        if execution is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Bid execution not found")
    return company, tender, execution


@router.post("/companies/{company_id}/tenders/{tender_id}/requirements/reconcile")
def reconcile_requirements(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _, tender, _ = _scope(db, company_id, tender_id, None, user)
    rows = reconcile_annexure_requirements(
        db,
        company_id=company_id,
        tender=tender,
        user=user,
    )
    return {"requirements": rows}


@router.post("/companies/{company_id}/tenders/{tender_id}/technical-bid")
def create_technical_bid(
    company_id: str,
    tender_id: str,
    execution_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _, tender, execution = _scope(db, company_id, tender_id, execution_id, user)
    bid = build_technical_bid(
        db,
        company_id=company_id,
        tender=tender,
        execution_id=execution.id if execution else None,
        user=user,
    )
    return {
        "id": bid.id,
        "status": bid.status,
        "content_hash": bid.content_hash,
        "readiness": bid.readiness,
        "fields": bid.fields,
    }


@router.post("/companies/{company_id}/tenders/{tender_id}/commercial-bid")
def create_commercial_bid(
    company_id: str,
    tender_id: str,
    payload: CommercialBidBuildRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _, tender, execution = _scope(
        db,
        company_id,
        tender_id,
        payload.execution_id,
        user,
    )
    bid = build_commercial_bid(
        db,
        company_id=company_id,
        tender=tender,
        execution_id=execution.id if execution else None,
        user=user,
        currency=payload.currency,
        items=[item.model_dump() for item in payload.items],
    )
    return {
        "id": bid.id,
        "status": bid.status,
        "content_hash": bid.content_hash,
        "currency": bid.currency,
        "items": bid.items,
        "totals": bid.totals,
        "calculation_trace": bid.calculation_trace,
        "validation_errors": bid.validation_errors,
    }


@router.post("/companies/{company_id}/tenders/{tender_id}/gemini-orchestrate")
def run_gemini_orchestration(
    company_id: str,
    tender_id: str,
    payload: GeminiOrchestrationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _, tender, execution = _scope(
        db,
        company_id,
        tender_id,
        payload.execution_id,
        user,
    )
    settings = get_settings()
    if not settings.ai_enabled:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Gemini orchestration is disabled; enable AI with operator consent.",
        )
    orchestrator = GeminiOrchestrator(
        db,
        company_id=company_id,
        tender=tender,
        execution=execution,
        user=user,
        settings=settings,
    )
    try:
        result = orchestrator.run_goal(payload.goal)
    except RuntimeError as cause:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(cause)) from cause
    return {
        "mode": result.mode,
        "tool_calls": result.tool_calls,
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
    }


@router.post("/companies/{company_id}/tenders/{tender_id}/gemini-smoke-test")
def run_gemini_smoke_test(
    company_id: str,
    tender_id: str,
    payload: GeminiSmokeTestRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _, tender, execution = _scope(
        db,
        company_id,
        tender_id,
        payload.execution_id,
        user,
    )
    settings = get_settings()
    if not settings.ai_enabled:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Gemini is operator-disabled; enable AI with approved budget before testing.",
        )
    orchestrator = GeminiOrchestrator(
        db,
        company_id=company_id,
        tender=tender,
        execution=execution,
        user=user,
        settings=settings,
    )
    try:
        return orchestrator.run_smoke_test()
    except RuntimeError as cause:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(cause)) from cause


@router.get("/companies/{company_id}/tenders/{tender_id}/technical-bid")
def get_technical_bid(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_company_role(db, company_id, user.id, WRITE_ROLES)
    bid = (
        db.query(TechnicalBid)
        .filter_by(company_id=company_id, tender_id=tender_id)
        .one_or_none()
    )
    if bid is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Technical bid not found")
    return {
        "id": bid.id,
        "status": bid.status,
        "content_hash": bid.content_hash,
        "readiness": bid.readiness,
        "fields": bid.fields,
    }


@router.get("/companies/{company_id}/tenders/{tender_id}/commercial-bid")
def get_commercial_bid(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_company_role(db, company_id, user.id, WRITE_ROLES)
    bid = (
        db.query(CommercialBid)
        .filter_by(company_id=company_id, tender_id=tender_id)
        .one_or_none()
    )
    if bid is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Commercial bid not found")
    return {
        "id": bid.id,
        "status": bid.status,
        "content_hash": bid.content_hash,
        "currency": bid.currency,
        "items": bid.items,
        "totals": bid.totals,
        "calculation_trace": bid.calculation_trace,
        "validation_errors": bid.validation_errors,
    }
