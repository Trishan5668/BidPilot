from pathlib import Path

import pymupdf
from docx import Document

from app.services.document_automation import (
    analyze_docx_template,
    edit_pdf,
    fill_docx_template,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_annexure_fixture_has_reusable_template_fields():
    content = (REPOSITORY_ROOT / "ANNEXTURE 1 TO 12.docx").read_bytes()
    analysis = analyze_docx_template("ANNEXTURE 1 TO 12.docx", content)

    assert analysis.format == "docx"
    assert analysis.table_count > 0
    assert analysis.paragraph_count > 0
    assert isinstance(analysis.fields, list)


def test_docx_population_preserves_document_structure_and_reports_missing_fields():
    source = REPOSITORY_ROOT / "ANNEXTURE 1 TO 12.docx"
    filled, analysis = fill_docx_template(
        source.name,
        source.read_bytes(),
        {"company_name": "Test Company"},
    )
    document = Document()
    document = __import__("docx").Document(__import__("io").BytesIO(filled))

    assert document.tables
    assert len(filled) > 0
    assert analysis.format == "docx"
    assert isinstance(analysis.missing_fields, list)


def test_pdf_form_filling_and_signature_overlay_are_renderable(tmp_path):
    source = pymupdf.open()
    page = source.new_page(width=300, height=400)
    page.insert_text((72, 72), "Tender number: ")
    page.insert_text((72, 110), "Authorized signatory:")
    page.insert_textbox(pymupdf.Rect(72, 80, 220, 100), " ", fontsize=10)
    source_bytes = source.tobytes()
    source.close()

    signature_document = pymupdf.open()
    signature_page = signature_document.new_page(width=100, height=40)
    signature_page.insert_text((10, 25), "SIGNATURE", fontsize=12)
    signature_png = signature_page.get_pixmap(alpha=False).tobytes("png")
    signature_document.close()

    result = edit_pdf(
        "enquiry.pdf",
        source_bytes,
        {"company_name": "Test Company"},
        signature_png=signature_png,
        signature_page=1,
        signature_rect=(150, 300, 260, 340),
    )

    assert result.page_count == 1
    assert result.signature_placed is True
    assert result.content.startswith(b"%PDF")
    output = pymupdf.open(stream=result.content, filetype="pdf")
    try:
        assert len(output) == 1
        assert output.load_page(0).get_text("text")
    finally:
        output.close()
