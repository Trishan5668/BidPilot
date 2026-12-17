import hashlib
from dataclasses import dataclass
from typing import Literal

from playwright.async_api import Page

from app.automation.page_inspector import inspect_visible_page
from app.automation.security_guard import require_safe_page


@dataclass(frozen=True)
class GemAdapterEvidence:
    status: Literal["VERIFIED", "UNVERIFIED", "FAILED"]
    section: str
    message: str
    visible_text: str
    details: dict[str, object] | None = None


async def discover_gem_tender(
    page: Page,
    tender_external_id: str,
    *,
    allow_localhost: bool = False,
) -> GemAdapterEvidence:
    await require_safe_page(page, allow_localhost=allow_localhost)
    visible_text = await page.locator("body").inner_text(timeout=5_000)
    if (
        tender_external_id.strip()
        and tender_external_id.strip().casefold() in visible_text.casefold()
    ):
        return GemAdapterEvidence(
            "VERIFIED",
            "tender_discovery",
            "The active page visibly contains the exact tender identifier.",
            visible_text[:2_500],
        )
    return GemAdapterEvidence(
        "UNVERIFIED",
        "tender_discovery",
        "The active page does not expose the expected tender identifier.",
        visible_text[:2_500],
    )


async def inspect_gem_section(
    page: Page,
    section: Literal["technical", "commercial", "upload", "validation"],
    *,
    allow_localhost: bool = False,
) -> GemAdapterEvidence:
    await require_safe_page(page, allow_localhost=allow_localhost)
    visible_text = await page.locator("body").inner_text(timeout=5_000)
    keywords = {
        "technical": ("technical", "specification", "compliance"),
        "commercial": ("commercial", "price", "quantity", "total"),
        "upload": ("upload", "attachment", "document"),
        "validation": ("error", "warning", "validation", "mandatory"),
    }[section]
    lowered = visible_text.casefold()
    matched = [keyword for keyword in keywords if keyword in lowered]
    status: Literal["VERIFIED", "UNVERIFIED"] = "VERIFIED" if matched else "UNVERIFIED"
    return GemAdapterEvidence(
        status,
        section,
        (
            f"Visible section markers matched: {', '.join(matched)}."
            if matched
            else "No recognizable section markers were found."
        ),
        visible_text[:2_500],
    )


async def save_gem_draft(
    page: Page,
    *,
    allow_localhost: bool = False,
) -> GemAdapterEvidence:
    await require_safe_page(page, allow_localhost=allow_localhost)
    candidates = page.get_by_role("button", name="Save Draft", exact=True)
    count = await candidates.count()
    if count != 1:
        return GemAdapterEvidence(
            "UNVERIFIED",
            "draft_save",
            "No exactly matched Save Draft control was visible.",
            (await page.locator("body").inner_text(timeout=5_000))[:2_500],
        )
    await candidates.click()
    visible_text = await page.locator("body").inner_text(timeout=5_000)
    return GemAdapterEvidence(
        "UNVERIFIED",
        "draft_save",
        (
            "Save Draft was clicked; persistence is not verified until the draft "
            "is reopened and read back."
        ),
        visible_text[:2_500],
    )


async def verify_gem_draft_readback(
    page: Page,
    expected_fields: list[dict[str, str]],
    *,
    allow_localhost: bool = False,
) -> GemAdapterEvidence:
    await require_safe_page(page, allow_localhost=allow_localhost)
    if not expected_fields:
        return GemAdapterEvidence(
            "UNVERIFIED",
            "draft_readback",
            "No approved field manifest was supplied for read-back.",
            "",
            {"field_results": [], "blocking_mismatches": 0},
        )
    await page.reload(wait_until="domcontentloaded", timeout=30_000)
    await require_safe_page(page, allow_localhost=allow_localhost)
    inspection = await inspect_visible_page(page)
    actual_fields = inspection.get("visible_field_metadata")
    actual_by_label = {}
    if isinstance(actual_fields, list):
        actual_by_label = {
            field["label"]: field.get("value")
            for field in actual_fields
            if isinstance(field, dict) and isinstance(field.get("label"), str)
        }
    field_results = []
    for expected in expected_fields:
        label = expected.get("label", "")
        expected_hash = expected.get("value_sha256", "")
        actual_value = actual_by_label.get(label)
        actual_hash = (
            hashlib.sha256(str(actual_value).encode("utf-8")).hexdigest()
            if isinstance(actual_value, (str, bool, int, float))
            else ""
        )
        field_results.append(
            {
                "label": label,
                "expected_sha256": expected_hash,
                "actual_sha256": actual_hash,
                "status": "MATCHED" if actual_hash == expected_hash else "MISMATCH",
            }
        )
    mismatch_count = sum(item["status"] != "MATCHED" for item in field_results)
    return GemAdapterEvidence(
        "VERIFIED" if mismatch_count == 0 else "FAILED",
        "draft_readback",
        (
            "All expected field hashes matched after reloading the saved draft."
            if mismatch_count == 0
            else "Reopened draft values are missing or differ from the approved field hashes."
        ),
        str(inspection.get("visible_text", "")),
        {
            "field_results": field_results,
            "blocking_mismatches": mismatch_count,
            "review_state_sha256": inspection.get("review_state_sha256"),
            "visible_field_metadata": actual_fields if isinstance(actual_fields, list) else [],
        },
    )
