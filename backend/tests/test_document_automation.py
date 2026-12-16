import io
from pathlib import Path

import pymupdf
from docx import Document

from app.services.document_automation import (
    FieldValue,
    PDFFieldPlacement,
    analyze_docx_template,
    edit_pdf,
    fill_docx_template,
    render_pdf_page,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def _confirmed(value: str) -> FieldValue:
    return FieldValue(
        value=value,
        source_kind="human_confirmed",
        source_label="test data",
        explicitly_confirmed=True,
    )


def test_actual_annexure_fixture_flags_example_data_and_declarations():
    content = (REPOSITORY_ROOT / "ANNEXTURE 1 TO 12.docx").read_bytes()
    analysis = analyze_docx_template("ANNEXTURE 1 TO 12.docx", content)

    assert analysis.format == "docx"
    assert analysis.table_count >= 7
    assert analysis.paragraph_count > 250
    assert "company_name" in {field.key for field in analysis.fields}
    assert analysis.prepopulated_fields
    assert analysis.declarations_requiring_confirmation
    assert all(field.value is None for field in analysis.fields)


def test_split_runs_tables_headers_and_footers_fill_without_losing_run_formatting():
    source = Document()
    paragraph = source.add_paragraph(style="Heading 2")
    paragraph.add_run("Bidder: {{company_").bold = True
    paragraph.add_run("name}}")
    paragraph.add_run(" / Mobile Number: ")
    paragraph.add_run("________").italic = True
    declaration = source.add_paragraph(
        "I hereby declare that the supplied information is accurate."
    )
    declaration.runs[0].bold = True
    table = source.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Authorized Person"
    table.cell(0, 1).text = "{{authorized_signatory}}"
    source.sections[0].header.paragraphs[0].text = "Tender {{tender_number}}"
    source.sections[0].footer.paragraphs[0].text = "Company {{company_name}}"
    buffer = io.BytesIO()
    source.save(buffer)
    content = buffer.getvalue()

    analysis = analyze_docx_template("template.docx", content)
    declaration_ids = set(analysis.declarations_requiring_confirmation)
    output, result = fill_docx_template(
        "template.docx",
        content,
        {
            "company_name": _confirmed("Verified Bidder"),
            "mobile_number": _confirmed("9000000000"),
            "authorized_signatory": _confirmed("Authorized Person"),
            "tender_number": _confirmed("TENDER-TEST-1"),
        },
        confirmed_declarations=declaration_ids,
    )
    filled = Document(io.BytesIO(output))

    assert filled.paragraphs[0].text == "Bidder: Verified Bidder / Mobile Number: 9000000000"
    assert filled.paragraphs[0].style.name == "Heading 2"
    assert filled.paragraphs[0].runs[0].bold is True
    assert filled.tables[0].cell(0, 1).text == "Authorized Person"
    assert "TENDER-TEST-1" in filled.sections[0].header.paragraphs[0].text
    assert "Verified Bidder" in filled.sections[0].footer.paragraphs[0].text
    assert filled.paragraphs[1].runs[0].bold is True
    assert not result.missing_fields
    assert not result.declarations_requiring_confirmation


def test_docx_filling_blocks_unconfirmed_declarations_and_example_data():
    source = REPOSITORY_ROOT / "ANNEXTURE 1 TO 12.docx"
    analysis = analyze_docx_template(source.name, source.read_bytes())

    try:
        fill_docx_template(source.name, source.read_bytes(), {})
    except ValueError as exc:
        assert "human confirmation" in str(exc)
    else:
        raise AssertionError("declarations must not be completed without confirmation")

    try:
        fill_docx_template(
            source.name,
            source.read_bytes(),
            {},
            confirmed_declarations=set(analysis.declarations_requiring_confirmation),
        )
    except ValueError as exc:
        assert "Pre-populated example fields" in str(exc)
    else:
        raise AssertionError("example seller values must not silently carry into a bid")


def test_actual_annexure_filled_copy_removes_embedded_example_identity_and_preserves_layout():
    source = REPOSITORY_ROOT / "ANNEXTURE 1 TO 12.docx"
    content = source.read_bytes()
    before = Document(io.BytesIO(content))
    analysis = analyze_docx_template(source.name, content)
    test_values = {
        field.key: _confirmed(f"TEST_DATA_{field.key.upper()}")
        for field in analysis.fields
        if not field.key.startswith("declaration_")
    }
    output, result = fill_docx_template(
        source.name,
        content,
        test_values,
        confirmed_declarations=set(analysis.declarations_requiring_confirmation),
    )
    after = Document(io.BytesIO(output))

    def document_text(document):
        pieces = [paragraph.text for paragraph in document.paragraphs]
        pieces.extend(
            cell.text
            for table in document.tables
            for row in table.rows
            for cell in row.cells
        )
        pieces.extend(
            paragraph.text
            for section in document.sections
            for paragraph in section.header.paragraphs
        )
        pieces.extend(
            paragraph.text
            for section in document.sections
            for paragraph in section.footer.paragraphs
        )
        return "\n".join(pieces).upper()

    original_text = document_text(before)
    output_text = document_text(after)
    assert "RAJ ENTERPRISES" in original_text
    assert "SONAL MORE" in original_text
    assert "RAJ ENTERPRISES" not in output_text
    assert "SONAL MORE" not in output_text
    assert len(before.tables) == len(after.tables)
    assert [len(table.rows) for table in before.tables] == [
        len(table.rows) for table in after.tables
    ]
    assert len(before.paragraphs) == len(after.paragraphs)
    assert not result.missing_fields
    assert not result.prepopulated_fields
    assert not result.declarations_requiring_confirmation


def test_clearing_example_values_also_removes_them_from_repeated_document_text():
    source = REPOSITORY_ROOT / "ANNEXTURE 1 TO 12.docx"
    content = source.read_bytes()
    analysis = analyze_docx_template(source.name, content)
    output, _ = fill_docx_template(
        source.name,
        content,
        {},
        confirmed_declarations=set(analysis.declarations_requiring_confirmation),
        clear_prepopulated=set(analysis.prepopulated_fields),
    )
    filled = Document(io.BytesIO(output))
    text = "\n".join(
        [paragraph.text for paragraph in filled.paragraphs]
        + [
            cell.text
            for table in filled.tables
            for row in table.rows
            for cell in row.cells
        ]
    ).upper()

    assert "RAJ ENTERPRISES" not in text
    assert "SONAL MORE" not in text


def _sample_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=400, height=500)
    widget = pymupdf.Widget()
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.field_name = "tender_number"
    widget.rect = pymupdf.Rect(72, 72, 280, 100)
    widget.field_value = ""
    page.add_widget(widget)
    content = document.tobytes()
    document.close()
    return content


def test_pdf_form_fill_coordinate_text_signature_authorization_and_rendering():
    source = _sample_pdf()
    signature_document = pymupdf.open()
    signature_page = signature_document.new_page(width=100, height=40)
    signature_page.insert_text((10, 25), "AUTHORIZED", fontsize=12)
    signature_png = signature_page.get_pixmap(alpha=False).tobytes("png")
    signature_document.close()

    result = edit_pdf(
        source,
        {"tender_number": "TENDER-TEST-1"},
        placements=[
            PDFFieldPlacement(
                key="company_name",
                page_number=1,
                rectangle=(72, 150, 280, 180),
                value="Verified Test Company",
            )
        ],
        signature_png=signature_png,
        signature_page=1,
        signature_rect=(72, 250, 220, 310),
        signature_authorized=True,
    )

    assert result.page_count == result.rendered_page_count == 1
    assert result.fields_filled == ["company_name", "tender_number"]
    assert result.signature_placed is True
    output = pymupdf.open(stream=result.content, filetype="pdf")
    try:
        page = output.load_page(0)
        assert "TENDER-TEST-1" in page.get_text()
        assert "Verified Test Company" in page.get_text()
        assert page.get_images(full=True)
        page.get_pixmap()
    finally:
        output.close()


def test_pdf_signature_image_requires_explicit_authorization():
    signature_document = pymupdf.open()
    signature_page = signature_document.new_page(width=100, height=40)
    signature_png = signature_page.get_pixmap().tobytes("png")
    signature_document.close()

    try:
        edit_pdf(
            _sample_pdf(),
            {},
            signature_png=signature_png,
            signature_page=1,
            signature_rect=(72, 150, 200, 200),
        )
    except ValueError as exc:
        assert "authorization" in str(exc)
    else:
        raise AssertionError("signature authorization must be explicit")


def test_pdf_preview_includes_page_size_and_interactive_field_metadata():
    png, page_count, widgets, page_size = render_pdf_page(_sample_pdf(), 1)

    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert page_count == 1
    assert page_size == (400.0, 500.0)
    assert widgets[0]["name"] == "tender_number"


def test_pdf_preview_api_exposes_page_metadata_to_frontend(client):
    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": "pdf-preview@example.com",
            "full_name": "PDF Preview",
            "password": "correct-horse-battery",
        },
    )
    assert registration.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "pdf-preview@example.com", "password": "correct-horse-battery"},
    )
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://testserver"}
    company = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "Preview Test Company"},
    )
    assert company.status_code == 201

    response = client.post(
        f"/api/v1/companies/{company.json()['id']}/document-automation/preview-pdf",
        headers=headers,
        data={"page_number": "1"},
        files={"file": ("sample.pdf", _sample_pdf(), "application/pdf")},
    )

    assert response.status_code == 200
    assert response.headers["x-pdf-page-size"] == "[400.0, 500.0]"
    assert response.headers["x-pdf-page-count"] == "1"
    assert "x-pdf-widgets" in response.headers["access-control-expose-headers"].lower()
