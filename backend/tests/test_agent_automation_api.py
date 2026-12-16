import hashlib
from io import BytesIO

import pymupdf
from docx import Document as WordDocument


def _register_and_login(client, email, full_name="Automation User"):
    password = "correct-horse-battery"
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": full_name, "password": password},
    )
    assert registered.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _create_company(client, headers, name="Automation Company"):
    response = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_tender(client, headers, company_id):
    response = client.post(
        f"/api/v1/companies/{company_id}/tenders",
        headers=headers,
        json={
            "external_id": "GEM-AUTOMATION-1",
            "title": "Mock procurement workflow",
            "source_url": "https://bidplus.gem.gov.in/tender/123",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_verified_fact(client, headers, company_id, company_name):
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), f"Legal name: {company_name}")
    content = pdf.tobytes()
    pdf.close()
    document = client.post(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
        data={"category": "other"},
        files={"file": ("legal-name.pdf", BytesIO(content), "application/pdf")},
    )
    assert document.status_code == 201, document.text
    verified_document = client.patch(
        f"/api/v1/companies/{company_id}/documents/{document.json()['id']}/review",
        headers=headers,
        json={"status": "verified"},
    )
    assert verified_document.status_code == 200, verified_document.text
    fact = client.post(
        f"/api/v1/companies/{company_id}/facts",
        headers=headers,
        json={
            "document_id": document.json()["id"],
            "fact_key": "legal_name",
            "fact_value": {"value": company_name},
            "normalized_value": {"value": company_name},
            "page_number": 1,
            "source_locator": "page:1",
            "supporting_text": f"Legal name: {company_name}",
        },
    )
    assert fact.status_code == 201, fact.text
    reviewed = client.patch(
        f"/api/v1/companies/{company_id}/facts/{fact.json()['id']}",
        headers=headers,
        json={
            "verification_status": "HUMAN_VERIFIED",
            "review_note": "Checked against the source document.",
        },
    )
    assert reviewed.status_code == 200, reviewed.text
    return fact.json()["id"]


def _register_device(client, headers, name):
    response = client.post(
        "/api/v1/agent/devices",
        headers=headers,
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_field_fill_jobs_use_current_tenant_facts_and_device_only_transfer(client):
    headers = _register_and_login(client, "agent-fill@example.com")
    company_id = _create_company(client, headers)
    tender_id = _create_tender(client, headers, company_id)
    fact_id = _create_verified_fact(client, headers, company_id, "Acme Industries")
    other_company_id = _create_company(client, headers, "Another Company")
    other_fact_id = _create_verified_fact(
        client,
        headers,
        other_company_id,
        "Different Seller",
    )

    cross_company = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/fill-fields",
        headers=headers,
        json={
            "tender_id": tender_id,
            "fields": [{
                "label": "Bidder name",
                "field_type": "text",
                "source_fact_id": other_fact_id,
                "source_value_key": "value",
                "human_approved": True,
            }],
        },
    )
    assert cross_company.status_code == 422

    declaration = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/fill-fields",
        headers=headers,
        json={
            "tender_id": tender_id,
            "fields": [{
                "label": "Bidder declaration",
                "field_type": "text",
                "source_fact_id": fact_id,
                "source_value_key": "value",
                "human_approved": True,
            }],
        },
    )
    assert declaration.status_code == 422

    queued = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/fill-fields",
        headers=headers,
        json={
            "tender_id": tender_id,
            "fields": [{
                "label": "Bidder name",
                "field_type": "text",
                "source_fact_id": fact_id,
                "source_value_key": "value",
                "human_approved": True,
            }],
        },
    )
    assert queued.status_code == 201, queued.text
    job = queued.json()
    assert "value" not in job["payload"]["fields"][0]
    assert job["payload"]["fields"][0]["source_fact_id"] == fact_id
    token = _register_device(client, headers, "Fill device")["access_token"]

    with client.websocket_connect("/api/v1/agent/connect") as socket:
        socket.send_json({"type": "authenticate", "token": token})
        assert socket.receive_json()["type"] == "authenticated"
        socket.send_json({"type": "poll"})
        assigned = socket.receive_json()
        assert assigned["job"]["id"] == job["id"]
        transfer_token = assigned["job"]["transfer_token"]
        device_credential_denied = client.get(
            f"/api/v1/agent/jobs/{job['id']}/fields",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert device_credential_denied.status_code == 401
        allowed = client.get(
            f"/api/v1/agent/jobs/{job['id']}/fields",
            headers={"Authorization": f"Bearer {transfer_token}"},
        )
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["fields"][0]["value"] == "Acme Industries"
        assert allowed.headers["cache-control"] == "no-store"
        denied = client.get(
            f"/api/v1/agent/jobs/{job['id']}/fields",
            headers={"Authorization": f"Bearer {transfer_token}"},
        )
        assert denied.status_code == 401
        socket.send_json({"type": "complete", "job_id": job["id"], "result": {"field_results": []}})
        assert socket.receive_json()["status"] == "completed"


def test_upload_jobs_stream_only_current_approved_tender_documents(client):
    owner_headers = _register_and_login(client, "agent-upload-owner@example.com")
    company_id = _create_company(client, owner_headers)
    tender_id = _create_tender(client, owner_headers, company_id)
    fact_id = _create_verified_fact(client, owner_headers, company_id, "Acme Industries")
    generated = client.post(
        f"/api/v1/companies/{company_id}/generated-documents",
        headers=owner_headers,
        json={
            "title": "Approved technical annexure",
            "document_kind": "technical_annexure",
            "tender_id": tender_id,
            "sections": [{
                "heading": "Company identity",
                "body": "The seller identity is verified.",
                "source_fact_ids": [fact_id],
            }],
        },
    )
    assert generated.status_code == 201, generated.text
    document = generated.json()
    pending = client.post(
        f"/api/v1/companies/{company_id}/generated-documents/{document['id']}/submit-for-review",
        headers=owner_headers,
    )
    assert pending.status_code == 201, pending.text
    not_approved = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/upload-document",
        headers=owner_headers,
        json={
            "tender_id": tender_id,
            "document_id": document["id"],
            "target_label": "Technical annexure",
            "human_approved": True,
        },
    )
    assert not_approved.status_code == 409

    approver_headers = _register_and_login(
        client,
        "agent-upload-approver@example.com",
        "Independent approver",
    )
    membership = client.post(
        f"/api/v1/companies/{company_id}/members",
        headers=owner_headers,
        json={"email": "agent-upload-approver@example.com", "role": "admin"},
    )
    assert membership.status_code == 201, membership.text
    approval = client.patch(
        f"/api/v1/companies/{company_id}/approvals/{pending.json()['id']}",
        headers=approver_headers,
        json={"status": "approved", "review_note": "Reviewed mock annexure."},
    )
    assert approval.status_code == 200, approval.text

    queued = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/upload-document",
        headers=owner_headers,
        json={
            "tender_id": tender_id,
            "document_id": document["id"],
            "target_label": "Technical annexure",
            "human_approved": True,
        },
    )
    assert queued.status_code == 201, queued.text
    job = queued.json()
    queued_stale = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/upload-document",
        headers=owner_headers,
        json={
            "tender_id": tender_id,
            "document_id": document["id"],
            "target_label": "Technical annexure",
            "human_approved": True,
        },
    )
    assert queued_stale.status_code == 201, queued_stale.text
    stale_job = queued_stale.json()
    token = _register_device(client, owner_headers, "Upload device")["access_token"]
    with client.websocket_connect("/api/v1/agent/connect") as socket:
        socket.send_json({"type": "authenticate", "token": token})
        assert socket.receive_json()["type"] == "authenticated"
        socket.send_json({"type": "poll"})
        assigned = socket.receive_json()["job"]
        assert assigned["id"] == job["id"]
        downloaded = client.get(
            f"/api/v1/agent/jobs/{job['id']}/file",
            headers={"Authorization": f"Bearer {assigned['transfer_token']}"},
        )
        assert downloaded.status_code == 200, downloaded.text
        assert downloaded.headers["cache-control"] == "no-store"
        assert hashlib.sha256(downloaded.content).hexdigest() == job["payload"]["expected_sha256"]
        assert WordDocument(BytesIO(downloaded.content)).paragraphs
        replayed = client.get(
            f"/api/v1/agent/jobs/{job['id']}/file",
            headers={"Authorization": f"Bearer {assigned['transfer_token']}"},
        )
        assert replayed.status_code == 401
        socket.send_json(
            {
                "type": "complete",
                "job_id": job["id"],
                "result": {"upload": {"status": "PORTAL_UPLOAD_VERIFIED"}},
            }
        )
        assert socket.receive_json()["status"] == "completed"
        changed = client.put(
            f"/api/v1/companies/{company_id}/generated-documents/{document['id']}",
            headers=owner_headers,
            json={
                "title": "Revised technical annexure",
                "document_kind": "technical_annexure",
                "tender_id": tender_id,
                "sections": [{
                    "heading": "Company identity",
                    "body": "The seller identity is verified.",
                    "source_fact_ids": [fact_id],
                }],
            },
        )
        assert changed.status_code == 200, changed.text
        socket.send_json({"type": "poll"})
        stale_assigned = socket.receive_json()["job"]
        assert stale_assigned["id"] == stale_job["id"]
        stale_download = client.get(
            f"/api/v1/agent/jobs/{stale_job['id']}/file",
            headers={"Authorization": f"Bearer {stale_assigned['transfer_token']}"},
        )
        assert stale_download.status_code == 409
        socket.send_json(
            {
                "type": "fail",
                "job_id": stale_job["id"],
                "message": "Approved document changed before upload.",
            }
        )
        assert socket.receive_json()["status"] == "failed"
