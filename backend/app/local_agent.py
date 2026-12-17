import asyncio
import base64
import getpass
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

import httpx
import websockets
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from websockets.exceptions import ConnectionClosed

from app.automation.browser_manager import BrowserSessionManager, default_profile_directory
from app.automation.form_filler import fill_approved_fields
from app.automation.gem_adapters import save_gem_draft, verify_gem_draft_readback
from app.automation.page_inspector import inspect_visible_page
from app.automation.security_guard import (
    is_blocked_field_label,
    is_official_gem_url,
    page_authentication_state,
    require_safe_page,
)
from app.automation.upload_manager import upload_approved_file

MAX_MESSAGE_BYTES = 32_000
MAX_APPROVED_DOWNLOAD_BYTES = 25 * 1024 * 1024
MAX_BROWSER_PREVIEW_BYTES = 2 * 1024 * 1024


class OpenTenderSourcePayload(BaseModel):
    action: Literal["open_tender_source"]
    url: str
    tender_title: str = "tender source"
    tender_id: str
    tender_external_id: str

    model_config = ConfigDict(extra="forbid")


class OpenTenderSourceJob(BaseModel):
    id: str
    kind: Literal["open_tender_source"]
    transfer_token: str | None = Field(default=None, min_length=40, max_length=128)
    payload: OpenTenderSourcePayload

    model_config = ConfigDict(extra="ignore")


class InspectCurrentPagePayload(BaseModel):
    action: Literal["inspect_current_page"]
    tender_id: str
    tender_title: str
    tender_external_id: str

    model_config = ConfigDict(extra="forbid")


class InspectCurrentPageJob(BaseModel):
    id: str
    kind: Literal["inspect_current_page"]
    transfer_token: str | None = Field(default=None, min_length=40, max_length=128)
    payload: InspectCurrentPagePayload

    model_config = ConfigDict(extra="ignore")


class DraftFieldExpectation(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    value_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    model_config = ConfigDict(extra="forbid")


class SaveAndVerifyDraftPayload(BaseModel):
    action: Literal["save_and_verify_draft"]
    tender_id: str
    tender_title: str
    tender_external_id: str
    expected_fields: list[DraftFieldExpectation] = Field(min_length=1, max_length=20)

    model_config = ConfigDict(extra="forbid")


class SaveAndVerifyDraftJob(BaseModel):
    id: str
    kind: Literal["save_and_verify_draft"]
    payload: SaveAndVerifyDraftPayload

    model_config = ConfigDict(extra="ignore")


class FillApprovedFieldsPayload(BaseModel):
    action: Literal["fill_approved_fields"]
    tender_id: str
    tender_title: str
    tender_external_id: str
    fields: list[dict[str, Any]]

    model_config = ConfigDict(extra="forbid")


class FillApprovedFieldsJob(BaseModel):
    id: str
    kind: Literal["fill_approved_fields"]
    transfer_token: str = Field(min_length=40, max_length=128)
    payload: FillApprovedFieldsPayload

    model_config = ConfigDict(extra="ignore")


class UploadApprovedDocumentPayload(BaseModel):
    action: Literal["upload_approved_document"]
    tender_id: str
    tender_title: str
    tender_external_id: str
    document_id: str
    target_label: str
    filename: str
    expected_sha256: str

    model_config = ConfigDict(extra="forbid")


class UploadApprovedDocumentJob(BaseModel):
    id: str
    company_id: str
    kind: Literal["upload_approved_document"]
    transfer_token: str = Field(min_length=40, max_length=128)
    payload: UploadApprovedDocumentPayload

    model_config = ConfigDict(extra="ignore")


class SubmitAuthorizedBidPayload(BaseModel):
    action: Literal["submit_authorized_bid"]
    tender_id: str
    tender_title: str
    tender_external_id: str
    package_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    bid_version: str = Field(min_length=71, max_length=71)
    inspection_job_id: str
    submit_button_label: str = Field(min_length=1, max_length=120)

    model_config = ConfigDict(extra="forbid")

    @field_validator("submit_button_label")
    @classmethod
    def allow_known_submit_control(cls, value: str) -> str:
        normalized = value.strip()
        if normalized.casefold() not in {
            "submit bid",
            "submit final bid",
            "final submit",
        }:
            raise ValueError("The final action label is not allowlisted")
        return normalized

    @field_validator("bid_version")
    @classmethod
    def bind_bid_version_to_package_hash(cls, value: str, info) -> str:
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", value):
            raise ValueError("The bid version must be bound to a package SHA-256.")
        package_hash = info.data.get("package_sha256")
        if package_hash is not None and value != f"sha256:{package_hash}":
            raise ValueError("The bid version does not match the authorized package hash.")
        return value


class SubmitAuthorizedBidJob(BaseModel):
    id: str
    kind: Literal["submit_authorized_bid"]
    transfer_token: str = Field(min_length=40, max_length=128)
    payload: SubmitAuthorizedBidPayload

    model_config = ConfigDict(extra="ignore")


AgentJob = (
    OpenTenderSourceJob
    | InspectCurrentPageJob
    | SaveAndVerifyDraftJob
    | FillApprovedFieldsJob
    | UploadApprovedDocumentJob
    | SubmitAuthorizedBidJob
)


def _safe_field_metadata(raw_fields: object) -> list[dict[str, object]]:
    if not isinstance(raw_fields, list):
        return []
    safe_fields: list[dict[str, object]] = []
    sensitive_pattern = re.compile(
        r"password|otp|one.time|captcha|mfa|security code|digital signature|dsc|bank",
        re.IGNORECASE,
    )
    for field in raw_fields:
        if not isinstance(field, dict):
            continue
        label = field.get("label")
        kind = field.get("type")
        if not isinstance(label, str) or not isinstance(kind, str):
            continue
        label = label.strip()[:120]
        kind = kind.strip().lower()[:30]
        if not label or sensitive_pattern.search(label) or kind in {"password", "hidden"}:
            continue
        options = field.get("options", [])
        if not isinstance(options, list):
            options = []
        metadata: dict[str, object] = {
            "type": kind,
            "label": label,
            "required": bool(field.get("required", False)),
            "options": [
                item.strip()[:40]
                for item in options[:2]
                if isinstance(item, str) and item.strip()
            ],
        }
        if field.get("review_only") is True or is_blocked_field_label(label):
            metadata["review_only"] = True
        value = field.get("value")
        if isinstance(value, (str, bool)):
            metadata["value"] = value
        safe_fields.append(metadata)
        if len(safe_fields) >= 20:
            break
    return safe_fields


def _page_data(visible_text: str, raw_fields: object) -> dict[str, object]:
    text = re.sub(r"\s+", " ", visible_text).strip()[:3_500]
    challenge = bool(
        re.search(
            r"\b(captcha|one.time password|\botp\b|\bmfa\b|multi.factor|"
            r"digital signature certificate|sign with dsc)\b",
            text,
            re.IGNORECASE,
        )
    )
    safe_fields = _safe_field_metadata(raw_fields)
    return {
        "visible_text": text,
        "visible_field_metadata": safe_fields,
        "page_content_read": bool(text),
        "page_content_character_count": len(text),
        "page_content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "security_challenge_detected": challenge,
    }


async def _capture_visible_page(page) -> dict[str, object]:
    result = await inspect_visible_page(page)
    authentication_state = await page_authentication_state(page)
    page_data = _page_data(
        str(result["visible_text"]),
        result["visible_field_metadata"],
    ) | authentication_state | {
        key: value
        for key, value in result.items()
        if key not in {"visible_text", "visible_field_metadata", "page_content_read",
                       "page_content_character_count", "page_content_sha256"}
    }
    page_data["visible_text"] = str(page_data.get("visible_text", ""))[:2_500]
    for key, limit, item_length in (
        ("visible_buttons", 12, 80),
        ("visible_final_action_buttons", 5, 80),
        ("main_headings", 6, 120),
        ("breadcrumbs", 4, 80),
        ("visible_notices", 4, 120),
    ):
        items = page_data.get(key)
        if isinstance(items, list):
            page_data[key] = [
                item[:item_length] for item in items[:limit] if isinstance(item, str)
            ]
    tables = page_data.get("visible_tables")
    if isinstance(tables, list):
        bounded_tables = []
        for table in tables[:3]:
            if not isinstance(table, dict):
                continue
            headings = table.get("headings")
            rows = table.get("rows")
            bounded_tables.append(
                {
                    "headings": [
                        item[:60] for item in headings[:4] if isinstance(item, str)
                    ] if isinstance(headings, list) else [],
                    "rows": [
                        [cell[:60] for cell in row[:4] if isinstance(cell, str)]
                        for row in rows[:2]
                        if isinstance(row, list)
                    ] if isinstance(rows, list) else [],
                }
            )
        page_data["visible_tables"] = bounded_tables
    return page_data


def _official_url(value: object) -> bool:
    return is_official_gem_url(value)


def _safe_page_url(value: str) -> str:
    parsed = urlsplit(value)
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, "", "")
    )[:2_048]


def _read_message(message: str | bytes) -> dict[str, object]:
    decoded = json.loads(message)
    if not isinstance(decoded, dict):
        raise RuntimeError("The BidPilot server returned an invalid message.")
    return decoded


def _submission_outcome(
    visible_text: str,
    dialog_evidence: list[dict[str, str]],
) -> tuple[str, str | None]:
    acknowledgement = re.search(
        r"(?:acknowledg(?:e)?ment(?:\s*(?:no|number|id))?|"
        r"submission\s*reference|bid\s*reference)\s*[:#-]?\s*"
        r"([A-Z0-9][A-Z0-9/-]{3,})",
        visible_text,
        re.I,
    )
    success = bool(
        re.search(
            r"bid\s+(?:has\s+been\s+)?submitted\s+successfully|"
            r"submission\s+successful|successfully\s+submitted",
            visible_text,
            re.I,
        )
    )
    failure = bool(
        re.search(
            r"submission\s+failed|bid\s+was\s+not\s+submitted|unable\s+to\s+submit",
            visible_text,
            re.I,
        )
    )
    challenge_text = " ".join(
        [visible_text, *(item["text"] for item in dialog_evidence)]
    )
    if re.search(
        r"digital signature|\bdsc\b|sign with|physical token|\bpin\b",
        challenge_text,
        re.I,
    ):
        return "WAITING_FOR_DSC_ACTION", None
    if re.search(r"captcha|\botp\b|\bmfa\b|one.time password", challenge_text, re.I):
        return "WAITING_FOR_USER_AUTHENTICATION", None
    if success and acknowledgement:
        return "SUBMITTED_AND_VERIFIED", acknowledgement.group(1)
    if failure:
        return "SUBMISSION_FAILED", acknowledgement.group(1) if acknowledgement else None
    return "SUBMISSION_ATTEMPTED_UNVERIFIED", acknowledgement.group(1) if acknowledgement else None


def _agent_http_base(endpoint: str) -> str:
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"ws", "wss"} or not parsed.path.endswith("/agent/connect"):
        raise ValueError("The agent WebSocket URL must end in /agent/connect.")
    scheme = "https" if parsed.scheme == "wss" else "http"
    base_path = parsed.path[: -len("/agent/connect")].rstrip("/")
    return urlunsplit((scheme, parsed.netloc, base_path, "", ""))


async def _fetch_agent_json(
    endpoint: str,
    transfer_token: str,
    job_id: str,
    resource: str,
    *,
    method: str = "GET",
    payload: dict[str, object] | None = None,
) -> dict[str, object]:
    url = f"{_agent_http_base(endpoint)}/agent/jobs/{job_id}/{resource}"
    async with httpx.AsyncClient(
        timeout=20,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        response = await client.request(
            method,
            url,
            headers={"Authorization": f"Bearer {transfer_token}"},
            json=payload,
        )
        response.raise_for_status()
        result = response.json()
    if not isinstance(result, dict):
        raise ValueError("The authenticated agent endpoint returned invalid data.")
    return result


async def _upload_browser_screenshot(
    endpoint: str,
    transfer_token: str,
    job_id: str,
    encoded_image: object,
) -> dict[str, object]:
    if not isinstance(encoded_image, str):
        raise ValueError("The local browser preview is invalid.")
    try:
        image = base64.b64decode(encoded_image, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise ValueError("The local browser preview is invalid.") from exc
    if not image or len(image) > MAX_BROWSER_PREVIEW_BYTES:
        raise ValueError("The local browser preview exceeds the transfer limit.")
    url = f"{_agent_http_base(endpoint)}/agent/jobs/{job_id}/browser-screenshot"
    async with httpx.AsyncClient(
        timeout=30,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        response = await client.post(
            url,
            content=image,
            headers={
                "Authorization": f"Bearer {transfer_token}",
                "Content-Type": "image/jpeg",
            },
        )
        response.raise_for_status()
        result = response.json()
    if not isinstance(result, dict) or not isinstance(result.get("sha256"), str):
        raise ValueError("The server returned invalid browser preview metadata.")
    return result


async def _download_approved_document(
    endpoint: str,
    job: UploadApprovedDocumentJob,
) -> Path:
    url = f"{_agent_http_base(endpoint)}/agent/jobs/{job.id}/file"
    async with httpx.AsyncClient(
        timeout=45,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        async with client.stream(
            "GET",
            url,
            headers={"Authorization": f"Bearer {job.transfer_token}"},
        ) as response:
            response.raise_for_status()
            content_length = response.headers.get("content-length")
            if content_length and int(content_length) > MAX_APPROVED_DOWNLOAD_BYTES:
                raise ValueError("The approved document exceeds the local download limit.")
            content = bytearray()
            async for chunk in response.aiter_bytes():
                content.extend(chunk)
                if len(content) > MAX_APPROVED_DOWNLOAD_BYTES:
                    raise ValueError("The approved document exceeds the local download limit.")
    actual_hash = hashlib.sha256(content).hexdigest()
    if actual_hash != job.payload.expected_sha256:
        raise ValueError("The approved document hash changed during transfer.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", job.company_id):
        raise ValueError("The company identifier is not safe for a local package path.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", job.payload.tender_id):
        raise ValueError("The tender identifier is not safe for a local package path.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", job.payload.document_id):
        raise ValueError("The document identifier is not safe for a local package path.")
    filename = Path(job.payload.filename).name
    if filename != job.payload.filename or Path(filename).suffix.lower() != ".docx":
        raise ValueError("The approved document filename is not a permitted DOCX name.")
    app_data = default_profile_directory().parent
    package_directory = (
        app_data / "ApprovedPackages" / job.company_id / job.payload.tender_id
    )
    package_directory.mkdir(parents=True, exist_ok=True)
    path = package_directory / filename
    temporary_path = path.with_suffix(".docx.pending")
    temporary_path.write_bytes(content)
    temporary_path.replace(path)
    return path


async def _confirm_local(prompt: str, accepted: str) -> bool:
    response = await asyncio.to_thread(input, prompt)
    return response.strip().casefold() == accepted.casefold()


async def _capture_result(
    manager: BrowserSessionManager,
    *,
    label: str,
    include_page: bool = True,
    share_screenshot: bool = False,
) -> dict[str, object]:
    page = await manager.active_page()
    screenshot_path, screenshot_hash = await manager.capture_screenshot(label)
    result: dict[str, object] = {
        "screenshot_sha256": screenshot_hash,
        "screenshot_stored_locally": True,
        "form_submitted": False,
        "requires_human_action": True,
    }
    if share_screenshot:
        from io import BytesIO

        with Image.open(screenshot_path) as opened:
            preview = opened.convert("RGB")
            preview.thumbnail((1024, 768))
            encoded = BytesIO()
            for quality in (55, 40, 28):
                encoded.seek(0)
                encoded.truncate()
                preview.save(encoded, format="JPEG", quality=quality, optimize=True)
                if encoded.tell() <= MAX_BROWSER_PREVIEW_BYTES:
                    break
            if encoded.tell() > MAX_BROWSER_PREVIEW_BYTES:
                raise ValueError("The browser preview exceeds the secure transfer limit.")
        result["_browser_screenshot_base64"] = base64.b64encode(
            encoded.getvalue()
        ).decode("ascii")
    if include_page:
        result.update(await _capture_visible_page(page))
    result["browser_state"] = await manager.state()
    return result


async def _verify_current_tender(
    page,
    *,
    tender_title: str,
    tender_external_id: str,
    allow_localhost: bool = False,
) -> None:
    await require_safe_page(page, allow_localhost=allow_localhost)
    page_details = await inspect_visible_page(page)
    page_identity = re.sub(
        r"\s+",
        " ",
        " ".join(
            [
                page.url,
                str(page_details["page_title"]),
                str(page_details["visible_text"]),
            ]
        ),
    ).casefold()
    if (
        tender_external_id.casefold() in page_identity
        or (
            len(tender_title.strip()) >= 8
            and tender_title.strip().casefold() in page_identity
        )
    ):
        return
    expected = f"confirm {tender_external_id}"
    if not await _confirm_local(
        (
            f"The visible page does not identify '{tender_title}' "
            f"({tender_external_id}). Verify it and type '{expected}': "
        ),
        expected,
    ):
        raise ValueError("The current page could not be confirmed as the selected tender.")


async def _tender_identity_is_visible(
    page,
    *,
    tender_title: str,
    tender_external_id: str,
    allow_localhost: bool = False,
) -> bool:
    if not is_official_gem_url(page.url, allow_localhost=allow_localhost):
        return False
    page_details = await inspect_visible_page(page)
    page_identity = re.sub(
        r"\s+",
        " ",
        " ".join(
            [
                page.url,
                str(page_details["page_title"]),
                str(page_details["visible_text"]),
            ]
        ),
    ).casefold()
    return (
        tender_external_id.casefold() in page_identity
        or (
            len(tender_title.strip()) >= 8
            and tender_title.strip().casefold() in page_identity
        )
    )


async def _execute_job(
    raw_job: object,
    manager: BrowserSessionManager,
    endpoint: str,
    token: str,
    active_tender: dict[str, str] | None,
) -> tuple[dict[str, object], dict[str, str] | None]:
    if not isinstance(raw_job, dict) or not isinstance(raw_job.get("kind"), str):
        raise ValueError("The agent received an invalid typed job.")
    kind = raw_job["kind"]
    try:
        if kind == "open_tender_source":
            job: AgentJob = OpenTenderSourceJob.model_validate(raw_job)
            if not _official_url(job.payload.url):
                raise ValueError("The task URL is not an allowed HTTPS GeM host.")
            page = await manager.navigate(job.payload.url)
            result = await _capture_result(
                manager,
                label=f"open-{job.id}",
                share_screenshot=True,
            )
            result["title"] = (await page.title())[:500]
            result["final_url"] = _safe_page_url(page.url)
            result["tender_identity_verified"] = await _tender_identity_is_visible(
                page,
                tender_title=job.payload.tender_title,
                tender_external_id=job.payload.tender_external_id,
                allow_localhost=manager.allow_localhost,
            )
            return result, {
                "id": job.payload.tender_id,
                "title": job.payload.tender_title,
                "external_id": job.payload.tender_external_id,
            }
        if kind == "inspect_current_page":
            job = InspectCurrentPageJob.model_validate(raw_job)
            page = await manager.active_page()
            if not is_official_gem_url(page.url, allow_localhost=manager.allow_localhost):
                raise ValueError("Navigate to the official GeM site before capturing the page.")
            identity_verified = await _tender_identity_is_visible(
                page,
                tender_title=job.payload.tender_title,
                tender_external_id=job.payload.tender_external_id,
                allow_localhost=manager.allow_localhost,
            )
            result = await _capture_result(
                manager,
                label=f"inspect-{job.id}",
                share_screenshot=True,
            )
            result["tender_identity_verified"] = identity_verified
            restored_tender = (
                {
                    "id": job.payload.tender_id,
                    "title": job.payload.tender_title,
                    "external_id": job.payload.tender_external_id,
                }
                if identity_verified
                else None
            )
            return result, restored_tender
        if kind == "save_and_verify_draft":
            job = SaveAndVerifyDraftJob.model_validate(raw_job)
            if active_tender is None or active_tender["id"] != job.payload.tender_id:
                raise ValueError(
                    "Open the selected tender in this agent session before saving its draft."
                )
            page = await manager.active_page()
            await _verify_current_tender(
                page,
                tender_title=job.payload.tender_title,
                tender_external_id=job.payload.tender_external_id,
                allow_localhost=manager.allow_localhost,
            )
            save_result = await save_gem_draft(
                page,
                allow_localhost=manager.allow_localhost,
            )
            readback = await verify_gem_draft_readback(
                page,
                [field.model_dump() for field in job.payload.expected_fields],
                allow_localhost=manager.allow_localhost,
            )
            result = await _capture_result(
                manager,
                label=f"draft-readback-{job.id}",
                include_page=False,
            )
            result["draft_save_status"] = save_result.status
            result["draft_readback"] = {
                "status": readback.status,
                "message": readback.message,
                **(readback.details or {}),
            }
            return result, active_tender
        if kind == "fill_approved_fields":
            job = FillApprovedFieldsJob.model_validate(raw_job)
            if active_tender is None or active_tender["id"] != job.payload.tender_id:
                raise ValueError(
                    "Open the selected tender in this agent session before filling fields."
                )
            approved = await _fetch_agent_json(
                endpoint,
                job.transfer_token,
                job.id,
                "fields",
            )
            fields = approved.get("fields")
            if not isinstance(fields, list) or len(fields) != len(job.payload.fields):
                raise ValueError("The approved field mapping changed; no fields were filled.")
            for expected, actual in zip(job.payload.fields, fields, strict=True):
                value = actual.get("value") if isinstance(actual, dict) else None
                digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()
                if (
                    not isinstance(actual, dict)
                    or digest != expected.get("value_sha256")
                    or actual.get("source_fact_id") != expected.get("source_fact_id")
                    or actual.get("source_version_id") != expected.get("source_version_id")
                    or actual.get("label") != expected.get("label")
                ):
                    raise ValueError("A verified company source changed; no fields were filled.")
            page = await manager.active_page()
            await _verify_current_tender(
                page,
                tender_title=job.payload.tender_title,
                tender_external_id=job.payload.tender_external_id,
                allow_localhost=manager.allow_localhost,
            )
            results = await fill_approved_fields(
                page,
                fields,
                allow_localhost=manager.allow_localhost,
            )
            result = await _capture_result(
                manager,
                label=f"fill-{job.id}",
                include_page=False,
            )
            result["field_results"] = results
            result["fields_verified"] = sum(
                item["status"] == "VERIFIED" for item in results
            )
            return result, active_tender
        if kind == "upload_approved_document":
            job = UploadApprovedDocumentJob.model_validate(raw_job)
            if active_tender is None or active_tender["id"] != job.payload.tender_id:
                raise ValueError("Open the selected tender in this agent session before uploading.")
            file_path = await _download_approved_document(endpoint, job)
            page = await manager.active_page()
            await _verify_current_tender(
                page,
                tender_title=job.payload.tender_title,
                tender_external_id=job.payload.tender_external_id,
                allow_localhost=manager.allow_localhost,
            )
            upload = await upload_approved_file(
                page,
                file_path,
                target_label=job.payload.target_label,
                expected_sha256=job.payload.expected_sha256,
                approved_root=file_path.parent,
                allow_localhost=manager.allow_localhost,
            )
            result = await _capture_result(
                manager,
                label=f"upload-{job.id}",
                include_page=False,
            )
            result["upload"] = upload
            return result, active_tender
        if kind == "submit_authorized_bid":
            job = SubmitAuthorizedBidJob.model_validate(raw_job)
            page = await manager.active_page()
            before = await inspect_visible_page(page)
            before_text = str(before.get("visible_text", ""))
            if re.search(
                r"\b(captcha|one.time password|\botp\b|\bmfa\b|multi.factor)\b",
                before_text,
                re.I,
            ):
                result = await _capture_result(manager, label=f"submit-wait-auth-{job.id}")
                result["submission_status"] = "WAITING_FOR_USER_AUTHENTICATION"
                result["submission_reference"] = None
                result["form_submitted"] = False
                return result, active_tender
            if not is_official_gem_url(
                page.url,
                allow_localhost=manager.allow_localhost,
            ):
                raise ValueError("The current page is not on an allowed GeM host.")
            if not await _tender_identity_is_visible(
                page,
                tender_title=job.payload.tender_title,
                tender_external_id=job.payload.tender_external_id,
                allow_localhost=manager.allow_localhost,
            ):
                raise ValueError("The live page does not visibly identify the authorized tender.")
            if re.search(
                r"digital signature|\bdsc\b|sign with|physical token|\bpin\b",
                before_text,
                re.I,
            ):
                result = await _capture_result(manager, label=f"submit-wait-dsc-{job.id}")
                result["submission_status"] = "WAITING_FOR_DSC_ACTION"
                result["submission_reference"] = None
                result["form_submitted"] = False
                return result, active_tender
            visible_final_actions = before.get("visible_final_action_buttons")
            if (
                not isinstance(visible_final_actions, list)
                or job.payload.submit_button_label not in visible_final_actions
            ):
                raise ValueError(
                    "The exact authorized final control is not visible on the current page."
                )
            preflight = await _fetch_agent_json(
                endpoint,
                job.transfer_token,
                job.id,
                "submission-preflight",
                method="POST",
                payload={
                    "package_sha256": job.payload.package_sha256,
                    "review_state_sha256": str(before.get("review_state_sha256", "")),
                    "current_url": str(before.get("current_url", "")),
                },
            )
            if (
                preflight.get("package_sha256") != job.payload.package_sha256
                or preflight.get("bid_version") != job.payload.bid_version
                or preflight.get("submit_button_label") != job.payload.submit_button_label
                or preflight.get("submission_attempt_started") is not True
                or preflight.get("inspection_state_sha256")
                != before.get("review_state_sha256")
                or preflight.get("inspection_url") != before.get("current_url")
            ):
                raise ValueError(
                    "Final submission preflight or live page state did not match authorization."
                )

            dialog_evidence: list[dict[str, str]] = []

            async def handle_dialog(dialog) -> None:
                dialog_text = dialog.message[:300]
                dialog_evidence.append({"type": dialog.type, "text": dialog_text})
                if re.search(
                    r"captcha|\botp\b|\bmfa\b|digital signature|\bdsc\b|\bpin\b",
                    dialog_text,
                    re.I,
                ):
                    await dialog.dismiss()
                elif dialog.type in {"alert", "confirm"}:
                    await dialog.accept()
                else:
                    await dialog.dismiss()

            page.on("dialog", handle_dialog)
            try:
                button = page.get_by_role(
                    "button",
                    name=job.payload.submit_button_label,
                    exact=True,
                )
                if await button.count() != 1 or not await button.is_enabled():
                    raise ValueError("The authorized final control is not uniquely actionable.")
                await button.click(timeout=10_000)
                await page.wait_for_timeout(2_000)
            finally:
                page.remove_listener("dialog", handle_dialog)

            after = await inspect_visible_page(page)
            after_text = str(after.get("visible_text", ""))
            submission_status, submission_reference = _submission_outcome(
                after_text,
                dialog_evidence,
            )
            result = await _capture_result(manager, label=f"submit-result-{job.id}")
            result["submission_status"] = submission_status
            result["submission_reference"] = submission_reference
            result["form_submitted"] = submission_status == "SUBMITTED_AND_VERIFIED"
            result["dialog_evidence"] = dialog_evidence
            result["package_sha256"] = job.payload.package_sha256
            return result, active_tender
    except ValidationError as exc:
        raise ValueError("The local agent rejected an invalid typed job payload.") from exc
    raise ValueError("Unsupported task type; no local action was performed.")


async def run_agent(endpoint: str, token: str) -> None:
    manager = BrowserSessionManager()
    active_tender: dict[str, str] | None = None
    try:
        async with websockets.connect(endpoint, max_size=MAX_MESSAGE_BYTES) as socket:
            await socket.send(json.dumps({"type": "authenticate", "token": token}))
            authenticated = _read_message(await socket.recv())
            if authenticated.get("type") != "authenticated":
                raise RuntimeError("The BidPilot server did not authenticate this device.")
            print(
                "Connected. Browser credentials stay local; final submission runs only "
                "after the company-scoped package authorization."
            )

            while True:
                await socket.send(json.dumps({"type": "poll"}))
                response = _read_message(await socket.recv())
                if response.get("type") == "no_task":
                    await asyncio.sleep(2)
                    continue
                if response.get("type") != "job":
                    raise RuntimeError("The BidPilot server returned an unsupported agent message.")
                raw_job = response.get("job")
                job_id = raw_job.get("id") if isinstance(raw_job, dict) else None
                if not isinstance(job_id, str):
                    raise RuntimeError("The BidPilot server returned a job without an identifier.")
                await socket.send(
                    json.dumps(
                        {
                            "type": "checkpoint",
                            "job_id": job_id,
                            "checkpoint": {"step": "local_job_started"},
                        }
                    )
                )
                await socket.recv()
                try:
                    result, active_tender = await _execute_job(
                        raw_job,
                        manager,
                        endpoint,
                        token,
                        active_tender,
                    )
                    encoded_screenshot = result.pop("_browser_screenshot_base64", None)
                    if encoded_screenshot is not None:
                        transfer_token = raw_job.get("transfer_token")
                        if not isinstance(transfer_token, str):
                            raise ValueError("The browser preview transfer was not authorized.")
                        screenshot = await _upload_browser_screenshot(
                            endpoint,
                            transfer_token,
                            job_id,
                            encoded_screenshot,
                        )
                        result["browser_screenshot_available"] = True
                        result["browser_screenshot_sha256"] = screenshot["sha256"]
                except Exception as exc:
                    print(f"Agent job {job_id} stopped safely: {type(exc).__name__}: {exc}")
                    await socket.send(
                        json.dumps(
                            {
                                "type": "fail",
                                "job_id": job_id,
                                "message": (
                                    f"Local agent stopped safely ({type(exc).__name__}); "
                                    "review the local browser and agent console."
                                ),
                            }
                        )
                    )
                    await socket.recv()
                    continue
                await socket.send(
                    json.dumps(
                        {
                            "type": "checkpoint",
                            "job_id": job_id,
                            "checkpoint": {
                                "step": "result_captured",
                                "result_sha256": hashlib.sha256(
                                    json.dumps(result, sort_keys=True).encode("utf-8")
                                ).hexdigest(),
                            },
                        }
                    )
                )
                await socket.recv()
                await socket.send(
                    json.dumps(
                        {
                            "type": "complete",
                            "job_id": job_id,
                            "result": result,
                        }
                    )
                )
                await socket.recv()
    finally:
        await manager.close()


async def main() -> None:
    endpoint = os.environ.get("BIDPILOT_AGENT_WS_URL", "").strip()
    if not endpoint:
        endpoint = input("BidPilot agent WebSocket URL (wss://...): ").strip()
    parsed_endpoint = urlsplit(endpoint)
    if (
        parsed_endpoint.username is not None
        or parsed_endpoint.password is not None
        or parsed_endpoint.query
        or parsed_endpoint.fragment
        or not (
            parsed_endpoint.scheme == "wss"
            or (
                parsed_endpoint.scheme == "ws"
                and parsed_endpoint.hostname in {"localhost", "127.0.0.1"}
            )
        )
    ):
        raise ValueError("Use a secure wss:// endpoint, or localhost for development.")
    token = getpass.getpass("One-time agent device token: ").strip()
    if not token:
        raise ValueError("An agent device token is required.")
    await run_agent(endpoint, token)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except ConnectionClosed as exc:
        raise SystemExit(f"BidPilot agent connection closed: {exc.code}") from exc
