import hashlib
import io
import mimetypes
import re
import zipfile
from pathlib import Path

from playwright.async_api import Page

from app.automation.form_filler import _target
from app.automation.security_guard import require_safe_page

MAX_APPROVED_UPLOAD_BYTES = 25 * 1024 * 1024
PORTAL_SUCCESS = re.compile(
    r"(?:upload|uploaded|uploading).{0,40}(?:success|complete)|"
    r"file attached successfully|document attached",
    re.IGNORECASE,
)

SIGNATURE_FORMATS = {
    "pdf": (b"%PDF-", ".pdf"),
    "docx": (b"PK", ".docx"),
    "doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", ".doc"),
    "xlsx": (b"PK", ".xlsx"),
    "xls": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", ".xls"),
    "jpg": (b"\xff\xd8\xff", ".jpg"),
    "jpeg": (b"\xff\xd8\xff", ".jpeg"),
    "png": (b"\x89PNG\r\n\x1a\n", ".png"),
    "zip": (b"PK", ".zip"),
}


def validate_upload_file(
    file_path: Path,
    *,
    approved_root: Path,
    accepted_formats: set[str] | None = None,
    max_bytes: int = MAX_APPROVED_UPLOAD_BYTES,
) -> dict[str, object]:
    resolved_root = approved_root.resolve()
    resolved_file = file_path.resolve()
    if resolved_root not in resolved_file.parents:
        raise ValueError("The selected file is outside the approved local package directory.")
    if not resolved_file.is_file():
        raise ValueError("The approved upload file does not exist.")
    if resolved_file.stat().st_size > max_bytes:
        raise ValueError("The approved upload exceeds the configured file-size limit.")

    suffix = resolved_file.suffix.lower().lstrip(".")
    allowed = accepted_formats or set(SIGNATURE_FORMATS)
    normalized_allowed = {item.lower().lstrip(".") for item in allowed}
    if suffix not in normalized_allowed:
        raise ValueError(f"The upload format '.{suffix}' is not accepted by this attachment slot.")
    if suffix not in SIGNATURE_FORMATS:
        raise ValueError("The upload format could not be validated.")

    content = resolved_file.read_bytes()
    signature, expected_suffix = SIGNATURE_FORMATS[suffix]
    if not content.startswith(signature):
        raise ValueError("The file signature does not match its declared format.")
    if suffix in {"docx", "xlsx", "zip"}:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                bad_member = next(
                    (
                        member.filename
                        for member in archive.infolist()
                        if member.filename.startswith("/")
                        or ".." in Path(member.filename.replace("\\", "/")).parts
                    ),
                    None,
                )
                if bad_member is not None:
                    raise ValueError("The ZIP container contains an unsafe archive member.")
                if archive.testzip() is not None:
                    raise ValueError("The ZIP container is corrupted.")
        except zipfile.BadZipFile as cause:
            raise ValueError("The ZIP container is malformed.") from cause
    if suffix == "docx" and not zipfile.is_zipfile(resolved_file):
        raise ValueError("The DOCX container is malformed.")

    mime_type = mimetypes.guess_type(resolved_file.name)[0] or "application/octet-stream"
    return {
        "filename": resolved_file.name,
        "suffix": suffix,
        "mime_type": mime_type,
        "size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


async def upload_approved_file(
    page: Page,
    file_path: Path,
    *,
    target_label: str,
    expected_sha256: str,
    approved_root: Path,
    allow_localhost: bool = False,
    accepted_formats: set[str] | None = None,
    max_bytes: int = MAX_APPROVED_UPLOAD_BYTES,
) -> dict[str, str]:
    await require_safe_page(page, allow_localhost=allow_localhost)
    resolved_file = file_path.resolve()
    validated = validate_upload_file(
        resolved_file,
        approved_root=approved_root,
        accepted_formats=accepted_formats,
        max_bytes=max_bytes,
    )
    file_hash = str(validated["sha256"])
    if not re.fullmatch(r"[a-f0-9]{64}", expected_sha256) or file_hash != expected_sha256:
        raise ValueError("The approved document hash does not match the selected file.")

    page_text = await page.locator("body").inner_text(timeout=3_000)
    if resolved_file.name.casefold() in page_text.casefold():
        return {
            "status": "HUMAN_REVIEW_REQUIRED",
            "filename": resolved_file.name,
            "message": (
                "This filename is already visible on the page; "
                "no duplicate upload was attempted."
            ),
            "sha256": file_hash,
        }

    locator = await _target(page, target_label)
    input_type = await locator.get_attribute("type")
    if input_type != "file":
        raise ValueError("The exact target label is not a file upload input.")
    await locator.set_input_files(str(resolved_file))
    await require_safe_page(page, allow_localhost=allow_localhost)
    visible_text = await page.locator("body").inner_text(timeout=5_000)
    filename_visible = resolved_file.name.casefold() in visible_text.casefold()
    if not filename_visible:
        return {
            "status": "HUMAN_REVIEW_REQUIRED",
            "filename": resolved_file.name,
            "message": "The page did not visibly confirm the selected filename.",
            "sha256": file_hash,
        }
    if PORTAL_SUCCESS.search(visible_text):
        status = "PORTAL_UPLOAD_VERIFIED"
        message = "The filename and a portal-visible success notice were observed."
    else:
        status = "UPLOAD_ACCEPTED_BY_PAGE"
        message = "The selected filename is visible; portal-side acceptance is not confirmed."
    return {
        "status": status,
        "filename": resolved_file.name,
        "message": message,
        "sha256": file_hash,
    }
