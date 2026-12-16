from pathlib import Path

import pymupdf
from docx import Document
from openpyxl import load_workbook

from app.core.config import Settings
from app.services.document_ingestion import extract_document_text


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_primary_reference_files_are_present_and_parseable():
    fixture_names = (
        "T2_0001_merged (1).pdf",
        "GeM-Bidding-10187380.pdf",
        "ANNEXTURE 1 TO 12.docx",
        "ANNEXTURE 1 TO 12.pdf",
        "filled.pdf",
        "FILES.xlsx",
        "GATC_9c820899-57c7-437e-9d881795069535386_kumarn74@indianoil.in.docx",
    )
    assert all((REPOSITORY_ROOT / name).is_file() for name in fixture_names)

    annexures = Document(REPOSITORY_ROOT / "ANNEXTURE 1 TO 12.docx")
    assert len(annexures.tables) > 0
    assert sum(len(table.rows) for table in annexures.tables) > 0

    workbook = load_workbook(REPOSITORY_ROOT / "FILES.xlsx", read_only=True, data_only=True)
    try:
        assert workbook.sheetnames == ["Sheet1"]
        sheet = workbook["Sheet1"]
        headers = [cell.value for cell in next(sheet.iter_rows(min_row=2, max_row=2))]
        assert {"ITEM DETAILS", "QTY", "UOM", "Rate", "Amount"}.issubset(set(headers))
        assert sheet.max_row > 2
    finally:
        workbook.close()

    merged = pymupdf.open(REPOSITORY_ROOT / "T2_0001_merged (1).pdf")
    try:
        assert len(merged) == 18
        assert all(not page.get_text("text").strip() for page in merged)
        assert all(page.get_images() for page in merged)
    finally:
        merged.close()


def test_scanned_reference_pdf_is_flagged_for_ocr_with_page_traceability():
    pdf_path = REPOSITORY_ROOT / "T2_0001_merged (1).pdf"
    settings = Settings(
        secret_key="fixture-test-secret-key-that-is-long-enough",
        ocr_enabled=False,
    )
    result = extract_document_text(pdf_path.name, pdf_path.read_bytes(), settings)

    assert result.status == "OCR_REQUIRED"
    assert result.character_count == 0
    assert {source["page_number"] for source in result.source_map} == set(range(1, 19))
