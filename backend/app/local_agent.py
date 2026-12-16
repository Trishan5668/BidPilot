import asyncio
import getpass
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import websockets
from playwright.async_api import Page, async_playwright
from pydantic import BaseModel, ConfigDict, ValidationError
from websockets.exceptions import ConnectionClosed

MAX_MESSAGE_BYTES = 10_000


class OpenTenderSourcePayload(BaseModel):
    action: Literal["open_tender_source"]
    url: str
    tender_title: str = "tender source"

    model_config = ConfigDict(extra="ignore")


class OpenTenderSourceJob(BaseModel):
    id: str
    kind: Literal["open_tender_source"]
    payload: OpenTenderSourcePayload

    model_config = ConfigDict(extra="ignore")


def _safe_field_metadata(raw_fields: object) -> list[dict[str, str]]:
    if not isinstance(raw_fields, list):
        return []
    safe_fields: list[dict[str, str]] = []
    sensitive_pattern = re.compile(
        r"password|otp|one.time|captcha|mfa|security code|digital signature|dsc|bank",
        re.IGNORECASE,
    )
    for field in raw_fields:
        if not isinstance(field, dict):
            continue
        label = field.get("label")
        kind = field.get("type")
        if not isinstance(label, str) or not isinstance(kind, str):
            continue
        label = label.strip()[:120]
        kind = kind.strip().lower()[:30]
        if (
            not label
            or sensitive_pattern.search(label)
            or kind in {"password", "hidden", "file"}
        ):
            continue
        safe_fields.append({"type": kind, "label": label})
        if len(safe_fields) >= 20:
            break
    return safe_fields


def _page_data(visible_text: str, raw_fields: object) -> dict[str, object]:
    text = re.sub(r"\s+", " ", visible_text).strip()[:3_500]
    challenge = bool(
        re.search(
            r"\b(captcha|one.time password|\botp\b|\bmfa\b|multi.factor|"
            r"digital signature certificate|sign with dsc)\b",
            text,
            re.IGNORECASE,
        )
    )
    return {
        "visible_text": text,
        "visible_field_metadata": _safe_field_metadata(raw_fields),
        "page_content_read": bool(text),
        "page_content_character_count": len(text),
        "page_content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "security_challenge_detected": challenge,
    }


async def _capture_visible_page(page: Page) -> dict[str, object]:
    locator = page.locator("body")
    visible_text = await locator.inner_text(timeout=10_000)
    fields = await page.locator("input, textarea, select, button").evaluate_all(
        """elements => elements
          .filter(element => {
            const style = window.getComputedStyle(element);
            const rect = element.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0 &&
              style.visibility !== "hidden" && style.display !== "none";
          })
          .map(element => {
            const type = (element.getAttribute("type") || element.tagName).toLowerCase();
            const label = element.getAttribute("aria-label") ||
              element.labels?.[0]?.innerText ||
              element.getAttribute("placeholder") || "";
            return { type, label: label.trim().slice(0, 120) };
          })
          .filter(field => field.label &&
            !/password|otp|one.time|captcha|mfa|security code|digital signature|dsc|bank/i
              .test(field.label))
          .slice(0, 20)"""
    )
    return _page_data(visible_text, fields)


async def _open_and_read_page(url: str) -> dict[str, object]:
    profile_root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    profile = profile_root / "BidPilot" / "GeMBrowserProfile"
    profile.mkdir(parents=True, exist_ok=True)
    screenshot_directory = profile / "screenshots"
    screenshot_directory.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            headless=False,
            accept_downloads=False,
        )
        try:
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            if not _official_url(page.url):
                raise RuntimeError("The page redirected outside the official GeM domain.")
            input(
                "Page opened in your persistent local profile. "
                "Press Enter to capture visible page data: "
            )
            title = await page.title()
            final_url = page.url
            page_data = await _capture_visible_page(page)
            screenshot_path = screenshot_directory / (
                f"bidpilot-gem-{hashlib.sha256(final_url.encode()).hexdigest()[:16]}.png"
            )
            await page.screenshot(path=screenshot_path, full_page=False)
        finally:
            await context.close()
    return {
        "title": title[:500],
        "final_url": final_url,
        **page_data,
        "screenshot_sha256": hashlib.sha256(Path(screenshot_path).read_bytes()).hexdigest(),
        "form_submitted": False,
        "requires_human_action": True,
    }


def _read_message(message: str | bytes) -> dict[str, object]:
    decoded = json.loads(message)
    if not isinstance(decoded, dict):
        raise RuntimeError("The BidPilot server returned an invalid message.")
    return decoded


def _official_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        hostname = (parsed.hostname or "").lower()
        return (
            parsed.scheme == "https"
            and parsed.username is None
            and parsed.password is None
            and (hostname == "gem.gov.in" or hostname.endswith(".gem.gov.in"))
            and parsed.port in (None, 443)
        )
    except ValueError:
        return False


async def run_agent(endpoint: str, token: str) -> None:
    async with websockets.connect(endpoint, max_size=MAX_MESSAGE_BYTES) as socket:
        await socket.send(json.dumps({"type": "authenticate", "token": token}))
        authenticated = _read_message(await socket.recv())
        if authenticated.get("type") != "authenticated":
            raise RuntimeError("The BidPilot server did not authenticate this device.")
        print("Connected. The agent can only open an explicitly queued GeM source in your browser.")

        while True:
            await socket.send(json.dumps({"type": "poll"}))
            response = _read_message(await socket.recv())
            if response.get("type") == "no_task":
                await asyncio.sleep(2)
                continue
            if response.get("type") != "job":
                raise RuntimeError("The BidPilot server returned an unsupported agent message.")
            raw_job = response.get("job")
            if not isinstance(raw_job, dict) or raw_job.get("kind") != "open_tender_source":
                job_id = raw_job.get("id") if isinstance(raw_job, dict) else None
                await socket.send(
                    json.dumps(
                        {
                            "type": "fail",
                            "job_id": job_id,
                            "message": "Unsupported task type; no local action was performed.",
                        }
                    )
                )
                await socket.recv()
                continue

            try:
                job = OpenTenderSourceJob.model_validate(raw_job)
            except ValidationError:
                job_id = raw_job.get("id")
                await socket.send(
                    json.dumps(
                        {
                            "type": "fail",
                            "job_id": job_id,
                            "message": (
                                "The local agent rejected an invalid "
                                "allowlisted task payload."
                            ),
                        }
                    )
                )
                await socket.recv()
                continue
            url = job.payload.url
            if not _official_url(url):
                await socket.send(
                    json.dumps(
                        {
                            "type": "fail",
                            "job_id": job.id,
                            "message": "The task URL is not an allowed HTTPS GeM host.",
                        }
                    )
                )
                await socket.recv()
                continue

            print(f"\nTask: open {job.payload.tender_title}")
            print(f"URL: {url}")
            confirmation = input("Open this page in your browser? Type 'open' to continue: ")
            if confirmation.strip().casefold() != "open":
                await socket.send(
                    json.dumps(
                        {
                            "type": "fail",
                            "job_id": job.id,
                            "message": "The local user cancelled the browser-open request.",
                        }
                    )
                )
                await socket.recv()
                continue

            await socket.send(
                json.dumps(
                    {
                        "type": "checkpoint",
                        "job_id": job.id,
                        "checkpoint": {"step": "user_confirmed_open"},
                    }
                )
            )
            await socket.recv()
            try:
                browser_result = await _open_and_read_page(url)
            except Exception as exc:
                await socket.send(
                    json.dumps(
                        {
                            "type": "fail",
                            "job_id": job.id,
                            "message": (
                                "Playwright could not open the permitted GeM page: "
                                f"{type(exc).__name__}."
                            ),
                        }
                    )
                )
                await socket.recv()
                continue
            await socket.send(
                json.dumps(
                    {
                        "type": "complete",
                        "job_id": job.id,
                        "result": browser_result,
                    }
                )
            )
            await socket.recv()


async def main() -> None:
    endpoint = os.environ.get("BIDPILOT_AGENT_WS_URL", "").strip()
    if not endpoint:
        endpoint = input("BidPilot agent WebSocket URL (wss://...): ").strip()
    parsed_endpoint = urlsplit(endpoint)
    if (
        parsed_endpoint.username is not None
        or parsed_endpoint.password is not None
        or parsed_endpoint.query
        or parsed_endpoint.fragment
        or not (
            parsed_endpoint.scheme == "wss"
            or (
                parsed_endpoint.scheme == "ws"
                and parsed_endpoint.hostname in {"localhost", "127.0.0.1"}
            )
        )
    ):
        raise ValueError("Use a secure wss:// endpoint, or localhost for development.")
    token = getpass.getpass("One-time agent device token: ").strip()
    if not token:
        raise ValueError("An agent device token is required.")
    await run_agent(endpoint, token)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except ConnectionClosed as exc:
        raise SystemExit(f"BidPilot agent connection closed: {exc.code}") from exc
