from io import BytesIO

import pymupdf
from docx import Document as WordDocument


def _register_and_login(client, email, full_name="Document User"):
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
        json={"name": "Draft Company", "legal_name": "Draft Company Limited"},
    )
    assert response.status_code == 201
    return response.json()["id"]


def _verified_source(client, headers, company_id):
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "Certificate of registration")
    content = pdf.tobytes()
    pdf.close()
    upload = client.post(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
        data={"category": "gst_certificate"},
        files={"file": ("certificate.pdf", BytesIO(content), "application/pdf")},
    )
    assert upload.status_code == 201, upload.text
    source = upload.json()
    reviewed = client.patch(
        f"/api/v1/companies/{company_id}/documents/{source['id']}/review",
        headers=headers,
        json={"status": "verified"},
    )
    assert reviewed.status_code == 200
    return source


def test_generated_documents_are_versioned_private_and_require_independent_review(client):
    owner_headers = _register_and_login(client, "draft-owner@example.com")
    company_id = _create_company(client, owner_headers)
    source = _verified_source(client, owner_headers, company_id)
    create = client.post(
        f"/api/v1/companies/{company_id}/generated-documents",
        headers=owner_headers,
        json={
            "title": "Registration response",
            "document_kind": "eligibility_response",
            "sections": [
                {
                    "heading": "Company registration",
                    "body": "The company is registered.",
                    "source_document_ids": [source["id"]],
                }
            ],
        },
    )
    assert create.status_code == 201, create.text
    document = create.json()
    assert document["status"] == "draft"
    assert document["current_version"] == 1
    assert document["source_snapshot"][0]["id"] == source["id"]

    downloaded = client.get(
        f"/api/v1/companies/{company_id}/generated-documents/{document['id']}/download",
        headers=owner_headers,
    )
    assert downloaded.status_code == 200
    generated = WordDocument(BytesIO(downloaded.content))
    assert "DRAFT - HUMAN REVIEW REQUIRED" in "\n".join(
        paragraph.text for paragraph in generated.paragraphs
    )
    assert "Certificate of registration" not in "\n".join(
        paragraph.text for paragraph in generated.paragraphs
    )

    submitted = client.post(
        f"/api/v1/companies/{company_id}/generated-documents/{document['id']}/submit-for-review",
        headers=owner_headers,
    )
    assert submitted.status_code == 201, submitted.text
    approval_id = submitted.json()["id"]
    own_approval = client.patch(
        f"/api/v1/companies/{company_id}/approvals/{approval_id}",
        headers=owner_headers,
        json={"status": "approved"},
    )
    assert own_approval.status_code == 403

    approver_headers = _register_and_login(
        client,
        "draft-approver@example.com",
        full_name="Independent Reviewer",
    )
    membership = client.post(
        f"/api/v1/companies/{company_id}/members",
        headers=owner_headers,
        json={"email": "draft-approver@example.com", "role": "admin"},
    )
    assert membership.status_code == 201, membership.text
    pending = client.get("/api/v1/dashboard/summary", headers=owner_headers)
    assert pending.json()["pending_approval_count"] == 1
    approved = client.patch(
        f"/api/v1/companies/{company_id}/approvals/{approval_id}",
        headers=approver_headers,
        json={"status": "approved", "review_note": "Checked against source."},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["reviewed_by"]
    assert client.get(
        "/api/v1/dashboard/summary",
        headers=owner_headers,
    ).json()["pending_approval_count"] == 0
    current = client.get(
        f"/api/v1/companies/{company_id}/generated-documents/{document['id']}",
        headers=owner_headers,
    )
    assert current.json()["status"] == "approved"

    changed = client.put(
        f"/api/v1/companies/{company_id}/generated-documents/{document['id']}",
        headers=owner_headers,
        json={
            "title": "Registration response revised",
            "document_kind": "eligibility_response",
            "sections": [
                {
                    "heading": "Company registration",
                    "body": "The company registration is confirmed.",
                    "source_document_ids": [source["id"]],
                }
            ],
        },
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["current_version"] == 2
    assert changed.json()["status"] == "draft"
    versions = client.get(
        f"/api/v1/companies/{company_id}/generated-documents/{document['id']}/versions",
        headers=owner_headers,
    )
    assert [version["version_number"] for version in versions.json()] == [2, 1]

    outsider_headers = _register_and_login(client, "draft-outsider@example.com")
    hidden = client.get(
        f"/api/v1/companies/{company_id}/generated-documents/{document['id']}/download",
        headers=outsider_headers,
    )
    assert hidden.status_code == 404


def test_generated_document_rejects_unverified_or_cross_company_sources(client):
    headers = _register_and_login(client, "draft-sources@example.com")
    company_id = _create_company(client, headers)
    other_company_id = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "Other Draft Company"},
    ).json()["id"]
    other_source = _verified_source(client, headers, other_company_id)

    invalid = client.post(
        f"/api/v1/companies/{company_id}/generated-documents",
        headers=headers,
        json={
            "title": "Invalid source",
            "sections": [
                {
                    "heading": "Evidence",
                    "body": "This should not be generated.",
                    "source_document_ids": [other_source["id"]],
                }
            ],
        },
    )
    assert invalid.status_code == 422
