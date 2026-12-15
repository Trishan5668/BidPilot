from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_company_role
from app.db.models import (
    Approval,
    AuditLog,
    Company,
    CompanyDocument,
    CompanyMember,
    CompanyRole,
    Participation,
    Tender,
    utc_now,
    User,
    new_id,
)
from app.db.session import get_db
from app.schemas.company import CompanyCreate, CompanyRead, CompanyUpdate, DashboardSummary

router = APIRouter(tags=["companies"])
READ_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer}
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin}


@router.get("/companies", response_model=list[CompanyRead])
def list_companies(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[Company]:
    return (
        db.query(Company)
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .filter(CompanyMember.user_id == user.id, Company.is_archived.is_(False))
        .order_by(Company.name)
        .all()
    )


@router.post("/companies", response_model=CompanyRead, status_code=status.HTTP_201_CREATED)
def create_company(
    payload: CompanyCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Company:
    company = Company(**payload.model_dump(), created_by=user.id)
    db.add(company)
    db.flush()
    db.add(
        CompanyMember(
            id=new_id(),
            company_id=company.id,
            user_id=user.id,
            role=CompanyRole.owner,
        )
    )
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company.id,
            action="company.created",
            resource_type="company",
            resource_id=company.id,
            details={},
        )
    )
    db.commit()
    db.refresh(company)
    return company


@router.get("/companies/{company_id}", response_model=CompanyRead)
def get_company(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Company:
    require_company_role(db, company_id, user.id, READ_ROLES)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


@router.patch("/companies/{company_id}", response_model=CompanyRead)
def update_company(
    company_id: str,
    payload: CompanyUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Company:
    require_company_role(db, company_id, user.id, WRITE_ROLES)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(company, field, value)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company.id,
            action="company.updated",
            resource_type="company",
            resource_id=company.id,
            details={"fields": sorted(payload.model_fields_set)},
        )
    )
    db.commit()
    db.refresh(company)
    return company


@router.post("/companies/{company_id}/archive", response_model=CompanyRead)
def archive_company(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Company:
    require_company_role(db, company_id, user.id, {CompanyRole.owner})
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    company.is_archived = True
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company.id,
            action="company.archived",
            resource_type="company",
            resource_id=company.id,
            details={},
        )
    )
    db.commit()
    db.refresh(company)
    return company


@router.get("/dashboard/summary", response_model=DashboardSummary)
def dashboard_summary(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> DashboardSummary:
    company_ids = (
        select(CompanyMember.company_id)
        .join(Company, Company.id == CompanyMember.company_id)
        .where(CompanyMember.user_id == user.id, Company.is_archived.is_(False))
    )
    document_count = (
        db.query(func.count(CompanyDocument.id))
        .filter(
            CompanyDocument.company_id.in_(company_ids),
            CompanyDocument.archived_at.is_(None),
        )
        .scalar()
    )
    pending_documents = (
        db.query(func.count(CompanyDocument.id))
        .filter(
            CompanyDocument.company_id.in_(company_ids),
            CompanyDocument.status == "pending_verification",
            CompanyDocument.archived_at.is_(None),
        )
        .scalar()
    )
    active_tenders = (
        db.query(func.count(Tender.id))
        .filter(
            Tender.company_id.in_(company_ids),
            Tender.status == "open",
            (Tender.closing_at.is_(None)) | (Tender.closing_at >= utc_now()),
        )
        .scalar()
    )
    return DashboardSummary(
        company_count=db.query(func.count(Company.id))
        .filter(Company.id.in_(company_ids), Company.is_archived.is_(False))
        .scalar()
        or 0,
        document_count=document_count or 0,
        pending_document_verification_count=pending_documents or 0,
        active_tender_count=active_tenders or 0,
        matching_tender_count=None,
        tenders_requiring_attention_count=None,
        missing_document_count=None,
        pending_approval_count=None,
        recent_automation_activity_count=None,
        participation_count=None,
    )
