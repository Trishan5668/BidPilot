from io import BytesIO

import pymupdf
from PIL import Image
from docx import Document as WordDocument
from openpyxl import Workbook
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.services.document_ingestion import UploadTooLarge, extract_document_text, read_and_validate_upload
from app.services.storage import LocalPrivateStorage, StorageUnavailable


def test_production_requires_configured_s3_storage():
    with pytest.raises(ValidationError, match="must use private S3-compatible storage"):
        Settings(app_env="production", secret_key="x" * 32)

    with pytest.raises(ValidationError, match="S3 storage configuration is incomplete"):
        Settings(
            app_env="production",
            secret_key="x" * 32,
            storage_backend="s3",
            malware_scan_enabled=True,
            ocr_enabled=True,
            smtp_host="smtp.example.com",
            smtp_username="mailer",
            smtp_password="mail-secret",
            smtp_from_email="noreply@example.com",
            frontend_base_url="https://bidpilot.example.com",
        )

    with pytest.raises(ValidationError, match="enable ClamAV malware scanning"):
        Settings(
            app_env="production",
            secret_key="x" * 32,
            storage_backend="s3",
            storage_bucket="private-documents",
            storage_access_key="test-access-key",
            storage_secret_key="test-secret-key",
            smtp_host="smtp.example.com",
            smtp_username="mailer",
            smtp_password="mail-secret",
            smtp_from_email="noreply@example.com",
            frontend_base_url="https://bidpilot.example.com",
        )

    settings = Settings(
        app_env="production",
        secret_key="x" * 32,
        storage_backend="s3",
        storage_bucket="private-documents",
        storage_access_key="test-access-key",
        storage_secret_key="test-secret-key",
        malware_scan_enabled=True,
        ocr_enabled=True,
        smtp_host="smtp.example.com",
        smtp_username="mailer",
        smtp_password="mail-secret",
        smtp_from_email="noreply@example.com",
        frontend_base_url="https://bidpilot.example.com",
    )
    assert settings.storage_backend == "s3"


def _register_and_login(client, email="vault@example.com"):
    password = "correct-horse-battery"
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Vault User", "password": password},
    )
    assert response.status_code == 201
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_company(client, headers, name="Vault Company"):
    response = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": name},
    )
    assert response.status_code == 201
    return response.json()["id"]


def _pdf(text):
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    content = document.tobytes()
    document.close()
    return content


def _upload_pdf(
    client,
    headers,
    company_id,
    content,
    filename="certificate.pdf",
    expires_on=None,
    category="gst_certificate",
):
    data = {"category": category}
    if expires_on is not None:
        data["expires_on"] = expires_on
    return client.post(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
        files={"file": (filename, content, "application/pdf")},
        data=data,
    )


def test_vault_upload_evidence_reviews_and_completeness(client):
    headers = _register_and_login(client)
    company_id = _create_company(client, headers)
    requirement = client.put(
        f"/api/v1/companies/{company_id}/vault/document-requirements/gst_certificate",
        headers=headers,
    )
    assert requirement.status_code == 200

    content = _pdf("Registration number: ABC-12345")
    uploaded = _upload_pdf(
        client,
        headers,
        company_id,
        content,
        filename="../../certificate.pdf",
    )
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()
    assert document["filename"] == "certificate.pdf"
    assert document["status"] == "pending_verification"
    assert document["versions_count"] == 1
    assert document["extraction_status"] == "READY"

    extraction = client.get(
        f"/api/v1/companies/{company_id}/documents/{document['id']}/extraction",
        headers=headers,
    )
    assert extraction.status_code == 200
    assert extraction.json()["source_map"][0]["page_number"] == 1

    invalid_fact = client.post(
        f"/api/v1/companies/{company_id}/facts",
        headers=headers,
        json={
            "document_id": document["id"],
            "fact_key": "registration_number",
            "fact_value": {"value": "WRONG"},
            "page_number": 1,
            "source_locator": "page:2",
            "supporting_text": "NOT IN DOCUMENT",
        },
    )
    assert invalid_fact.status_code == 422

    fact_response = client.post(
        f"/api/v1/companies/{company_id}/facts",
        headers=headers,
        json={
            "document_id": document["id"],
            "fact_key": "registration_number",
            "fact_value": {"value": "ABC-12345"},
            "page_number": 1,
            "source_locator": "page:1",
            "supporting_text": "ABC-12345",
        },
    )
    assert fact_response.status_code == 201
    fact = fact_response.json()
    assert fact["verification_status"] == "UNVERIFIED"
    assert fact["verified_by"] is None
    assert fact["source_version_id"]
    assert fact["source_locator"] == "page:1"

    reviewed_fact = client.patch(
        f"/api/v1/companies/{company_id}/facts/{fact['id']}",
        headers=headers,
        json={
            "verification_status": "HUMAN_VERIFIED",
            "review_note": "Checked against the source",
        },
    )
    assert reviewed_fact.status_code == 200
    assert reviewed_fact.json()["verification_status"] == "HUMAN_VERIFIED"
    assert reviewed_fact.json()["verified_by"]
    revisions = client.get(
        f"/api/v1/companies/{company_id}/facts/{fact['id']}/revisions",
        headers=headers,
    )
    assert revisions.status_code == 200
    assert revisions.json()[0]["previous_status"] == "UNVERIFIED"
    assert revisions.json()[0]["new_status"] == "HUMAN_VERIFIED"

    reviewed_document = client.patch(
        f"/api/v1/companies/{company_id}/documents/{document['id']}/review",
        headers=headers,
        json={"status": "verified"},
    )
    assert reviewed_document.status_code == 200
    completeness = client.get(
        f"/api/v1/companies/{company_id}/vault/completeness",
        headers=headers,
    )
    assert completeness.json()["completeness_percent"] == 100
    assert completeness.json()["satisfied_categories"] == ["gst_certificate"]

    assert client.post(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
        files={"file": ("duplicate.pdf", content, "application/pdf")},
        data={"category": "gst_certificate"},
    ).status_code == 409

    assert client.post(
        f"/api/v1/companies/{company_id}/documents/{document['id']}/archive",
        headers=headers,
    ).status_code == 200
    summary = client.get("/api/v1/dashboard/summary", headers=headers).json()
    assert summary["document_count"] == 0
    assert client.get(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
    ).json() == []
    assert client.delete(
        f"/api/v1/companies/{company_id}/vault/document-requirements/gst_certificate",
        headers=headers,
    ).status_code == 204


def test_vault_versions_preserve_content_and_enforce_company_isolation(client):
    owner_headers = _register_and_login(client)
    company_id = _create_company(client, owner_headers)
    original_content = _pdf("First certificate version")
    uploaded = _upload_pdf(
        client,
        owner_headers,
        company_id,
        original_content,
        expires_on="2030-01-01",
    )
    assert uploaded.status_code == 201, uploaded.text
    document_id = uploaded.json()["id"]
    original_versions = client.get(
        f"/api/v1/companies/{company_id}/documents/{document_id}/versions",
        headers=owner_headers,
    ).json()
    original_version_id = original_versions[0]["id"]
    fact = client.post(
        f"/api/v1/companies/{company_id}/facts",
        headers=owner_headers,
        json={
            "document_id": document_id,
            "fact_key": "certificate_text",
            "fact_value": {"value": "First certificate version"},
            "page_number": 1,
            "supporting_text": "First certificate version",
        },
    ).json()
    verified = client.patch(
        f"/api/v1/companies/{company_id}/facts/{fact['id']}",
        headers=owner_headers,
        json={"verification_status": "HUMAN_VERIFIED"},
    )
    assert verified.status_code == 200
    assert verified.json()["source_version_id"] == original_version_id

    replacement_content = _pdf("Second certificate version")
    replacement = client.post(
        f"/api/v1/companies/{company_id}/documents/{document_id}/versions",
        headers=owner_headers,
        files={"file": ("certificate-v2.pdf", replacement_content, "application/pdf")},
    )
    assert replacement.status_code == 200
    assert replacement.json()["versions_count"] == 2
    assert replacement.json()["expires_on"] == "2030-01-01"
    invalidated_fact = client.get(
        f"/api/v1/companies/{company_id}/facts",
        headers=owner_headers,
    ).json()[0]
    assert invalidated_fact["verification_status"] == "UNVERIFIED"
    assert invalidated_fact["verified_by"] is None
    invalidation_revision = client.get(
        f"/api/v1/companies/{company_id}/facts/{fact['id']}/revisions",
        headers=owner_headers,
    ).json()[0]
    assert invalidation_revision["previous_source_version_id"] == original_version_id

    versions = client.get(
        f"/api/v1/companies/{company_id}/documents/{document_id}/versions",
        headers=owner_headers,
    )
    assert [version["version_number"] for version in versions.json()] == [2, 1]
    original_version_id = versions.json()[1]["id"]
    original_extraction = client.get(
        f"/api/v1/companies/{company_id}/documents/{document_id}/versions/"
        f"{original_version_id}/extraction",
        headers=owner_headers,
    )
    assert original_extraction.status_code == 200
    assert "First certificate version" in original_extraction.json()["extracted_text"]

    updated_evidence = client.patch(
        f"/api/v1/companies/{company_id}/facts/{fact['id']}",
        headers=owner_headers,
        json={"supporting_text": "Second certificate version"},
    )
    assert updated_evidence.status_code == 200
    assert updated_evidence.json()["source_version_id"] == versions.json()[0]["id"]
    reverified = client.patch(
        f"/api/v1/companies/{company_id}/facts/{fact['id']}",
        headers=owner_headers,
        json={
            "verification_status": "HUMAN_VERIFIED",
            "review_note": "Checked against the replacement version",
        },
    )
    assert reverified.status_code == 200
    assert reverified.json()["verification_status"] == "HUMAN_VERIFIED"
    download = client.get(
        f"/api/v1/companies/{company_id}/documents/{document_id}/versions/"
        f"{original_version_id}/download",
        headers=owner_headers,
    )
    assert download.status_code == 200
    assert download.content == original_content

    other_headers = _register_and_login(client, "other-vault@example.com")
    assert client.get(
        f"/api/v1/companies/{company_id}/documents",
        headers=other_headers,
    ).status_code == 404
    assert client.get(
        f"/api/v1/companies/{company_id}/documents/{document_id}/download",
        headers=other_headers,
    ).status_code == 404
    assert _upload_pdf(
        client,
        owner_headers,
        company_id,
        replacement_content,
    ).status_code == 409


def test_vault_rejects_mismatched_upload_and_marks_image_for_ocr(client):
    headers = _register_and_login(client)
    company_id = _create_company(client, headers)
    invalid = _upload_pdf(client, headers, company_id, b"not a PDF")
    assert invalid.status_code == 422

    image_buffer = BytesIO()
    Image.new("RGB", (20, 20), color="white").save(image_buffer, format="PNG")
    image_upload = client.post(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
        files={"file": ("scan.png", image_buffer.getvalue(), "image/png")},
        data={"category": "gst_certificate"},
    )
    assert image_upload.status_code == 201, image_upload.text
    assert image_upload.json()["extraction_status"] == "OCR_REQUIRED"
    unsupported_fact = client.post(
        f"/api/v1/companies/{company_id}/facts",
        headers=headers,
        json={
            "document_id": image_upload.json()["id"],
            "fact_key": "unreadable_value",
            "fact_value": {"value": "unknown"},
            "supporting_text": "anything",
        },
    )
    assert unsupported_fact.status_code == 422


def test_vault_expiry_and_document_status_filters(client):
    headers = _register_and_login(client)
    company_id = _create_company(client, headers)
    assert client.put(
        f"/api/v1/companies/{company_id}/vault/document-requirements/pan",
        headers=headers,
    ).status_code == 200
    upload = _upload_pdf(
        client,
        headers,
        company_id,
        _pdf("Permanent Account Number"),
        filename="pan.pdf",
        expires_on="2020-01-01",
        category="pan",
    )
    assert upload.status_code == 201, upload.text
    document_id = upload.json()["id"]
    assert upload.json()["status"] == "expired"
    assert client.get(
        f"/api/v1/companies/{company_id}/documents",
        params={"document_status": "verified"},
        headers=headers,
    ).json() == []
    expired = client.get(
        f"/api/v1/companies/{company_id}/documents",
        params={"document_status": "expired"},
        headers=headers,
    ).json()
    assert [item["id"] for item in expired] == [document_id]
    completeness = client.get(
        f"/api/v1/companies/{company_id}/vault/completeness",
        headers=headers,
    ).json()
    assert completeness["expired_categories"] == ["pan"]
    assert completeness["completeness_percent"] == 0


def test_document_extraction_supports_docx_xlsx_and_upload_limits():
    word = WordDocument()
    word.add_paragraph("Legal name: Acme Industries")
    word_buffer = BytesIO()
    word.save(word_buffer)
    word_result = extract_document_text("company.docx", word_buffer.getvalue())
    assert word_result.status == "READY"
    assert "Acme Industries" in word_result.extracted_text
    assert word_result.source_map[0]["locator"] == "paragraph:1"

    image = Image.new("RGB", (20, 20), color="white")
    image_buffer = BytesIO()
    image.save(image_buffer, format="PNG")
    scanned_word = WordDocument()
    scanned_word.add_picture(BytesIO(image_buffer.getvalue()))
    scanned_word_buffer = BytesIO()
    scanned_word.save(scanned_word_buffer)
    assert extract_document_text(
        "scanned.docx",
        scanned_word_buffer.getvalue(),
    ).status == "OCR_REQUIRED"

    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Registration"
    sheet["A1"] = "GSTIN"
    sheet["B1"] = "27ABCDE1234F1Z5"
    excel_buffer = BytesIO()
    workbook.save(excel_buffer)
    excel_result = extract_document_text("company.xlsx", excel_buffer.getvalue())
    assert excel_result.status == "READY"
    assert "27ABCDE1234F1Z5" in excel_result.extracted_text
    assert excel_result.source_map[0]["locator"] == "sheet:Registration:row:1"

    with pytest.raises(UploadTooLarge):
        read_and_validate_upload(BytesIO(b"x" * 10), "large.pdf", max_bytes=8)

    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_image(page.rect, stream=image_buffer.getvalue())
    scanned_pdf = extract_document_text("scan.pdf", pdf.tobytes())
    pdf.close()
    assert scanned_pdf.status == "OCR_REQUIRED"


def test_ocr_extracts_scanned_pdf_and_image_text(monkeypatch):
    settings = Settings(
        app_env="test",
        secret_key="x" * 32,
        ocr_enabled=True,
    )
    image = Image.new("RGB", (20, 20), color="white")
    image_buffer = BytesIO()
    image.save(image_buffer, format="PNG")
    monkeypatch.setattr(
        "app.services.document_ingestion._run_tesseract",
        lambda image_bytes, config: "recognized tender text",
    )

    image_result = extract_document_text("scan.png", image_buffer.getvalue(), settings)
    assert image_result.status == "READY"
    assert "recognized tender text" in image_result.extracted_text
    assert image_result.source_map[0]["locator"] == "image:1"

    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_image(page.rect, stream=image_buffer.getvalue())
    scanned_pdf = extract_document_text("scan.pdf", pdf.tobytes(), settings)
    pdf.close()
    assert scanned_pdf.status == "READY"
    assert scanned_pdf.method == "pymupdf+tesseract"
    assert scanned_pdf.source_map[0]["page_number"] == 1


def test_upload_is_rejected_if_malware_scanner_is_unavailable(client, monkeypatch):
    headers = _register_and_login(client)
    company_id = _create_company(client, headers)

    def unavailable(_content):
        from app.services.malware_scanner import ScannerUnavailable

        raise ScannerUnavailable("scanner down")

    monkeypatch.setattr("app.api.routes.vault.scan_uploaded_content", unavailable)
    response = client.post(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
        data={"category": "other"},
        files={"file": ("certificate.pdf", _pdf("Certificate"), "application/pdf")},
    )
    assert response.status_code == 503
    assert client.get(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
    ).json() == []


def test_docx_fact_evidence_uses_paragraph_source_locator(client):
    headers = _register_and_login(client)
    company_id = _create_company(client, headers)
    word = WordDocument()
    word.add_paragraph("Legal name: Acme Industries")
    word_buffer = BytesIO()
    word.save(word_buffer)
    uploaded = client.post(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
        files={"file": ("company.docx", word_buffer.getvalue(), "application/docx")},
        data={"category": "other"},
    )
    assert uploaded.status_code == 201, uploaded.text
    document_id = uploaded.json()["id"]

    fact = client.post(
        f"/api/v1/companies/{company_id}/facts",
        headers=headers,
        json={
            "document_id": document_id,
            "fact_key": "legal_name",
            "fact_value": {"value": "Acme Industries"},
            "source_locator": "paragraph:1",
            "supporting_text": "Acme Industries",
        },
    )
    assert fact.status_code == 201, fact.text
    assert fact.json()["source_locator"] == "paragraph:1"

    wrong_location = client.post(
        f"/api/v1/companies/{company_id}/facts",
        headers=headers,
        json={
            "document_id": document_id,
            "fact_key": "wrong_location",
            "fact_value": {"value": "Acme Industries"},
            "source_locator": "paragraph:2",
            "supporting_text": "Acme Industries",
        },
    )
    assert wrong_location.status_code == 422


def test_local_private_storage_round_trip_and_path_traversal_rejection(tmp_path):
    storage = LocalPrivateStorage(tmp_path)
    storage.put_bytes("companies/company/document/version", b"private", "application/pdf")
    assert storage.get_bytes("companies/company/document/version") == b"private"
    with pytest.raises(StorageUnavailable):
        storage.put_bytes("../outside", b"unsafe", "application/pdf")
