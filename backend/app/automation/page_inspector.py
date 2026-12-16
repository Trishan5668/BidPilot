import hashlib
import json
import re
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import Page

from app.automation.security_guard import is_blocked_field_label


def _redact_visible_text(value: str) -> str:
    normalized = re.sub(r"\s+", " ", value).strip()
    return re.sub(
        r"\b(password|one[- ]time password|otp|captcha(?: answer| code)?|"
        r"mfa(?: code)?|security code|pin)\b\s*(?::|=|-)?\s*"
        r"[A-Za-z0-9._-]{3,}",
        r"\1: [REDACTED]",
        normalized,
        flags=re.IGNORECASE,
    )


async def inspect_visible_page(page: Page) -> dict[str, object]:
    text = _redact_visible_text((await page.locator("body").inner_text()) or "")
    details = await page.evaluate(
        """() => {
          const visible = element => {
            const style = window.getComputedStyle(element);
            const rect = element.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0 &&
              style.visibility !== "hidden" && style.display !== "none";
          };
          const labelFor = element => {
            const labels = element.labels
              ? Array.from(element.labels).map(label => label.innerText).join(" ")
              : "";
            const labelledBy = (element.getAttribute("aria-labelledby") || "")
              .split(/\\s+/).map(id => document.getElementById(id)?.innerText || "").join(" ");
            const closest = element.closest("label");
            return (element.getAttribute("aria-label") || labelledBy || labels ||
              (closest && closest.innerText) || element.getAttribute("placeholder") ||
              element.getAttribute("title") || "").replace(/\\s+/g, " ").trim().slice(0, 120);
          };
          const controls = Array.from(document.querySelectorAll(
            "input, textarea, select"
          )).filter(visible).map((element, index) => {
            const type = element.tagName.toLowerCase() === "textarea"
              ? "textarea" : (element.getAttribute("type") ||
                (element.tagName.toLowerCase() === "input" ? "text" : element.tagName))
                  .toLowerCase();
            const label = labelFor(element);
            return {
              type,
              label: label || `Unlabeled ${type} field ${index + 1}`,
              label_known: Boolean(label),
              required: Boolean(
                element.required || element.getAttribute("aria-required") === "true"
              ),
              value: element.type === "checkbox" || element.type === "radio"
                ? Boolean(element.checked)
                : element.tagName === "SELECT"
                  ? String(element.value || "").slice(0, 250)
                  : element.type === "file"
                    ? Array.from(element.files || [])
                        .map(file => file.name).join(", ").slice(0, 250)
                    : String(element.value || "").slice(0, 250),
              options: element.tagName === "SELECT"
                ? Array.from(element.options).slice(0, 10).map(option =>
                    option.textContent.trim().slice(0, 60))
                : []
            };
          }).slice(0, 20);
          const buttons = Array.from(document.querySelectorAll(
            "button, input[type=button], input[type=submit], [role=button]"
          )).filter(visible).map(element =>
            (element.innerText || element.value || element.getAttribute("aria-label") || "")
              .replace(/\\s+/g, " ").trim().slice(0, 100)
          ).filter(Boolean).slice(0, 20);
          const headings = Array.from(document.querySelectorAll("h1, h2, h3"))
            .filter(visible).map(element =>
              element.innerText.replace(/\\s+/g, " ").trim().slice(0, 160)
            ).filter(Boolean).slice(0, 10);
          const breadcrumbs = Array.from(document.querySelectorAll(
            "[aria-label*=breadcrumb] a, nav[aria-label*=breadcrumb] li"
          )).filter(visible).map(element =>
            element.innerText.replace(/\\s+/g, " ").trim().slice(0, 100)
          ).filter(Boolean).slice(0, 8);
          const notices = Array.from(document.querySelectorAll(
            '[role=alert], [aria-live], .error, .success, .alert'
          )).filter(visible).map(element =>
            element.innerText.replace(/\\s+/g, " ").trim().slice(0, 180)
          ).filter(Boolean).slice(0, 8);
          const tables = Array.from(document.querySelectorAll("table")).filter(visible)
            .slice(0, 3).map(table => ({
              headings: Array.from(table.querySelectorAll("th")).slice(0, 6)
                .map(cell => cell.innerText.replace(/\\s+/g, " ").trim().slice(0, 80)),
              rows: Array.from(table.querySelectorAll("tr")).slice(0, 4).map(row =>
                Array.from(row.querySelectorAll("th, td")).slice(0, 6).map(cell =>
                  cell.innerText.replace(/\\s+/g, " ").trim().slice(0, 80)
                )
              )
            }));
          return { controls, buttons, headings, breadcrumbs, notices, tables };
        }"""
    )
    safe_controls = []
    sensitive_pattern = re.compile(
        r"password|one.time|otp|captcha|mfa|multi.factor|security code|"
        r"digital signature|dsc|bank",
        re.IGNORECASE,
    )
    for control in details["controls"]:
        label = control["label"]
        kind = control["type"]
        if (
            not label
            or sensitive_pattern.search(label)
            or kind in {"password", "hidden"}
        ):
            continue
        metadata = {
            "type": kind[:30],
            "label": label,
            "required": bool(control["required"]),
            "options": control["options"][:15],
            "review_only": (
                is_blocked_field_label(label) or control.get("label_known") is False
            ),
        }
        value = control.get("value")
        if isinstance(value, (str, bool)):
            metadata["value"] = value
        safe_controls.append(metadata)
        if len(safe_controls) >= 20:
            break
    safe_buttons = [
        label
        for label in details["buttons"]
        if not is_blocked_field_label(label)
    ]
    final_action_pattern = re.compile(
        r"^(?:submit bid|submit final bid|final submit)$",
        re.IGNORECASE,
    )
    visible_final_action_buttons = [
        label
        for label in details["buttons"]
        if final_action_pattern.fullmatch(label.strip())
    ]
    visible_text = text[:2_500]
    parsed_url = urlsplit(page.url)
    safe_url = urlunsplit(
        (parsed_url.scheme, parsed_url.netloc, parsed_url.path, "", "")
    )[:2_048]
    review_state = {
        "current_url": safe_url,
        "page_title": (await page.title())[:500],
        "visible_text": visible_text,
        "visible_field_metadata": safe_controls,
        "visible_buttons": safe_buttons[:30],
        "visible_final_action_buttons": visible_final_action_buttons[:5],
        "main_headings": details["headings"],
        "breadcrumbs": details["breadcrumbs"],
        "visible_notices": details["notices"],
        "visible_tables": details["tables"],
    }
    review_state_hash = hashlib.sha256(
        json.dumps(
            review_state,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    return {
        **review_state,
        "review_state_sha256": review_state_hash,
        "page_content_read": bool(visible_text),
        "page_content_character_count": len(visible_text),
        "page_content_sha256": hashlib.sha256(visible_text.encode("utf-8")).hexdigest(),
    }
