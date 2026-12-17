from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import (
    CompanyDocument,
    DocumentVersion,
    GeneratedDocument,
    Tender,
    TenderDocument,
    VerifiedFact,
)
from app.services.eligibility import is_current_document, is_current_verified_fact
from app.services.tender_ai_analysis import locate_evidence_quote


def validate_source_snapshot(
    db: Session,
    *,
    company_id: str,
    document: GeneratedDocument,
    today: date,
) -> dict[str, Any]:
    """Check that every recorded source still refers to current evidence."""
    sources = document.source_snapshot if isinstance(document.source_snapshot, list) else []
    results: list[dict[str, Any]] = []
    for source in sources:
        if not isinstance(source, dict):
            results.append({"source_type": "unknown", "current": False})
            continue
        source_type = source.get("source_type")
        source_id = source.get("id")
        current = False
        if source_type == "fact" and isinstance(source_id, str):
            fact = db.get(VerifiedFact, source_id)
            current = bool(
                fact
                and is_current_verified_fact(db, fact, company_id, today)
                and fact.source_version_id == source.get("source_version_id")
                and (fact.normalized_value or fact.fact_value) == source.get("value")
            )
        elif source_type == "document" and isinstance(source_id, str):
            company_document = db.get(CompanyDocument, source_id)
            latest_version = (
                db.query(DocumentVersion)
                .filter_by(company_id=company_id, document_id=source_id)
                .order_by(DocumentVersion.version_number.desc())
                .first()
            )
            current = bool(
                company_document
                and company_document.company_id == company_id
                and is_current_document(company_document, today)
                and latest_version
                and latest_version.id == source.get("source_version_id")
                and latest_version.sha256 == source.get("sha256")
            )
        elif source_type == "tender_document" and isinstance(source_id, str):
            tender_source = db.get(TenderDocument, source_id)
            tender = (
                db.get(Tender, tender_source.tender_id)
                if tender_source is not None
                else None
            )
            latest = (
                db.query(TenderDocument)
                .filter_by(
                    tender_id=tender_source.tender_id,
                    document_type=tender_source.document_type,
                )
                .order_by(TenderDocument.version_number.desc())
                .first()
                if tender_source is not None
                else None
            )
            quote = source.get("quote")
            quote_span = (
                locate_evidence_quote(tender_source.extracted_text, quote)
                if tender_source is not None and isinstance(quote, str)
                else None
            )
            quote_current = quote_span is not None
            locator = source.get("source_locator")
            page = source.get("page_number")
            map_entries = tender_source.source_map if tender_source is not None else []
            quote_segments = [
                item
                for item in map_entries
                if isinstance(item, dict)
                and quote_span is not None
                and isinstance(item.get("start"), int)
                and isinstance(item.get("end"), int)
                and item["start"] <= quote_span[0]
                and item["end"] >= quote_span[1]
            ]
            locator_current = not isinstance(locator, str) or any(
                item.get("locator") == locator for item in quote_segments
            )
            page_current = not isinstance(page, int) or any(
                item.get("page_number") == page for item in quote_segments
            )
            current = bool(
                tender_source
                and tender
                and tender.company_id == company_id
                and tender.id == document.tender_id
                and latest
                and latest.id == tender_source.id
                and tender_source.sha256 == source.get("sha256")
                and tender_source.version_number == source.get("version_number")
                and tender_source.extraction_status in {"READY", "PARTIAL_OCR_REQUIRED"}
                and quote_current
                and locator_current
                and page_current
            )
        results.append(
            {
                "source_type": source_type if isinstance(source_type, str) else "unknown",
                "id": source_id,
                "current": current,
            }
        )

    has_sources = bool(sources)
    stale = [item for item in results if not item["current"]]
    if not has_sources:
        status = "NO_PROVENANCE"
    elif stale:
        status = "STALE_OR_INVALID"
    else:
        status = "CURRENT"
    return {
        "status": status,
        "has_sources": has_sources,
        "current": has_sources and not stale,
        "sources": results,
    }
