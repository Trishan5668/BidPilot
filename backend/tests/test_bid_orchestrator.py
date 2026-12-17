import hashlib
import io
import zipfile
from pathlib import Path

import pymupdf
from docx import Document

from app.api.routes.documents import _safe_package_filename
from app.db.models import (
    AuditLog,
    AutomationJob,
    CompanyDocument,
    CompanyDocumentRequirement,
    EligibilityCheck,
    GeneratedDocument,
    GeneratedDocumentVersion,
    Requirement,
    Tender,
    TenderDocument,
    new_id,
    utc_now,
)
from app.db.session import SessionLocal
from app.services.bid_package import verify_bid_package_snapshot
from app.services.document_automation import (
    FieldValue,
    analyze_docx_template,
    fill_docx_template,
)
from app.services.document_ingestion import extract_document_text
from app.services.storage import get_storage

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_bid_package_filenames_are_safe_for_zip_extraction():
    assert _safe_package_filename(r"..\..\CON.docx") == "_CON.docx"
    assert _safe_package_filename("C:company.pdf") == "C_company.pdf"
    assert _safe_package_filename("/outside/path/evidence.pdf") == "evidence.pdf"


def _create_user_and_tender(client):
    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": "orchestrator@example.com",
            "full_name": "Orchestrator Test",
            "password": "correct-horse-battery",
        },
    )
    assert registration.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": "orchestrator@example.com",
            "password": "correct-horse-battery",
        },
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    company = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "MOCK TEST COMPANY LLC"},
    )
    assert company.status_code == 201
    company_id = company.json()["id"]
    tender = client.post(
        f"/api/v1/companies/{company_id}/tenders",
        headers=headers,
        json={
            "external_id": "MOCK-REFERENCE-TENDER-1",
            "title": "Mock test using supplied GeM tender reference",
            "status": "open",
        },
    )
    assert tender.status_code == 201
    return registration.json()["id"], headers, company_id, tender.json()["id"]


def _mock_evidence_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=400, height=500)
    page.insert_text((40, 50), "MOCK TEST COMPANY LLC - TEST EVIDENCE ONLY")
    content = document.tobytes()
    document.close()
    return content


def test_reference_tender_annexure_vault_readiness_and_exact_bid_zip(client):
    user_id, headers, company_id, tender_id = _create_user_and_tender(client)
    tender_path = REPOSITORY_ROOT / "GeM-Bidding-10187380.pdf"
    tender_bytes = tender_path.read_bytes()
    extraction = extract_document_text(tender_path.name, tender_bytes)
    assert extraction.status == "READY"
    assert extraction.character_count > 0
    quote = next(
        line.strip()
        for line in extraction.extracted_text.splitlines()
        if len(line.strip()) >= 40 and not line.startswith("[")
    )

    template_path = REPOSITORY_ROOT / "ANNEXTURE 1 TO 12.docx"
    template_bytes = template_path.read_bytes()
    template_analysis = analyze_docx_template(template_path.name, template_bytes)
    values = {
        field.key: FieldValue(
            value=(
                "MOCK TEST COMPANY LLC"
                if field.semantic_key in {"company_name", "company_legal_name"}
                else f"MOCK TEST DATA {field.semantic_key or field.key}"
            ),
            source_kind="human_confirmed",
            source_label="MOCK TEST DATA - NOT A REAL SELLER",
            explicitly_confirmed=True,
        )
        for field in template_analysis.fields
        if not field.key.startswith("declaration_")
    }
    annexure_bytes, fill_result = fill_docx_template(
        template_path.name,
        template_bytes,
        values,
        confirmed_declarations=set(
            template_analysis.declarations_requiring_confirmation
        ),
    )
    assert not fill_result.missing_fields
    annexure = Document(io.BytesIO(annexure_bytes))
    annexure_text = "\n".join(
        [paragraph.text for paragraph in annexure.paragraphs]
        + [
            cell.text
            for table in annexure.tables
            for row in table.rows
            for cell in row.cells
        ]
    ).upper()
    assert "MOCK TEST COMPANY LLC" in annexure_text
    assert "RAJ ENTERPRISES" not in annexure_text
    assert "SONAL MORE" not in annexure_text

    storage = get_storage()
    tender_document_id = new_id()
    company_document_id = new_id()
    generated_document_id = new_id()
    requirement_id = new_id()
    evidence_pdf = _mock_evidence_pdf()
    tender_key = f"companies/{company_id}/tenders/{tender_document_id}.pdf"
    evidence_key = f"companies/{company_id}/documents/{company_document_id}.pdf"
    annexure_key = f"companies/{company_id}/generated/{generated_document_id}.docx"
    storage.put_bytes(tender_key, tender_bytes, "application/pdf")
    storage.put_bytes(evidence_key, evidence_pdf, "application/pdf")
    storage.put_bytes(
        annexure_key,
        annexure_bytes,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    source_snapshot = [
        {
            "source_type": "tender_document",
            "id": tender_document_id,
            "label": tender_path.name,
            "tender_id": tender_id,
            "version_number": 1,
            "sha256": hashlib.sha256(tender_bytes).hexdigest(),
            "source_locator": extraction.source_map[0]["locator"],
            "page_number": extraction.source_map[0]["page_number"],
            "quote": quote,
        }
    ]

    db = SessionLocal()
    try:
        db.add(
            TenderDocument(
                id=tender_document_id,
                tender_id=tender_id,
                filename=tender_path.name,
                storage_key=tender_key,
                document_type="tender",
                content_type="application/pdf",
                size_bytes=len(tender_bytes),
                sha256=hashlib.sha256(tender_bytes).hexdigest(),
                extraction_status=extraction.status,
                extraction_method=extraction.method,
                extracted_text=extraction.extracted_text,
                source_map=extraction.source_map,
                character_count=extraction.character_count,
                uploaded_by=user_id,
            )
        )
        db.flush()
        db.add(
            Requirement(
                id=requirement_id,
                tender_id=tender_id,
                kind="financial",
                description="MOCK TEST: turnover must meet the tender threshold",
                source_document_id=tender_document_id,
                source_evidence={
                    "quote": quote,
                    "source_locator": extraction.source_map[0]["locator"],
                    "page_number": extraction.source_map[0]["page_number"],
                },
                is_mandatory=True,
                evaluation_rule={
                    "type": "document_category",
                    "document_category": "pan",
                },
            )
        )
        db.add(
            CompanyDocument(
                id=company_document_id,
                company_id=company_id,
                document_type="pan",
                filename="mock-company-evidence.pdf",
                storage_key=evidence_key,
                content_type="application/pdf",
                size_bytes=len(evidence_pdf),
                sha256=hashlib.sha256(evidence_pdf).hexdigest(),
                status="verified",
                uploaded_by=user_id,
            )
        )
        db.add(
            CompanyDocumentRequirement(
                id=new_id(),
                company_id=company_id,
                category="pan",
                created_by=user_id,
            )
        )
        db.add(
            EligibilityCheck(
                id=new_id(),
                company_id=company_id,
                tender_id=tender_id,
                status="READY_FOR_HUMAN_REVIEW",
                results={
                    "requirements": [
                        {"requirement_id": requirement_id, "outcome": "MET"}
                    ]
                },
                created_by=user_id,
            )
        )
        db.add(
            GeneratedDocument(
                id=generated_document_id,
                company_id=company_id,
                tender_id=tender_id,
                title="Mock Test Annexure",
                document_kind="annexure",
                storage_key=annexure_key,
                sections=[],
                source_snapshot=source_snapshot,
                content_hash=hashlib.sha256(annexure_bytes).hexdigest(),
                current_version=1,
                status="approved",
                created_by=user_id,
                reviewed_by=user_id,
            )
        )
        db.add(
            GeneratedDocumentVersion(
                id=new_id(),
                company_id=company_id,
                generated_document_id=generated_document_id,
                version_number=1,
                storage_key=annexure_key,
                content_hash=hashlib.sha256(annexure_bytes).hexdigest(),
                sections=[],
                source_snapshot=source_snapshot,
                created_by=user_id,
            )
        )
        db.commit()
    finally:
        db.close()

    readiness_response = client.get(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/bid-readiness",
        headers=headers,
    )
    assert readiness_response.status_code == 200, readiness_response.text
    readiness = readiness_response.json()
    assert readiness["readiness"] == "READY_FOR_HUMAN_REVIEW"
    assert readiness["requirements"][0]["source_traceable"] is True
    assert readiness["requirements"][0]["source"]["quote_verified"] is True
    assert readiness["workflow"]["eligibility"] == "READY_FOR_HUMAN_REVIEW"
    assert readiness["workflow"]["final_submission"] == "human_controlled"

    package_response = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/bid-package",
        headers=headers,
        json={
            "items": [
                {
                    "key": "mock-company-evidence",
                    "source_type": "company_document",
                    "source_id": company_document_id,
                },
                {
                    "key": "mock-approved-annexure",
                    "source_type": "generated_document",
                    "source_id": generated_document_id,
                },
            ],
            "required_item_keys": [
                "mock-company-evidence",
                "mock-approved-annexure",
            ],
        },
    )
    assert package_response.status_code == 200, package_response.text
    package_hash = hashlib.sha256(package_response.content).hexdigest()
    db = SessionLocal()
    try:
        package_audit = (
            db.query(AuditLog)
            .filter_by(
                company_id=company_id,
                action="bid_package.downloaded",
                resource_id=tender_id,
            )
            .order_by(AuditLog.created_at.desc())
            .first()
        )
        tender_row = db.get(Tender, tender_id)
        assert package_audit is not None
        assert tender_row is not None
        assert package_audit.details["package_sha256"] == package_hash
        assert verify_bid_package_snapshot(
            db,
            company_id=company_id,
            tender=tender_row,
            details=package_audit.details,
        )
        storage.put_bytes(annexure_key, b"tampered test bytes", "application/octet-stream")
        assert not verify_bid_package_snapshot(
            db,
            company_id=company_id,
            tender=tender_row,
            details=package_audit.details,
        )
        storage.put_bytes(
            annexure_key,
            annexure_bytes,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        inspection_id = new_id()
        inspection_created_at = utc_now()
        db.add(
            AutomationJob(
                id=inspection_id,
                company_id=company_id,
                created_by=user_id,
                kind="inspect_current_page",
                status="completed",
                checkpoint={"step": "complete"},
                payload={"tender_id": tender_id},
                result={
                    "current_url": "https://bidplus.gem.gov.in/tender/123",
                    "tender_identity_verified": True,
                    "visible_final_action_buttons": ["Submit Bid"],
                    "review_state_sha256": "b" * 64,
                },
                created_at=inspection_created_at,
                updated_at=inspection_created_at,
                completed_at=inspection_created_at,
            )
        )
        db.commit()
    finally:
        db.close()

    authorized = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/authorize-final-submission",
        headers=headers,
        json={
            "tender_id": tender_id,
            "package_sha256": package_hash,
            "inspection_job_id": inspection_id,
            "submit_button_label": "Submit Bid",
            "human_authorized": True,
        },
    )
    assert authorized.status_code == 201, authorized.text
    assert authorized.json()["kind"] == "submit_authorized_bid"
    assert authorized.json()["payload"]["package_sha256"] == package_hash
    assert authorized.json()["payload"]["bid_version"] == f"sha256:{package_hash}"
    authorization_event = client.get(
        f"/api/v1/companies/{company_id}/agent/jobs",
        headers=headers,
    )
    assert any(
        job["kind"] == "submit_authorized_bid"
        for job in authorization_event.json()
    )
    duplicate_authorization = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/authorize-final-submission",
        headers=headers,
        json={
            "tender_id": tender_id,
            "package_sha256": package_hash,
            "inspection_job_id": inspection_id,
            "submit_button_label": "Submit Bid",
            "human_authorized": True,
        },
    )
    assert duplicate_authorization.status_code == 409

    device = client.post(
        "/api/v1/agent/devices",
        headers=headers,
        json={"name": "Authorization test device"},
    )
    assert device.status_code == 201
    with client.websocket_connect("/api/v1/agent/connect") as socket:
        socket.send_json({"type": "authenticate", "token": device.json()["access_token"]})
        assert socket.receive_json()["type"] == "authenticated"
        socket.send_json({"type": "poll"})
        assigned = socket.receive_json()["job"]
        assert assigned["id"] == authorized.json()["id"]
        preflight = client.post(
            f"/api/v1/agent/jobs/{assigned['id']}/submission-preflight",
            headers={"Authorization": f"Bearer {assigned['transfer_token']}"},
            json={
                "package_sha256": package_hash,
                "review_state_sha256": "b" * 64,
                "current_url": "https://bidplus.gem.gov.in/tender/123",
            },
        )
        assert preflight.status_code == 200, preflight.text
        assert preflight.json()["package_sha256"] == package_hash
        assert preflight.json()["bid_version"] == f"sha256:{package_hash}"
        assert preflight.json()["inspection_state_sha256"] == "b" * 64
        assert preflight.json()["submission_attempt_started"] is True
        socket.send_json(
            {
                "type": "fail",
                "job_id": assigned["id"],
                "message": "Test completed before local mock browser click.",
            }
        )
        assert socket.receive_json()["status"] == "failed"
    db = SessionLocal()
    try:
        failed_submission = db.get(AutomationJob, authorized.json()["id"])
        outcome_audit = (
            db.query(AuditLog)
            .filter_by(
                action="agent_job.failed",
                resource_id=authorized.json()["id"],
            )
            .one()
        )
        assert failed_submission is not None
        assert failed_submission.result["submission_status"] == "SUBMISSION_ATTEMPTED_UNVERIFIED"
        assert outcome_audit.details["submission_status"] == "SUBMISSION_ATTEMPTED_UNVERIFIED"
    finally:
        db.close()
    retry_after_ambiguous_attempt = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/agent/authorize-final-submission",
        headers=headers,
        json={
            "tender_id": tender_id,
            "package_sha256": package_hash,
            "inspection_job_id": inspection_id,
            "submit_button_label": "Submit Bid",
            "human_authorized": True,
        },
    )
    assert retry_after_ambiguous_attempt.status_code == 409

    with zipfile.ZipFile(io.BytesIO(package_response.content)) as package:
        assert set(package.namelist()) == {
            "mock-company-evidence.pdf",
            "Mock Test Annexure.docx",
        }
        assert package.testzip() is None
        packaged_annexure = Document(io.BytesIO(package.read("Mock Test Annexure.docx")))
        packaged_text = "\n".join(
            paragraph.text for paragraph in packaged_annexure.paragraphs
        ).upper()
        assert "RAJ ENTERPRISES" not in packaged_text
        assert "SONAL MORE" not in packaged_text
        packaged_pdf = pymupdf.open(
            stream=package.read("mock-company-evidence.pdf"),
            filetype="pdf",
        )
        try:
            assert len(packaged_pdf) == 1
            assert "MOCK TEST COMPANY LLC" in packaged_pdf[0].get_text()
        finally:
            packaged_pdf.close()

    second_company = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "Another Test Tenant"},
    )
    assert second_company.status_code == 201
    foreign_id = new_id()
    foreign_content = _mock_evidence_pdf()
    foreign_key = (
        f"companies/{second_company.json()['id']}/documents/{foreign_id}.pdf"
    )
    get_storage().put_bytes(foreign_key, foreign_content, "application/pdf")
    db = SessionLocal()
    try:
        db.add(
            CompanyDocument(
                id=foreign_id,
                company_id=second_company.json()["id"],
                document_type="pan",
                filename="foreign-company.pdf",
                storage_key=foreign_key,
                content_type="application/pdf",
                size_bytes=len(foreign_content),
                sha256=hashlib.sha256(foreign_content).hexdigest(),
                status="verified",
                uploaded_by=user_id,
            )
        )
        db.commit()
    finally:
        db.close()
    foreign = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/bid-package",
        headers=headers,
        json={
            "items": [
                {
                    "key": "foreign-company",
                    "source_type": "company_document",
                    "source_id": foreign_id,
                },
                {
                    "key": "approved-annexure",
                    "source_type": "generated_document",
                    "source_id": generated_document_id,
                },
            ],
            "required_item_keys": ["foreign-company", "approved-annexure"],
        },
    )
    assert foreign.status_code == 404
    assert foreign.json()["error"]["message"] == "A selected company document was not found"


def test_bid_package_rejects_missing_required_items_and_unready_workflow(client):
    _, headers, company_id, tender_id = _create_user_and_tender(client)

    missing = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/bid-package",
        headers=headers,
        json={
            "items": [
                {
                    "key": "one",
                    "source_type": "company_document",
                    "source_id": new_id(),
                }
            ],
            "required_item_keys": ["not-selected"],
        },
    )
    assert missing.status_code == 422

    blocked = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/bid-package",
        headers=headers,
        json={
            "items": [
                {
                    "key": "required",
                    "source_type": "company_document",
                    "source_id": new_id(),
                }
            ],
            "required_item_keys": ["required"],
        },
    )
    assert blocked.status_code == 409
    assert "workflow gaps" in blocked.json()["error"]["message"]
