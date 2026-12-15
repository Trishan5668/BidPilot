from datetime import datetime, timedelta, timezone
from io import BytesIO

import pymupdf


def _register_and_login(client, email):
    password = "correct-horse-battery"
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Tender User", "password": password},
    )
    assert response.status_code == 201
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_company(client, headers, name):
    response = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": name},
    )
    assert response.status_code == 201
    return response.json()["id"]


def _make_pdf(text):
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    content = document.tobytes()
    document.close()
    return content


def _create_tender(client, headers, company_id, external_id="GEM/2026/B/123"):
    return client.post(
        f"/api/v1/companies/{company_id}/tenders",
        headers=headers,
        json={
            "external_id": external_id,
            "title": "Supply of laboratory equipment",
            "buyer": "Department of Testing",
            "source_url": "https://example.gov.in/tenders/123",
            "closing_at": "2030-01-01T10:00:00Z",
        },
    )


def test_tender_documents_analysis_requirements_and_corrigenda(client):
    headers = _register_and_login(client, "tender-owner@example.com")
    company_id = _create_company(client, headers, "Tender Company")
    tender_response = _create_tender(client, headers, company_id)
    assert tender_response.status_code == 201
    tender = tender_response.json()
    invalid_update = client.patch(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}",
        headers=headers,
        json={"title": None},
    )
    assert invalid_update.status_code == 422

    text = "Annual turnover must exceed INR 10 lakh.\nDelivery period is 30 days."
    uploaded = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/documents",
        headers=headers,
        data={"document_type": "eligibility"},
        files={"file": ("eligibility.pdf", _make_pdf(text), "application/pdf")},
    )
    assert uploaded.status_code == 201
    document = uploaded.json()
    assert document["extraction_status"] == "READY"
    assert document["version_number"] == 1

    extraction = client.get(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/documents/"
        f"{document['id']}/extraction",
        headers=headers,
    )
    assert extraction.status_code == 200
    assert "Annual turnover" in extraction.json()["extracted_text"]

    analysis = client.get(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/analysis",
        headers=headers,
    )
    assert analysis.status_code == 200
    candidates = analysis.json()["candidate_requirements"]
    assert {candidate["kind"] for candidate in candidates} >= {"financial", "delivery"}
    turnover_candidate = next(
        candidate for candidate in candidates if candidate["kind"] == "financial"
    )
    assert turnover_candidate["source_document_id"] == document["id"]
    assert turnover_candidate["page_number"] == 1
    assert analysis.json()["analysis_method"] == "local_keyword_scan_v1"
    assert analysis.json()["review_required"] is True

    requirement = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/requirements",
        headers=headers,
        json={
            "kind": turnover_candidate["kind"],
            "description": turnover_candidate["description"],
            "source_document_id": document["id"],
            "source_evidence": {
                "quote": turnover_candidate["evidence_quote"],
                "source_locator": turnover_candidate["source_locator"],
                "page_number": turnover_candidate["page_number"],
            },
        },
    )
    assert requirement.status_code == 201
    assert requirement.json()["source_document_id"] == document["id"]

    revised_closing = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    corrigendum = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/corrigenda",
        headers=headers,
        json={
            "external_id": "CORR-01",
            "title": "Closing date extended",
            "summary": "The closing date has been extended.",
            "revised_closing_at": revised_closing,
            "source_document_id": document["id"],
        },
    )
    assert corrigendum.status_code == 201
    assert corrigendum.json()["revised_closing_at"] is not None
    updated_tender = client.get(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}",
        headers=headers,
    )
    assert updated_tender.json()["closing_at"] is not None
    assert updated_tender.json()["closing_at"].startswith(revised_closing[:19])

    duplicate_corrigendum = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/corrigenda",
        headers=headers,
        json={
            "external_id": "CORR-01",
            "title": "Duplicate notice",
            "summary": "Should not replace the first notice.",
        },
    )
    assert duplicate_corrigendum.status_code == 409


def test_tender_uniqueness_and_documents_are_company_scoped(client):
    headers = _register_and_login(client, "tender-scope@example.com")
    company_a = _create_company(client, headers, "Tender Company A")
    company_b = _create_company(client, headers, "Tender Company B")
    tender_a = _create_tender(client, headers, company_a)
    tender_b = _create_tender(client, headers, company_b)
    assert tender_a.status_code == 201
    assert tender_b.status_code == 201

    duplicate = _create_tender(client, headers, company_a)
    assert duplicate.status_code == 409

    outsider_headers = _register_and_login(client, "tender-outsider@example.com")
    hidden_tender = client.get(
        f"/api/v1/companies/{company_a}/tenders/{tender_a.json()['id']}",
        headers=outsider_headers,
    )
    assert hidden_tender.status_code == 404

    file_content = _make_pdf("Official tender notice")
    uploaded = client.post(
        f"/api/v1/companies/{company_a}/tenders/{tender_a.json()['id']}/documents",
        headers=headers,
        data={"document_type": "notice"},
        files={"file": ("notice.pdf", file_content, "application/pdf")},
    )
    assert uploaded.status_code == 201
    duplicate_file = client.post(
        f"/api/v1/companies/{company_a}/tenders/{tender_a.json()['id']}/documents",
        headers=headers,
        data={"document_type": "notice"},
        files={"file": ("notice-copy.pdf", file_content, "application/pdf")},
    )
    assert duplicate_file.status_code == 409
    cross_tender_link = client.post(
        f"/api/v1/companies/{company_b}/tenders/{tender_b.json()['id']}/corrigenda",
        headers=headers,
        json={
            "external_id": "CORR-CROSS",
            "title": "Invalid source association",
            "summary": "A document from another tender cannot be linked.",
            "source_document_id": uploaded.json()["id"],
        },
    )
    assert cross_tender_link.status_code == 404

    same_file_other_company = client.post(
        f"/api/v1/companies/{company_b}/tenders/{tender_b.json()['id']}/documents",
        headers=headers,
        data={"document_type": "notice"},
        files={"file": ("notice.pdf", file_content, "application/pdf")},
    )
    assert same_file_other_company.status_code == 201

    invalid_document = client.post(
        f"/api/v1/companies/{company_a}/tenders/{tender_a.json()['id']}/documents",
        headers=headers,
        data={"document_type": "notice"},
        files={"file": ("fake.pdf", BytesIO(b"not a pdf"), "application/pdf")},
    )
    assert invalid_document.status_code == 422
