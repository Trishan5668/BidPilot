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
    allowed = set(SIGNATURE_FORMATS) if accepted_formats is None else accepted_formats
    normalized_allowed = {item.lower().lstrip(".") for item in allowed}
    if suffix not in normalized_allowed:
        raise ValueError(f"The upload format '.{suffix}' is not accepted by this attachment slot.")
    if suffix not in SIGNATURE_FORMATS:
        raise ValueError("The upload format could not be validated.")

    content = resolved_file.read_bytes()
    signature, _ = SIGNATURE_FORMATS[suffix]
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
) -> dict[str, str | bool]:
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

    locator = await _target(page, target_label)
    input_type = await locator.get_attribute("type")
    if input_type != "file":
        raise ValueError("The exact target label is not a file upload input.")

    before = await locator.evaluate(
        """(input, expectedLabel) => {
          const normalize = value => (value || "").replace(/\\s+/g, " ").trim();
          const containers = [
            "[data-attachment-slot]", "[data-upload-slot]", "fieldset",
            "tr", "[role=group]", ".attachment-slot", ".upload-slot",
            ".form-group", ".form-field", "section"
          ];
          let container = null;
          for (const selector of containers) {
            const candidate = input.closest(selector);
            if (candidate && normalize(candidate.innerText).includes(expectedLabel)) {
              container = candidate;
              break;
            }
          }
          if (!container) return null;
          const heading = container.querySelector(
            "legend, h1, h2, h3, h4, [data-slot-name], [aria-label]"
          );
          const slot = normalize(
            container.getAttribute("data-attachment-slot") ||
            container.getAttribute("data-upload-slot") ||
            container.getAttribute("data-slot-name") ||
            (heading && (heading.getAttribute("data-slot-name") ||
              heading.getAttribute("aria-label") || heading.innerText)) ||
            container.getAttribute("aria-label")
          );
          const entries = Array.from(container.querySelectorAll(
            "[data-attachment], [data-uploaded-file], [role=row], [role=listitem], " +
            "table tr, li"
          )).map(item => normalize(item.innerText)).filter(Boolean);
          return {
            slot,
            entries,
            inputFiles: Array.from(input.files || []).map(file => file.name)
          };
        }""",
        target_label,
    )
    if isinstance(before, dict) and resolved_file.name in before.get("inputFiles", []):
        return {
            "status": "UPLOAD_ACCEPTED_UNVERIFIED",
            "actual_slot": str(before.get("slot") or ""),
            "portal_attachment_entry_verified": False,
            "portal_readback_result": "duplicate input selection; no second upload attempted",
            "filename": resolved_file.name,
            "message": (
                "The file input already contains this filename; no duplicate upload was attempted."
            ),
            "sha256": file_hash,
            "mime_type": str(validated["mime_type"]),
            "size_bytes": str(validated["size_bytes"]),
        }
    if not isinstance(before, dict):
        return {
            "status": "UPLOAD_ACCEPTED_UNVERIFIED",
            "actual_slot": "",
            "portal_attachment_entry_verified": False,
            "portal_readback_result": "no semantic attachment-slot container found",
            "filename": resolved_file.name,
            "message": "No bounded attachment slot could be identified; upload was not attempted.",
            "sha256": file_hash,
            "mime_type": str(validated["mime_type"]),
            "size_bytes": str(validated["size_bytes"]),
        }
    if before.get("slot", "").strip().casefold() != target_label.strip().casefold():
        return {
            "status": "UPLOAD_ACCEPTED_UNVERIFIED",
            "actual_slot": str(before.get("slot") or ""),
            "portal_attachment_entry_verified": False,
            "portal_readback_result": "expected and actual attachment slots do not match",
            "filename": resolved_file.name,
            "message": "The input is not inside the exact expected attachment slot; upload was not attempted.",
            "sha256": file_hash,
            "mime_type": str(validated["mime_type"]),
            "size_bytes": str(validated["size_bytes"]),
        }
    before_entries = set(before.get("entries", []))
    await locator.set_input_files(str(resolved_file))
    await require_safe_page(page, allow_localhost=allow_localhost)
    after = await locator.evaluate(
        """(input, expectedLabel) => {
          const normalize = value => (value || "").replace(/\\s+/g, " ").trim();
          const selectors = [
            "[data-attachment-slot]", "[data-upload-slot]", "fieldset",
            "tr", "[role=group]", ".attachment-slot", ".upload-slot",
            ".form-group", ".form-field", "section"
          ];
          let container = null;
          for (const selector of selectors) {
            const candidate = input.closest(selector);
            if (candidate && normalize(candidate.innerText).includes(expectedLabel)) {
              container = candidate;
              break;
            }
          }
          if (!container) return null;
          const heading = container.querySelector(
            "legend, h1, h2, h3, h4, [data-slot-name], [aria-label]"
          );
          const slot = normalize(
            container.getAttribute("data-attachment-slot") ||
            container.getAttribute("data-upload-slot") ||
            container.getAttribute("data-slot-name") ||
            (heading && (heading.getAttribute("data-slot-name") ||
              heading.getAttribute("aria-label") || heading.innerText)) ||
            container.getAttribute("aria-label")
          );
          const entries = Array.from(container.querySelectorAll(
            "[data-attachment], [data-uploaded-file], [role=row], [role=listitem], " +
            "table tr, li"
          )).map(item => normalize(item.innerText)).filter(Boolean);
          return {slot, entries};
        }""",
        target_label,
    )
    actual_slot = str(after.get("slot") or "") if isinstance(after, dict) else ""
    matching_entry = (
        any(
            resolved_file.name.casefold() in entry.casefold()
            for entry in after.get("entries", [])
        )
        if isinstance(after, dict)
        else False
    )
    is_new_entry = (
        any(
            resolved_file.name.casefold() in entry.casefold()
            for entry in after.get("entries", [])
            if entry not in before_entries
        )
        if isinstance(after, dict)
        else False
    )
    slot_verified = (
        actual_slot.casefold() == target_label.strip().casefold()
        and matching_entry
        and is_new_entry
    )
    status = "PORTAL_SLOT_VERIFIED" if slot_verified else "UPLOAD_ACCEPTED_UNVERIFIED"
    message = (
        "A new attachment entry containing the exact filename was read back inside the expected slot."
        if slot_verified
        else "File selection occurred, but exact-slot attachment persistence was not confirmed."
    )
    return {
        "status": status,
        "actual_slot": actual_slot,
        "portal_attachment_entry_verified": slot_verified,
        "portal_readback_result": (
            "new exact-filename attachment entry observed in expected slot"
            if slot_verified
            else "no new exact-filename attachment entry confirmed in expected slot"
        ),
        "filename": resolved_file.name,
        "message": message,
        "sha256": file_hash,
        "mime_type": str(validated["mime_type"]),
        "size_bytes": str(validated["size_bytes"]),
    }
