import asyncio
import getpass
import json
import os
import webbrowser
from urllib.parse import urlsplit

import websockets
from websockets.exceptions import ConnectionClosed

MAX_MESSAGE_BYTES = 10_000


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
            job = response.get("job")
            if not isinstance(job, dict) or job.get("kind") != "open_tender_source":
                job_id = job.get("id") if isinstance(job, dict) else None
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

            payload = job.get("payload")
            if not isinstance(payload, dict):
                raise RuntimeError("The BidPilot server returned a task without a valid payload.")
            url = payload.get("url")
            if not isinstance(url, str) or not _official_url(url):
                await socket.send(
                    json.dumps(
                        {
                            "type": "fail",
                            "job_id": job["id"],
                            "message": "The task URL is not an allowed HTTPS GeM host.",
                        }
                    )
                )
                await socket.recv()
                continue

            tender_title = payload.get("tender_title", "tender source")
            print(f"\nTask: open {tender_title}")
            print(f"URL: {url}")
            confirmation = input("Open this page in your browser? Type 'open' to continue: ")
            if confirmation.strip().casefold() != "open":
                await socket.send(
                    json.dumps(
                        {
                            "type": "fail",
                            "job_id": job["id"],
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
                        "job_id": job["id"],
                        "checkpoint": {"step": "user_confirmed_open"},
                    }
                )
            )
            await socket.recv()
            opened = webbrowser.open_new_tab(url)
            if not opened:
                await socket.send(
                    json.dumps(
                        {
                            "type": "fail",
                            "job_id": job["id"],
                            "message": "The local browser did not accept the open request.",
                        }
                    )
                )
                await socket.recv()
                continue
            await socket.send(
                json.dumps(
                    {
                        "type": "complete",
                        "job_id": job["id"],
                        "result": {
                            "browser_open_requested": bool(opened),
                            "requires_human_action": True,
                            "page_content_read": False,
                            "form_submitted": False,
                        },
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
