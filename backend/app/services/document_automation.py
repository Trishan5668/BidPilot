import io
import re
import zipfile
from dataclasses import dataclass
from typing import Any

import pymupdf
from docx import Document
from docx.oxml.ns import qn

FIELD_PATTERN = re.compile(
    r"(?P<label>[A-Za-z][A-Za-z0-9 /().,'&%-]{2,90}?)\s*:\s*"
    r"(?P<blank>_{2,}|\.{3,}|\[\s*\])"
)
POPULATED_FIELD_PATTERN = re.compile(
    r"(?P<label>[A-Za-z][A-Za-z0-9 /().,'&%-]{2,90}?)\s*:\s*"
    r"(?P<value>[^\r\n\t]{1,250})"
)
PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")
DECLARATION_PATTERN = re.compile(
    r"\b(?:hereby\s+declare|i\s*/?\s*we\s+declare|we\s+declare|"
    r"i\s+hereby\s+certify|we\s+hereby\s+certify|hereby\s+certify|"
    r"undertake\s+that|we\s+confirm\s+that|i\s+confirm\s+that)\b",
    re.IGNORECASE,
)
CONDITIONAL_PATTERN = re.compile(
    r"\b(?:if\s+applicable|where\s+applicable|as\s+applicable|if\s+any|"
    r"where\s+required|as\s+required)\b",
    re.IGNORECASE,
)
OPTIONAL_PATTERN = re.compile(r"\boptional\b", re.IGNORECASE)
MAX_TEMPLATE_BYTES = 25 * 1024 * 1024
MAX_PDF_PAGES = 500
MAX_FIELD_VALUE_LENGTH = 2_000

SEMANTIC_LABELS: tuple[tuple[str, str], ...] = (
    ("name of authorized person", "authorized_signatory"),
    ("authorized person", "authorized_signatory"),
    ("authorized signatory", "authorized_signatory"),
    ("name of signatory", "authorized_signatory"),
    ("bidder name", "company_name"),
    ("name of company", "company_name"),
    ("vendor's name", "company_name"),
    ("company name", "company_name"),
    ("legal name", "company_legal_name"),
    ("registered office", "registered_address"),
    ("complete address", "company_address"),
    ("address", "company_address"),
    ("mobile", "mobile_number"),
    ("contact no", "contact_number"),
    ("email", "email_address"),
    ("e mail", "email_address"),
    ("pan no", "pan"),
    ("pan", "pan"),
    ("gstin registration no", "gstin"),
    ("gstin", "gstin"),
    ("corporate identification no", "cin"),
    ("cin", "cin"),
    ("vendor code", "vendor_code"),
    ("sap vendor code", "vendor_code"),
    ("offer reference no", "offer_reference"),
    ("offer reference", "offer_reference"),
    ("gem bid number", "tender_number"),
    ("gem bid no", "tender_number"),
    ("tender no", "tender_number"),
    ("tender number", "tender_number"),
    ("date", "date"),
    ("place", "place"),
    ("designation", "designation"),
    ("remarks", "remarks"),
    ("deviation proposed", "deviation"),
)


@dataclass(frozen=True)
class TemplateField:
    key: str
    label: str
    locator: str
    required: bool
    field_type: str = "mandatory"
    semantic_key: str | None = None
    prepopulated: bool = False
    value: str | None = None
    requires_human_confirmation: bool = False
    review_excerpt: str | None = None


@dataclass(frozen=True)
class TemplateAnalysis:
    filename: str
    format: str
    fields: list[TemplateField]
    missing_fields: list[str]
    table_count: int
    paragraph_count: int
    prepopulated_fields: list[str]
    declarations_requiring_confirmation: list[str]


@dataclass(frozen=True)
class FieldValue:
    value: str
    source_kind: str
    source_label: str
    explicitly_confirmed: bool = False


@dataclass(frozen=True)
class PDFFieldPlacement:
    key: str
    page_number: int
    rectangle: tuple[float, float, float, float]
    value: str


@dataclass(frozen=True)
class PDFEditResult:
    content: bytes
    page_count: int
    fields_found: list[str]
    fields_filled: list[str]
    missing_fields: list[str]
    signature_placed: bool
    signature_page: int | None
    signature_rectangle: tuple[float, float, float, float] | None
    rendered_page_count: int


@dataclass(frozen=True)
class _Occurrence:
    field: TemplateField
    paragraph: Any | None = None
    start: int | None = None
    end: int | None = None
    cell: Any | None = None
    sample_text: str | None = None


def _normalized_label(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def _semantic_key(label: str) -> str | None:
    normalized = _normalized_label(label)
    if "gstin" in normalized:
        if "invoice" in normalized:
            return "gstin_invoice"
        if "suppl" in normalized or "goods will be supplied" in normalized:
            return "gstin_supply"
        if "order" in normalized or "consignee" in normalized:
            return "gstin_order"
        return "gstin"
    for phrase, key in SEMANTIC_LABELS:
        if phrase in normalized:
            return key
    return None


def _field_type(label_or_context: str) -> tuple[str, bool, bool]:
    if DECLARATION_PATTERN.search(label_or_context):
        return "declaration", True, True
    if OPTIONAL_PATTERN.search(label_or_context):
        return "optional", False, False
    if CONDITIONAL_PATTERN.search(label_or_context):
        return "conditional", True, False
    return "mandatory", True, False


def _slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:100] or "field"


def _field(
    key: str,
    label: str,
    locator: str,
    context: str,
    *,
    prepopulated: bool = False,
) -> TemplateField:
    field_type, required, confirmation = _field_type(context)
    return TemplateField(
        key=key,
        label=label,
        locator=locator,
        required=required,
        field_type=field_type,
        semantic_key=_semantic_key(label),
        prepopulated=prepopulated,
        requires_human_confirmation=confirmation,
        review_excerpt=context[:500] if confirmation else None,
    )


def _story_roots(document: Any) -> list[tuple[str, Any]]:
    roots: list[tuple[str, Any]] = [("body", document.element)]
    seen = {str(document.part.partname)}
    for section_index, section in enumerate(document.sections, start=1):
        for variant in (
            ("header", section.header),
            ("first_header", section.first_page_header),
            ("even_header", section.even_page_header),
            ("footer", section.footer),
            ("first_footer", section.first_page_footer),
            ("even_footer", section.even_page_footer),
        ):
            name, story = variant
            element = story._element
            part_name = str(story.part.partname)
            if part_name not in seen:
                roots.append((f"section:{section_index}:{name}", element))
                seen.add(part_name)
    return roots


def _paragraph_text_nodes(paragraph: Any) -> tuple[list[Any], str]:
    nodes = list(paragraph.iter(qn("w:t")))
    return nodes, "".join(node.text or "" for node in nodes)


def _page_widgets(page: Any) -> list[pymupdf.Widget]:
    widgets = page.widgets()
    if widgets is None:
        return []
    return [
        widget
        for widget in widgets
        if isinstance(widget, pymupdf.Widget)
    ]


def _table_targets(roots: list[tuple[str, Any]]) -> tuple[list[_Occurrence], int]:
    fields: list[_Occurrence] = []
    table_count = 0
    for story_name, root in roots:
        for table in root.iter(qn("w:tbl")):
            table_count += 1
            for row_number, row in enumerate(table.iter(qn("w:tr")), start=1):
                cells = row.findall(qn("w:tc"))
                for cell_number in range(1, len(cells)):
                    label = "".join(
                        node.text or "" for node in cells[cell_number - 1].iter(qn("w:t"))
                    ).strip()
                    if len(label) < 3 or label.isdigit():
                        continue
                    semantic = _semantic_key(label)
                    if semantic is None and not (
                        ":" in label
                        or any(
                            word in label.lower()
                            for word in ("name", "address", "date", "code")
                        )
                    ):
                        continue
                    cell = cells[cell_number]
                    cell_text = "".join(node.text or "" for node in cell.iter(qn("w:t"))).strip()
                    if not semantic and cell_text:
                        continue
                    key = semantic or _slug(label.rstrip(":"))
                    locator = (
                        f"{story_name}:table:{table_count}:row:{row_number}:"
                        f"cell:{cell_number + 1}"
                    )
                    paragraph = next(iter(cell.iter(qn("w:p"))), None)
                    _, paragraph_text = (
                        _paragraph_text_nodes(paragraph) if paragraph is not None else ([], "")
                    )
                    span: tuple[int, int] | None = None
                    placeholder = PLACEHOLDER_PATTERN.search(paragraph_text)
                    blank = re.fullmatch(r"\s*(?:_{2,}|\.{3,}|\[\s*\])\s*", paragraph_text)
                    if placeholder:
                        span = (placeholder.start(), placeholder.end())
                    elif blank:
                        visible_blank = paragraph_text.strip()
                        start = paragraph_text.find(visible_blank)
                        span = (start, start + len(visible_blank))
                    field = _field(
                        key,
                        label.rstrip(":"),
                        locator,
                        f"{label} {cell_text}",
                        prepopulated=bool(cell_text and not PLACEHOLDER_PATTERN.search(cell_text)),
                    )
                    fields.append(
                        _Occurrence(
                            field,
                            paragraph=paragraph,
                            start=span[0] if span else None,
                            end=span[1] if span else None,
                            cell=cell,
                            sample_text=cell_text if field.prepopulated else None,
                        )
                    )
    return fields, table_count


def _paragraph_targets(roots: list[tuple[str, Any]]) -> tuple[list[_Occurrence], int]:
    fields: list[_Occurrence] = []
    paragraph_count = 0
    for story_name, root in roots:
        for paragraph_number, paragraph in enumerate(root.iter(qn("w:p")), start=1):
            paragraph_count += 1
            nodes, text = _paragraph_text_nodes(paragraph)
            if not nodes or not text.strip():
                continue
            locator = f"{story_name}:paragraph:{paragraph_number}"
            if DECLARATION_PATTERN.search(text):
                key = f"declaration_{_slug(story_name)}_{paragraph_number}"
                fields.append(
                    _Occurrence(
                        _field(key, "Declaration statement", locator, text),
                        paragraph=paragraph,
                    )
                )
            for match in PLACEHOLDER_PATTERN.finditer(text):
                key = _slug(match.group(1))
                fields.append(
                    _Occurrence(
                        _field(key, match.group(1).replace("_", " "), locator, text),
                        paragraph=paragraph,
                        start=match.start(),
                        end=match.end(),
                    )
                )
            for match in FIELD_PATTERN.finditer(text):
                label = match.group("label").strip(" .")
                key = _semantic_key(label) or _slug(label)
                fields.append(
                    _Occurrence(
                        _field(key, label, locator, text),
                        paragraph=paragraph,
                        start=match.start("blank"),
                        end=match.end("blank"),
                    )
                )
            for match in POPULATED_FIELD_PATTERN.finditer(text):
                label = match.group("label").strip(" .")
                semantic = _semantic_key(label)
                value = match.group("value").strip()
                if semantic is None or not value:
                    continue
                fields.append(
                    _Occurrence(
                        _field(
                            semantic,
                            label,
                            locator,
                            text,
                            prepopulated=True,
                        ),
                        paragraph=paragraph,
                        start=match.start("value"),
                        end=match.end("value"),
                        sample_text=value,
                    )
                )
    return fields, paragraph_count


def _analyze(
    content: bytes,
    filename: str,
) -> tuple[TemplateAnalysis, list[_Occurrence], list[tuple[str, Any]], Any]:
    if len(content) > MAX_TEMPLATE_BYTES:
        raise ValueError("The template exceeds the supported size limit")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if "word/document.xml" not in archive.namelist():
                raise ValueError("The file is not a valid DOCX template")
        document = Document(io.BytesIO(content))
    except (zipfile.BadZipFile, KeyError, OSError, ValueError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith("The file is"):
            raise
        raise ValueError("The DOCX template is damaged or invalid") from exc

    roots = _story_roots(document)
    paragraph_fields, paragraph_count = _paragraph_targets(roots)
    table_fields, table_count = _table_targets(roots)
    all_occurrences = paragraph_fields + table_fields
    unique: dict[tuple[str, str], _Occurrence] = {}
    for occurrence in all_occurrences:
        unique.setdefault((occurrence.field.key, occurrence.field.locator), occurrence)
    occurrences = list(unique.values())
    fields = [occurrence.field for occurrence in occurrences]
    declarations = sorted(
        field.key for field in fields if field.requires_human_confirmation
    )
    prepopulated = sorted(field.key for field in fields if field.prepopulated)
    missing = sorted(
        field.key
        for field in fields
        if field.required and not field.prepopulated and field.field_type != "declaration"
    )
    analysis = TemplateAnalysis(
        filename=filename,
        format="docx",
        fields=fields,
        missing_fields=missing,
        table_count=table_count,
        paragraph_count=paragraph_count,
        prepopulated_fields=prepopulated,
        declarations_requiring_confirmation=declarations,
    )
    return analysis, occurrences, roots, document


def analyze_docx_template(filename: str, content: bytes) -> TemplateAnalysis:
    return _analyze(content, filename)[0]


def _replace_span(nodes: list[Any], start: int, end: int, replacement: str) -> None:
    if start < 0 or end < start:
        raise ValueError("Invalid document field position")
    offset = 0
    affected: list[tuple[Any, int, int, str]] = []
    for node in nodes:
        text = node.text or ""
        node_start, node_end = offset, offset + len(text)
        if node_end > start and node_start < end:
            affected.append(
                (node, max(0, start - node_start), min(len(text), end - node_start), text)
            )
        offset = node_end
    if start == end:
        for node in nodes:
            text = node.text or ""
            if offset - len(text) <= start <= offset:
                relative = start - (offset - len(text))
                node.text = text[:relative] + replacement + text[relative:]
                return
            offset += 0
        if nodes:
            nodes[-1].text = (nodes[-1].text or "") + replacement
        return
    if not affected:
        return
    for index, (node, local_start, local_end, text) in enumerate(affected):
        before = text[:local_start]
        after = text[local_end:]
        node.text = before + (replacement if index == 0 else "") + after
        if node.text.startswith(" ") or node.text.endswith(" "):
            node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def _replace_paragraph_fields(
    paragraph: Any,
    occurrences: list[_Occurrence],
    values: dict[str, FieldValue],
    confirmed_declarations: set[str],
) -> set[str]:
    nodes, _ = _paragraph_text_nodes(paragraph)
    if not nodes:
        return set()
    replacements: list[tuple[int, int, str, str]] = []
    filled: set[str] = set()
    paragraph_declarations = {
        occurrence.field.key
        for occurrence in occurrences
        if occurrence.paragraph is paragraph and occurrence.field.key.startswith("declaration_")
    }
    for occurrence in occurrences:
        field = occurrence.field
        if occurrence.cell is not None or occurrence.paragraph is not paragraph:
            continue
        if field.key.startswith("declaration_"):
            continue
        value = values.get(field.key)
        if value is None:
            continue
        if value.source_kind not in {"verified_company_fact", "human_confirmed"}:
            continue
        if value.source_kind == "human_confirmed" and not value.explicitly_confirmed:
            continue
        if (
            (field.requires_human_confirmation or paragraph_declarations)
            and not paragraph_declarations.issubset(confirmed_declarations)
        ):
            continue
        if occurrence.start is None or occurrence.end is None:
            continue
        if len(value.value) > MAX_FIELD_VALUE_LENGTH:
            raise ValueError(f"Value for {field.key} exceeds the supported length")
        replacements.append((occurrence.start, occurrence.end, value.value, field.key))
    for start, end, replacement, key in sorted(replacements, reverse=True):
        _replace_span(nodes, start, end, replacement)
        filled.add(key)
    return filled


def _replace_sample_text(
    roots: list[tuple[str, Any]],
    substitutions: dict[str, str],
) -> None:
    ordered = sorted(substitutions.items(), key=lambda item: len(item[0]), reverse=True)
    for _, root in roots:
        for paragraph in root.iter(qn("w:p")):
            nodes, text = _paragraph_text_nodes(paragraph)
            matches: list[tuple[int, int, str]] = []
            for sample_text, replacement in ordered:
                if not sample_text or sample_text.casefold() == replacement.casefold():
                    continue
                for match in re.finditer(re.escape(sample_text), text, flags=re.IGNORECASE):
                    matches.append((match.start(), match.end(), replacement))
            for start, end, replacement in sorted(matches, reverse=True):
                _replace_span(nodes, start, end, replacement)


def fill_docx_template(
    filename: str,
    content: bytes,
    values: dict[str, FieldValue],
    *,
    confirmed_declarations: set[str] | None = None,
    clear_prepopulated: set[str] | None = None,
) -> tuple[bytes, TemplateAnalysis]:
    analysis, occurrences, roots, document = _analyze(content, filename)
    confirmations = confirmed_declarations or set()
    cleared = clear_prepopulated or set()
    known_keys = {field.key for field in analysis.fields}
    unknown_confirmations = confirmations - set(analysis.declarations_requiring_confirmation)
    unknown_clears = cleared - known_keys
    if unknown_confirmations or unknown_clears:
        raise ValueError("Unknown declaration confirmation or pre-populated field key")
    if cleared & values.keys():
        raise ValueError("A field cannot be both populated and explicitly cleared")
    required_declarations = set(analysis.declarations_requiring_confirmation)
    unconfirmed = required_declarations - confirmations
    if unconfirmed:
        raise ValueError(
            "Legal declarations require explicit human confirmation: "
            + ", ".join(sorted(unconfirmed))
        )

    unresolved_prepopulated = {
        field.key
        for field in analysis.fields
        if field.prepopulated and field.key not in values and field.key not in cleared
    }
    if unresolved_prepopulated:
        raise ValueError(
            "Pre-populated example fields must be replaced with sourced values "
            "or explicitly cleared: "
            + ", ".join(sorted(unresolved_prepopulated))
        )

    filled: set[str] = set()
    for _, root in roots:
        for paragraph in root.iter(qn("w:p")):
            filled.update(
                _replace_paragraph_fields(
                    paragraph,
                    occurrences,
                    values,
                    confirmations,
                )
            )

    substitutions: dict[str, str] = {}
    for occurrence in occurrences:
        field = occurrence.field
        if occurrence.cell is None:
            continue
        value = values.get(field.key)
        if field.key in cleared and value is None:
            if occurrence.sample_text:
                substitutions[occurrence.sample_text] = ""
            for node in occurrence.cell.iter(qn("w:t")):
                node.text = ""
            continue
        if value is None or value.source_kind not in {"verified_company_fact", "human_confirmed"}:
            continue
        if occurrence.sample_text and value.explicitly_confirmed:
            substitutions[occurrence.sample_text] = value.value
        if value.source_kind == "human_confirmed" and not value.explicitly_confirmed:
            continue
        if field.requires_human_confirmation and field.key not in confirmations:
            continue
        paragraphs = list(occurrence.cell.iter(qn("w:p")))
        if not paragraphs:
            continue
        paragraph = paragraphs[0]
        nodes, text = _paragraph_text_nodes(paragraph)
        if field.prepopulated:
            if not value.explicitly_confirmed:
                continue
            if nodes:
                _replace_span(nodes, 0, len(text), value.value)
            else:
                from docx.oxml import OxmlElement

                run = OxmlElement("w:r")
                text_node = OxmlElement("w:t")
                text_node.text = value.value
                run.append(text_node)
                paragraph.append(run)
        elif text.strip():
            if occurrence.start is not None and occurrence.end is not None:
                _replace_span(
                    _paragraph_text_nodes(paragraph)[0],
                    occurrence.start,
                    occurrence.end,
                    value.value,
                )
            else:
                continue
        else:
            from docx.oxml import OxmlElement

            run = OxmlElement("w:r")
            text_node = OxmlElement("w:t")
            text_node.text = value.value
            run.append(text_node)
            paragraph.append(run)
        filled.add(field.key)

    _replace_sample_text(roots, substitutions)
    output = io.BytesIO()
    document.save(output)
    final_fields = [
        TemplateField(
            key=field.key,
            label=field.label,
            locator=field.locator,
            required=field.required,
            field_type=field.field_type,
            semantic_key=field.semantic_key,
            prepopulated=field.prepopulated and field.key not in cleared,
            value=values[field.key].value if field.key in values else None,
            requires_human_confirmation=field.requires_human_confirmation,
            review_excerpt=field.review_excerpt,
        )
        for field in analysis.fields
    ]
    final_analysis = TemplateAnalysis(
        filename=filename,
        format=analysis.format,
        fields=final_fields,
        missing_fields=sorted(
            field.key
            for field in analysis.fields
            if field.required
            and field.field_type != "declaration"
            and field.key not in filled
            and field.key not in cleared
        ),
        table_count=analysis.table_count,
        paragraph_count=analysis.paragraph_count,
        prepopulated_fields=sorted(unresolved_prepopulated),
        declarations_requiring_confirmation=sorted(unconfirmed),
    )
    return output.getvalue(), final_analysis


def render_pdf_page(
    content: bytes,
    page_number: int,
    *,
    dpi: int = 120,
) -> tuple[bytes, int, list[dict[str, Any]], tuple[float, float]]:
    if len(content) > MAX_TEMPLATE_BYTES:
        raise ValueError("The PDF exceeds the supported size limit")
    if not 1 <= dpi <= 300:
        raise ValueError("Preview DPI must be between 1 and 300")
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except pymupdf.FileDataError as exc:
        raise ValueError("The PDF is damaged or invalid") from exc
    if document.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported")
    if len(document) > MAX_PDF_PAGES:
        raise ValueError("The PDF exceeds the supported page limit")
    if not 1 <= page_number <= len(document):
        raise ValueError("The requested page is outside the PDF")
    page = document.load_page(page_number - 1)
    page_size = (float(page.rect.width), float(page.rect.height))
    widgets: list[dict[str, Any]] = []
    for widget in _page_widgets(page):
        rectangle = getattr(widget, "rect", None)
        if rectangle is None:
            continue
        widgets.append(
            {
                "name": getattr(widget, "field_name", None),
                "type": int(getattr(widget, "field_type", 0)),
                "rectangle": [
                    round(rectangle.x0, 2),
                    round(rectangle.y0, 2),
                    round(rectangle.x1, 2),
                    round(rectangle.y1, 2),
                ],
            }
        )
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72), alpha=False)
    png = pixmap.tobytes("png")
    page_count = len(document)
    document.close()
    return png, page_count, widgets, page_size


def edit_pdf(
    content: bytes,
    field_values: dict[str, str],
    *,
    placements: list[PDFFieldPlacement] | None = None,
    signature_png: bytes | None = None,
    signature_page: int | None = None,
    signature_rect: tuple[float, float, float, float] | None = None,
    signature_authorized: bool = False,
) -> PDFEditResult:
    if len(content) > MAX_TEMPLATE_BYTES:
        raise ValueError("The PDF exceeds the supported size limit")
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except pymupdf.FileDataError as exc:
        raise ValueError("The PDF is damaged or invalid") from exc
    if document.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported")
    if len(document) > MAX_PDF_PAGES:
        raise ValueError("The PDF exceeds the supported page limit")

    fields_found: list[str] = []
    fields_filled: list[str] = []
    missing_fields: list[str] = []
    for page in document:
        for widget in _page_widgets(page):
            name = str(getattr(widget, "field_name", "") or "")
            if not name:
                continue
            fields_found.append(name)
            if name in field_values:
                setattr(widget, "field_value", field_values[name])
                widget.update()
                fields_filled.append(name)
    missing_fields.extend(name for name in field_values if name not in fields_found)

    for placement in placements or []:
        if not 1 <= placement.page_number <= len(document):
            raise ValueError(f"Placement page for {placement.key} is outside the PDF")
        if len(placement.value) > MAX_FIELD_VALUE_LENGTH:
            raise ValueError(f"Value for {placement.key} exceeds the supported length")
        page = document.load_page(placement.page_number - 1)
        rect = pymupdf.Rect(*placement.rectangle)
        if rect.width <= 0 or rect.height <= 0 or not page.rect.contains(rect):
            raise ValueError(f"Placement rectangle for {placement.key} is outside the page")
        remaining_space = page.insert_textbox(
            rect,
            placement.value,
            fontsize=min(12, max(6, rect.height * 0.6)),
            overlay=True,
        )
        if remaining_space < 0:
            raise ValueError(f"Text for {placement.key} does not fit its placement rectangle")
        fields_filled.append(placement.key)

    signature_placed = False
    placed_signature_page: int | None = None
    placed_signature_rectangle: tuple[float, float, float, float] | None = None
    if signature_png is not None:
        if not signature_authorized:
            raise ValueError(
                "Explicit signatory authorization is required before signature placement"
            )
        if signature_page is None or signature_rect is None:
            raise ValueError("Signature page and placement coordinates are required")
        if not 1 <= signature_page <= len(document):
            raise ValueError("The signature page is outside the PDF")
        page = document.load_page(signature_page - 1)
        rect = pymupdf.Rect(*signature_rect)
        if rect.width <= 0 or rect.height <= 0 or not page.rect.contains(rect):
            raise ValueError("The signature placement rectangle is outside the page")
        try:
            from PIL import Image

            with Image.open(io.BytesIO(signature_png)) as image:
                if image.format != "PNG" or image.width * image.height > 4_000_000:
                    raise ValueError(
                        "Signature image must be a PNG within the supported pixel limit"
                    )
                image.verify()
        except (OSError, ValueError) as exc:
            raise ValueError("The signature image is invalid") from exc
        page.insert_image(rect, stream=signature_png, keep_proportion=True, overlay=True)
        signature_placed = True
        placed_signature_page = signature_page
        placed_signature_rectangle = signature_rect

    output = document.tobytes(use_objstms=True, garbage=4, deflate=True)
    page_count = len(document)
    rendered_page_count = 0
    try:
        verification = pymupdf.open(stream=output, filetype="pdf")
        if len(verification) != page_count:
            raise ValueError("Edited PDF page count changed unexpectedly")
        for page in verification:
            page.get_pixmap(matrix=pymupdf.Matrix(0.5, 0.5), alpha=False)
            rendered_page_count += 1
        for name in fields_filled:
            if name in fields_found and not any(
                getattr(widget, "field_name", None) == name
                and str(getattr(widget, "field_value", "")) == field_values[name]
                for page in verification
                for widget in _page_widgets(page)
            ):
                raise ValueError(f"PDF field {name} did not retain its requested value")
        for placement in placements or []:
            page_text = verification.load_page(placement.page_number - 1).get_text("text")
            if placement.value not in page_text:
                raise ValueError(f"PDF placement {placement.key} failed text verification")
        if signature_placed:
            if placed_signature_page is None or placed_signature_rectangle is None:
                raise ValueError("Signature placement metadata is incomplete")
            signature_page_output = verification.load_page(placed_signature_page - 1)
            signature_rect_output = pymupdf.Rect(*placed_signature_rectangle)
            if not any(
                image_rect.intersects(signature_rect_output)
                for image in signature_page_output.get_images(full=True)
                for image_rect in signature_page_output.get_image_rects(image[0])
            ):
                raise ValueError("Signature image failed output verification")
        verification.close()
    except pymupdf.FileDataError as exc:
        raise ValueError("Edited PDF failed integrity validation") from exc
    finally:
        document.close()
    return PDFEditResult(
        content=output,
        page_count=page_count,
        fields_found=sorted(set(fields_found)),
        fields_filled=sorted(set(fields_filled)),
        missing_fields=sorted(set(missing_fields)),
        signature_placed=signature_placed,
        signature_page=placed_signature_page,
        signature_rectangle=placed_signature_rectangle,
        rendered_page_count=rendered_page_count,
    )
