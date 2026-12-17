import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta
from io import BytesIO
from urllib.parse import quote, urlsplit

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from PIL import Image, UnidentifiedImageError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_current_user, require_company_role
from app.automation.security_guard import is_blocked_field_label
from app.core.config import get_settings
from app.db.models import (
    AgentDevice,
    AgentSession,
    AttachmentVerification,
    AuditLog,
    AutomationJob,
    BidExecution,
    Company,
    CompanyMember,
    CompanyRole,
    GeneratedDocument,
    GeneratedDocumentVersion,
    PortalReconciliation,
    Tender,
    User,
    VerifiedFact,
    new_id,
    utc_now,
)
from app.db.session import SessionLocal, get_db
from app.schemas.agent import (
    AgentDeviceCreate,
    AgentDeviceRead,
    AgentDeviceRegistered,
    AgentDraftSaveRequest,
    AgentFillFieldsRequest,
    AgentInspectPageRequest,
    AgentUploadDocumentRequest,
    AttachmentVerificationRead,
    AutomationJobRead,
    FinalSubmissionAuthorizationRequest,
    OpenTenderSourceRequest,
    PortalReconciliationRead,
    SubmissionPreflightRequest,
)
from app.services.bid_package import verify_bid_package_snapshot
from app.services.browser_observations import latest_browser_job, safe_browser_observation
from app.services.eligibility import is_current_verified_fact
from app.services.storage import StorageObjectNotFound, StorageUnavailable, get_storage

router = APIRouter(tags=["local agent"])
logger = logging.getLogger(__name__)
READ_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer}
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}
MAX_AGENT_MESSAGE_BYTES = 25_000
MAX_BROWSER_PREVIEW_BYTES = 2 * 1024 * 1024


def _credential_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _attachment_slot_is_verified(
    payload: dict[str, object],
    upload: dict[str, object],
) -> bool:
    expected_slot = payload.get("target_label")
    actual_slot = upload.get("actual_slot")
    return (
        isinstance(expected_slot, str)
        and isinstance(actual_slot, str)
        and actual_slot.strip().casefold() == expected_slot.strip().casefold()
        and upload.get("filename") == payload.get("filename")
        and upload.get("sha256") == payload.get("expected_sha256")
        and upload.get("portal_attachment_entry_verified") is True
        and upload.get("status") == "PORTAL_SLOT_VERIFIED"
    )


def _record_portal_readback(
    db: Session,
    *,
    inspection_job: AutomationJob,
    result: dict[str, object],
    user_id: str,
) -> PortalReconciliation | None:
    tender_id = inspection_job.payload.get("tender_id")
    if not isinstance(tender_id, str) or not inspection_job.company_id:
        return None
    fill_jobs = (
        db.query(AutomationJob)
        .filter_by(
            company_id=inspection_job.company_id,
            kind="fill_approved_fields",
            status="completed",
        )
        .order_by(AutomationJob.created_at.desc())
        .limit(50)
        .all()
    )
    expected: dict[str, str] = {}
    for fill_job in fill_jobs:
        if fill_job.payload.get("tender_id") != tender_id:
            continue
        fields = fill_job.payload.get("fields")
        if not isinstance(fields, list):
            continue
        for field in fields:
            if not isinstance(field, dict):
                continue
            label = field.get("label")
            value_hash = field.get("value_sha256")
            if (
                isinstance(label, str)
                and isinstance(value_hash, str)
                and re.fullmatch(r"[a-f0-9]{64}", value_hash)
            ):
                expected.setdefault(label, value_hash)
    if not expected:
        return None

    actual_fields = result.get("visible_field_metadata")
    actual_by_label = {
        field["label"]: field.get("value")
        for field in actual_fields
        if isinstance(actual_fields, list)
        and isinstance(field, dict)
        and isinstance(field.get("label"), str)
    } if isinstance(actual_fields, list) else {}
    comparisons = []
    for label, expected_hash in sorted(expected.items()):
        actual_value = actual_by_label.get(label)
        actual_hash = (
            hashlib.sha256(str(actual_value).encode("utf-8")).hexdigest()
            if isinstance(actual_value, (str, bool, int, float))
            else None
        )
        comparisons.append(
            {
                "label": label,
                "expected_sha256": expected_hash,
                "actual_sha256": actual_hash,
                "status": (
                    "MATCHED"
                    if actual_hash == expected_hash
                    else "MISSING" if actual_hash is None else "MISMATCH"
                ),
            }
        )
    failures = sum(item["status"] != "MATCHED" for item in comparisons)
    intended_hash = hashlib.sha256(
        json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    actual_hash = hashlib.sha256(
        json.dumps(
            {
                item["label"]: item["actual_sha256"]
                for item in comparisons
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    active_execution = (
        db.query(BidExecution)
        .filter_by(company_id=inspection_job.company_id, tender_id=tender_id)
        .filter(BidExecution.status.in_(("active", "paused")))
        .order_by(BidExecution.created_at.desc())
        .first()
    )
    record = PortalReconciliation(
        id=new_id(),
        company_id=inspection_job.company_id,
        tender_id=tender_id,
        execution_id=active_execution.id if active_execution else None,
        inspection_job_id=inspection_job.id,
        intended_values_hash=intended_hash,
        actual_values_hash=actual_hash,
        results=comparisons,
        status="VERIFIED" if failures == 0 else "MISMATCH",
        blocking_mismatches=failures,
    )
    db.add(record)
    result["portal_reconciliation"] = {
        "id": record.id,
        "status": record.status,
        "blocking_mismatches": failures,
        "field_count": len(comparisons),
    }
    db.add(
        AuditLog(
            user_id=user_id,
            company_id=inspection_job.company_id,
            action="agent.portal_readback_reconciled",
            resource_type="tender",
            resource_id=tender_id,
            details={
                "reconciliation_id": record.id,
                "inspection_job_id": inspection_job.id,
                "status": record.status,
                "blocking_mismatches": failures,
                "field_count": len(comparisons),
            },
        )
    )
    return record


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


def _queue_job(
    db: Session,
    *,
    company_id: str,
    tender: Tender,
    user: User,
    kind: str,
    payload: dict[str, object],
    audit_details: dict[str, object] | None = None,
) -> AutomationJob:
    job = AutomationJob(
        id=new_id(),
        company_id=company_id,
        created_by=user.id,
        kind=kind,
        status="queued",
        checkpoint={"step": "queued"},
        payload=payload,
    )
    db.add(job)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="agent_job.queued",
            resource_type="automation_job",
            resource_id=job.id,
            details={
                "kind": job.kind,
                "tender_id": tender.id,
                **(audit_details or {}),
            },
        )
    )
    db.commit()
    db.refresh(job)
    return job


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


def _fact_value(fact: VerifiedFact, key: str) -> str | bool:
    candidates = (fact.normalized_value, fact.fact_value)
    for candidate in candidates:
        if not isinstance(candidate, dict) or key not in candidate:
            continue
        value = candidate[key]
        if isinstance(value, (str, bool, int, float)):
            normalized = str(value).strip() if not isinstance(value, bool) else value
            if normalized != "":
                return normalized
    raise HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "The selected source fact does not contain one unambiguous scalar value.",
    )


def _fact_value_hash(value: str | bool) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _assigned_agent_job(
    db: Session,
    *,
    device: AgentDevice,
    job_id: str,
    expected_kind: str,
) -> AutomationJob:
    job = (
        db.query(AutomationJob)
        .filter_by(
            id=job_id,
            device_id=device.id,
            status="in_progress",
            kind=expected_kind,
        )
        .one_or_none()
    )
    if job is None or job.company_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active agent job not found")
    agent_user = db.get(User, device.user_id)
    if agent_user is None or not agent_user.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active agent job not found")
    membership = (
        db.query(CompanyMember.id)
        .join(Company, Company.id == CompanyMember.company_id)
        .filter(
            CompanyMember.company_id == job.company_id,
            CompanyMember.user_id == device.user_id,
            Company.is_archived.is_(False),
        )
        .first()
    )
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active agent job not found")
    return job


def _assigned_transfer_job(
    db: Session,
    *,
    job_id: str,
    expected_kind: str,
    authorization: str | None,
) -> AutomationJob:
    if not isinstance(authorization, str) or not authorization.startswith("Bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "A one-time transfer token is required")
    transfer_token = authorization[7:].strip()
    if len(transfer_token) < 40:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "A one-time transfer token is required")
    job = (
        db.query(AutomationJob)
        .filter_by(id=job_id, kind=expected_kind, status="in_progress")
        .one_or_none()
    )
    if job is None or job.device_id is None or not isinstance(job.checkpoint, dict):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "The transfer token is invalid or expired",
        )
    checkpoint = job.checkpoint
    expected_hash = checkpoint.get("transfer_token_hash")
    expires_at = checkpoint.get("transfer_token_expires_at")
    try:
        expires = datetime.fromisoformat(str(expires_at)).astimezone(UTC)
    except ValueError:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "The transfer token is invalid or expired",
        ) from None
    if (
        not isinstance(expected_hash, str)
        or not hmac.compare_digest(_credential_hash(transfer_token), expected_hash)
        or checkpoint.get("transfer_token_used") is True
        or expires <= datetime.now(UTC)
    ):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "The transfer token is invalid or expired",
        )
    device = db.get(AgentDevice, job.device_id)
    if device is None or device.revoked_at is not None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "The transfer token is invalid or expired",
        )
    job = _assigned_agent_job(
        db,
        device=device,
        job_id=job_id,
        expected_kind=expected_kind,
    )
    job.checkpoint = {**checkpoint, "transfer_token_used": True}
    db.commit()
    return job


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


@router.get("/companies/{company_id}/agent/browser")
def read_shared_browser_state(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _require_company(db, company_id, user)
    membership = (
        db.query(CompanyMember.role)
        .filter_by(company_id=company_id, user_id=user.id)
        .one_or_none()
    )
    now = datetime.now(UTC)
    connected_devices = (
        db.query(AgentDevice, AgentSession)
        .join(CompanyMember, CompanyMember.user_id == AgentDevice.user_id)
        .join(Company, Company.id == CompanyMember.company_id)
        .join(AgentSession, AgentSession.device_id == AgentDevice.id)
        .join(User, User.id == AgentDevice.user_id)
        .filter(
            CompanyMember.company_id == company_id,
            CompanyMember.role.in_(WRITE_ROLES),
            Company.is_archived.is_(False),
            User.is_active.is_(True),
            AgentDevice.revoked_at.is_(None),
            AgentDevice.last_seen_at >= now - timedelta(seconds=45),
            AgentSession.disconnected_at.is_(None),
        )
        .order_by(AgentDevice.last_seen_at.desc())
        .all()
    )
    devices_by_id: dict[str, dict[str, object]] = {}
    for device, _session in connected_devices:
        devices_by_id.setdefault(
            device.id,
            {
                "id": device.id,
                "name": device.name,
                "last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None,
            },
        )
    latest_job = (
        db.query(AutomationJob)
        .filter(
            AutomationJob.company_id == company_id,
            AutomationJob.kind.in_(("open_tender_source", "inspect_current_page")),
        )
        .order_by(AutomationJob.updated_at.desc())
        .first()
    )
    observation_job = latest_browser_job(db, company_id)
    observation = safe_browser_observation(observation_job) if observation_job else None
    return {
        "can_control": bool(membership and membership.role in WRITE_ROLES),
        "connected": bool(devices_by_id),
        "devices": list(devices_by_id.values()),
        "latest_job": (
            {
                "id": latest_job.id,
                "kind": latest_job.kind,
                "status": latest_job.status,
                "tender_id": latest_job.payload.get("tender_id"),
                "updated_at": latest_job.updated_at.isoformat(),
            }
            if latest_job
            else None
        ),
        "latest_observation": observation,
        "screenshot_job_id": (
            observation_job.id
            if observation_job
            and isinstance(observation_job.checkpoint, dict)
            and isinstance(observation_job.checkpoint.get("browser_screenshot_key"), str)
            else None
        ),
    }


@router.post("/agent/jobs/{job_id}/browser-screenshot")
async def upload_browser_screenshot(
    job_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "image/jpeg":
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "A JPEG preview is required")
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            declared_size = int(content_length)
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid preview size") from None
        if declared_size > MAX_BROWSER_PREVIEW_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The preview is too large")
    received = bytearray()
    async for chunk in request.stream():
        received.extend(chunk)
        if len(received) > MAX_BROWSER_PREVIEW_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The preview is too large")
    image_bytes = bytes(received)
    if not image_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The preview is empty or too large")
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            if image.format != "JPEG" or image.width > 1_024 or image.height > 768:
                raise ValueError("Unexpected preview format or dimensions")
            image.verify()
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The preview is invalid",
        ) from None

    candidate = (
        db.query(AutomationJob)
        .filter_by(id=job_id, status="in_progress")
        .one_or_none()
    )
    if candidate is None or candidate.kind not in {"open_tender_source", "inspect_current_page"}:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active browser job not found")
    job = _assigned_transfer_job(
        db,
        job_id=job_id,
        expected_kind=candidate.kind,
        authorization=authorization,
    )
    if job.company_id is None or job.device_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active browser job not found")
    screenshot_hash = hashlib.sha256(image_bytes).hexdigest()
    storage_key = f"agent-browser/{job.company_id}/{job.device_id}/{job.id}.jpg"
    try:
        storage = get_storage()
        await run_in_threadpool(storage.put_bytes, storage_key, image_bytes, "image/jpeg")
    except (StorageUnavailable, RuntimeError) as exc:
        logger.warning("Browser preview storage unavailable: %s", type(exc).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The private browser preview could not be stored",
        ) from exc
    checkpoint = dict(job.checkpoint or {})
    checkpoint.update(
        {
            "browser_screenshot_key": storage_key,
            "browser_screenshot_sha256": screenshot_hash,
            "browser_screenshot_size_bytes": len(image_bytes),
            "browser_screenshot_content_type": "image/jpeg",
        }
    )
    job.checkpoint = checkpoint
    job.updated_at = utc_now()
    db.add(
        AuditLog(
            user_id=job.created_by,
            company_id=job.company_id,
            action="agent_browser.preview_captured",
            resource_type="automation_job",
            resource_id=job.id,
            details={"sha256": screenshot_hash, "size_bytes": len(image_bytes)},
        )
    )
    db.commit()
    return {"sha256": screenshot_hash, "size_bytes": len(image_bytes)}


@router.get("/companies/{company_id}/agent/jobs/{job_id}/screenshot")
def read_browser_screenshot(
    company_id: str,
    job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user)
    job = (
        db.query(AutomationJob)
        .filter(
            AutomationJob.id == job_id,
            AutomationJob.company_id == company_id,
            AutomationJob.kind.in_(("open_tender_source", "inspect_current_page")),
            AutomationJob.status == "completed",
        )
        .one_or_none()
    )
    if job is None or job.device_id is None or not isinstance(job.checkpoint, dict):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Browser preview not found")
    expected_key = f"agent-browser/{company_id}/{job.device_id}/{job.id}.jpg"
    if job.checkpoint.get("browser_screenshot_key") != expected_key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Browser preview not found")
    try:
        image_bytes = get_storage().get_bytes(expected_key)
    except StorageObjectNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Browser preview not found") from exc
    except (StorageUnavailable, RuntimeError) as exc:
        logger.warning("Browser preview storage unavailable: %s", type(exc).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The private browser preview is temporarily unavailable",
        ) from exc
    if (
        len(image_bytes) > MAX_BROWSER_PREVIEW_BYTES
        or hashlib.sha256(image_bytes).hexdigest()
        != job.checkpoint.get("browser_screenshot_sha256")
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Browser preview not found")
    return Response(
        content=image_bytes,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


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
    tender = _get_company_tender(db, company_id, tender_id)
    if not _official_tender_url(tender.source_url):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The tender source must be an HTTPS URL on gem.gov.in",
        )
    return _queue_job(
        db,
        company_id=company_id,
        tender=tender,
        user=user,
        kind="open_tender_source",
        payload={
            "action": "open_tender_source",
            "url": tender.source_url,
            "tender_id": tender.id,
            "tender_title": tender.title,
            "tender_external_id": tender.external_id,
        },
    )


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/agent/inspect-page",
    response_model=AutomationJobRead,
    status_code=status.HTTP_201_CREATED,
)
def queue_inspect_page_job(
    company_id: str,
    tender_id: str,
    payload: AgentInspectPageRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationJob:
    _require_company(db, company_id, user, WRITE_ROLES)
    if payload.tender_id != tender_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Tender identifier mismatch")
    tender = _get_company_tender(db, company_id, tender_id)
    return _queue_job(
        db,
        company_id=company_id,
        tender=tender,
        user=user,
        kind="inspect_current_page",
        payload={
            "action": "inspect_current_page",
            "tender_id": tender.id,
            "tender_title": tender.title,
            "tender_external_id": tender.external_id,
        },
    )


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/agent/save-and-verify-draft",
    response_model=AutomationJobRead,
    status_code=status.HTTP_201_CREATED,
)
def queue_save_and_verify_draft_job(
    company_id: str,
    tender_id: str,
    payload: AgentDraftSaveRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationJob:
    _require_company(db, company_id, user, WRITE_ROLES)
    if payload.tender_id != tender_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Tender identifier mismatch")
    tender = _get_company_tender(db, company_id, tender_id)
    fill_jobs = (
        db.query(AutomationJob)
        .filter_by(
            company_id=company_id,
            kind="fill_approved_fields",
            status="completed",
        )
        .order_by(AutomationJob.created_at.desc())
        .limit(100)
        .all()
    )
    expected_by_label: dict[str, dict[str, str]] = {}
    for fill_job in fill_jobs:
        if fill_job.payload.get("tender_id") != tender_id:
            continue
        fields = fill_job.payload.get("fields")
        results = (
            fill_job.result.get("field_results")
            if isinstance(fill_job.result, dict)
            else None
        )
        if not isinstance(fields, list) or not isinstance(results, list):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "A previous field fill has no verifiable result; draft save is blocked.",
            )
        result_by_label = {
            item.get("label"): item
            for item in results
            if isinstance(item, dict) and isinstance(item.get("label"), str)
        }
        for field in fields:
            if not isinstance(field, dict):
                continue
            label = field.get("label")
            if not isinstance(label, str) or label in expected_by_label:
                continue
            result = result_by_label.get(label)
            if (
                not isinstance(result, dict)
                or result.get("status") != "VERIFIED"
                or not isinstance(field.get("value_sha256"), str)
            ):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"Field {label!r} was not verified as filled; draft save is blocked.",
                )
            expected_by_label[label] = {
                "label": label,
                "value_sha256": field["value_sha256"],
            }
    if not expected_by_label:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "No successfully filled approved fields are available for draft read-back.",
        )
    return _queue_job(
        db,
        company_id=company_id,
        tender=tender,
        user=user,
        kind="save_and_verify_draft",
        payload={
            "action": "save_and_verify_draft",
            "tender_id": tender.id,
            "tender_title": tender.title,
            "tender_external_id": tender.external_id,
            "expected_fields": list(expected_by_label.values()),
        },
    )


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/agent/fill-fields",
    response_model=AutomationJobRead,
    status_code=status.HTTP_201_CREATED,
)
def queue_fill_fields_job(
    company_id: str,
    tender_id: str,
    payload: AgentFillFieldsRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationJob:
    _require_company(db, company_id, user, WRITE_ROLES)
    if payload.tender_id != tender_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Tender identifier mismatch")
    tender = _get_company_tender(db, company_id, tender_id)
    prepared_fields: list[dict[str, object]] = []
    seen_labels: set[str] = set()
    for requested in payload.fields:
        label = requested.label.strip()
        if is_blocked_field_label(label):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                (
                    "Legal declarations, credentials, security challenges, and final actions "
                    "are not automatable."
                ),
            )
        if label.casefold() in seen_labels:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "A visible field may only be mapped once per action.",
            )
        seen_labels.add(label.casefold())
        fact = db.get(VerifiedFact, requested.source_fact_id)
        if (
            fact is None
            or not is_current_verified_fact(db, fact, company_id, datetime.now(UTC).date())
        ):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Every source must be a current human-verified fact for this company.",
            )
        if re.search(r"password|otp|captcha|mfa|bank|digital.signature|dsc", fact.fact_key, re.I):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Sensitive credentials and security data cannot be mapped to browser fields.",
            )
        value = _fact_value(fact, requested.source_value_key)
        if requested.field_type in {"checkbox", "radio"} and not isinstance(value, bool):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Checkbox and radio fields require an explicitly boolean verified fact.",
            )
        if requested.field_type in {"text", "textarea", "number", "date", "select"}:
            if not isinstance(value, str) or len(value) > 2_000:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "This field type requires a verified text value.",
                )
        evidence = fact.supporting_text or json.dumps(
            fact.normalized_value or fact.fact_value,
            ensure_ascii=False,
            sort_keys=True,
        )
        if str(value).casefold() not in evidence.casefold():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "The proposed value is not present in the verified source evidence.",
            )
        prepared_fields.append(
            {
                "label": label,
                "field_type": requested.field_type,
                "source_fact_id": fact.id,
                "source_version_id": fact.source_version_id,
                "source_value_key": requested.source_value_key,
                "value_sha256": _fact_value_hash(value),
            }
        )
    return _queue_job(
        db,
        company_id=company_id,
        tender=tender,
        user=user,
        kind="fill_approved_fields",
        payload={
            "action": "fill_approved_fields",
            "tender_id": tender.id,
            "tender_title": tender.title,
            "tender_external_id": tender.external_id,
            "fields": prepared_fields,
        },
        audit_details={
            "operator_approved": True,
            "fields": [
                {
                    "label": field["label"],
                    "source_fact_id": field["source_fact_id"],
                    "source_version_id": field["source_version_id"],
                    "value_sha256": field["value_sha256"],
                }
                for field in prepared_fields
            ],
        },
    )


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/agent/upload-document",
    response_model=AutomationJobRead,
    status_code=status.HTTP_201_CREATED,
)
def queue_upload_document_job(
    company_id: str,
    tender_id: str,
    payload: AgentUploadDocumentRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationJob:
    _require_company(db, company_id, user, WRITE_ROLES)
    if payload.tender_id != tender_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Tender identifier mismatch")
    if is_blocked_field_label(payload.target_label):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Security, declaration, signing, and submission controls are not automatable.",
        )
    tender = _get_company_tender(db, company_id, tender_id)
    document = (
        db.query(GeneratedDocument)
        .filter_by(id=payload.document_id, company_id=company_id, tender_id=tender_id)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender document not found")
    if document.status != "approved":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only an explicitly approved generated document can be uploaded.",
        )
    version = (
        db.query(GeneratedDocumentVersion)
        .filter_by(
            company_id=company_id,
            generated_document_id=document.id,
            version_number=document.current_version,
        )
        .one_or_none()
    )
    if version is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The approved document version is unavailable",
        )
    filename = re.sub(r"[^A-Za-z0-9._-]+", "_", document.title).strip("._-")[:150]
    if not filename:
        filename = "approved-document"
    if not filename.lower().endswith(".docx"):
        filename += ".docx"
    return _queue_job(
        db,
        company_id=company_id,
        tender=tender,
        user=user,
        kind="upload_approved_document",
        payload={
            "action": "upload_approved_document",
            "tender_id": tender.id,
            "tender_title": tender.title,
            "tender_external_id": tender.external_id,
            "document_id": document.id,
            "document_version_id": version.id,
            "target_label": payload.target_label.strip(),
            "filename": filename,
            "expected_sha256": version.content_hash,
            "content_type": (
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            ),
        },
        audit_details={
            "operator_approved": True,
            "document_id": document.id,
            "document_version": version.version_number,
            "document_sha256": version.content_hash,
            "target_label": payload.target_label.strip(),
        },
    )


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/agent/authorize-final-submission",
    response_model=AutomationJobRead,
    status_code=status.HTTP_201_CREATED,
)
def authorize_final_submission(
    company_id: str,
    tender_id: str,
    payload: FinalSubmissionAuthorizationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationJob:
    _require_company(db, company_id, user, WRITE_ROLES)
    if payload.tender_id != tender_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Tender identifier mismatch")
    tender = (
        db.query(Tender)
        .filter_by(id=tender_id, company_id=company_id)
        .with_for_update()
        .one_or_none()
    )
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")

    package_audit = (
        db.query(AuditLog)
        .filter_by(
            company_id=company_id,
            action="bid_package.downloaded",
            resource_type="tender",
            resource_id=tender_id,
        )
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    if (
        package_audit is None
        or not isinstance(package_audit.details, dict)
        or package_audit.details.get("package_sha256") != payload.package_sha256
        or not verify_bid_package_snapshot(
            db,
            company_id=company_id,
            tender=tender,
            details=package_audit.details,
        )
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The reviewed bid package is missing, stale, or no longer matches its source evidence.",
        )

    inspection = (
        db.query(AutomationJob)
        .filter_by(
            id=payload.inspection_job_id,
            company_id=company_id,
            kind="inspect_current_page",
            status="completed",
        )
        .one_or_none()
    )
    result = inspection.result if inspection and isinstance(inspection.result, dict) else {}
    visible_buttons = result.get("visible_final_action_buttons")
    latest_inspections = (
        db.query(AutomationJob)
        .filter_by(
            company_id=company_id,
            kind="inspect_current_page",
            status="completed",
        )
        .order_by(AutomationJob.created_at.desc())
        .limit(100)
        .all()
    )
    latest_inspection_for_tender = next(
        (
            candidate
            for candidate in latest_inspections
            if candidate.payload.get("tender_id") == tender_id
        ),
        None,
    )
    if (
        inspection is None
        or latest_inspection_for_tender is None
        or latest_inspection_for_tender.id != inspection.id
        or inspection.payload.get("tender_id") != tender_id
        or inspection.created_at < package_audit.created_at
        or result.get("tender_identity_verified") is not True
        or not _official_tender_url(result.get("current_url"))
        or not re.fullmatch(
            r"[a-f0-9]{64}",
            str(result.get("review_state_sha256", "")),
        )
        or not isinstance(visible_buttons, list)
        or payload.submit_button_label not in visible_buttons
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A fresh verified inspection of this tender and its exact final control is required.",
        )

    company_jobs = (
        db.query(AutomationJob)
        .filter_by(company_id=company_id)
        .all()
    )
    if any(
        job.kind in {
            "open_tender_source",
            "fill_approved_fields",
            "upload_approved_document",
            "save_and_verify_draft",
        }
        and job.payload.get("tender_id") == tender_id
        and job.created_at > inspection.created_at
        and job.status != "cancelled"
        for job in company_jobs
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            (
                "The inspected portal state is stale because a navigation, field, "
                "or upload action was queued afterward."
            ),
        )

    previous_submissions = [
        job
        for job in company_jobs
        if job.kind == "submit_authorized_bid"
        and job.payload.get("tender_id") == tender_id
        and (
            job.status in {"queued", "in_progress", "interrupted"}
            or (
                isinstance(job.checkpoint, dict)
                and job.checkpoint.get("submission_attempt_started") is True
            )
            or (
                isinstance(job.result, dict)
                and job.result.get("submission_status")
                in {
                    "SUBMITTED_AND_VERIFIED",
                    "SUBMISSION_ATTEMPTED_UNVERIFIED",
                    "SUBMISSION_FAILED",
                }
            )
        )
    ]
    if previous_submissions:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            (
                "A final submission job already exists or may have reached GeM; "
                "inspect portal status before any recovery."
            ),
        )
    waiting_jobs = [
        job
        for job in company_jobs
        if job.kind == "submit_authorized_bid"
        and job.payload.get("tender_id") == tender_id
        and job.status == "completed"
        and isinstance(job.result, dict)
        and job.result.get("submission_status") == "WAITING_FOR_USER_AUTHENTICATION"
    ]
    if waiting_jobs and any(
        inspection.created_at <= waiting_job.completed_at
        for waiting_job in waiting_jobs
        if waiting_job.completed_at is not None
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Reinspect the tender after completing local authentication before resuming.",
        )

    job_id = new_id()
    authorization_event_id = new_id()
    job = AutomationJob(
        id=job_id,
        company_id=company_id,
        created_by=user.id,
        kind="submit_authorized_bid",
        status="queued",
        checkpoint={"step": "queued", "authorization_event_id": authorization_event_id},
        payload={
            "action": "submit_authorized_bid",
            "tender_id": tender.id,
            "tender_title": tender.title,
            "tender_external_id": tender.external_id,
            "bid_version": f"sha256:{payload.package_sha256}",
            "package_sha256": payload.package_sha256,
            "inspection_job_id": inspection.id,
            "submit_button_label": payload.submit_button_label,
        },
    )
    db.add(job)
    db.add(
        AuditLog(
            id=authorization_event_id,
            user_id=user.id,
            company_id=company_id,
            action="bid_submission.final_authorized",
            resource_type="tender",
            resource_id=tender_id,
            details={
                "automation_job_id": job_id,
                "bid_version": f"sha256:{payload.package_sha256}",
                "package_sha256": payload.package_sha256,
                "inspection_job_id": inspection.id,
                "submit_button_label": payload.submit_button_label,
            },
        )
    )
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="agent_job.queued",
            resource_type="automation_job",
            resource_id=job_id,
            details={"kind": job.kind, "tender_id": tender.id},
        )
    )
    db.commit()
    db.refresh(job)
    return job


@router.post("/agent/jobs/{job_id}/submission-preflight")
def verify_submission_preflight(
    job_id: str,
    payload: SubmissionPreflightRequest,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    job = _assigned_transfer_job(
        db,
        job_id=job_id,
        expected_kind="submit_authorized_bid",
        authorization=authorization,
    )
    tender_id = job.payload.get("tender_id")
    package_hash = job.payload.get("package_sha256")
    if (
        not isinstance(tender_id, str)
        or not isinstance(package_hash, str)
        or payload.package_sha256 != package_hash
        or job.payload.get("bid_version") != f"sha256:{package_hash}"
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "The final authorization is invalid.")
    tender = (
        db.query(Tender)
        .filter_by(id=tender_id, company_id=job.company_id)
        .one_or_none()
    )
    package_audit = (
        db.query(AuditLog)
        .filter_by(
            company_id=job.company_id,
            action="bid_package.downloaded",
            resource_type="tender",
            resource_id=tender_id,
        )
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    if (
        tender is None
        or package_audit is None
        or not isinstance(package_audit.details, dict)
        or package_audit.details.get("package_sha256") != package_hash
        or not verify_bid_package_snapshot(
            db,
            company_id=job.company_id or "",
            tender=tender,
            details=package_audit.details,
        )
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The authorized bid package changed; final submission is blocked.",
        )
    inspection = db.get(AutomationJob, job.payload.get("inspection_job_id"))
    recent_inspections = (
        db.query(AutomationJob)
        .filter_by(
            company_id=job.company_id,
            kind="inspect_current_page",
            status="completed",
        )
        .order_by(AutomationJob.created_at.desc())
        .limit(100)
        .all()
    )
    latest_inspection_for_tender = next(
        (
            candidate
            for candidate in recent_inspections
            if candidate.payload.get("tender_id") == tender_id
        ),
        None,
    )
    inspection_result = (
        inspection.result
        if inspection is not None and isinstance(inspection.result, dict)
        else {}
    )
    visible_buttons = inspection_result.get("visible_final_action_buttons")
    if (
        inspection is None
        or latest_inspection_for_tender is None
        or latest_inspection_for_tender.id != inspection.id
        or inspection.company_id != job.company_id
        or inspection.kind != "inspect_current_page"
        or inspection.status != "completed"
        or inspection.payload.get("tender_id") != tender_id
        or not _official_tender_url(inspection_result.get("current_url"))
        or not re.fullmatch(
            r"[a-f0-9]{64}",
            str(inspection_result.get("review_state_sha256", "")),
        )
        or not isinstance(visible_buttons, list)
        or job.payload.get("submit_button_label") not in visible_buttons
        or payload.review_state_sha256
        != inspection_result.get("review_state_sha256")
        or payload.current_url != inspection_result.get("current_url")
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The final authorization's page inspection is no longer available.",
        )
    prior_fill_jobs = (
        db.query(AutomationJob)
        .filter_by(
            company_id=job.company_id,
            kind="fill_approved_fields",
            status="completed",
        )
        .order_by(AutomationJob.created_at.desc())
        .limit(100)
        .all()
    )
    if any(
        fill_job.payload.get("tender_id") == tender_id
        and fill_job.created_at <= inspection.created_at
        for fill_job in prior_fill_jobs
    ):
        reconciliation = (
            db.query(PortalReconciliation)
            .filter_by(
                company_id=job.company_id,
                tender_id=tender_id,
                inspection_job_id=inspection.id,
            )
            .one_or_none()
        )
        if reconciliation is None or reconciliation.status != "VERIFIED":
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Portal read-back did not verify every previously filled field.",
            )
    later_mutation = (
        db.query(AutomationJob)
        .filter_by(company_id=job.company_id)
        .all()
    )
    if any(
        candidate.kind in {
            "open_tender_source",
            "fill_approved_fields",
            "upload_approved_document",
        }
        and candidate.payload.get("tender_id") == tender_id
        and candidate.created_at > inspection.created_at
        and candidate.status != "cancelled"
        for candidate in later_mutation
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A navigation, field, or upload action changed the bid after authorization.",
        )

    job.checkpoint = {
        **(job.checkpoint if isinstance(job.checkpoint, dict) else {}),
        "step": "submission_attempt_started",
        "submission_attempt_started": True,
        "submission_attempt_started_at": utc_now().isoformat(),
    }
    db.add(
        AuditLog(
            user_id=job.created_by,
            company_id=job.company_id,
            action="bid_submission.attempt_started",
            resource_type="automation_job",
            resource_id=job.id,
            details={"package_sha256": package_hash, "tender_id": tender_id},
        )
    )
    db.commit()
    return {
        "package_sha256": package_hash,
        "bid_version": job.payload.get("bid_version"),
        "submit_button_label": job.payload.get("submit_button_label"),
        "inspection_state_sha256": inspection_result["review_state_sha256"],
        "inspection_url": inspection_result["current_url"],
        "submission_attempt_started": True,
    }


@router.get("/agent/jobs/{job_id}/fields")
def download_approved_field_values(
    job_id: str,
    response: Response,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    job = _assigned_transfer_job(
        db,
        job_id=job_id,
        expected_kind="fill_approved_fields",
        authorization=authorization,
    )
    values: list[dict[str, object]] = []
    for mapping in job.payload.get("fields", []):
        if not isinstance(mapping, dict):
            raise HTTPException(status.HTTP_409_CONFLICT, "The approved field mapping is invalid")
        if is_blocked_field_label(str(mapping.get("label", ""))):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "The mapping targets a protected human-only field.",
            )
        fact = db.get(VerifiedFact, mapping.get("source_fact_id"))
        if (
            fact is None
            or job.company_id is None
            or not is_current_verified_fact(db, fact, job.company_id, datetime.now(UTC).date())
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "A verified source changed or expired; the field action was stopped.",
            )
        value = _fact_value(fact, str(mapping.get("source_value_key", "")))
        if _fact_value_hash(value) != mapping.get("value_sha256"):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "A verified source changed; the field action was stopped.",
            )
        values.append(
            {
                "label": mapping["label"],
                "field_type": mapping["field_type"],
                "source_fact_id": fact.id,
                "source_version_id": fact.source_version_id,
                "value": value,
            }
        )
    return {"fields": values}


@router.get("/agent/jobs/{job_id}/file")
def download_approved_job_file(
    job_id: str,
    response: Response,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Response:
    response.headers["Cache-Control"] = "no-store"
    job = _assigned_transfer_job(
        db,
        job_id=job_id,
        expected_kind="upload_approved_document",
        authorization=authorization,
    )
    document = (
        db.query(GeneratedDocument)
        .filter_by(
            id=job.payload.get("document_id"),
            company_id=job.company_id,
            tender_id=job.payload.get("tender_id"),
            status="approved",
        )
        .one_or_none()
    )
    if document is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The selected document is no longer approved for this tender.",
        )
    version = (
        db.query(GeneratedDocumentVersion)
        .filter_by(
            company_id=job.company_id,
            generated_document_id=document.id,
            version_number=document.current_version,
        )
        .one_or_none()
    )
    expected_hash = job.payload.get("expected_sha256")
    if version is None or version.content_hash != expected_hash:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The approved document version changed after this upload was queued.",
        )
    try:
        content = get_storage().get_bytes(version.storage_key)
    except StorageObjectNotFound as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Approved document content not found",
        ) from exc
    except StorageUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Private document storage is unavailable",
        ) from exc
    if hashlib.sha256(content).hexdigest() != expected_hash:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The stored document bytes do not match the approved version hash.",
        )
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "Approved document exceeds upload limit",
        )
    safe_filename = str(job.payload.get("filename", "approved-document.docx"))
    db.add(
        AuditLog(
            user_id=job.created_by,
            company_id=job.company_id,
            action="agent_job.approved_file_downloaded",
            resource_type="automation_job",
            resource_id=job.id,
            details={"document_id": document.id, "sha256": expected_hash},
        )
    )
    db.commit()
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(safe_filename)}",
            "Content-Length": str(len(content)),
            "Cache-Control": "no-store",
        },
    )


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


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/attachment-verifications",
    response_model=list[AttachmentVerificationRead],
)
def list_attachment_verifications(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AttachmentVerification]:
    _require_company(db, company_id, user)
    _get_company_tender(db, company_id, tender_id)
    return (
        db.query(AttachmentVerification)
        .filter_by(company_id=company_id, tender_id=tender_id)
        .order_by(AttachmentVerification.created_at.desc())
        .limit(100)
        .all()
    )


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/portal-reconciliations",
    response_model=list[PortalReconciliationRead],
)
def list_portal_reconciliations(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PortalReconciliation]:
    _require_company(db, company_id, user)
    _get_company_tender(db, company_id, tender_id)
    return (
        db.query(PortalReconciliation)
        .filter_by(company_id=company_id, tender_id=tender_id)
        .order_by(PortalReconciliation.created_at.desc())
        .limit(100)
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
        serialized = json.dumps(message, separators=(",", ":"), allow_nan=False)
        return len(serialized.encode("utf-8")) <= MAX_AGENT_MESSAGE_BYTES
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
        except TimeoutError:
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
                        CompanyMember.role.in_(WRITE_ROLES),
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
                checkpoint: dict[str, object] = {
                    "step": "leased",
                    "leased_at": utc_now().isoformat(),
                }
                transfer_token = None
                if job.kind in {
                    "open_tender_source",
                    "inspect_current_page",
                    "fill_approved_fields",
                    "upload_approved_document",
                    "submit_authorized_bid",
                }:
                    transfer_token = secrets.token_urlsafe(32)
                    checkpoint.update(
                        {
                            "transfer_token_hash": _credential_hash(transfer_token),
                            "transfer_token_expires_at": (
                                datetime.now(UTC) + timedelta(minutes=5)
                            ).isoformat(),
                            "transfer_token_used": False,
                        }
                    )
                job.checkpoint = checkpoint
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
                job_data = AutomationJobRead.model_validate(job).model_dump(mode="json")
                if transfer_token is not None:
                    job_data["transfer_token"] = transfer_token
                await websocket.send_json(
                    {
                        "type": "job",
                        "job": job_data,
                    }
                )
                continue

            job_id = message.get("job_id")
            if message_type not in {"checkpoint", "complete", "fail"} or not isinstance(
                job_id, str
            ):
                await websocket.close(code=1008)
                return
            job = (
                db.query(AutomationJob)
                .filter_by(id=job_id, device_id=device.id, status="in_progress")
                .one_or_none()
            )
            if job is None:
                await websocket.send_json(
                    {"type": "error", "message": "Job is not assigned to this device"}
                )
                continue
            membership = (
                db.query(CompanyMember.id)
                .join(Company, Company.id == CompanyMember.company_id)
                .filter(
                    CompanyMember.company_id == job.company_id,
                    CompanyMember.user_id == agent_user.id,
                    CompanyMember.role.in_(WRITE_ROLES),
                    Company.is_archived.is_(False),
                )
                .first()
            )
            if membership is None:
                job.status = "interrupted"
                job.device_id = None
                job.updated_at = utc_now()
                db.commit()
                await websocket.send_json(
                    {"type": "error", "message": "Company access was removed"}
                )
                continue

            if message_type in {"complete", "fail"}:
                db.refresh(job)
            if message_type == "checkpoint":
                checkpoint = message.get("checkpoint")
                if not isinstance(checkpoint, dict) or not _safe_message_size(checkpoint):
                    await websocket.send_json({"type": "error", "message": "Invalid checkpoint"})
                    continue
                db.refresh(job)
                transfer_state = {
                    key: value
                    for key, value in (job.checkpoint or {}).items()
                    if key.startswith("transfer_token_")
                    or key.startswith("browser_screenshot_")
                }
                job.checkpoint = {**transfer_state, **checkpoint}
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
                if job.kind in {"inspect_current_page", "save_and_verify_draft"}:
                    reconciliation_result = result
                    if job.kind == "save_and_verify_draft":
                        readback = result.get("draft_readback")
                        if isinstance(readback, dict):
                            reconciliation_result = {
                                **result,
                                "visible_field_metadata": readback.get(
                                    "visible_field_metadata", []
                                ),
                            }
                    _record_portal_readback(
                        db,
                        inspection_job=job,
                        result=reconciliation_result,
                        user_id=agent_user.id,
                    )
                if job.kind == "upload_approved_document":
                    upload = result.get("upload")
                    if not isinstance(upload, dict):
                        upload = {}
                    expected_slot = job.payload.get("target_label")
                    actual_slot = upload.get("actual_slot")
                    filename = upload.get("filename")
                    file_hash = upload.get("sha256")
                    slot_readback = upload.get("portal_attachment_entry_verified") is True
                    verified = _attachment_slot_is_verified(job.payload, upload)
                    reported_size = upload.get("size_bytes")
                    try:
                        expected_size = int(reported_size)
                    except (TypeError, ValueError):
                        expected_size = 0
                    if expected_size < 0:
                        expected_size = 0
                    verification = AttachmentVerification(
                        id=new_id(),
                        company_id=job.company_id,
                        tender_id=str(job.payload.get("tender_id", "")),
                        document_id=str(job.payload.get("document_id", "")),
                        document_version_id=(
                            str(job.payload["document_version_id"])
                            if job.payload.get("document_version_id")
                            else None
                        ),
                        automation_job_id=job.id,
                        expected_slot=(
                            expected_slot[:160] if isinstance(expected_slot, str) else ""
                        ),
                        actual_slot=actual_slot[:160] if isinstance(actual_slot, str) else None,
                        filename=(
                            filename[:255] if isinstance(filename, str)
                            else str(job.payload.get("filename", ""))[:255]
                        ),
                        sha256=str(job.payload.get("expected_sha256", ""))[:64],
                        mime_type=str(
                            upload.get(
                                "mime_type",
                                job.payload.get("content_type", "application/octet-stream"),
                            )
                        )[:120],
                        size_bytes=expected_size,
                        upload_result=str(upload.get("status", "UNKNOWN"))[:40],
                        portal_readback_result={
                            "result": str(upload.get("portal_readback_result", ""))[:500],
                            "attachment_entry_verified": slot_readback,
                            "reported_filename": filename,
                            "reported_sha256": file_hash,
                        },
                        status="PORTAL_SLOT_VERIFIED" if verified else "UPLOAD_ACCEPTED_UNVERIFIED",
                        verified_at=utc_now() if verified else None,
                    )
                    db.add(verification)
                    db.add(
                        AuditLog(
                            user_id=agent_user.id,
                            company_id=job.company_id,
                            action="agent_attachment.verification_recorded",
                            resource_type="tender",
                            resource_id=job.payload.get("tender_id"),
                            details={
                                "verification_id": verification.id,
                                "document_id": verification.document_id,
                                "expected_slot": verification.expected_slot,
                                "actual_slot": verification.actual_slot,
                                "sha256": verification.sha256,
                                "status": verification.status,
                            },
                        )
                    )
            else:
                message_text = message.get("message", "The local agent reported a failure.")
                if not isinstance(message_text, str):
                    await websocket.send_json(
                        {"type": "error", "message": "Invalid failure message"}
                    )
                    continue
                failure_result: dict[str, object] = {"message": message_text[:1000]}
                if (
                    job.kind == "submit_authorized_bid"
                    and isinstance(job.checkpoint, dict)
                    and job.checkpoint.get("submission_attempt_started") is True
                ):
                    failure_result["submission_status"] = "SUBMISSION_ATTEMPTED_UNVERIFIED"
                job.result = failure_result
                job.status = "failed"
            job.completed_at = utc_now()
            job.updated_at = utc_now()
            audit_details: dict[str, object] = {"device_id": device.id}
            if job.kind == "submit_authorized_bid":
                audit_details.update(
                    {
                        "package_sha256": job.payload.get("package_sha256"),
                        "submission_status": (
                            job.result.get("submission_status")
                            if isinstance(job.result, dict)
                            else None
                        ),
                        "submission_reference": (
                            job.result.get("submission_reference")
                            if isinstance(job.result, dict)
                            else None
                        ),
                    }
                )
            db.add(
                AuditLog(
                    user_id=agent_user.id,
                    company_id=job.company_id,
                    action=f"agent_job.{job.status}",
                    resource_type="automation_job",
                    resource_id=job.id,
                    details=audit_details,
                )
            )
            db.commit()
            await websocket.send_json(
                {"type": "job_updated", "job_id": job.id, "status": job.status}
            )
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
