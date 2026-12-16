import hashlib
import re

from playwright.async_api import Page

from app.automation.security_guard import is_blocked_field_label


async def inspect_visible_page(page: Page) -> dict[str, object]:
    text = re.sub(r"\s+", " ", (await page.locator("body").inner_text()) or "").strip()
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
          )).filter(visible).map(element => {
            const type = element.tagName.toLowerCase() === "textarea"
              ? "textarea" : (element.getAttribute("type") ||
                (element.tagName.toLowerCase() === "input" ? "text" : element.tagName))
                  .toLowerCase();
            return {
              type,
              label: labelFor(element),
              required: Boolean(
                element.required || element.getAttribute("aria-required") === "true"
              ),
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
    for control in details["controls"]:
        label = control["label"]
        kind = control["type"]
        if not label or is_blocked_field_label(label) or kind in {"password", "hidden"}:
            continue
        safe_controls.append(
            {
                "type": kind[:30],
                "label": label,
                "required": bool(control["required"]),
                "options": control["options"][:15],
            }
        )
        if len(safe_controls) >= 20:
            break
    safe_buttons = [
        label
        for label in details["buttons"]
        if not is_blocked_field_label(label)
    ]
    visible_text = text[:2_500]
    return {
        "current_url": page.url[:2_048],
        "page_title": (await page.title())[:500],
        "visible_text": visible_text,
        "visible_field_metadata": safe_controls,
        "visible_buttons": safe_buttons[:30],
        "main_headings": details["headings"],
        "breadcrumbs": details["breadcrumbs"],
        "visible_notices": details["notices"],
        "visible_tables": details["tables"],
        "page_content_read": bool(visible_text),
        "page_content_character_count": len(visible_text),
        "page_content_sha256": hashlib.sha256(visible_text.encode("utf-8")).hexdigest(),
    }
