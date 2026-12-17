import re
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Requirement, Tender, TenderDocument

MAX_CANDIDATES = 60
MAX_SEARCH_RESULTS = 30
ANNEXURE_TERMS = (
    "annexure",
    "appendix",
    "proforma",
    "pro forma",
    "declaration",
    "undertaking",
    "certificate",
    "affidavit",
    "format",
    "schedule",
    "boq",
    "price bid",
    "price schedule",
    "compliance matrix",
    "technical bid",
    "commercial bid",
    "bid security",
    "bank guarantee",
    "emd",
    "performance security",
    "upload",
    "submit",
    "furnish",
    "enclose",
    "attach",
)


def _sources(document: TenderDocument):
    for source in document.source_map or []:
        start, end = source.get("start"), source.get("end")
        if isinstance(start, int) and isinstance(end, int) and start <= end:
            yield source, document.extracted_text[start:end]


def _candidate_rows(documents: list[TenderDocument]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for document in documents:
        if document.extraction_status not in {"READY", "PARTIAL_OCR_REQUIRED"}:
            continue
        for source, segment in _sources(document):
            for line in segment.splitlines():
                quote = re.sub(r"\s+", " ", line).strip()
                if not quote:
                    continue
                normalized = quote.casefold()
                matching_terms = [term for term in ANNEXURE_TERMS if term in normalized]
                if not matching_terms:
                    continue
                key = (document.id, normalized)
                if key in seen:
                    continue
                seen.add(key)
                rows.append(
                    {
                        "document_id": document.id,
                        "filename": document.filename,
                        "sha256": document.sha256,
                        "version_number": document.version_number,
                        "quote": quote[:1_500],
                        "source_locator": source.get("locator"),
                        "page_number": source.get("page_number"),
                        "candidate_terms": matching_terms[:8],
                        "review_state": "candidate_requires_confirmation",
                    }
                )
                if len(rows) >= MAX_CANDIDATES:
                    return rows
    return rows


def analyze_tender_sources(
    db: Session,
    *,
    company_id: str,
    tender_id: str,
) -> dict[str, Any]:
    tender = db.query(Tender).filter_by(id=tender_id, company_id=company_id).one_or_none()
    if tender is None:
        raise ValueError("Tender not found in the selected company.")
    documents = (
        db.query(TenderDocument)
        .filter_by(tender_id=tender.id)
        .order_by(TenderDocument.document_type, TenderDocument.version_number.desc())
        .all()
    )
    latest_by_type: dict[str, TenderDocument] = {}
    for document in documents:
        latest_by_type.setdefault(document.document_type, document)
    requirements = (
        db.query(Requirement)
        .filter_by(tender_id=tender.id)
        .order_by(Requirement.id)
        .all()
    )
    candidates = _candidate_rows(list(latest_by_type.values()))
    return {
        "tender": {
            "id": tender.id,
            "external_id": tender.external_id,
            "title": tender.title,
            "buyer": tender.buyer,
            "status": tender.status,
            "source_url": tender.source_url,
            "closing_at": tender.closing_at.isoformat() if tender.closing_at else None,
        },
        "documents": [
            {
                "id": document.id,
                "filename": document.filename,
                "document_type": document.document_type,
                "version_number": document.version_number,
                "is_latest_type_version": latest_by_type.get(document.document_type) is document,
                "sha256": document.sha256,
                "extraction_status": document.extraction_status,
                "extraction_method": document.extraction_method,
                "character_count": document.character_count,
                "source_segments": len(document.source_map or []),
            }
            for document in documents[:100]
        ],
        "recorded_requirements": [
            {
                "id": requirement.id,
                "kind": requirement.kind,
                "title": requirement.title,
                "description": requirement.description,
                "mandatory": requirement.is_mandatory,
                "source_document_id": requirement.source_document_id,
                "source_evidence": requirement.source_evidence,
                "completion_status": requirement.completion_status,
            }
            for requirement in requirements[:300]
        ],
        "annexure_candidates": candidates,
        "candidate_count": len(candidates),
        "candidates_truncated": len(candidates) == MAX_CANDIDATES,
        "candidate_notice": (
            "Candidates are text matches for review; they are not confirmed tender requirements."
        ),
    }


def search_tender_evidence(
    db: Session,
    *,
    company_id: str,
    tender_id: str,
    query: str,
) -> dict[str, Any]:
    tender = db.query(Tender).filter_by(id=tender_id, company_id=company_id).one_or_none()
    if tender is None:
        raise ValueError("Tender not found in the selected company.")
    terms = [term for term in re.findall(r"[\w.-]{2,}", query.casefold()) if len(term) > 1]
    if not terms:
        raise ValueError("Search needs at least one meaningful term.")
    documents = (
        db.query(TenderDocument)
        .filter_by(tender_id=tender.id)
        .order_by(TenderDocument.document_type, TenderDocument.version_number.desc())
        .limit(200)
        .all()
    )
    latest: dict[str, TenderDocument] = {}
    for document in documents:
        latest.setdefault(document.document_type, document)
    results: list[dict[str, Any]] = []
    for document in documents:
        if latest.get(document.document_type) is not document:
            continue
        for source, segment in _sources(document):
            for line in segment.splitlines():
                quote = re.sub(r"\s+", " ", line).strip()
                if not quote:
                    continue
                matched = [term for term in terms if term in quote.casefold()]
                if not matched:
                    continue
                results.append(
                    {
                        "document_id": document.id,
                        "filename": document.filename,
                        "sha256": document.sha256,
                        "version_number": document.version_number,
                        "quote": quote[:1_500],
                        "source_locator": source.get("locator"),
                        "page_number": source.get("page_number"),
                        "matched_terms": matched[:12],
                    }
                )
                if len(results) >= MAX_SEARCH_RESULTS:
                    break
            if len(results) >= MAX_SEARCH_RESULTS:
                break
        if len(results) >= MAX_SEARCH_RESULTS:
            break
    return {
        "tender_id": tender.id,
        "query": query,
        "results": results,
        "truncated": len(results) == MAX_SEARCH_RESULTS,
        "untrusted_source_text": True,
    }
