import hashlib
import io
import json

import pymupdf
import pytest

from app.db.models import AuditLog
from app.db.session import SessionLocal
from app.services.pdf_merger import (
    MAX_PDF_FILE_BYTES,
    PDFMergeError,
    PDFMergeSource,
    inspect_pdf,
    merge_pdf_documents,
)


def _pdf_bytes(*page_texts: str) -> bytes:
    document = pymupdf.open()
    for text in page_texts:
        page = document.new_page(width=400, height=500)
        page.insert_text((50, 80), text)
    content = document.tobytes()
    document.close()
    return content


def _auth_company(client, email: str = "pdf-merge@example.com") -> tuple[str, dict[str, str]]:
    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "PDF Merge User",
            "password": "correct-horse-battery",
        },
    )
    assert registration.status_code == 201, registration.text
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "correct-horse-battery"},
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    company = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "PDF Merge Company"},
    )
    assert company.status_code == 201, company.text
    return company.json()["id"], headers


def test_inspection_reports_pages_and_rejects_encrypted_or_corrupt_pdfs():
    content = _pdf_bytes("page one", "page two")
    inspection = inspect_pdf(content, "evidence.pdf")
    assert inspection.page_count == 2
    assert inspection.size_bytes == len(content)
    assert inspection.interactive_field_count == 0

    with pytest.raises(PDFMergeError, match="corrupted or unsupported"):
        inspect_pdf(b"not a PDF", "corrupt.pdf")
    with pytest.raises(PDFMergeError, match="only PDF"):
        inspect_pdf(content, "evidence.docx")
    with pytest.raises(PDFMergeError, match="25 MiB"):
        inspect_pdf(b"x" * (MAX_PDF_FILE_BYTES + 1), "large.pdf")


def test_inspection_rejects_password_protected_pdfs():
    document = pymupdf.open()
    document.new_page()
    buffer = io.BytesIO()
    document.save(
        buffer,
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner",
        user_pw="secret",
    )
    document.close()
    with pytest.raises(PDFMergeError, match="password-protected"):
        inspect_pdf(buffer.getvalue(), "encrypted.pdf")


def test_inspection_detects_interactive_fields_and_warns_on_merge():
    document = pymupdf.open()
    page = document.new_page()
    widget = pymupdf.Widget()
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.field_name = "form_value"
    widget.rect = pymupdf.Rect(72, 72, 240, 100)
    page.add_widget(widget)
    content = document.tobytes()
    document.close()

    assert inspect_pdf(content, "form.pdf").interactive_field_count == 1
    result = merge_pdf_documents(
        [
            PDFMergeSource("form.pdf", content),
            PDFMergeSource("second.pdf", _pdf_bytes("second")),
        ]
    )
    assert any("form fields" in warning for warning in result.warnings)


def test_merge_keeps_requested_order_ranges_and_page_rotation():
    first = _pdf_bytes("first page", "selected from first")
    second = _pdf_bytes("second source")
    result = merge_pdf_documents(
        [
            PDFMergeSource(
                filename="first.pdf",
                content=first,
                page_ranges="2",
                rotations={2: 90},
            ),
            PDFMergeSource(
                filename="second.pdf",
                content=second,
                page_ranges="1",
            ),
        ]
    )
    merged = pymupdf.open(stream=result.content, filetype="pdf")
    try:
        assert result.page_count == 2
        assert len(merged) == 2
        assert "selected from first" in merged[0].get_text()
        assert "second source" in merged[1].get_text()
        assert merged[0].rotation == 90
        assert result.source_pages == [
            {"filename": "first.pdf", "selected_pages": [2]},
            {"filename": "second.pdf", "selected_pages": [1]},
        ]
    finally:
        merged.close()


@pytest.mark.parametrize(
    ("page_ranges", "message"),
    [
        ("0", "outside"),
        ("1-3", "outside"),
        ("1,1", "selected more than once"),
        ("2-1", "outside"),
        ("1,,2", "page ranges must use"),
    ],
)
def test_merge_rejects_invalid_page_ranges(page_ranges: str, message: str):
    with pytest.raises(PDFMergeError, match=message):
        merge_pdf_documents(
            [
                PDFMergeSource("first.pdf", _pdf_bytes("one", "two"), page_ranges),
                PDFMergeSource("second.pdf", _pdf_bytes("three")),
            ]
        )


def test_merge_rejects_duplicate_sources():
    content = _pdf_bytes("same content")
    with pytest.raises(PDFMergeError, match="duplicate"):
        merge_pdf_documents(
            [
                PDFMergeSource("first.pdf", content),
                PDFMergeSource("copy.pdf", content),
            ]
        )


def test_pdf_tools_api_inspects_previews_merges_and_audits_without_changing_sources(client):
    company_id, headers = _auth_company(client)
    first = _pdf_bytes("first page", "selected page")
    second = _pdf_bytes("second source")
    first_hash = hashlib.sha256(first).hexdigest()

    inspected = client.post(
        f"/api/v1/companies/{company_id}/pdf-tools/inspect",
        headers=headers,
        files=[
            ("files", ("first.pdf", first, "application/pdf")),
            ("files", ("second.pdf", second, "application/pdf")),
        ],
    )
    assert inspected.status_code == 200, inspected.text
    assert [item["page_count"] for item in inspected.json()["items"]] == [2, 1]

    preview = client.post(
        f"/api/v1/companies/{company_id}/pdf-tools/preview",
        headers=headers,
        data={"page_number": "2"},
        files={"file": ("first.pdf", first, "application/pdf")},
    )
    assert preview.status_code == 200, preview.text
    assert preview.headers["content-type"].startswith("image/png")
    assert preview.headers["x-pdf-page-count"] == "2"
    assert preview.content.startswith(b"\x89PNG\r\n\x1a\n")
    invalid_preview = client.post(
        f"/api/v1/companies/{company_id}/pdf-tools/preview",
        headers=headers,
        data={"page_number": "1"},
        files={"file": ("broken.pdf", b"broken", "application/pdf")},
    )
    assert invalid_preview.status_code == 422
    assert "damaged or invalid" in invalid_preview.json()["error"]["message"]

    plan = {
        "sources": [
            {"file_index": 1, "page_ranges": "1", "rotations": [{"page_number": 1, "degrees": 90}]},
            {"file_index": 0, "page_ranges": "2", "rotations": []},
        ],
        "confirm_related_bundle": True,
        "acknowledge_pdf_features": True,
    }
    not_confirmed = {**plan, "confirm_related_bundle": False}
    blocked = client.post(
        f"/api/v1/companies/{company_id}/pdf-tools/merge",
        headers=headers,
        data={"merge_plan": json.dumps(not_confirmed)},
        files=[
            ("files", ("first.pdf", first, "application/pdf")),
            ("files", ("second.pdf", second, "application/pdf")),
        ],
    )
    assert blocked.status_code == 422
    assert "Confirm" in blocked.json()["error"]["message"]
    missing_ack = {**plan, "acknowledge_pdf_features": False}
    blocked_features = client.post(
        f"/api/v1/companies/{company_id}/pdf-tools/merge",
        headers=headers,
        data={"merge_plan": json.dumps(missing_ack)},
        files=[
            ("files", ("first.pdf", first, "application/pdf")),
            ("files", ("second.pdf", second, "application/pdf")),
        ],
    )
    assert blocked_features.status_code == 422
    assert "Acknowledge" in blocked_features.json()["error"]["message"]

    merged_response = client.post(
        f"/api/v1/companies/{company_id}/pdf-tools/merge",
        headers={**headers, "Origin": "http://testserver"},
        data={"merge_plan": json.dumps(plan)},
        files=[
            ("files", ("first.pdf", first, "application/pdf")),
            ("files", ("second.pdf", second, "application/pdf")),
        ],
    )
    assert merged_response.status_code == 200, merged_response.text
    assert merged_response.headers["content-type"] == "application/pdf"
    assert merged_response.headers["x-pdf-page-count"] == "2"
    assert merged_response.headers["x-pdf-source-count"] == "2"
    assert "x-pdf-warnings" in merged_response.headers["access-control-expose-headers"].lower()
    assert merged_response.headers["cache-control"] == "no-store"
    assert json.loads(merged_response.headers["x-pdf-warnings"])
    merged = pymupdf.open(stream=merged_response.content, filetype="pdf")
    try:
        assert "second source" in merged[0].get_text()
        assert "selected page" in merged[1].get_text()
        assert merged[0].rotation == 90
    finally:
        merged.close()
    assert hashlib.sha256(first).hexdigest() == first_hash

    db = SessionLocal()
    try:
        audit = (
            db.query(AuditLog)
            .filter_by(company_id=company_id, action="pdf_tools.merged")
            .one()
        )
        assert audit.details["output_page_count"] == 2
        assert len(audit.details["sources"]) == 2
    finally:
        db.close()


def test_pdf_tools_api_reports_bad_files_and_enforces_company_isolation(client):
    company_id, owner_headers = _auth_company(client, "pdf-owner@example.com")
    inspected = client.post(
        f"/api/v1/companies/{company_id}/pdf-tools/inspect",
        headers=owner_headers,
        files=[
            ("files", ("valid.pdf", _pdf_bytes("ready"), "application/pdf")),
            ("files", ("broken.pdf", b"broken", "application/pdf")),
        ],
    )
    assert inspected.status_code == 200
    assert [item["status"] for item in inspected.json()["items"]] == ["ready", "error"]
    assert "corrupted" in inspected.json()["items"][1]["message"]

    _, other_headers = _auth_company(client, "other-company@example.com")
    forbidden = client.post(
        f"/api/v1/companies/{company_id}/pdf-tools/inspect",
        headers=other_headers,
        files={"files": ("valid.pdf", _pdf_bytes("private"), "application/pdf")},
    )
    assert forbidden.status_code == 404


def test_merge_rejects_invalid_plan_and_out_of_range_rotation():
    source = PDFMergeSource(
        filename="source.pdf",
        content=_pdf_bytes("one page"),
        rotations={2: 90},
    )
    with pytest.raises(PDFMergeError, match="existing page"):
        merge_pdf_documents([source, PDFMergeSource("second.pdf", _pdf_bytes("another"))])


def test_pdf_merge_source_keeps_original_byte_payload_unchanged():
    content = _pdf_bytes("untouched")
    original_hash = hashlib.sha256(content).hexdigest()
    merge_pdf_documents(
        [PDFMergeSource("first.pdf", content), PDFMergeSource("second.pdf", _pdf_bytes("two"))]
    )
    assert hashlib.sha256(content).hexdigest() == original_hash
