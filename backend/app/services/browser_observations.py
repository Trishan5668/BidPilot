import re
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy.orm import Session

from app.automation.security_guard import is_blocked_field_label, is_official_gem_url
from app.db.models import AutomationJob

BROWSER_JOB_KINDS = ("open_tender_source", "inspect_current_page")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_INDIAN_PHONE = re.compile(r"(?<!\w)(?:\+?91[\s-]?)?[6-9]\d(?:[\s-]?\d){8}(?!\w)")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.IGNORECASE)
_GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b", re.IGNORECASE)
_LONG_NUMBER = re.compile(r"(?<!\d)\d{8,18}(?!\d)")
_SENSITIVE_LABEL_VALUE = re.compile(
    r"\b(?:e-?mail|mobile|phone|contact|address|gstin|pan|aadhaar|account|ifsc|"
    r"bank|password|otp|pin|turnover|bid amount|price|quotation|tax id)\b"
    r"\s*(?:number|no\.?|is)?\s*(?:[:=\-]\s*)?[^,;|.]{1,80}",
    re.IGNORECASE,
)


def latest_browser_job(
    db: Session,
    company_id: str,
    *,
    tender_id: str | None = None,
    completed_only: bool = True,
) -> AutomationJob | None:
    query = db.query(AutomationJob).filter(
        AutomationJob.company_id == company_id,
        AutomationJob.kind.in_(BROWSER_JOB_KINDS),
    )
    if completed_only:
        query = query.filter(AutomationJob.status == "completed")
    for job in query.order_by(AutomationJob.updated_at.desc()).limit(50):
        if tender_id is None or job.payload.get("tender_id") == tender_id:
            return job
    return None


def _safe_string(value: object, *, limit: int = 300) -> str:
    if not isinstance(value, str):
        return ""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    text = re.sub(r"\s+", " ", text).strip()
    text = _EMAIL.sub("[redacted email]", text)
    text = _INDIAN_PHONE.sub("[redacted phone]", text)
    text = _GSTIN.sub("[redacted registration number]", text)
    text = _PAN.sub("[redacted registration number]", text)
    text = _LONG_NUMBER.sub("[redacted number]", text)
    text = _SENSITIVE_LABEL_VALUE.sub("[redacted sensitive detail]", text)
    return text[:limit]


def _safe_url(value: object) -> str | None:
    if not is_official_gem_url(value):
        return None
    parsed = urlsplit(value)
    return urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))


def safe_browser_observation(job: AutomationJob) -> dict[str, object]:
    result = job.result if isinstance(job.result, dict) else {}
    checkpoint = job.checkpoint if isinstance(job.checkpoint, dict) else {}
    browser_state = result.get("browser_state")
    browser_state = browser_state if isinstance(browser_state, dict) else {}
    login_required = result.get("login_required") is True
    challenge = result.get("security_challenge_detected") is True
    intervention_required = result.get("requires_human_intervention") is True
    current_url = _safe_url(
        result.get("current_url")
        or result.get("final_url")
        or browser_state.get("current_url")
    )
    raw_fields = result.get("visible_field_metadata")
    fields = raw_fields if isinstance(raw_fields, list) else []

    # Remove values captured from every visible control before sharing nearby page text.
    sensitive_values: list[str] = []
    for field in fields:
        if not isinstance(field, dict):
            continue
        value = field.get("value")
        if isinstance(value, (str, int, float)) and len(str(value).strip()) >= 4:
            sensitive_values.append(str(value).strip())

    def safe_text(value: object, limit: int = 220) -> str:
        text = _safe_string(value, limit=2_000)
        for secret in sensitive_values:
            text = re.sub(re.escape(secret), "[redacted field value]", text, flags=re.I)
        return text[:limit]

    try:
        open_tab_count = int(browser_state.get("open_tab_count", 0) or 0)
    except (TypeError, ValueError):
        open_tab_count = 0
    observation: dict[str, object] = {
        "job_id": job.id,
        "tender_id": job.payload.get("tender_id"),
        "observed_at": (
            job.completed_at.isoformat()
            if job.completed_at
            else job.updated_at.isoformat()
        ),
        "login_required": login_required,
        "security_challenge_detected": challenge,
        "requires_human_intervention": intervention_required,
        "tender_identity_verified": result.get("tender_identity_verified") is True,
        "current_url": current_url,
        "page_title": safe_text(result.get("page_title") or result.get("title"), 180),
        "browser_state": {
            "running": browser_state.get("running") is True,
            "open_tab_count": min(max(open_tab_count, 0), 20),
        },
        "screenshot_available": isinstance(checkpoint.get("browser_screenshot_key"), str),
    }
    if login_required or challenge:
        observation.update(
            {
                "visible_text": "",
                "main_headings": [],
                "visible_notices": [],
                "visible_buttons": [],
                "visible_fields": [],
                "table_headings": [],
            }
        )
        return observation

    raw_text = result.get("visible_text")
    observation["visible_text"] = safe_text(raw_text, 1_800)
    headings = result.get("main_headings")
    observation["main_headings"] = [
        safe_text(value, 160) for value in headings[:8] if isinstance(value, str)
    ] if isinstance(headings, list) else []
    notices = result.get("visible_notices")
    observation["visible_notices"] = [
        safe_text(value, 180) for value in notices[:6] if isinstance(value, str)
    ] if isinstance(notices, list) else []
    buttons = result.get("visible_buttons")
    observation["visible_buttons"] = [
        safe_text(value, 80)
        for value in buttons[:12]
        if isinstance(value, str) and not is_blocked_field_label(value)
    ] if isinstance(buttons, list) else []
    observation["visible_fields"] = [
        {
            "label": safe_text(field.get("label"), 100),
            "type": safe_text(field.get("type"), 24),
            "required": field.get("required") is True,
        }
        for field in fields[:20]
        if isinstance(field, dict)
        and isinstance(field.get("label"), str)
        and not is_blocked_field_label(field["label"])
    ]
    tables = result.get("visible_tables")
    observation["table_headings"] = [
        [safe_text(item, 80) for item in table.get("headings", [])[:6] if isinstance(item, str)]
        for table in tables[:3]
        if isinstance(table, dict) and isinstance(table.get("headings"), list)
    ] if isinstance(tables, list) else []
    return observation
