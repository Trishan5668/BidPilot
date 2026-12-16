import hashlib
import re
from dataclasses import dataclass

import pymupdf

MAX_PDF_FILE_BYTES = 25 * 1024 * 1024
MAX_PDF_TOTAL_BYTES = 100 * 1024 * 1024
MAX_PDF_FILES = 10
MAX_PDF_PAGES_PER_FILE = 500
MAX_MERGED_PAGES = 1_000
MAX_MERGED_OUTPUT_BYTES = 200 * 1024 * 1024


class PDFMergeError(ValueError):
    pass


@dataclass(frozen=True)
class PDFMergeSource:
    filename: str
    content: bytes
    page_ranges: str = ""
    rotations: dict[int, int] | None = None


@dataclass(frozen=True)
class PDFInspection:
    page_count: int
    size_bytes: int
    interactive_field_count: int
    signature_field_count: int


@dataclass(frozen=True)
class PDFMergeResult:
    content: bytes
    page_count: int
    source_pages: list[dict[str, object]]
    warnings: list[str]


def _safe_filename(filename: str) -> str:
    return filename.replace("\\", "/").rsplit("/", 1)[-1] or "unnamed.pdf"


def _open_pdf(content: bytes, filename: str) -> pymupdf.Document:
    safe_filename = _safe_filename(filename)
    if not safe_filename.lower().endswith(".pdf"):
        raise PDFMergeError(f"{safe_filename}: only PDF files are supported.")
    if not content:
        raise PDFMergeError(f"{safe_filename}: the file is empty.")
    if len(content) > MAX_PDF_FILE_BYTES:
        raise PDFMergeError(f"{safe_filename}: the PDF exceeds the 25 MiB limit.")
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError) as exc:
        raise PDFMergeError(f"{safe_filename}: the PDF is corrupted or unsupported.") from exc
    if not document.is_pdf:
        document.close()
        raise PDFMergeError(f"{safe_filename}: the uploaded file is not a PDF.")
    if document.needs_pass or document.is_encrypted:
        document.close()
        raise PDFMergeError(f"{safe_filename}: password-protected PDFs are not supported.")
    if not len(document):
        document.close()
        raise PDFMergeError(f"{safe_filename}: the PDF contains no pages.")
    if len(document) > MAX_PDF_PAGES_PER_FILE:
        document.close()
        raise PDFMergeError(f"{safe_filename}: the PDF exceeds the 500-page limit.")
    return document


def inspect_pdf(content: bytes, filename: str) -> PDFInspection:
    document = _open_pdf(content, filename)
    try:
        interactive_fields = 0
        signature_fields = 0
        for page in document:
            widgets = page.widgets()
            if widgets is None:
                continue
            for widget in widgets:
                interactive_fields += 1
                field_type = str(getattr(widget, "field_type_string", "")).casefold()
                if "signature" in field_type:
                    signature_fields += 1
        return PDFInspection(
            page_count=len(document),
            size_bytes=len(content),
            interactive_field_count=interactive_fields,
            signature_field_count=signature_fields,
        )
    finally:
        document.close()


def _parse_page_ranges(value: str, page_count: int, filename: str) -> list[int]:
    normalized = value.strip()
    if not normalized or normalized.casefold() == "all":
        return list(range(page_count))
    selected: list[int] = []
    seen: set[int] = set()
    for token in normalized.split(","):
        part = token.strip()
        if not part:
            raise PDFMergeError(
                f"{_safe_filename(filename)}: page ranges must use values such as 1-3,5."
            )
        if re.fullmatch(r"\d+", part):
            start = end = int(part)
        else:
            match = re.fullmatch(r"(\d+)\s*-\s*(\d+)", part)
            if match is None:
                raise PDFMergeError(
                    f"{_safe_filename(filename)}: page ranges must use values such as 1-3,5."
                )
            start, end = (int(value) for value in match.groups())
        if start < 1 or end < start or end > page_count:
            raise PDFMergeError(
                f"{_safe_filename(filename)}: page range '{part}' is outside "
                f"the available 1-{page_count} pages."
            )
        for page_number in range(start, end + 1):
            if page_number in seen:
                raise PDFMergeError(
                    f"{_safe_filename(filename)}: page {page_number} is selected more than once."
                )
            selected.append(page_number - 1)
            seen.add(page_number)
    return selected


def merge_pdf_documents(sources: list[PDFMergeSource]) -> PDFMergeResult:
    if not 2 <= len(sources) <= MAX_PDF_FILES:
        raise PDFMergeError("Select between 2 and 10 PDF files to merge.")
    if sum(len(source.content) for source in sources) > MAX_PDF_TOTAL_BYTES:
        raise PDFMergeError("The combined source PDFs exceed the 100 MiB total limit.")

    hashes: set[str] = set()
    for source in sources:
        content_hash = hashlib.sha256(source.content).hexdigest()
        if content_hash in hashes:
            raise PDFMergeError(
                f"{_safe_filename(source.filename)}: this is a duplicate of another selected PDF."
            )
        hashes.add(content_hash)

    merged = pymupdf.open()
    total_pages = 0
    source_page_details: list[dict[str, object]] = []
    has_interactive_fields = False
    try:
        for source in sources:
            source_document = _open_pdf(source.content, source.filename)
            try:
                selected_pages = _parse_page_ranges(
                    source.page_ranges,
                    len(source_document),
                    source.filename,
                )
                if not selected_pages:
                    raise PDFMergeError(
                        f"{_safe_filename(source.filename)}: select at least one page."
                    )
                rotations = source.rotations or {}
                if any(
                    page < 1
                    or page > len(source_document)
                    or rotation not in {0, 90, 180, 270}
                    for page, rotation in rotations.items()
                ):
                    raise PDFMergeError(
                        f"{_safe_filename(source.filename)}: page rotations must use "
                        "an existing page and 0, 90, 180, or 270 degrees."
                    )
                selected_page_numbers = {index + 1 for index in selected_pages}
                if any(page not in selected_page_numbers for page in rotations):
                    raise PDFMergeError(
                        f"{_safe_filename(source.filename)}: rotation is set for a page "
                        "that is not included in its page ranges."
                    )
                total_pages += len(selected_pages)
                if total_pages > MAX_MERGED_PAGES:
                    raise PDFMergeError(
                        "The merged PDF would exceed the 1,000-page limit."
                    )
                fields = 0
                for page_index in selected_pages:
                    widgets = source_document.load_page(page_index).widgets()
                    if widgets is not None:
                        fields += sum(1 for _ in widgets)
                has_interactive_fields = has_interactive_fields or fields > 0
                for page_index in selected_pages:
                    merged.insert_pdf(
                        source_document,
                        from_page=page_index,
                        to_page=page_index,
                        links=1,
                        annots=1,
                    )
                    rotation = rotations.get(page_index + 1, 0)
                    if rotation:
                        added_page = merged.load_page(len(merged) - 1)
                        added_page.set_rotation((added_page.rotation + rotation) % 360)
                source_page_details.append(
                    {
                        "filename": _safe_filename(source.filename),
                        "selected_pages": [page + 1 for page in selected_pages],
                    }
                )
            finally:
                source_document.close()

        if not total_pages:
            raise PDFMergeError("The merge plan did not select any pages.")
        output = merged.tobytes(garbage=4, deflate=True)
    finally:
        merged.close()

    if len(output) > MAX_MERGED_OUTPUT_BYTES:
        raise PDFMergeError("The merged PDF exceeds the 200 MiB output limit.")
    try:
        validation = pymupdf.open(stream=output, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError) as exc:
        raise PDFMergeError("The generated PDF could not be reopened for validation.") from exc
    try:
        if not validation.is_pdf or len(validation) != total_pages:
            raise PDFMergeError("The generated PDF did not pass page-count validation.")
        for page in validation:
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(0.25, 0.25), alpha=False)
            if pixmap.width <= 0 or pixmap.height <= 0:
                raise PDFMergeError("A page in the generated PDF could not be rendered.")
    except PDFMergeError:
        raise
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise PDFMergeError("A page in the generated PDF could not be rendered.") from exc
    finally:
        validation.close()

    warnings = [
        "Merging creates a new file; source digital signatures do not validate the merged PDF."
    ]
    if has_interactive_fields:
        warnings.append(
            "Interactive PDF form fields may no longer be editable in the merged output."
        )
    return PDFMergeResult(
        content=output,
        page_count=total_pages,
        source_pages=source_page_details,
        warnings=warnings,
    )
