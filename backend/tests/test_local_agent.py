import hashlib

import pytest
from starlette.websockets import WebSocketDisconnect

from app.api.routes.agent import _official_tender_url
from app.db.models import AgentDevice
from app.db.session import SessionLocal
from app.local_agent import _official_url


def _register_and_login(client, email):
    password = "correct-horse-battery"
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Agent User", "password": password},
    )
    assert response.status_code == 201
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_company(client, headers):
    response = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "Agent Company"},
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_agent_source_allowlist_and_token_storage():
    assert _official_tender_url("https://gem.gov.in/tender/123")
    assert _official_tender_url("https://bidplus.gem.gov.in/tender/123")
    assert not _official_tender_url("http://gem.gov.in/tender/123")
    assert not _official_tender_url("https://gem.gov.in.attacker.example/")
    assert not _official_tender_url("https://user@gem.gov.in/")
    assert not _official_tender_url("https://other.gov.in/")
    assert _official_url("https://bidplus.gem.gov.in/tender/123")
    assert not _official_url("http://gem.gov.in/tender/123")


def test_local_agent_can_only_poll_company_scoped_explicit_source_jobs(client):
    headers = _register_and_login(client, "agent-owner@example.com")
    company_id = _create_company(client, headers)
    tender = client.post(
        f"/api/v1/companies/{company_id}/tenders",
        headers=headers,
        json={
            "external_id": "GEM-AGENT-1",
            "title": "Public supply tender",
            "source_url": "https://bidplus.gem.gov.in/tender/123",
        },
    )
    assert tender.status_code == 201, tender.text
    tender_id = tender.json()["id"]
    job = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/open-source",
        headers=headers,
        json={"tender_id": tender_id},
    )
    assert job.status_code == 201, job.text
    assert job.json()["kind"] == "open_tender_source"
    assert job.json()["status"] == "queued"

    device = client.post(
        "/api/v1/agent/devices",
        headers=headers,
        json={"name": "Test laptop"},
    )
    assert device.status_code == 201, device.text
    token = device.json()["access_token"]
    db = SessionLocal()
    try:
        stored = db.get(AgentDevice, device.json()["id"])
        assert stored is not None
        assert stored.credential_hash == hashlib.sha256(token.encode()).hexdigest()
        assert stored.credential_hash != token
    finally:
        db.close()

    with client.websocket_connect("/api/v1/agent/connect") as socket:
        socket.send_json({"type": "authenticate", "token": token})
        assert socket.receive_json()["type"] == "authenticated"
        socket.send_json({"type": "poll"})
        assigned = socket.receive_json()
        assert assigned["type"] == "job"
        assert assigned["job"]["id"] == job.json()["id"]
        assert assigned["job"]["payload"]["url"] == "https://bidplus.gem.gov.in/tender/123"
        socket.send_json(
            {
                "type": "checkpoint",
                "job_id": job.json()["id"],
                "checkpoint": {"step": "user_confirmed_open"},
            }
        )
        assert socket.receive_json()["type"] == "checkpoint_saved"
        socket.send_json(
            {
                "type": "complete",
                "job_id": job.json()["id"],
                "result": {
                    "browser_open_requested": True,
                    "requires_human_action": True,
                    "page_content_read": False,
                    "form_submitted": False,
                },
            }
        )
        assert socket.receive_json()["status"] == "completed"

    job_state = client.get(
        f"/api/v1/companies/{company_id}/agent/jobs",
        headers=headers,
    )
    assert job_state.status_code == 200
    assert job_state.json()[0]["status"] == "completed"
    assert job_state.json()[0]["result"]["form_submitted"] is False

    revoked = client.post(
        f"/api/v1/agent/devices/{device.json()['id']}/revoke",
        headers=headers,
    )
    assert revoked.status_code == 200
    assert revoked.json()["revoked_at"] is not None
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/agent/connect") as socket:
            socket.send_json({"type": "authenticate", "token": token})
            socket.receive_json()


def test_agent_refuses_non_gem_sources_and_marks_disconnected_tasks_interrupted(client):
    headers = _register_and_login(client, "agent-disconnect@example.com")
    company_id = _create_company(client, headers)
    tender = client.post(
        f"/api/v1/companies/{company_id}/tenders",
        headers=headers,
        json={
            "external_id": "NON-GEM-1",
            "title": "Untrusted source",
            "source_url": "https://example.com/tender/123",
        },
    )
    tender_id = tender.json()["id"]
    refused = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/open-source",
        headers=headers,
        json={"tender_id": tender_id},
    )
    assert refused.status_code == 422

    allowed_tender = client.post(
        f"/api/v1/companies/{company_id}/tenders",
        headers=headers,
        json={
            "external_id": "GEM-RETRY-1",
            "title": "Allowed source",
            "source_url": "https://gem.gov.in/tender/456",
        },
    )
    allowed_id = allowed_tender.json()["id"]
    queued = client.post(
        f"/api/v1/companies/{company_id}/tenders/{allowed_id}/agent/open-source",
        headers=headers,
        json={"tender_id": allowed_id},
    )
    assert queued.status_code == 201
    device = client.post(
        "/api/v1/agent/devices",
        headers=headers,
        json={"name": "Interrupted task device"},
    ).json()

    with client.websocket_connect("/api/v1/agent/connect") as socket:
        socket.send_json({"type": "authenticate", "token": device["access_token"]})
        socket.receive_json()
        socket.send_json({"type": "poll"})
        assert socket.receive_json()["type"] == "job"

    jobs = client.get(f"/api/v1/companies/{company_id}/agent/jobs", headers=headers)
    assert jobs.json()[0]["status"] == "interrupted"
