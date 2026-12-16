import io
import subprocess
import stat
import warnings
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, BinaryIO

import pymupdf
import pytesseract
from docx import Document as WordDocument
from docx.opc.exceptions import PackageNotFoundError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from PIL import Image, UnidentifiedImageError

from app.core.config import Settings, get_settings


MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200
MAX_EXTRACTED_CHARACTERS = 250_000
MAX_PDF_PAGES = 1_000
MAX_WORKSHEET_ROWS = 2_000
MAX_WORKSHEET_COLUMNS = 100
MAX_XLSX_CELLS = 100_000
MAX_PACKAGE_ENTRIES = 10_000
MAX_EXTRACTED_SEGMENTS = 20_000
MAX_IMAGE_PIXELS = 40_000_000
CHUNK_SIZE = 64 * 1024

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".xlsx",
    ".jpg",
    ".jpeg",
    ".png",
}


class InvalidDocumentContent(ValueError):
    pass


class UploadTooLarge(ValueError):
    pass


class OCRUnavailable(RuntimeError):
    pass


class OCRProcessingError(RuntimeError):
    pass


@dataclass(frozen=True)
class ValidatedUpload:
    filename: str
    content_type: str
    content: bytes


@dataclass(frozen=True)
class ExtractionResult:
    status: str
    method: str
    extracted_text: str
    source_map: list[dict[str, Any]]
    character_count: int


@dataclass(frozen=True)
class OCRPageResult:
    text: str
    confidence: float | None
    word_count: int


def sanitize_filename(filename: str | None) -> str:
    if not filename:
        raise InvalidDocumentContent("A filename is required")
    basename = filename.replace("\\", "/").split("/")[-1]
    basename = "".join(
        character for character in basename if character.isprintable() and character not in "\r\n"
    ).strip()
    if not basename or basename in {".", ".."}:
        raise InvalidDocumentContent("The filename is invalid")
    if len(basename) > 255:
        suffix = PurePosixPath(basename).suffix[:16]
        basename = basename[: 255 - len(suffix)] + suffix
    if PurePosixPath(basename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise InvalidDocumentContent("Supported file types are PDF, DOCX, XLSX, JPG, and PNG")
    return basename


def read_and_validate_upload(
    file_object: BinaryIO,
    filename: str | None,
    max_bytes: int,
) -> ValidatedUpload:
    safe_filename = sanitize_filename(filename)
    parts: list[bytes] = []
    size = 0
    while True:
        chunk = file_object.read(CHUNK_SIZE)
        if not chunk:
            break
        size += len(chunk)
        if size > max_bytes:
            raise UploadTooLarge("The file exceeds the configured upload size limit")
        parts.append(chunk)
    content = b"".join(parts)
    if not content:
        raise InvalidDocumentContent("Empty files cannot be uploaded")
    content_type = validate_content(safe_filename, content)
    return ValidatedUpload(safe_filename, content_type, content)


def validate_content(filename: str, content: bytes) -> str:
    extension = PurePosixPath(filename).suffix.lower()
    if extension == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise InvalidDocumentContent("The file contents do not match a PDF")
        return "application/pdf"
    if extension in {".jpg", ".jpeg", ".png"}:
        expected = "image/png" if extension == ".png" else "image/jpeg"
        _validate_image(content, expected)
        return expected
    if extension in {".docx", ".xlsx"}:
        _validate_office_package(content, extension)
        return (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if extension == ".docx"
            else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    raise InvalidDocumentContent("This file type is not supported")


def _validate_image(content: bytes, expected_type: str) -> None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                if image.format != ("PNG" if expected_type == "image/png" else "JPEG"):
                    raise InvalidDocumentContent("The file contents do not match its extension")
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise InvalidDocumentContent("The image dimensions exceed the supported limit")
                image.verify()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, UnidentifiedImageError, OSError) as exc:
        raise InvalidDocumentContent("The image file is invalid or exceeds safe processing limits") from exc


def _validate_office_package(content: bytes, extension: str) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            if len(names) > MAX_PACKAGE_ENTRIES:
                raise InvalidDocumentContent("The Office document contains too many package entries")
            total_uncompressed = 0
            for entry in archive.infolist():
                path = PurePosixPath(entry.filename)
                mode = entry.external_attr >> 16
                if (
                    path.is_absolute()
                    or "\\" in entry.filename
                    or any(part in {"..", "."} for part in path.parts)
                    or entry.flag_bits & 0x1
                    or stat.S_ISLNK(mode)
                ):
                    raise InvalidDocumentContent("The Office document package is unsafe")
                total_uncompressed += entry.file_size
                if (
                    total_uncompressed > MAX_UNCOMPRESSED_BYTES
                    or (entry.file_size > 0 and entry.compress_size == 0)
                    or (
                        entry.compress_size > 0
                        and entry.file_size / entry.compress_size > MAX_COMPRESSION_RATIO
                    )
                ):
                    raise InvalidDocumentContent("The Office document exceeds safe processing limits")
            required = (
                {"[Content_Types].xml", "word/document.xml"}
                if extension == ".docx"
                else {"[Content_Types].xml", "xl/workbook.xml"}
            )
            if not required.issubset(names):
                raise InvalidDocumentContent("The file contents do not match an Office document")
    except zipfile.BadZipFile as exc:
        raise InvalidDocumentContent("The Office document package is invalid") from exc


def extract_document_text(
    filename: str,
    content: bytes,
    settings: Settings | None = None,
) -> ExtractionResult:
    config = settings or get_settings()
    extension = PurePosixPath(filename).suffix.lower()
    if extension == ".pdf":
        return _extract_pdf(content, config)
    if extension == ".docx":
        return _extract_docx(content)
    if extension == ".xlsx":
        return _extract_xlsx(content)
    if extension in {".jpg", ".jpeg", ".png"} and config.ocr_enabled:
        text = _run_tesseract(content, config)
        return _build_result([("image:1", text)], "tesseract")
    return ExtractionResult(
        status="OCR_REQUIRED",
        method="none",
        extracted_text="",
        source_map=[],
        character_count=0,
    )


def _build_result(
    segments: list[tuple[str, str]],
    method: str,
    *,
    empty_pages: list[int] | None = None,
    ocr_required: bool = False,
    limit_reached: bool = False,
    ocr_confidence: dict[str, float | None] | None = None,
) -> ExtractionResult:
    text_parts: list[str] = []
    source_map: list[dict[str, Any]] = []
    offset = 0
    truncated = False
    for locator, value in segments:
        if not value.strip():
            if locator.startswith("page:"):
                page_number = int(locator.partition(":")[2])
                source_map.append({"page_number": page_number, "start": None, "end": None})
            continue
        separator = "\n\n" if text_parts else ""
        prefix = f"{separator}[{locator}]\n"
        remaining = MAX_EXTRACTED_CHARACTERS - offset - len(prefix)
        if remaining <= 0:
            truncated = True
            break
        bounded_value = value[:remaining]
        start = offset + len(prefix)
        end = start + len(bounded_value)
        text_parts.extend((prefix, bounded_value))
        source: dict[str, Any] = {"locator": locator, "start": start, "end": end}
        if locator.startswith("page:"):
            source["page_number"] = int(locator.partition(":")[2])
            if ocr_confidence and locator in ocr_confidence:
                source["ocr_confidence"] = ocr_confidence[locator]
        source_map.append(source)
        offset = end
        if len(bounded_value) < len(value):
            truncated = True
            break
    text = "".join(text_parts)
    if truncated or limit_reached:
        status = "LIMIT_REACHED"
    elif (empty_pages or ocr_required) and text:
        status = "PARTIAL_OCR_REQUIRED"
    elif empty_pages or ocr_required:
        status = "OCR_REQUIRED"
    elif not text:
        status = "NO_TEXT"
    else:
        status = "READY"
    return ExtractionResult(
        status=status,
        method=method,
        extracted_text=text,
        source_map=source_map,
        character_count=len(text),
    )


def _extract_pdf(content: bytes, settings: Settings) -> ExtractionResult:
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except pymupdf.FileDataError as exc:
        raise InvalidDocumentContent("The PDF file is damaged or invalid") from exc
    with document:
        if document.is_encrypted:
            raise InvalidDocumentContent("Password-protected PDFs are not supported")
        if len(document) > MAX_PDF_PAGES:
            return ExtractionResult("LIMIT_REACHED", "pymupdf", "", [], 0)
        segments: list[tuple[str, str]] = []
        empty_pages: list[int] = []
        ocr_pages = 0
        limit_reached = False
        ocr_confidence: dict[str, float | None] = {}
        for index in range(len(document)):
            page = document.load_page(index)
            page_text = page.get_text("text")
            if not isinstance(page_text, str):
                raise InvalidDocumentContent("The PDF text layer is invalid")
            text = page_text.strip()
            locator = f"page:{index + 1}"
            if text:
                segments.append((locator, text))
                continue
            if not page.get_images():
                segments.append((locator, text))
                continue
            if not settings.ocr_enabled:
                empty_pages.append(index + 1)
                segments.append((locator, text))
                continue
            if ocr_pages >= settings.ocr_max_pages:
                limit_reached = True
                empty_pages.append(index + 1)
                segments.append((locator, text))
                continue
            scale = settings.ocr_dpi / 72
            if page.rect.width * page.rect.height * scale * scale > MAX_IMAGE_PIXELS:
                limit_reached = True
                segments.append((locator, text))
                continue
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            ocr_result = _run_tesseract_details(pixmap.tobytes("png"), settings)
            segments.append((locator, ocr_result.text))
            ocr_confidence[locator] = ocr_result.confidence
            ocr_pages += 1
    return _build_result(
        segments,
        "pymupdf+tesseract" if ocr_pages else "pymupdf",
        empty_pages=empty_pages,
        ocr_required=bool(empty_pages),
        limit_reached=limit_reached,
        ocr_confidence=ocr_confidence,
    )


def _run_tesseract(image_bytes: bytes, settings: Settings) -> str:
    if not settings.ocr_enabled:
        raise OCRUnavailable("OCR is disabled")
    command = [
        settings.ocr_tesseract_command,
        "stdin",
        "stdout",
        "-l",
        settings.ocr_languages,
        "--psm",
        "6",
    ]
    try:
        result = subprocess.run(
            command,
            input=image_bytes,
            capture_output=True,
            timeout=settings.ocr_timeout_seconds,
            check=False,
        )
    except FileNotFoundError as exc:
        raise OCRUnavailable("Tesseract is not installed or configured") from exc
    except subprocess.TimeoutExpired as exc:
        raise OCRProcessingError("OCR exceeded the configured processing time limit") from exc
    except OSError as exc:
        raise OCRUnavailable("Tesseract could not be started") from exc
    if result.returncode != 0:
        raise OCRProcessingError("Tesseract could not process the uploaded image")
    try:
        return result.stdout.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError as exc:
        raise OCRProcessingError("Tesseract returned invalid text") from exc


def _run_tesseract_details(image_bytes: bytes, settings: Settings) -> OCRPageResult:
    text = _run_tesseract(image_bytes, settings)
    try:
        pytesseract.pytesseract.tesseract_cmd = settings.ocr_tesseract_command
        with Image.open(io.BytesIO(image_bytes)) as image:
            data = pytesseract.image_to_data(
                image,
                lang=settings.ocr_languages,
                config="--psm 6",
                output_type=pytesseract.Output.DICT,
                timeout=settings.ocr_timeout_seconds,
            )
        confidences = [
            float(value)
            for value in data.get("conf", [])
            if str(value).strip() and float(value) >= 0
        ]
        word_count = sum(
            1
            for value in data.get("text", [])
            if isinstance(value, str) and value.strip()
        )
        confidence = (
            round(sum(confidences) / len(confidences) / 100, 4)
            if confidences
            else None
        )
        return OCRPageResult(text=text, confidence=confidence, word_count=word_count)
    except (FileNotFoundError, subprocess.TimeoutExpired, pytesseract.TesseractError, OSError):
        return OCRPageResult(text=text, confidence=None, word_count=len(text.split()))


def _extract_docx(content: bytes) -> ExtractionResult:
    try:
        document = WordDocument(io.BytesIO(content))
    except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise InvalidDocumentContent("The DOCX file is damaged or invalid") from exc
    segments: list[tuple[str, str]] = []
    limit_reached = False
    for index, paragraph in enumerate(document.paragraphs, start=1):
        if paragraph.text.strip():
            segments.append((f"paragraph:{index}", paragraph.text.strip()))
            if len(segments) >= MAX_EXTRACTED_SEGMENTS:
                limit_reached = True
                break
    for table_index, table in enumerate(document.tables, start=1):
        if limit_reached:
            break
        for row_index, row in enumerate(table.rows, start=1):
            values = [cell.text.strip() for cell in row.cells]
            row_text = " | ".join(value for value in values if value)
            if row_text:
                segments.append((f"table:{table_index}:row:{row_index}", row_text))
                if len(segments) >= MAX_EXTRACTED_SEGMENTS:
                    limit_reached = True
                    break
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        has_embedded_images = any(
            name.startswith("word/media/") for name in archive.namelist()
        )
    return _build_result(
        segments,
        "python-docx",
        ocr_required=has_embedded_images or bool(document.inline_shapes),
        limit_reached=limit_reached,
    )


def _extract_xlsx(content: bytes) -> ExtractionResult:
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise InvalidDocumentContent("The XLSX file is damaged or invalid") from exc
    segments: list[tuple[str, str]] = []
    limit_reached = False
    cells_consumed = 0
    try:
        for worksheet in workbook.worksheets:
            if cells_consumed >= MAX_XLSX_CELLS:
                limit_reached = True
                break
            if (
                worksheet.max_row is not None
                and worksheet.max_row > MAX_WORKSHEET_ROWS
            ) or (
                worksheet.max_column is not None
                and worksheet.max_column > MAX_WORKSHEET_COLUMNS
            ):
                limit_reached = True
            max_row = min(worksheet.max_row or MAX_WORKSHEET_ROWS, MAX_WORKSHEET_ROWS)
            max_column = min(
                worksheet.max_column or MAX_WORKSHEET_COLUMNS,
                MAX_WORKSHEET_COLUMNS,
            )
            if worksheet.max_row is None and worksheet.max_column is None:
                continue
            remaining_cells = MAX_XLSX_CELLS - cells_consumed
            columns_to_read = min(max_column, remaining_cells)
            rows_to_read = min(max_row, remaining_cells // columns_to_read)
            if rows_to_read < max_row:
                limit_reached = True
            for row in worksheet.iter_rows(max_row=rows_to_read, max_col=columns_to_read):
                cells_consumed += len(row)
                values = [f"{cell.coordinate}={cell.value}" for cell in row if cell.value is not None]
                if values:
                    segments.append((f"sheet:{worksheet.title}:row:{row[0].row}", " | ".join(values)))
                    if len(segments) >= MAX_EXTRACTED_SEGMENTS:
                        limit_reached = True
                        break
            if len(segments) >= MAX_EXTRACTED_SEGMENTS:
                break
    finally:
        workbook.close()
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        has_embedded_images = any(name.startswith("xl/media/") for name in archive.namelist())
    return _build_result(
        segments,
        "openpyxl",
        ocr_required=has_embedded_images,
        limit_reached=limit_reached,
    )
