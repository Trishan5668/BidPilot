import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.db.models import AuditLog, User, UserSession, new_id, utc_now
from app.db.session import get_db
from app.schemas.auth import LoginRequest, MessageResponse, RegisterRequest, TokenResponse, UserRead

router = APIRouter(prefix="/auth", tags=["authentication"])
logger = logging.getLogger(__name__)
limiter = Limiter(key_func=get_remote_address)


def _issue_session(user: User, response: Response, db: Session) -> TokenResponse:
    settings = get_settings()
    session_id = new_id()
    access_token, access_expires_at = create_access_token(user.id, session_id)
    refresh_token = create_refresh_token()
    now = datetime.now(timezone.utc)
    session = UserSession(
        id=session_id,
        user_id=user.id,
        access_token_hash=hash_token(access_token),
        refresh_token_hash=hash_token(refresh_token),
        access_expires_at=access_expires_at,
        refresh_expires_at=now + timedelta(days=settings.refresh_token_days),
    )
    db.add(session)
    response.set_cookie(
        key="bidpilot_refresh",
        value=refresh_token,
        httponly=True,
        secure=settings.app_env == "production",
        samesite="none" if settings.app_env == "production" else "lax",
        path="/api/v1/auth",
        max_age=settings.refresh_token_days * 24 * 60 * 60,
    )
    return TokenResponse(access_token=access_token, expires_at=access_expires_at)


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)) -> User:
    user = User(
        email=str(payload.email).lower(),
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    try:
        db.flush()
        db.add(
            AuditLog(
                user_id=user.id,
                action="user.registered",
                resource_type="user",
                resource_id=user.id,
                details={},
            )
        )
        db.commit()
        db.refresh(user)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists") from exc
    logger.info("User registered", extra={"request_id": request.state.request_id})
    return user


@router.post("/login", response_model=TokenResponse)
@limiter.limit("5/minute")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    user = db.query(User).filter_by(email=str(payload.email).lower()).one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash) or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    result = _issue_session(user, response, db)
    db.add(
        AuditLog(
            user_id=user.id,
            action="user.logged_in",
            resource_type="user",
            resource_id=user.id,
            details={},
        )
    )
    db.commit()
    logger.info("User authenticated", extra={"request_id": request.state.request_id})
    return result


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    if request.headers.get("x-requested-with") != "BidPilot":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Refresh request rejected")
    raw_token = request.cookies.get("bidpilot_refresh")
    if not raw_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh session required")
    session = (
        db.query(UserSession)
        .filter_by(refresh_token_hash=hash_token(raw_token))
        .one_or_none()
    )
    now = datetime.now(timezone.utc)
    if (
        session is None
        or session.revoked_at is not None
        or _as_utc(session.refresh_expires_at) <= now
    ):
        response.delete_cookie("bidpilot_refresh", path="/api/v1/auth")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh session is invalid or expired")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account is not active")

    replacement = create_refresh_token()
    access_token, access_expires_at = create_access_token(user.id, session.id)
    session.refresh_token_hash = hash_token(replacement)
    session.access_token_hash = hash_token(access_token)
    session.access_expires_at = access_expires_at
    db.commit()
    settings = get_settings()
    response.set_cookie(
        key="bidpilot_refresh",
        value=replacement,
        httponly=True,
        secure=settings.app_env == "production",
        samesite="none" if settings.app_env == "production" else "lax",
        path="/api/v1/auth",
        max_age=settings.refresh_token_days * 24 * 60 * 60,
    )
    return TokenResponse(access_token=access_token, expires_at=access_expires_at)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    db.query(UserSession).filter_by(
        id=request.state.session_id,
        user_id=user.id,
        revoked_at=None,
    ).update(
        {"revoked_at": utc_now()}
    )
    db.add(
        AuditLog(
            user_id=user.id,
            action="user.logged_out",
            resource_type="user_session",
            resource_id=request.state.session_id,
            details={},
        )
    )
    db.commit()
    response.delete_cookie("bidpilot_refresh", path="/api/v1/auth")
    return MessageResponse(message="Signed out")


@router.get("/me", response_model=UserRead)
def me(user: User = Depends(get_current_user)) -> User:
    return user
