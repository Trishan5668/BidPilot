import re
from datetime import date
from typing import Any

from pydantic import ValidationError
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.models import (
    CompanyDocument,
    CompanyDocumentRequirement,
    EligibilityCheck,
    GeneratedDocument,
    Participation,
    Requirement,
    Tender,
    TenderDocument,
)
from app.schemas.eligibility import EvaluationRule
from app.services.document_provenance import validate_source_snapshot
from app.services.eligibility import evaluate_rule, is_current_document


def _normalized_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _requirement_source(
    requirement: Requirement,
    documents_by_id: dict[str, TenderDocument],
) -> tuple[bool, dict[str, Any]]:
    source_document_id = requirement.source_document_id
    source = documents_by_id.get(source_document_id or "")
    evidence = requirement.source_evidence if isinstance(requirement.source_evidence, dict) else {}
    quote = evidence.get("quote")
    locator = evidence.get("source_locator")
    page_number = evidence.get("page_number")
    if source is None or not isinstance(quote, str) or not quote.strip():
        return False, {
            "document_id": source_document_id,
            "quote": quote if isinstance(quote, str) else None,
            "source_locator": locator if isinstance(locator, str) else None,
            "page_number": page_number if isinstance(page_number, int) else None,
        }

    quote_found = _normalized_text(quote) in _normalized_text(source.extracted_text)
    locators = {
        entry.get("locator")
        for entry in source.source_map
        if isinstance(entry, dict) and isinstance(entry.get("locator"), str)
    }
    locator_found = not isinstance(locator, str) or locator in locators
    page_found = (
        not isinstance(page_number, int)
        or any(
            isinstance(entry, dict) and entry.get("page_number") == page_number
            for entry in source.source_map
        )
    )
    traceable = (
        source.extraction_status in {"READY", "PARTIAL_OCR_REQUIRED"}
        and quote_found
        and locator_found
        and page_found
    )
    return traceable, {
        "document_id": source.id,
        "filename": source.filename,
        "quote": quote,
        "source_locator": locator if isinstance(locator, str) else None,
        "page_number": page_number if isinstance(page_number, int) else None,
        "quote_verified": quote_found,
        "locator_verified": locator_found,
        "page_verified": page_found,
    }


def build_bid_readiness(
    db: Session,
    *,
    company_id: str,
    tender: Tender,
    today: date,
) -> dict[str, Any]:
    company_documents = (
        db.query(CompanyDocument)
        .filter_by(company_id=company_id)
        .order_by(CompanyDocument.filename, CompanyDocument.id)
        .all()
    )
    current_company_documents = [
        document
        for document in company_documents
        if is_current_document(document, today)
    ]
    document_categories = {document.document_type for document in current_company_documents}
    configured_categories = {
        requirement.category
        for requirement in db.query(CompanyDocumentRequirement)
        .filter_by(company_id=company_id)
        .all()
    }
    missing_document_categories = sorted(configured_categories - document_categories)

    tender_documents = (
        db.query(TenderDocument)
        .filter_by(tender_id=tender.id)
        .order_by(TenderDocument.filename, TenderDocument.id)
        .all()
    )
    tender_documents_by_id = {document.id: document for document in tender_documents}
    requirements = (
        db.query(Requirement)
        .filter_by(tender_id=tender.id)
        .order_by(Requirement.id)
        .all()
    )
    requirement_rows = []
    for requirement in requirements:
        traceable, source = _requirement_source(requirement, tender_documents_by_id)
        requirement_rows.append(
            {
                "id": requirement.id,
                "kind": requirement.kind,
                "description": requirement.description,
                "mandatory": requirement.is_mandatory,
                "source_traceable": traceable,
                "source": source,
            }
        )

    eligibility = (
        db.query(EligibilityCheck)
        .filter_by(company_id=company_id, tender_id=tender.id)
        .order_by(EligibilityCheck.created_at.desc())
        .first()
    )
    current_requirement_results = []
    for requirement in requirements:
        try:
            rule = (
                EvaluationRule.model_validate(requirement.evaluation_rule)
                if requirement.evaluation_rule is not None
                else None
            )
        except ValidationError:
            evaluated = {
                "outcome": "UNKNOWN",
                "explanation": (
                    "The stored rule is invalid; correct it before evaluating this requirement."
                ),
                "evidence": [],
                "product_comparisons": [],
            }
        else:
            evaluated = evaluate_rule(db, company_id, rule, today)
        current_requirement_results.append(
            {
                "requirement_id": requirement.id,
                "outcome": evaluated["outcome"],
                "explanation": evaluated["explanation"],
                "evidence": evaluated["evidence"],
                "product_comparisons": evaluated["product_comparisons"],
            }
        )
    generated_documents = (
        db.query(GeneratedDocument)
        .filter(
            GeneratedDocument.company_id == company_id,
            or_(
                GeneratedDocument.tender_id.is_(None),
                GeneratedDocument.tender_id == tender.id,
            ),
        )
        .order_by(GeneratedDocument.updated_at.desc())
        .all()
    )
    participation = (
        db.query(Participation)
        .filter_by(company_id=company_id, tender_id=tender.id)
        .order_by(Participation.updated_at.desc())
        .first()
    )

    missing_sources = [
        row["id"]
        for row in requirement_rows
        if row["mandatory"] and not row["source_traceable"]
    ]
    unprocessed_tender_documents = [
        document.id
        for document in tender_documents
        if document.extraction_status != "READY"
        or not document.extracted_text.strip()
    ]
    mandatory_rule_results = [
        result
        for result, requirement in zip(
            current_requirement_results,
            requirements,
            strict=True,
        )
        if requirement.is_mandatory
    ]
    eligibility_ready = bool(
        eligibility is not None
        and eligibility.status == "READY_FOR_HUMAN_REVIEW"
        and mandatory_rule_results
        and all(result["outcome"] == "MET" for result in mandatory_rule_results)
    )
    generated_provenance = {
        document.id: validate_source_snapshot(
            db,
            company_id=company_id,
            document=document,
            today=today,
        )
        for document in generated_documents
    }
    approved_documents = [
        document
        for document in generated_documents
        if document.status == "approved"
        and generated_provenance[document.id]["current"]
    ]
    approved_documents_with_stale_sources = [
        document
        for document in generated_documents
        if document.status == "approved"
        and not generated_provenance[document.id]["current"]
    ]
    blocking_gaps = []
    if not tender_documents:
        blocking_gaps.append("No tender source documents are attached.")
    if unprocessed_tender_documents:
        blocking_gaps.append("One or more tender documents need extraction or OCR review.")
    if not requirements:
        blocking_gaps.append("No tender requirements have been recorded.")
    if missing_sources:
        blocking_gaps.append("One or more mandatory requirements lack verified source evidence.")
    if missing_document_categories:
        blocking_gaps.append("Configured company document categories are missing current evidence.")
    if not eligibility_ready:
        blocking_gaps.append(
            "A saved eligibility report and current verified evidence must both be review-ready."
        )
    if not approved_documents:
        blocking_gaps.append(
            "No independently approved bid document with current source provenance is available."
        )
    if approved_documents_with_stale_sources:
        blocking_gaps.append(
            "One or more approved bid documents have missing or stale source provenance."
        )

    return {
        "company_id": company_id,
        "tender": {
            "id": tender.id,
            "external_id": tender.external_id,
            "title": tender.title,
            "status": tender.status,
            "closing_at": tender.closing_at.isoformat() if tender.closing_at else None,
        },
        "workflow": {
            "tender_intake": "complete",
            "document_extraction": (
                "needs_review" if unprocessed_tender_documents else "complete"
            ),
            "requirement_matrix": (
                "needs_review" if not requirements or missing_sources else "complete"
            ),
            "company_evidence": (
                "missing" if missing_document_categories else "available"
            ),
            "eligibility": (
                "READY_FOR_HUMAN_REVIEW" if eligibility_ready else "needs_review"
            ),
            "approved_documents": "available" if approved_documents else "missing",
            "human_review": participation.status if participation else "not_started",
            "final_submission": "human_controlled",
        },
        "tender_documents": [
            {
                "id": document.id,
                "filename": document.filename,
                "extraction_status": document.extraction_status,
                "character_count": document.character_count,
                "source_map": document.source_map,
            }
            for document in tender_documents
        ],
        "requirements": requirement_rows,
        "current_requirement_results": current_requirement_results,
        "company_evidence": [
            {
                "id": document.id,
                "category": document.document_type,
                "filename": document.filename,
                "expires_on": document.expiry_date.isoformat() if document.expiry_date else None,
            }
            for document in current_company_documents
        ],
        "missing_document_categories": missing_document_categories,
        "required_company_document_categories": sorted(configured_categories),
        "eligibility": (
            {
                "id": eligibility.id,
                "status": eligibility.status,
                "results": eligibility.results,
            }
            if eligibility is not None
            else None
        ),
        "generated_documents": [
            {
                "id": document.id,
                "title": document.title,
                "document_kind": document.document_kind,
                "status": document.status,
                "current_version": document.current_version,
                "source_provenance": generated_provenance[document.id],
            }
            for document in generated_documents
        ],
        "blocking_gaps": blocking_gaps,
        "readiness": "READY_FOR_HUMAN_REVIEW" if not blocking_gaps else "REVIEW_REQUIRED",
        "final_submission_requires_human_action": True,
    }
