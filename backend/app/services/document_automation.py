import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Iterable

import pymupdf
from docx import Document


FIELD_PATTERN = re.compile(
    r"(?P<label>[A-Za-z][A-Za-z0-9 /._%-]{2,80}):?\s*(?:_+|\[\s*\]|\{\{\s*[A-Za-z0-9_.-]+\s*\}\})",
    re.MULTILINE,
)
PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")
MAX_TEMPLATE_BYTES = 25 * 1024 * 1024


@dataclass(frozen=True)
class TemplateField:
    key: str
    label: str
    locator: str
    required: bool
    value: str | None = None


@dataclass(frozen=True)
class TemplateAnalysis:
    filename: str
    format: str
    fields: list[TemplateField]
    missing_fields: list[str]
    table_count: int
    paragraph_count: int


@dataclass(frozen=True)
class PDFEditResult:
    content: bytes
    page_count: int
    fields_found: list[str]
    fields_filled: list[str]
    missing_fields: list[str]
    signature_placed: bool


def analyze_docx_template(filename: str, content: bytes) -> TemplateAnalysis:
    if len(content) > MAX_TEMPLATE_BYTES:
        raise ValueError("The template exceeds the supported size limit")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if "word/document.xml" not in archive.namelist():
                raise ValueError("The file is not a valid DOCX template")
        document = Document(io.BytesIO(content))
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise ValueError("The DOCX template is damaged or invalid") from exc

    fields: list[TemplateField] = []
    for paragraph_index, paragraph in enumerate(document.paragraphs, start=1):
        for match in PLACEHOLDER_PATTERN.finditer(paragraph.text):
            key = match.group(1)
            fields.append(
                TemplateField(key=key, label=key.replace("_", " "), locator=f"paragraph:{paragraph_index}", required=True)
            )
        for match in FIELD_PATTERN.finditer(paragraph.text):
            label = match.group("label").strip(" .")
            key = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
            if key:
                fields.append(
                    TemplateField(key=key, label=label, locator=f"paragraph:{paragraph_index}", required=True)
                )
    for table_index, table in enumerate(document.tables, start=1):
        for row_index, row in enumerate(table.rows, start=1):
            for cell_index, cell in enumerate(row.cells, start=1):
                for match in PLACEHOLDER_PATTERN.finditer(cell.text):
                    key = match.group(1)
                    fields.append(
                        TemplateField(
                            key=key,
                            label=key.replace("_", " "),
                            locator=f"table:{table_index}:row:{row_index}:cell:{cell_index}",
                            required=True,
                        )
                    )
    unique: dict[tuple[str, str], TemplateField] = {}
    for field in fields:
        unique.setdefault((field.key, field.locator), field)
    fields = list(unique.values())
    return TemplateAnalysis(
        filename=filename,
        format="docx",
        fields=fields,
        missing_fields=[field.key for field in fields],
        table_count=len(document.tables),
        paragraph_count=len(document.paragraphs),
    )


def fill_docx_template(
    filename: str,
    content: bytes,
    values: dict[str, str],
) -> tuple[bytes, TemplateAnalysis]:
    analysis = analyze_docx_template(filename, content)
    document = Document(io.BytesIO(content))

    def replace_in_paragraph(paragraph) -> None:
        text = paragraph.text
        replacements = dict(values)
        for placeholder in PLACEHOLDER_PATTERN.findall(text):
            if placeholder in replacements:
                text = text.replace("{{" + placeholder + "}}", replacements[placeholder])
                text = text.replace("{{ " + placeholder + " }}", replacements[placeholder])
        for field in analysis.fields:
            if field.key in replacements:
                label_pattern = rf"(?P<label>{re.escape(field.label)}):?\s*[_{{]{{1,}}"
                text = re.sub(label_pattern, lambda _match: f"{field.label}: {replacements[field.key]}", text)
        if text != paragraph.text:
            for run in paragraph.runs:
                run.text = ""
            if paragraph.runs:
                paragraph.runs[0].text = text
            else:
                paragraph.add_run(text)

    for paragraph in document.paragraphs:
        replace_in_paragraph(paragraph)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    replace_in_paragraph(paragraph)

    output = io.BytesIO()
    document.save(output)
    filled = {field.key for field in analysis.fields if field.key in values}
    missing = [field.key for field in analysis.fields if field.key not in values]
    final = TemplateAnalysis(
        filename=filename,
        format=analysis.format,
        fields=[TemplateField(field.key, field.label, field.locator, field.required, values.get(field.key)) for field in analysis.fields],
        missing_fields=sorted(set(missing)),
        table_count=analysis.table_count,
        paragraph_count=analysis.paragraph_count,
    )
    return output.getvalue(), final


def edit_pdf(
    filename: str,
    content: bytes,
    field_values: dict[str, str],
    *,
    signature_png: bytes | None = None,
    signature_page: int | None = None,
    signature_rect: tuple[float, float, float, float] | None = None,
) -> PDFEditResult:
    if len(content) > MAX_TEMPLATE_BYTES:
        raise ValueError("The PDF exceeds the supported size limit")
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except pymupdf.FileDataError as exc:
        raise ValueError("The PDF is damaged or invalid") from exc
    if document.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported")

    fields_found: list[str] = []
    fields_filled: list[str] = []
    missing_fields: list[str] = []
    for page in document:
        for widget in page.widgets() or []:
            name = widget.field_name or ""
            if name:
                fields_found.append(name)
                if name in field_values:
                    widget.field_value = field_values[name]
                    widget.field_flags = widget.field_flags
                    widget.update()
                    fields_filled.append(name)
    for name in field_values:
        if name not in fields_found:
            missing_fields.append(name)

    signature_placed = False
    if signature_png is not None:
        if signature_page is None or signature_rect is None:
            raise ValueError("Signature page and placement coordinates are required")
        if not 1 <= signature_page <= len(document):
            raise ValueError("The signature page is outside the PDF")
        page = document.load_page(signature_page - 1)
        rect = pymupdf.Rect(*signature_rect)
        if rect.width <= 0 or rect.height <= 0 or not page.rect.contains(rect):
            raise ValueError("The signature placement rectangle is outside the page")
        page.insert_image(rect, stream=signature_png, keep_proportion=True, overlay=True)
        signature_placed = True

    output = document.tobytes(use_objstms=True, garbage=4, deflate=True)
    page_count = len(document)
    document.close()
    return PDFEditResult(
        content=output,
        page_count=page_count,
        fields_found=sorted(set(fields_found)),
        fields_filled=sorted(set(fields_filled)),
        missing_fields=sorted(set(missing_fields)),
        signature_placed=signature_placed,
    )
