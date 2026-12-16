import hashlib
import re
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


async def upload_approved_file(
    page: Page,
    file_path: Path,
    *,
    target_label: str,
    expected_sha256: str,
    approved_root: Path,
    allow_localhost: bool = False,
) -> dict[str, str]:
    await require_safe_page(page, allow_localhost=allow_localhost)
    resolved_root = approved_root.resolve()
    resolved_file = file_path.resolve()
    if resolved_root not in resolved_file.parents:
        raise ValueError("The selected file is outside the approved local package directory.")
    if resolved_file.suffix.lower() != ".docx" or not resolved_file.is_file():
        raise ValueError("Only an existing approved DOCX package file may be uploaded.")
    if resolved_file.stat().st_size > MAX_APPROVED_UPLOAD_BYTES:
        raise ValueError("The approved document exceeds the 25 MiB upload limit.")
    content = resolved_file.read_bytes()
    if not content.startswith(b"PK"):
        raise ValueError("The approved DOCX does not have the expected ZIP document signature.")
    file_hash = hashlib.sha256(content).hexdigest()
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
