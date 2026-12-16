import re
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

_BLOCKED_FIELD = re.compile(
    r"password|one.time|otp|captcha|mfa|multi.factor|security code|"
    r"digital signature|dsc|bank credential|declaration|undertaking|"
    r"attestation|terms and conditions|\bagree\b|\baccept\b|"
    r"final submission|submit bid|place bid",
    re.IGNORECASE,
)
_CHALLENGE = re.compile(
    r"captcha|enter (?:the )?(?:otp|one.time password|password)|"
    r"one.time password|multi.factor|\bmfa\b|sign with (?:your )?dsc|"
    r"digital signature certificate",
    re.IGNORECASE,
)
def is_official_gem_url(value: object, *, allow_localhost: bool = False) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        hostname = (parsed.hostname or "").lower()
        official = (
            parsed.scheme == "https"
            and parsed.username is None
            and parsed.password is None
            and (hostname == "gem.gov.in" or hostname.endswith(".gem.gov.in"))
            and parsed.port in (None, 443)
        )
        local = (
            allow_localhost
            and parsed.scheme == "http"
            and hostname in {"localhost", "127.0.0.1"}
            and parsed.username is None
            and parsed.password is None
        )
        return official or local
    except ValueError:
        return False


def is_blocked_field_label(label: str) -> bool:
    return bool(_BLOCKED_FIELD.search(label))


async def page_requires_human_intervention(page: Page) -> bool:
    try:
        text = await page.locator("body").inner_text(timeout=3_000)
        password_input_visible = await page.locator('input[type="password"]').evaluate_all(
            """elements => elements.some(element => {
              const style = window.getComputedStyle(element);
              const rect = element.getBoundingClientRect();
              return rect.width > 0 && rect.height > 0 &&
                style.visibility !== "hidden" && style.display !== "none";
            })"""
        )
        challenge_field_visible = await page.locator(
            "input, textarea, select"
        ).evaluate_all(
            """elements => elements.some(element => {
              const style = window.getComputedStyle(element);
              const rect = element.getBoundingClientRect();
              if (!rect.width || !rect.height ||
                  style.visibility === "hidden" || style.display === "none") return false;
              const labels = element.labels
                ? Array.from(element.labels).map(label => label.innerText).join(" ")
                : "";
              const labelledBy = (element.getAttribute("aria-labelledby") || "")
                .split(/\\s+/).map(id => document.getElementById(id)?.innerText || "").join(" ");
              const protectedTerms = "password|one.time|otp|captcha|mfa|multi.factor|" +
                "security code|digital.signature|dsc";
              return new RegExp(protectedTerms, "i")
                .test([element.getAttribute("aria-label"), labels, labelledBy,
                  element.getAttribute("placeholder"), element.getAttribute("name"),
                  element.id].filter(Boolean).join(" "));
            })"""
        )
    except PlaywrightError as exc:
        raise ValueError("The visible page could not be inspected safely.") from exc
    return bool(
        password_input_visible
        or challenge_field_visible
        or _CHALLENGE.search(text[:8_000])
    )


async def require_safe_page(page: Page, *, allow_localhost: bool = False) -> None:
    if not is_official_gem_url(page.url, allow_localhost=allow_localhost):
        raise ValueError("Automation is limited to the official GeM site.")
    if await page_requires_human_intervention(page):
        raise ValueError(
            "A login or security challenge may be present; continue manually in the browser."
        )
