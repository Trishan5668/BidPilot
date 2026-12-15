import asyncio
import hashlib
import json
import logging
import secrets
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_company_role
from app.core.config import get_settings
from app.db.models import (
    AgentDevice,
    AgentSession,
    AuditLog,
    AutomationJob,
    Company,
    CompanyMember,
    CompanyRole,
    Tender,
    User,
    new_id,
    utc_now,
)
from app.db.session import SessionLocal, get_db
from app.schemas.agent import (
    AgentDeviceCreate,
    AgentDeviceRead,
    AgentDeviceRegistered,
    AutomationJobRead,
    OpenTenderSourceRequest,
)

router = APIRouter(tags=["local agent"])
logger = logging.getLogger(__name__)
READ_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer}
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}
MAX_AGENT_MESSAGE_BYTES = 10_000


def _credential_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _official_tender_url(value: str | None) -> bool:
    if not value:
        return False
    try:
        parsed = urlsplit(value)
        hostname = (parsed.hostname or "").lower()
        return (
            parsed.scheme == "https"
            and parsed.username is None
            and parsed.password is None
            and (hostname == "gem.gov.in" or hostname.endswith(".gem.gov.in"))
            and parsed.port in (None, 443)
        )
    except ValueError:
        return False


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


@router.post(
    "/agent/devices",
    response_model=AgentDeviceRegistered,
    status_code=status.HTTP_201_CREATED,
)
def register_device(
    payload: AgentDeviceCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentDeviceRegistered:
    token = secrets.token_urlsafe(32)
    device = AgentDevice(
        id=new_id(),
        user_id=user.id,
        name=payload.name,
        credential_hash=_credential_hash(token),
    )
    db.add(device)
    db.add(
        AuditLog(
            user_id=user.id,
            action="agent_device.registered",
            resource_type="agent_device",
            resource_id=device.id,
            details={"name": device.name},
        )
    )
    db.commit()
    db.refresh(device)
    return AgentDeviceRegistered(
        id=device.id,
        name=device.name,
        revoked_at=device.revoked_at,
        last_seen_at=device.last_seen_at,
        created_at=device.created_at,
        access_token=token,
    )


@router.get("/agent/devices", response_model=list[AgentDeviceRead])
def list_devices(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AgentDevice]:
    return (
        db.query(AgentDevice)
        .filter_by(user_id=user.id)
        .order_by(AgentDevice.created_at.desc())
        .all()
    )


@router.post(
    "/agent/devices/{device_id}/revoke",
    response_model=AgentDeviceRead,
)
def revoke_device(
    device_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentDevice:
    device = (
        db.query(AgentDevice)
        .filter_by(id=device_id, user_id=user.id)
        .one_or_none()
    )
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent device not found")
    if device.revoked_at is None:
        device.revoked_at = utc_now()
        db.add(
            AuditLog(
                user_id=user.id,
                action="agent_device.revoked",
                resource_type="agent_device",
                resource_id=device.id,
                details={},
            )
        )
        db.commit()
        db.refresh(device)
    return device


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/agent/open-source",
    response_model=AutomationJobRead,
    status_code=status.HTTP_201_CREATED,
)
def queue_open_source_job(
    company_id: str,
    tender_id: str,
    payload: OpenTenderSourceRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationJob:
    _require_company(db, company_id, user, WRITE_ROLES)
    if payload.tender_id != tender_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Tender identifier mismatch")
    tender = (
        db.query(Tender)
        .filter_by(id=tender_id, company_id=company_id)
        .one_or_none()
    )
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")
    if not _official_tender_url(tender.source_url):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The tender source must be an HTTPS URL on gem.gov.in",
        )
    job = AutomationJob(
        id=new_id(),
        company_id=company_id,
        created_by=user.id,
        kind="open_tender_source",
        status="queued",
        checkpoint={"step": "queued"},
        payload={
            "action": "open_tender_source",
            "url": tender.source_url,
            "tender_id": tender.id,
            "tender_title": tender.title,
        },
    )
    db.add(job)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="agent_job.queued",
            resource_type="automation_job",
            resource_id=job.id,
            details={"kind": job.kind, "tender_id": tender.id},
        )
    )
    db.commit()
    db.refresh(job)
    return job


@router.get(
    "/companies/{company_id}/agent/jobs",
    response_model=list[AutomationJobRead],
)
def list_company_jobs(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AutomationJob]:
    _require_company(db, company_id, user)
    return (
        db.query(AutomationJob)
        .filter_by(company_id=company_id)
        .order_by(AutomationJob.created_at.desc())
        .limit(50)
        .all()
    )


@router.post(
    "/companies/{company_id}/agent/jobs/{job_id}/cancel",
    response_model=AutomationJobRead,
)
def cancel_queued_job(
    company_id: str,
    job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationJob:
    _require_company(db, company_id, user, WRITE_ROLES)
    job = (
        db.query(AutomationJob)
        .filter_by(id=job_id, company_id=company_id)
        .one_or_none()
    )
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent job not found")
    if job.status != "queued":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only queued jobs can be cancelled; ask the local agent to stop if it has started",
        )
    job.status = "cancelled"
    job.updated_at = utc_now()
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="agent_job.cancelled",
            resource_type="automation_job",
            resource_id=job.id,
            details={},
        )
    )
    db.commit()
    db.refresh(job)
    return job


def _safe_message_size(message: object) -> bool:
    try:
        return len(json.dumps(message, separators=(",", ":"), allow_nan=False).encode("utf-8")) <= MAX_AGENT_MESSAGE_BYTES
    except (TypeError, ValueError):
        return False


@router.websocket("/agent/connect")
async def connect_local_agent(websocket: WebSocket) -> None:
    settings = get_settings()
    origin = websocket.headers.get("origin")
    if origin and origin not in settings.frontend_origins:
        await websocket.close(code=1008)
        return
    if settings.app_env == "production" and websocket.url.scheme != "wss":
        await websocket.close(code=1008)
        return

    await websocket.accept()
    db: Session = SessionLocal()
    session: AgentSession | None = None
    device: AgentDevice | None = None
    try:
        try:
            authentication = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        except asyncio.TimeoutError:
            await websocket.close(code=1008)
            return
        token = authentication.get("token") if isinstance(authentication, dict) else None
        if (
            not isinstance(authentication, dict)
            or authentication.get("type") != "authenticate"
            or not isinstance(token, str)
            or len(token) < 40
        ):
            await websocket.close(code=4401)
            return
        device = (
            db.query(AgentDevice)
            .filter_by(credential_hash=_credential_hash(token), revoked_at=None)
            .one_or_none()
        )
        if device is None:
            await websocket.close(code=4401)
            return
        agent_user = db.get(User, device.user_id)
        if agent_user is None or not agent_user.is_active:
            await websocket.close(code=4401)
            return

        session = AgentSession(id=new_id(), device_id=device.id, connected_at=utc_now())
        device.last_seen_at = utc_now()
        db.add(session)
        db.commit()
        await websocket.send_json({"type": "authenticated", "device_id": device.id})

        while True:
            message = await websocket.receive_json()
            if not isinstance(message, dict) or not _safe_message_size(message):
                await websocket.close(code=1009)
                return
            db.refresh(device)
            if device.revoked_at is not None:
                await websocket.close(code=4401)
                return
            device.last_seen_at = utc_now()
            message_type = message.get("type")
            if message_type == "poll":
                job = (
                    db.query(AutomationJob)
                    .join(
                        CompanyMember,
                        CompanyMember.company_id == AutomationJob.company_id,
                    )
                    .join(Company, Company.id == AutomationJob.company_id)
                    .filter(
                        CompanyMember.user_id == agent_user.id,
                        Company.is_archived.is_(False),
                        AutomationJob.status == "queued",
                        AutomationJob.device_id.is_(None),
                        AutomationJob.company_id.is_not(None),
                    )
                    .order_by(AutomationJob.created_at)
                    .first()
                )
                if job is None:
                    db.commit()
                    await websocket.send_json({"type": "no_task"})
                    continue
                job.status = "in_progress"
                job.device_id = device.id
                job.checkpoint = {"step": "leased", "leased_at": utc_now().isoformat()}
                job.updated_at = utc_now()
                db.add(
                    AuditLog(
                        user_id=agent_user.id,
                        company_id=job.company_id,
                        action="agent_job.leased",
                        resource_type="automation_job",
                        resource_id=job.id,
                        details={"device_id": device.id},
                    )
                )
                db.commit()
                await websocket.send_json(
                    {"type": "job", "job": AutomationJobRead.model_validate(job).model_dump(mode="json")}
                )
                continue

            job_id = message.get("job_id")
            if message_type not in {"checkpoint", "complete", "fail"} or not isinstance(job_id, str):
                await websocket.close(code=1008)
                return
            job = (
                db.query(AutomationJob)
                .filter_by(id=job_id, device_id=device.id, status="in_progress")
                .one_or_none()
            )
            if job is None:
                await websocket.send_json({"type": "error", "message": "Job is not assigned to this device"})
                continue
            membership = (
                db.query(CompanyMember.id)
                .join(Company, Company.id == CompanyMember.company_id)
                .filter(
                    CompanyMember.company_id == job.company_id,
                    CompanyMember.user_id == agent_user.id,
                    Company.is_archived.is_(False),
                )
                .first()
            )
            if membership is None:
                job.status = "interrupted"
                job.device_id = None
                job.updated_at = utc_now()
                db.commit()
                await websocket.send_json({"type": "error", "message": "Company access was removed"})
                continue

            if message_type == "checkpoint":
                checkpoint = message.get("checkpoint")
                if not isinstance(checkpoint, dict) or not _safe_message_size(checkpoint):
                    await websocket.send_json({"type": "error", "message": "Invalid checkpoint"})
                    continue
                job.checkpoint = checkpoint
                job.updated_at = utc_now()
                db.commit()
                await websocket.send_json({"type": "checkpoint_saved", "job_id": job.id})
                continue

            if message_type == "complete":
                result = message.get("result")
                if not isinstance(result, dict) or not _safe_message_size(result):
                    await websocket.send_json({"type": "error", "message": "Invalid result"})
                    continue
                job.result = result
                job.status = "completed"
            else:
                message_text = message.get("message", "The local agent reported a failure.")
                if not isinstance(message_text, str):
                    await websocket.send_json({"type": "error", "message": "Invalid failure message"})
                    continue
                job.result = {"message": message_text[:1000]}
                job.status = "failed"
            job.completed_at = utc_now()
            job.updated_at = utc_now()
            db.add(
                AuditLog(
                    user_id=agent_user.id,
                    company_id=job.company_id,
                    action=f"agent_job.{job.status}",
                    resource_type="automation_job",
                    resource_id=job.id,
                    details={"device_id": device.id},
                )
            )
            db.commit()
            await websocket.send_json({"type": "job_updated", "job_id": job.id, "status": job.status})
    except WebSocketDisconnect:
        pass
    finally:
        if device is not None:
            if session is not None:
                session.disconnected_at = utc_now()
            db.query(AutomationJob).filter_by(
                device_id=device.id,
                status="in_progress",
            ).update(
                {"status": "interrupted", "updated_at": utc_now()},
                synchronize_session=False,
            )
            db.commit()
        db.close()
