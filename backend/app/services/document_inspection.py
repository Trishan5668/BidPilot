from dataclasses import asdict
from io import BytesIO
from pathlib import PurePosixPath
from typing import Any

import pymupdf
from openpyxl import load_workbook
from PIL import Image

from app.core.config import Settings, get_settings
from app.services.document_automation import analyze_docx_template
from app.services.document_ingestion import extract_document_text

MAX_DOCUMENT_BYTES = 50 * 1024 * 1024
MAX_PREVIEW_CHARS = 18_000


def inspect_document_bytes(
    *,
    filename: str,
    content: bytes,
    settings: Settings | None = None,
) -> dict[str, Any]:
    if not content:
        raise ValueError("The saved document is empty.")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise ValueError("The saved document exceeds the inspection size limit.")
    extension = PurePosixPath(filename).suffix.lower()
    if extension not in {".pdf", ".docx", ".xlsx", ".jpg", ".jpeg", ".png"}:
        raise ValueError("This file format is not supported for document inspection.")
    extraction = extract_document_text(filename, content, settings or get_settings())
    structure: dict[str, Any] = {}
    if extension == ".docx":
        analysis = analyze_docx_template(filename, content)
        structure = {
            "kind": "word_template",
            "table_count": analysis.table_count,
            "paragraph_count": analysis.paragraph_count,
            "fields": [asdict(field) for field in analysis.fields[:100]],
            "missing_fields": analysis.missing_fields[:100],
            "declarations_requiring_confirmation": (
                analysis.declarations_requiring_confirmation[:100]
            ),
        }
    elif extension == ".pdf":
        with pymupdf.open(stream=content, filetype="pdf") as pdf:
            fields: list[dict[str, Any]] = []
            for page_index, page in enumerate(pdf):
                for widget in page.widgets() or []:
                    fields.append(
                        {
                            "name": widget.field_name,
                            "type": widget.field_type_string,
                            "value": str(widget.field_value or "")[:500],
                            "page_number": page_index + 1,
                        }
                    )
                    if len(fields) >= 200:
                        break
                if len(fields) >= 200:
                    break
            structure = {
                "kind": "pdf",
                "page_count": len(pdf),
                "form_fields": fields,
                "form_fields_truncated": len(fields) == 200,
            }
    elif extension == ".xlsx":
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=False)
        sheets = []
        try:
            for worksheet in workbook.worksheets[:100]:
                preview_rows = []
                for row in worksheet.iter_rows(min_row=1, max_row=20, max_col=12, values_only=True):
                    values = [str(value)[:500] if value is not None else None for value in row]
                    if any(value is not None for value in values):
                        preview_rows.append(values)
                sheets.append(
                    {
                        "name": worksheet.title,
                        "max_row": worksheet.max_row,
                        "max_column": worksheet.max_column,
                        "preview_rows": preview_rows,
                    }
                )
        finally:
            workbook.close()
        structure = {"kind": "spreadsheet", "sheets": sheets}
    else:
        with Image.open(BytesIO(content)) as image:
            structure = {
                "kind": "image",
                "format": image.format,
                "width": image.width,
                "height": image.height,
                "ocr_enabled": bool(settings or get_settings()).ocr_enabled,
            }
    return {
        "filename": filename,
        "format": extension.lstrip("."),
        "size_bytes": len(content),
        "extraction_status": extraction.status,
        "extraction_method": extraction.method,
        "character_count": extraction.character_count,
        "extracted_text": extraction.extracted_text[:MAX_PREVIEW_CHARS],
        "truncated": len(extraction.extracted_text) > MAX_PREVIEW_CHARS,
        "source_map": extraction.source_map[:100],
        "structure": structure,
        "untrusted_source_text": True,
    }
