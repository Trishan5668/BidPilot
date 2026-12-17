from dataclasses import dataclass
from typing import Literal

from playwright.async_api import Page

from app.automation.security_guard import require_safe_page


@dataclass(frozen=True)
class GemAdapterEvidence:
    status: Literal["VERIFIED", "UNVERIFIED", "FAILED"]
    section: str
    message: str
    visible_text: str


async def discover_gem_tender(
    page: Page,
    tender_external_id: str,
    *,
    allow_localhost: bool = False,
) -> GemAdapterEvidence:
    await require_safe_page(page, allow_localhost=allow_localhost)
    visible_text = await page.locator("body").inner_text(timeout=5_000)
    if tender_external_id.strip() and tender_external_id.strip().casefold() in visible_text.casefold():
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
    await page.wait_for_timeout(250)
    visible_text = await page.locator("body").inner_text(timeout=5_000)
    confirmed = any(
        marker in visible_text.casefold()
        for marker in ("draft saved", "saved successfully", "draft saved successfully")
    )
    return GemAdapterEvidence(
        "VERIFIED" if confirmed else "UNVERIFIED",
        "draft_save",
        (
            "A Save Draft control was clicked and visible confirmation was observed."
            if confirmed
            else "Save Draft was clicked but success was not confirmed."
        ),
        visible_text[:2_500],
    )
