from io import BytesIO

import pymupdf


def _register_and_login(client, email, full_name):
    password = "correct-horse-battery"
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": full_name, "password": password},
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
        json={"name": "Participation Company"},
    )
    assert response.status_code == 201
    return response.json()["id"]


def _approved_document(client, company_id, owner, reviewer):
    source_pdf = pymupdf.open()
    source_pdf.new_page().insert_text((72, 72), "Company source certificate")
    uploaded = client.post(
        f"/api/v1/companies/{company_id}/documents",
        headers=owner,
        data={"category": "gst_certificate"},
        files={"file": ("certificate.pdf", BytesIO(source_pdf.tobytes()), "application/pdf")},
    )
    source_pdf.close()
    assert uploaded.status_code == 201, uploaded.text
    source = uploaded.json()
    assert client.patch(
        f"/api/v1/companies/{company_id}/documents/{source['id']}/review",
        headers=owner,
        json={"status": "verified"},
    ).status_code == 200
    created = client.post(
        f"/api/v1/companies/{company_id}/generated-documents",
        headers=owner,
        json={
            "title": "Tender response",
            "sections": [
                {
                    "heading": "Company details",
                    "body": "Details to be checked by the bid team.",
                    "source_document_ids": [source["id"]],
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    doc_id = created.json()["id"]
    approval = client.post(
        f"/api/v1/companies/{company_id}/generated-documents/{doc_id}/submit-for-review",
        headers=owner,
    )
    assert approval.status_code == 201
    approved = client.patch(
        f"/api/v1/companies/{company_id}/approvals/{approval.json()['id']}",
        headers=reviewer,
        json={"status": "approved"},
    )
    assert approved.status_code == 200, approved.text
    return doc_id


def test_participation_requires_human_checklist_and_independent_review(client):
    owner = _register_and_login(client, "participation-owner@example.com", "Bid Owner")
    reviewer = _register_and_login(client, "participation-reviewer@example.com", "Bid Reviewer")
    company_id = _create_company(client, owner)
    membership = client.post(
        f"/api/v1/companies/{company_id}/members",
        headers=owner,
        json={"email": "participation-reviewer@example.com", "role": "admin"},
    )
    assert membership.status_code == 201

    tender_response = client.post(
        f"/api/v1/companies/{company_id}/tenders",
        headers=owner,
        json={"external_id": "PARTICIPATE-1", "title": "Public supply contract"},
    )
    assert tender_response.status_code == 201, tender_response.text
    tender_id = tender_response.json()["id"]
    check = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/eligibility/evaluate",
        headers=owner,
    )
    assert check.status_code == 201
    assert check.json()["status"] == "REVIEW_REQUIRED"
    document_id = _approved_document(client, company_id, owner, reviewer)
    other_tender = client.post(
        f"/api/v1/companies/{company_id}/tenders",
        headers=owner,
        json={"external_id": "PARTICIPATE-2", "title": "Different public contract"},
    )
    assert other_tender.status_code == 201
    mismatched_evidence = client.post(
        f"/api/v1/companies/{company_id}/participations",
        headers=owner,
        json={
            "tender_id": other_tender.json()["id"],
            "eligibility_check_id": check.json()["id"],
            "generated_document_id": document_id,
        },
    )
    assert mismatched_evidence.status_code == 404

    created = client.post(
        f"/api/v1/companies/{company_id}/participations",
        headers=owner,
        json={
            "tender_id": tender_id,
            "eligibility_check_id": check.json()["id"],
            "generated_document_id": document_id,
        },
    )
    assert created.status_code == 201, created.text
    participation_id = created.json()["id"]
    summary = client.get("/api/v1/dashboard/summary", headers=owner)
    assert summary.json()["participation_count"] == 1
    assert summary.json()["pending_approval_count"] == 0
    too_early = client.post(
        f"/api/v1/companies/{company_id}/participations/{participation_id}/record-submission",
        headers=owner,
        json={"external_reference": "MANUAL-REF-1", "human_submitted": True},
    )
    assert too_early.status_code == 409

    one_item = client.patch(
        f"/api/v1/companies/{company_id}/participations/{participation_id}/checklist",
        headers=owner,
        json={"legal_compliance_confirmed": False},
    )
    assert one_item.status_code == 200
    incomplete = client.post(
        f"/api/v1/companies/{company_id}/participations/{participation_id}/submit-for-review",
        headers=owner,
    )
    assert incomplete.status_code == 422
    for key in (
        "legal_compliance_confirmed",
        "eligibility_reviewed",
        "documents_reviewed",
        "commercial_terms_reviewed",
    ):
        updated = client.patch(
            f"/api/v1/companies/{company_id}/participations/{participation_id}/checklist",
            headers=owner,
            json={key: True},
        )
        assert updated.status_code == 200, updated.text

    submitted_for_review = client.post(
        f"/api/v1/companies/{company_id}/participations/{participation_id}/submit-for-review",
        headers=owner,
    )
    assert submitted_for_review.status_code == 200, submitted_for_review.text
    self_approval = client.patch(
        f"/api/v1/companies/{company_id}/participations/{participation_id}/review",
        headers=owner,
        json={"status": "approved"},
    )
    assert self_approval.status_code == 403
    approved = client.patch(
        f"/api/v1/companies/{company_id}/participations/{participation_id}/review",
        headers=reviewer,
        json={"status": "approved", "review_note": "Reviewed the evidence and checklist."},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "ready_for_submission"

    recorded = client.post(
        f"/api/v1/companies/{company_id}/participations/{participation_id}/record-submission",
        headers=owner,
        json={"external_reference": "PORTAL-ACK-123", "human_submitted": True},
    )
    assert recorded.status_code == 200, recorded.text
    assert recorded.json()["status"] == "recorded_as_submitted"
    assert recorded.json()["external_reference"] == "PORTAL-ACK-123"

    withdrawal_record = client.post(
        f"/api/v1/companies/{company_id}/participations",
        headers=owner,
        json={
            "tender_id": tender_id,
            "eligibility_check_id": check.json()["id"],
            "generated_document_id": document_id,
        },
    )
    assert withdrawal_record.status_code == 201
    withdrawn = client.post(
        f"/api/v1/companies/{company_id}/participations/{withdrawal_record.json()['id']}/withdraw",
        headers=owner,
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["status"] == "withdrawn"
    assert client.post(
        f"/api/v1/companies/{company_id}/participations/{withdrawal_record.json()['id']}/withdraw",
        headers=owner,
    ).status_code == 409

    events = client.get(
        f"/api/v1/companies/{company_id}/participations/{participation_id}/events",
        headers=owner,
    )
    assert events.status_code == 200
    assert any(event["action"] == "human_submission_recorded" for event in events.json())

    outsider = _register_and_login(
        client,
        "participation-outsider@example.com",
        "Outside User",
    )
    hidden = client.get(
        f"/api/v1/companies/{company_id}/participations/{participation_id}",
        headers=outsider,
    )
    assert hidden.status_code == 404
