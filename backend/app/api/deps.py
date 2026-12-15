import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import decode_access_token, hash_token
from app.db.models import CompanyMember, CompanyRole, User, UserSession
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    try:
        claims = decode_access_token(credentials.credentials)
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc
    session = db.get(UserSession, claims["session_id"])
    if (
        session is None
        or session.user_id != claims["user_id"]
        or session.revoked_at is not None
        or session.access_token_hash != hash_token(credentials.credentials)
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session is no longer active")
    user = db.get(User, claims["user_id"])
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account is not active")
    request.state.user_id = user.id
    request.state.session_id = session.id
    return user


def require_company_role(
    db: Session,
    company_id: str,
    user_id: str,
    allowed_roles: set[CompanyRole],
) -> CompanyMember:
    membership = (
        db.query(CompanyMember)
        .filter_by(company_id=company_id, user_id=user_id)
        .one_or_none()
    )
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    if membership.role not in allowed_roles:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient company permissions")
    return membership
