from io import BytesIO
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt


def build_draft_docx(
    *,
    title: str,
    company_name: str,
    tender_title: str | None,
    sections: list[dict[str, Any]],
) -> bytes:
    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.7)
    section.bottom_margin = Inches(0.7)

    heading = document.add_heading(title, level=0)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    warning = document.add_paragraph("DRAFT - HUMAN REVIEW REQUIRED")
    warning.alignment = WD_ALIGN_PARAGRAPH.CENTER
    warning.runs[0].bold = True
    warning.runs[0].font.size = Pt(10)

    metadata = document.add_paragraph()
    metadata.add_run("Company: ").bold = True
    metadata.add_run(company_name)
    if tender_title:
        metadata.add_run("\nTender: ").bold = True
        metadata.add_run(tender_title)

    document.add_paragraph(
        "This draft is a working document. Confirm every statement, source, tender condition, "
        "and required attachment before use."
    )
    for entry in sections:
        document.add_heading(str(entry["heading"]), level=1)
        document.add_paragraph(str(entry["body"]))
        sources = entry.get("sources", [])
        if sources:
            source_paragraph = document.add_paragraph()
            source_paragraph.add_run("Source references: ").bold = True
            source_paragraph.add_run(
                "; ".join(
                    (
                        f"{source['label']} [{source['source_type']}:{source['id']}]"
                        + (
                            f", page {source['page_number']}"
                            if source.get("page_number") is not None
                            else ""
                        )
                        + (
                            f", {source['source_locator']}"
                            if source.get("source_locator")
                            else ""
                        )
                        + (f' — “{source["quote"]}”' if source.get("quote") else "")
                    )
                    for source in sources
                )
            )

    output = BytesIO()
    document.save(output)
    return output.getvalue()
