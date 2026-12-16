import asyncio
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
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from websockets.exceptions import ConnectionClosed

from app.automation.browser_manager import BrowserSessionManager, default_profile_directory
from app.automation.form_filler import fill_approved_fields
from app.automation.page_inspector import inspect_visible_page
from app.automation.security_guard import (
    is_official_gem_url,
    require_safe_page,
)
from app.automation.upload_manager import upload_approved_file

MAX_MESSAGE_BYTES = 32_000
MAX_APPROVED_DOWNLOAD_BYTES = 25 * 1024 * 1024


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
    payload: InspectCurrentPagePayload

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


AgentJob = (
    OpenTenderSourceJob
    | InspectCurrentPageJob
    | FillApprovedFieldsJob
    | UploadApprovedDocumentJob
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
        safe_fields.append(
            {
                "type": kind,
                "label": label,
                "required": bool(field.get("required", False)),
                "options": [
                    item.strip()[:100]
                    for item in options[:15]
                    if isinstance(item, str) and item.strip()
                ],
            }
        )
        if len(safe_fields) >= 30:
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
    return _page_data(
        str(result["visible_text"]),
        result["visible_field_metadata"],
    ) | {
        key: value
        for key, value in result.items()
        if key not in {"visible_text", "visible_field_metadata", "page_content_read",
                       "page_content_character_count", "page_content_sha256"}
    }


def _official_url(value: object) -> bool:
    return is_official_gem_url(value)


def _read_message(message: str | bytes) -> dict[str, object]:
    decoded = json.loads(message)
    if not isinstance(decoded, dict):
        raise RuntimeError("The BidPilot server returned an invalid message.")
    return decoded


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
) -> dict[str, object]:
    url = f"{_agent_http_base(endpoint)}/agent/jobs/{job_id}/{resource}"
    async with httpx.AsyncClient(
        timeout=20,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        response = await client.get(
            url,
            headers={"Authorization": f"Bearer {transfer_token}"},
        )
        response.raise_for_status()
        result = response.json()
    if not isinstance(result, dict):
        raise ValueError("The authenticated agent endpoint returned invalid data.")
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
) -> dict[str, object]:
    page = await manager.active_page()
    screenshot_path, screenshot_hash = await manager.capture_screenshot(label)
    result: dict[str, object] = {
        "screenshot_sha256": screenshot_hash,
        "screenshot_stored_locally": True,
        "form_submitted": False,
        "requires_human_action": True,
    }
    if include_page:
        result.update(await _capture_visible_page(page))
    result["browser_state"] = await manager.state()
    return result


async def _verify_current_tender(
    page,
    *,
    tender_title: str,
    tender_external_id: str,
) -> None:
    await require_safe_page(page)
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
            if not await _confirm_local(
                f"\nOpen {job.payload.tender_title} in your persistent browser? Type 'open': ",
                "open",
            ):
                raise ValueError("The local user cancelled the browser-open request.")
            page = await manager.navigate(job.payload.url)
            result = await _capture_result(manager, label=f"open-{job.id}")
            result["title"] = (await page.title())[:500]
            result["final_url"] = page.url
            result["local_user_confirmed"] = True
            return result, {
                "id": job.payload.tender_id,
                "title": job.payload.tender_title,
                "external_id": job.payload.tender_external_id,
            }
        if kind == "inspect_current_page":
            job = InspectCurrentPageJob.model_validate(raw_job)
            if active_tender is None or active_tender["id"] != job.payload.tender_id:
                raise ValueError(
                    "Open the selected tender in this agent session before inspecting it."
                )
            if not await _confirm_local(
                "Capture the currently visible GeM page structure? Type 'inspect': ",
                "inspect",
            ):
                raise ValueError("The local user cancelled page inspection.")
            page = await manager.active_page()
            await _verify_current_tender(
                page,
                tender_title=job.payload.tender_title,
                tender_external_id=job.payload.tender_external_id,
            )
            result = await _capture_result(manager, label=f"inspect-{job.id}")
            result["local_user_confirmed"] = True
            return result, active_tender
        if kind == "fill_approved_fields":
            job = FillApprovedFieldsJob.model_validate(raw_job)
            if active_tender is None or active_tender["id"] != job.payload.tender_id:
                raise ValueError(
                    "Open the selected tender in this agent session before filling fields."
                )
            if not await _confirm_local(
                (
                    f"Fill {len(job.payload.fields)} approved field(s) for "
                    f"{job.payload.tender_title} ({job.payload.tender_external_id})? "
                    "Type 'fill': "
                ),
                "fill",
            ):
                raise ValueError("The local user cancelled field filling.")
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
            result["local_user_confirmed"] = True
            return result, active_tender
        if kind == "upload_approved_document":
            job = UploadApprovedDocumentJob.model_validate(raw_job)
            if active_tender is None or active_tender["id"] != job.payload.tender_id:
                raise ValueError("Open the selected tender in this agent session before uploading.")
            if not await _confirm_local(
                (
                    f"Upload '{job.payload.filename}' to {job.payload.tender_title} "
                    f"({job.payload.tender_external_id})? Type 'upload': "
                ),
                "upload",
            ):
                raise ValueError("The local user cancelled the document upload.")
            file_path = await _download_approved_document(endpoint, job)
            page = await manager.active_page()
            await _verify_current_tender(
                page,
                tender_title=job.payload.tender_title,
                tender_external_id=job.payload.tender_external_id,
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
            result["local_user_confirmed"] = True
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
                "Connected. The visible persistent browser stays local; "
                "security challenges, declarations, and submission remain manual."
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
                            "checkpoint": {"step": "local_user_confirmation_required"},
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
