import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_company_role
from app.core.config import get_settings
from app.db.models import (
    AuditLog,
    Company,
    CompanyInvitation,
    CompanyMember,
    CompanyRole,
    User,
    new_id,
    utc_now,
)
from app.db.session import get_db
from app.schemas.invitations import (
    CompanyInvitationAccept,
    CompanyInvitationAccepted,
    CompanyInvitationCreate,
    CompanyInvitationRead,
)
from app.services.invitations import InvitationDeliveryError, send_company_invitation

router = APIRouter(tags=["company invitations"])
ADMIN_ROLES = {CompanyRole.owner, CompanyRole.admin}
logger = logging.getLogger(__name__)


def _require_company_admin(db: Session, company_id: str, user: User) -> Company:
    require_company_role(db, company_id, user.id, ADMIN_ROLES)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@router.get(
    "/companies/{company_id}/invitations",
    response_model=list[CompanyInvitationRead],
)
def list_invitations(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CompanyInvitation]:
    _require_company_admin(db, company_id, user)
    return (
        db.query(CompanyInvitation)
        .filter_by(company_id=company_id)
        .order_by(CompanyInvitation.created_at.desc())
        .limit(100)
        .all()
    )


@router.post(
    "/companies/{company_id}/invitations",
    response_model=CompanyInvitationRead,
    status_code=status.HTTP_201_CREATED,
)
def create_invitation(
    company_id: str,
    payload: CompanyInvitationCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CompanyInvitation:
    membership = require_company_role(db, company_id, user.id, ADMIN_ROLES)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    if membership.role == CompanyRole.admin and payload.role == CompanyRole.admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner can invite an admin")

    account = db.query(User).filter_by(email=str(payload.email).lower()).one_or_none()
    if account is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This email already has an account; add it from the company members screen",
        )

    now = datetime.now(timezone.utc)
    existing = (
        db.query(CompanyInvitation)
        .filter_by(company_id=company_id, email=str(payload.email).lower(), status="pending")
        .one_or_none()
    )
    if existing is not None and _as_utc(existing.expires_at) > now:
        raise HTTPException(status.HTTP_409_CONFLICT, "A pending invitation already exists")
    if existing is not None:
        existing.status = "expired"

    token = secrets.token_urlsafe(48)
    invitation = CompanyInvitation(
        id=new_id(),
        company_id=company_id,
        email=str(payload.email).lower(),
        role=payload.role,
        token_hash=_token_hash(token),
        status="pending",
        expires_at=now + timedelta(hours=get_settings().invitation_expiry_hours),
        created_by=user.id,
    )
    db.add(invitation)
    try:
        db.flush()
        db.add(
            AuditLog(
                user_id=user.id,
                company_id=company_id,
                action="company.invitation_created",
                resource_type="company_invitation",
                resource_id=invitation.id,
                details={"email": invitation.email, "role": invitation.role.value},
            )
        )
        db.commit()
        db.refresh(invitation)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A pending invitation already exists for this email",
        ) from exc

    try:
        send_company_invitation(
            email=invitation.email,
            company_name=company.name,
            token=token,
            expires_at=_as_utc(invitation.expires_at),
        )
    except InvitationDeliveryError as exc:
        invitation.status = "delivery_failed"
        db.add(
            AuditLog(
                user_id=user.id,
                company_id=company_id,
                action="company.invitation_delivery_failed",
                resource_type="company_invitation",
                resource_id=invitation.id,
                details={},
            )
        )
        db.commit()
        db.refresh(invitation)
        logger.warning(
            "Company invitation delivery failed",
            extra={"company_id": company_id, "invitation_id": invitation.id},
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Invitation was saved but could not be emailed; retry after SMTP is available",
        ) from exc
    return invitation


@router.post(
    "/companies/{company_id}/invitations/{invitation_id}/revoke",
    response_model=CompanyInvitationRead,
)
def revoke_invitation(
    company_id: str,
    invitation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CompanyInvitation:
    _require_company_admin(db, company_id, user)
    invitation = (
        db.query(CompanyInvitation)
        .filter_by(id=invitation_id, company_id=company_id)
        .one_or_none()
    )
    if invitation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found")
    if invitation.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only pending invitations can be revoked")
    invitation.status = "revoked"
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="company.invitation_revoked",
            resource_type="company_invitation",
            resource_id=invitation.id,
            details={},
        )
    )
    db.commit()
    db.refresh(invitation)
    return invitation


@router.post(
    "/invitations/accept",
    response_model=CompanyInvitationAccepted,
)
def accept_invitation(
    payload: CompanyInvitationAccept,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CompanyInvitationAccepted:
    invitation = (
        db.query(CompanyInvitation)
        .filter_by(token_hash=_token_hash(payload.token), status="pending")
        .one_or_none()
    )
    if invitation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation is invalid or no longer active")
    if _as_utc(invitation.expires_at) <= datetime.now(timezone.utc):
        invitation.status = "expired"
        db.commit()
        raise HTTPException(status.HTTP_410_GONE, "Invitation has expired")
    if invitation.email != user.email.lower():
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Sign in with the email address to which this invitation was sent",
        )
    company = db.get(Company, invitation.company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company is no longer available")
    existing = (
        db.query(CompanyMember)
        .filter_by(company_id=company.id, user_id=user.id)
        .one_or_none()
    )
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "You are already a member of this company")

    membership = CompanyMember(
        id=new_id(),
        company_id=company.id,
        user_id=user.id,
        role=invitation.role,
    )
    invitation.status = "accepted"
    invitation.accepted_by = user.id
    invitation.accepted_at = utc_now()
    db.add(membership)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company.id,
            action="company.invitation_accepted",
            resource_type="company_invitation",
            resource_id=invitation.id,
            details={"role": invitation.role.value},
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Invitation was already accepted") from exc
    return CompanyInvitationAccepted(
        company_id=company.id,
        company_name=company.name,
        role=invitation.role,
        status="accepted",
    )


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
