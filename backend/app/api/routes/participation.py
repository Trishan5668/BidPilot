from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_company_role
from app.db.models import (
    AuditLog,
    Company,
    CompanyRole,
    EligibilityCheck,
    GeneratedDocument,
    Participation,
    ParticipationEvent,
    Tender,
    User,
    new_id,
    utc_now,
)
from app.db.session import get_db
from app.schemas.participation import (
    HumanSubmissionRecord,
    ParticipationChecklistUpdate,
    ParticipationCreate,
    ParticipationEventRead,
    ParticipationRead,
    ParticipationReviewDecision,
)

router = APIRouter(tags=["guided participation"])
READ_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer}
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}
REVIEW_ROLES = {CompanyRole.owner, CompanyRole.admin}
CHECKLIST_KEYS = (
    "legal_compliance_confirmed",
    "eligibility_reviewed",
    "documents_reviewed",
    "commercial_terms_reviewed",
)


def _require_company(
    db: Session,
    company_id: str,
    user: User,
    roles: set[CompanyRole] = READ_ROLES,
) -> Company:
    require_company_role(db, company_id, user.id, roles)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _get_participation(
    db: Session,
    company_id: str,
    participation_id: str,
) -> Participation:
    participation = (
        db.query(Participation)
        .filter_by(id=participation_id, company_id=company_id)
        .one_or_none()
    )
    if participation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Participation record not found")
    return participation


def _event(
    db: Session,
    *,
    user: User,
    participation: Participation,
    action: str,
    details: dict[str, object] | None = None,
) -> None:
    db.add(
        ParticipationEvent(
            id=new_id(),
            company_id=participation.company_id,
            participation_id=participation.id,
            actor_id=user.id,
            action=action,
            details=details or {},
        )
    )
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=participation.company_id,
            action=f"participation.{action}",
            resource_type="participation",
            resource_id=participation.id,
            details=details or {},
        )
    )


def _validate_evidence(
    db: Session,
    *,
    company_id: str,
    tender_id: str,
    eligibility_check_id: str | None,
    generated_document_id: str | None,
) -> tuple[EligibilityCheck | None, GeneratedDocument | None]:
    check: EligibilityCheck | None = None
    document: GeneratedDocument | None = None
    if eligibility_check_id:
        check = (
            db.query(EligibilityCheck)
            .filter_by(
                id=eligibility_check_id,
                company_id=company_id,
                tender_id=tender_id,
            )
            .one_or_none()
        )
        if check is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                "Eligibility report not found for this company and tender",
            )
    if generated_document_id:
        document = (
            db.query(GeneratedDocument)
            .filter_by(id=generated_document_id, company_id=company_id)
            .one_or_none()
        )
        if document is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Generated document not found")
        if document.status != "approved":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Only an independently approved document can be attached",
            )
        if document.tender_id not in {None, tender_id}:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Generated document is attached to a different tender",
            )
    return check, document


@router.post(
    "/companies/{company_id}/participations",
    response_model=ParticipationRead,
    status_code=status.HTTP_201_CREATED,
)
def create_participation(
    company_id: str,
    payload: ParticipationCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Participation:
    _require_company(db, company_id, user, WRITE_ROLES)
    tender = (
        db.query(Tender)
        .filter_by(id=payload.tender_id, company_id=company_id)
        .one_or_none()
    )
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")
    _validate_evidence(
        db,
        company_id=company_id,
        tender_id=tender.id,
        eligibility_check_id=payload.eligibility_check_id,
        generated_document_id=payload.generated_document_id,
    )
    participation = Participation(
        id=new_id(),
        company_id=company_id,
        tender_id=tender.id,
        status="draft",
        eligibility_check_id=payload.eligibility_check_id,
        generated_document_id=payload.generated_document_id,
        checklist={key: False for key in CHECKLIST_KEYS},
        created_by=user.id,
    )
    db.add(participation)
    _event(db, user=user, participation=participation, action="created")
    db.commit()
    db.refresh(participation)
    return participation


@router.get(
    "/companies/{company_id}/participations",
    response_model=list[ParticipationRead],
)
def list_participations(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Participation]:
    _require_company(db, company_id, user)
    return (
        db.query(Participation)
        .filter_by(company_id=company_id)
        .order_by(Participation.updated_at.desc())
        .all()
    )


@router.get(
    "/companies/{company_id}/participations/review-queue",
    response_model=list[ParticipationRead],
)
def list_participation_review_queue(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Participation]:
    _require_company(db, company_id, user, REVIEW_ROLES)
    return (
        db.query(Participation)
        .filter_by(company_id=company_id, status="awaiting_human_review")
        .order_by(Participation.updated_at)
        .all()
    )


@router.get(
    "/companies/{company_id}/participations/{participation_id}",
    response_model=ParticipationRead,
)
def get_participation(
    company_id: str,
    participation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Participation:
    _require_company(db, company_id, user)
    return _get_participation(db, company_id, participation_id)


@router.get(
    "/companies/{company_id}/participations/{participation_id}/events",
    response_model=list[ParticipationEventRead],
)
def list_participation_events(
    company_id: str,
    participation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ParticipationEvent]:
    _require_company(db, company_id, user)
    _get_participation(db, company_id, participation_id)
    return (
        db.query(ParticipationEvent)
        .filter_by(company_id=company_id, participation_id=participation_id)
        .order_by(ParticipationEvent.created_at.desc())
        .all()
    )


@router.patch(
    "/companies/{company_id}/participations/{participation_id}/checklist",
    response_model=ParticipationRead,
)
def update_participation_checklist(
    company_id: str,
    participation_id: str,
    payload: ParticipationChecklistUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Participation:
    _require_company(db, company_id, user, WRITE_ROLES)
    participation = _get_participation(db, company_id, participation_id)
    if participation.status not in {"draft", "preparing"}:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The review checklist is locked after submission for human review",
        )
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No checklist changes supplied")
    participation.checklist = {
        **{key: False for key in CHECKLIST_KEYS},
        **(participation.checklist or {}),
        **changes,
    }
    if participation.status == "draft":
        participation.status = "preparing"
    participation.updated_at = utc_now()
    _event(
        db,
        user=user,
        participation=participation,
        action="checklist_updated",
        details={"fields": sorted(changes)},
    )
    db.commit()
    db.refresh(participation)
    return participation


@router.post(
    "/companies/{company_id}/participations/{participation_id}/submit-for-review",
    response_model=ParticipationRead,
)
def submit_participation_for_review(
    company_id: str,
    participation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Participation:
    _require_company(db, company_id, user, WRITE_ROLES)
    participation = _get_participation(db, company_id, participation_id)
    if participation.status != "preparing":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Participation must be in preparation before internal review",
        )
    if any(not participation.checklist.get(key, False) for key in CHECKLIST_KEYS):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Complete every human checklist item before requesting review",
        )
    check, document = _validate_evidence(
        db,
        company_id=company_id,
        tender_id=participation.tender_id,
        eligibility_check_id=participation.eligibility_check_id,
        generated_document_id=participation.generated_document_id,
    )
    if check is None or check.status == "NOT_READY":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Attach a current eligibility report that is not marked NOT_READY",
        )
    if document is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Attach an independently approved bid document",
        )
    tender = db.get(Tender, participation.tender_id)
    closing_at = tender.closing_at if tender is not None else None
    if closing_at is not None and closing_at.tzinfo is None:
        closing_at = closing_at.replace(tzinfo=timezone.utc)
    if (
        tender is None
        or tender.status != "open"
        or (
            closing_at is not None
            and closing_at < datetime.now(timezone.utc)
        )
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Tender is not currently open for preparation",
        )
    participation.status = "awaiting_human_review"
    participation.updated_at = utc_now()
    _event(
        db,
        user=user,
        participation=participation,
        action="submitted_for_human_review",
        details={
            "eligibility_check_id": check.id,
            "eligibility_status": check.status,
            "generated_document_id": document.id,
        },
    )
    db.commit()
    db.refresh(participation)
    return participation


@router.patch(
    "/companies/{company_id}/participations/{participation_id}/review",
    response_model=ParticipationRead,
)
def review_participation(
    company_id: str,
    participation_id: str,
    payload: ParticipationReviewDecision,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Participation:
    _require_company(db, company_id, user, REVIEW_ROLES)
    participation = _get_participation(db, company_id, participation_id)
    if participation.status != "awaiting_human_review":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Participation is not awaiting human review",
        )
    if participation.created_by == user.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "The requester cannot approve their own participation",
        )
    participation.status = (
        "ready_for_submission" if payload.status == "approved" else "preparing"
    )
    participation.reviewed_by = user.id
    participation.reviewed_at = utc_now()
    participation.review_note = payload.review_note
    participation.updated_at = utc_now()
    _event(
        db,
        user=user,
        participation=participation,
        action=f"review_{payload.status}",
        details={"review_note": payload.review_note},
    )
    db.commit()
    db.refresh(participation)
    return participation


@router.post(
    "/companies/{company_id}/participations/{participation_id}/record-submission",
    response_model=ParticipationRead,
)
def record_human_submission(
    company_id: str,
    participation_id: str,
    payload: HumanSubmissionRecord,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Participation:
    _require_company(db, company_id, user, WRITE_ROLES)
    participation = _get_participation(db, company_id, participation_id)
    if participation.status != "ready_for_submission":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Participation must pass independent human review before recording submission",
        )
    participation.status = "recorded_as_submitted"
    participation.external_reference = payload.external_reference
    participation.submitted_at = utc_now()
    participation.updated_at = utc_now()
    _event(
        db,
        user=user,
        participation=participation,
        action="human_submission_recorded",
        details={
            "external_reference": payload.external_reference,
            "human_attested": True,
            "portal_action_performed_by_bidpilot": False,
        },
    )
    db.commit()
    db.refresh(participation)
    return participation


@router.post(
    "/companies/{company_id}/participations/{participation_id}/withdraw",
    response_model=ParticipationRead,
)
def withdraw_participation(
    company_id: str,
    participation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Participation:
    _require_company(db, company_id, user, WRITE_ROLES)
    participation = _get_participation(db, company_id, participation_id)
    if participation.status in {"recorded_as_submitted", "withdrawn"}:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Submitted or already withdrawn participation cannot be withdrawn",
        )
    participation.status = "withdrawn"
    participation.updated_at = utc_now()
    _event(db, user=user, participation=participation, action="withdrawn")
    db.commit()
    db.refresh(participation)
    return participation
