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
    r"captcha|enter (?:the )?(?:otp|one.time password)|"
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


async def page_authentication_state(page: Page) -> dict[str, bool]:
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
              const protectedTerms = "one.time|otp|captcha|mfa|multi.factor|" +
                "security code|digital.signature|dsc";
              return new RegExp(protectedTerms, "i")
                .test([element.getAttribute("aria-label"), labels, labelledBy,
                  element.getAttribute("placeholder"), element.getAttribute("name"),
                  element.id].filter(Boolean).join(" "));
            })"""
        )
        login_form_visible = await page.locator(
            "input, button, [role=button]"
        ).evaluate_all(
            """elements => {
              const visible = element => {
                const style = window.getComputedStyle(element);
                const rect = element.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0 &&
                  style.visibility !== "hidden" && style.display !== "none";
              };
              const fields = elements.filter(element => visible(element) &&
                element.tagName.toLowerCase() === "input");
              const loginField = fields.some(element => {
                const labels = element.labels
                  ? Array.from(element.labels).map(label => label.innerText).join(" ")
                  : "";
                return /email|user\\s*name|mobile number|phone number/i.test(
                  [labels, element.getAttribute("aria-label"), element.placeholder,
                    element.name, element.id].filter(Boolean).join(" ")
                );
              });
              const loginAction = elements.some(element => visible(element) &&
                element.tagName.toLowerCase() !== "input" &&
                /^(sign in|log in|login|continue)$/i.test(
                  (element.innerText || element.getAttribute("aria-label") || "")
                    .replace(/\\s+/g, " ").trim()
                ));
              return loginField && loginAction;
            }"""
        )
    except PlaywrightError as exc:
        raise ValueError("The visible page could not be inspected safely.") from exc
    challenge_detected = bool(challenge_field_visible or _CHALLENGE.search(text[:8_000]))
    login_text = bool(
        re.search(r"\b(sign in|log in|login to your|seller login)\b", text[:8_000], re.I)
    )
    login_required = (
        bool(password_input_visible and not challenge_detected)
        or bool(login_form_visible)
        or login_text
    )
    return {
        "login_required": login_required,
        "security_challenge_detected": challenge_detected,
        "requires_human_intervention": bool(
            login_required or password_input_visible or challenge_detected
        ),
    }


async def page_requires_human_intervention(page: Page) -> bool:
    state = await page_authentication_state(page)
    return state["requires_human_intervention"]


async def require_safe_page(page: Page, *, allow_localhost: bool = False) -> None:
    if not is_official_gem_url(page.url, allow_localhost=allow_localhost):
        raise ValueError("Automation is limited to the official GeM site.")
    if await page_requires_human_intervention(page):
        raise ValueError(
            "A login or security challenge may be present; continue manually in the browser."
        )
