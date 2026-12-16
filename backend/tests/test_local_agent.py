import hashlib

import pytest
from starlette.websockets import WebSocketDisconnect

from app.api.routes.agent import _official_tender_url
from app.automation.page_inspector import _redact_visible_text
from app.db.models import AgentDevice
from app.db.session import SessionLocal
from app.local_agent import (
    OpenTenderSourceJob,
    SubmitAuthorizedBidJob,
    _official_url,
    _page_data,
    _submission_outcome,
)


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


def test_agent_reports_visible_text_and_filters_sensitive_fields():
    result = _page_data(
        "  Tender details   upload required ",
        [
            {"type": "text", "label": "Bidder name"},
            {"type": "password", "label": "Password"},
            {"type": "text", "label": "One-time code"},
            {"type": "file", "label": "Upload document"},
        ],
    )

    assert result["page_content_read"] is True
    assert result["visible_text"] == "Tender details upload required"
    assert result["page_content_character_count"] == len("Tender details upload required")
    assert result["security_challenge_detected"] is False
    assert result["visible_field_metadata"] == [
        {
            "type": "text",
            "label": "Bidder name",
            "required": False,
            "options": [],
        },
        {
            "type": "file",
            "label": "Upload document",
            "required": False,
            "options": [],
        },
    ]


def test_agent_marks_empty_text_and_detects_security_challenges():
    empty_page = _page_data(" \n ", [])
    challenge_page = _page_data("Please enter your one-time password to proceed.", [])

    assert empty_page["page_content_read"] is False
    assert challenge_page["page_content_read"] is True
    assert challenge_page["security_challenge_detected"] is True
    assert _redact_visible_text("OTP: 123456 Password=private-value") == (
        "OTP: [REDACTED] Password: [REDACTED]"
    )


def test_agent_task_parser_accepts_only_the_typed_page_open_action():
    job = OpenTenderSourceJob.model_validate(
        {
            "id": "job-id",
            "kind": "open_tender_source",
            "status": "queued",
            "payload": {
                "action": "open_tender_source",
                "url": "https://gem.gov.in/tender/1",
                "tender_title": "Reference tender",
                "tender_id": "tender-id",
                "tender_external_id": "GEM/2026/B/12345",
            },
        }
    )

    assert job.id == "job-id"
    assert job.payload.url == "https://gem.gov.in/tender/1"
    assert job.payload.tender_external_id == "GEM/2026/B/12345"
    with pytest.raises(ValueError):
        OpenTenderSourceJob.model_validate(
            {
                "id": "job-id",
                "kind": "submit_bid",
                "payload": {"url": "https://gem.gov.in/tender/1"},
            }
        )


def test_final_submission_job_requires_typed_scope_and_outcome_evidence():
    job = SubmitAuthorizedBidJob.model_validate(
        {
            "id": "submit-job",
            "kind": "submit_authorized_bid",
            "transfer_token": "x" * 48,
            "payload": {
                "action": "submit_authorized_bid",
                "tender_id": "tender-1",
                "tender_title": "Reference tender",
                "tender_external_id": "GEM/2026/B/12345",
                "package_sha256": "a" * 64,
                "bid_version": "sha256:" + "a" * 64,
                "inspection_job_id": "inspection-1",
                "submit_button_label": "Submit Bid",
            },
        }
    )
    assert job.payload.package_sha256 == "a" * 64
    with pytest.raises(ValueError):
        SubmitAuthorizedBidJob.model_validate(
            {
                "id": "submit-job",
                "kind": "submit_authorized_bid",
                "transfer_token": "x" * 48,
                "payload": {
                    "action": "submit_authorized_bid",
                    "tender_id": "tender-1",
                    "tender_title": "Reference tender",
                    "tender_external_id": "GEM/2026/B/12345",
                    "package_sha256": "b" * 64,
                    "bid_version": "sha256:" + "a" * 64,
                    "inspection_job_id": "inspection-1",
                    "submit_button_label": "Submit Bid",
                },
            }
        )
    assert _submission_outcome(
        "Bid submitted successfully. Acknowledgement No: GEM123456",
        [],
    ) == ("SUBMITTED_AND_VERIFIED", "GEM123456")
    assert _submission_outcome("Bid submitted successfully.", []) == (
        "SUBMISSION_ATTEMPTED_UNVERIFIED",
        None,
    )
    assert _submission_outcome("Submission failed.", []) == ("SUBMISSION_FAILED", None)
    assert _submission_outcome(
        "Complete digital signature to continue.",
        [],
    ) == ("WAITING_FOR_DSC_ACTION", None)
    with pytest.raises(ValueError):
        SubmitAuthorizedBidJob.model_validate(
            {
                "id": "submit-job",
                "kind": "submit_authorized_bid",
                "transfer_token": "x" * 48,
                "payload": {
                    "action": "click_anything",
                    "tender_id": "tender-1",
                    "tender_title": "Reference tender",
                    "tender_external_id": "GEM/2026/B/12345",
                    "package_sha256": "a" * 64,
                    "bid_version": "sha256:" + "a" * 64,
                    "inspection_job_id": "inspection-1",
                    "submit_button_label": "Delete",
                },
            }
        )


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
