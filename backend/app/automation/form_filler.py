import hashlib
import re
from typing import Any

from playwright.async_api import Locator, Page

from app.automation.security_guard import (
    is_blocked_field_label,
    require_safe_page,
)

SUPPORTED_TYPES = {"text", "textarea", "number", "date", "select", "checkbox", "radio"}


def _value_hash(value: str | bool) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _valid_value(field_type: str, value: str | bool) -> bool:
    if field_type in {"checkbox", "radio"}:
        return isinstance(value, bool) and (field_type != "radio" or value)
    if not isinstance(value, str) or len(value) > 2_000:
        return False
    if field_type == "number":
        return bool(re.fullmatch(r"-?\d+(?:\.\d+)?", value.strip()))
    if field_type == "date":
        return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value))
    return True


async def _target(page: Page, label: str) -> Locator:
    locator = page.get_by_label(label, exact=True)
    count = await locator.count()
    if count != 1:
        raise ValueError(f"Expected one exact visible label for '{label}', found {count}.")
    if not await locator.is_visible():
        raise ValueError(f"The field '{label}' is not visible.")
    return locator


async def fill_approved_fields(
    page: Page,
    fields: list[dict[str, Any]],
    *,
    allow_localhost: bool = False,
) -> list[dict[str, str]]:
    await require_safe_page(page, allow_localhost=allow_localhost)
    results: list[dict[str, str]] = []
    for index, field in enumerate(fields):
        label = str(field["label"]).strip()
        field_type = str(field["field_type"]).lower()
        value = field["value"]
        source_fact_id = str(field["source_fact_id"])
        if (
            not label
            or is_blocked_field_label(label)
            or field_type not in SUPPORTED_TYPES
            or not _valid_value(field_type, value)
        ):
            results.append(
                {
                    "label": label[:120],
                    "status": "FAILED",
                    "message": "Field is unsafe or its value does not match the supported type.",
                    "source_fact_id": source_fact_id,
                }
            )
            break
        try:
            locator = await _target(page, label)
            await locator.wait_for(state="visible", timeout=5_000)
            actual_type = await locator.evaluate(
                """element => element.tagName.toLowerCase() === "textarea"
                  ? "textarea"
                  : (element.getAttribute("type") || element.tagName).toLowerCase()"""
            )
            expected_tag = {
                "textarea": "textarea",
                "select": "select",
                "checkbox": "checkbox",
                "radio": "radio",
                "text": "text",
                "number": "number",
                "date": "date",
            }[field_type]
            if actual_type != expected_tag:
                raise ValueError(
                    f"Expected a {expected_tag} control for '{label}', found {actual_type}."
                )
            if field_type == "checkbox":
                current: str | bool = await locator.is_checked()
            elif field_type == "radio":
                current = await locator.is_checked()
            elif field_type == "select":
                selected_option = locator.locator("option:checked")
                current = (
                    await selected_option.inner_text()
                    if await locator.input_value()
                    else ""
                )
            else:
                current = await locator.input_value()
            if current == value or (
                isinstance(current, str)
                and isinstance(value, str)
                and current.strip() == value.strip()
            ):
                status = "VERIFIED"
                message = "Existing value already matches; no change was made."
            elif current not in ("", False):
                status = "HUMAN_APPROVAL_REQUIRED"
                message = "The field already contains a different value; it was not overwritten."
            else:
                if field_type == "select":
                    option_labels = await locator.locator("option").all_text_contents()
                    exact_options = [
                        option.strip()
                        for option in option_labels
                        if option.strip() == value
                    ]
                    if len(exact_options) != 1:
                        raise ValueError(
                            "The requested dropdown option is not a unique exact match."
                        )
                    await locator.select_option(label=value)
                elif field_type in {"checkbox", "radio"}:
                    await locator.set_checked(value)
                else:
                    await locator.fill(value)
                if field_type in {"checkbox", "radio"}:
                    verified = await locator.is_checked() is value
                elif field_type == "select":
                    selected = await locator.locator("option:checked").inner_text()
                    verified = selected.strip() == value
                else:
                    actual_value = await locator.input_value()
                    verified = actual_value == value
                if not verified:
                    status = "FAILED"
                    message = "The field did not match the intended value after read-back."
                else:
                    status = "VERIFIED"
                    message = "Value was read back and matched."
            await require_safe_page(page, allow_localhost=allow_localhost)
            results.append(
                {
                    "label": label[:120],
                    "status": status,
                    "message": message,
                    "source_fact_id": source_fact_id,
                    "value_sha256": _value_hash(value),
                }
            )
        except Exception as exc:
            results.append(
                {
                    "label": label[:120],
                    "status": "FAILED",
                    "message": (
                        f"{type(exc).__name__}; no value change was confirmed."
                    ),
                    "source_fact_id": source_fact_id,
                }
            )
            break
        if results[-1]["status"] != "VERIFIED":
            break
    for field in fields[len(results):]:
        results.append(
            {
                "label": str(field.get("label", ""))[:120],
                "status": "SKIPPED",
                "message": "A prior field requires review; later fields were not attempted.",
                "source_fact_id": str(field.get("source_fact_id", "")),
            }
        )
    return results
