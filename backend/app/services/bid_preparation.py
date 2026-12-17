import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import (
    AuditLog,
    CommercialBid,
    Requirement,
    TechnicalBid,
    Tender,
    TenderDocument,
    User,
    new_id,
    utc_now,
)


def canonical_hash(payload: object) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def reconcile_annexure_requirements(
    db: Session,
    *,
    company_id: str,
    tender: Tender,
    user: User,
) -> list[dict[str, Any]]:
    tender_documents = (
        db.query(TenderDocument)
        .filter_by(tender_id=tender.id)
        .order_by(TenderDocument.filename)
        .all()
    )
    templates = [
        document
        for document in tender_documents
        if document.filename.lower().endswith((".docx", ".pdf"))
    ]
    requirements = (
        db.query(Requirement)
        .filter_by(tender_id=tender.id)
        .order_by(Requirement.id)
        .all()
    )
    rows: list[dict[str, Any]] = []
    annexure_terms = (
        "annexure",
        "declaration",
        "undertaking",
        "certificate",
        "format",
        "technical compliance",
        "financial",
        "commercial",
    )
    for requirement in requirements:
        text = f"{requirement.title or ''} {requirement.description or ''}".casefold()
        if not any(term in text for term in annexure_terms):
            continue
        title = (requirement.title or "").strip().casefold()
        matching_templates = [
            document
            for document in templates
            if title and title in document.filename.casefold()
        ]
        status = "TEMPLATE_FOUND" if matching_templates else "AWAITING_COMPANY_INFORMATION"
        requirement.category = (
            "declaration"
            if "declaration" in text or "undertaking" in text
            else "annexure"
        )
        requirement.completion_status = status
        requirement.template_reference = (
            matching_templates[0].filename if matching_templates else requirement.template_reference
        )
        evidence = requirement.source_evidence if isinstance(requirement.source_evidence, dict) else {}
        source_filename = None
        if requirement.source_document_id:
            source_document = (
                db.query(TenderDocument)
                .filter_by(id=requirement.source_document_id)
                .one_or_none()
            )
            source_filename = source_document.filename if source_document else None
        requirement.evidence_references = [
            {
                "filename": source_filename,
                "source_document_id": requirement.source_document_id,
                "quote": evidence.get("quote"),
                "page_number": evidence.get("page_number"),
                "locator": evidence.get("source_locator"),
            }
        ]
        db.add(requirement)
        rows.append(
            {
                "requirement_id": requirement.id,
                "category": requirement.category,
                "status": status,
                "template_reference": requirement.template_reference,
                "evidence_references": requirement.evidence_references,
            }
        )
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="tender.requirements.reconciled",
            resource_type="tender",
            resource_id=tender.id,
            details={"annexure_count": len(rows), "requirement_count": len(requirements)},
        )
    )
    db.commit()
    return rows


def build_technical_bid(
    db: Session,
    *,
    company_id: str,
    tender: Tender,
    execution_id: str | None,
    user: User,
) -> TechnicalBid:
    requirements = (
        db.query(Requirement)
        .filter_by(tender_id=tender.id)
        .order_by(Requirement.id)
        .all()
    )
    fields: list[dict[str, Any]] = []
    unresolved: list[str] = []
    for requirement in requirements:
        evidence = [
            item
            for item in (requirement.evidence_references or [])
            if isinstance(item, dict)
            and item.get("company_evidence") is True
            and (
                item.get("company_document_id")
                or item.get("verified_fact_id")
            )
        ]
        has_evidence = bool(evidence)
        status = "COMPLIANT" if has_evidence else "EVIDENCE_MISSING"
        if not has_evidence:
            unresolved.append(requirement.id)
        fields.append(
            {
                "requirement_id": requirement.id,
                "title": requirement.title or requirement.description,
                "mandatory": requirement.is_mandatory,
                "status": status,
                "source_references": evidence,
                "value": None,
                "review_required": not has_evidence,
            }
        )
    readiness = {
        "ready": not unresolved,
        "field_count": len(fields),
        "unresolved_requirement_ids": unresolved,
        "blocking": bool(unresolved),
    }
    content_hash = canonical_hash({"fields": fields, "readiness": readiness})
    existing = (
        db.query(TechnicalBid)
        .filter_by(company_id=company_id, tender_id=tender.id)
        .one_or_none()
    )
    if existing is None:
        existing = TechnicalBid(
            id=new_id(),
            company_id=company_id,
            tender_id=tender.id,
            execution_id=execution_id,
            created_by=user.id,
        )
    existing.execution_id = execution_id
    existing.fields = fields
    existing.readiness = readiness
    existing.content_hash = content_hash
    existing.status = "ready" if readiness["ready"] else "awaiting_review"
    existing.updated_at = utc_now()
    db.add(existing)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="bid.technical_built",
            resource_type="tender",
            resource_id=tender.id,
            details={"hash": content_hash, "field_count": len(fields), "ready": readiness["ready"]},
        )
    )
    db.commit()
    db.refresh(existing)
    return existing


def build_commercial_bid(
    db: Session,
    *,
    company_id: str,
    tender: Tender,
    execution_id: str | None,
    user: User,
    currency: str,
    items: list[dict[str, Any]],
) -> CommercialBid:
    trace: list[dict[str, Any]] = []
    normalized_items: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    grand_total = Decimal("0")
    for index, item in enumerate(items):
        item_id = str(item.get("item_id") or f"item-{index + 1}")
        try:
            quantity = Decimal(str(item["quantity"]))
            unit_price = Decimal(str(item["unit_price"]))
            tax_rate = Decimal(str(item.get("tax_rate", "0")))
            freight = Decimal(str(item.get("freight", "0")))
            additional = Decimal(str(item.get("additional_charges", "0")))
        except (KeyError, InvalidOperation, ValueError):
            errors.append({"item_id": item_id, "code": "INVALID_COMMERCIAL_VALUE"})
            continue
        if min(quantity, unit_price, tax_rate, freight, additional) < 0:
            errors.append({"item_id": item_id, "code": "NEGATIVE_COMMERCIAL_VALUE"})
            continue
        base = (quantity * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tax = (base * tax_rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        line_total = (base + tax + freight + additional).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        grand_total += line_total
        normalized = {
            "item_id": item_id,
            "description": str(item.get("description", ""))[:500],
            "quantity": str(quantity),
            "unit": str(item.get("unit", ""))[:40],
            "unit_price": str(unit_price),
            "tax_rate": str(tax_rate),
            "tax_amount": str(tax),
            "freight": str(freight),
            "additional_charges": str(additional),
            "base_amount": str(base),
            "line_total": str(line_total),
            "source": item.get("source"),
            "approved": item.get("approved") is True,
        }
        normalized_items.append(normalized)
        trace.append(
            {
                "item_id": item_id,
                "formula": "quantity * unit_price",
                "base_amount": str(base),
                "tax_amount": str(tax),
                "line_total": str(line_total),
            }
        )
        if item.get("approved") is not True:
            errors.append({"item_id": item_id, "code": "PRICE_NOT_APPROVED"})
    grand = grand_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    totals = {
        "grand_total": str(grand),
        "item_count": len(normalized_items),
        "currency": currency,
    }
    content_hash = canonical_hash({"currency": currency, "items": normalized_items, "totals": totals})
    existing = (
        db.query(CommercialBid)
        .filter_by(company_id=company_id, tender_id=tender.id)
        .one_or_none()
    )
    if existing is None:
        existing = CommercialBid(
            id=new_id(),
            company_id=company_id,
            tender_id=tender.id,
            execution_id=execution_id,
            created_by=user.id,
        )
    existing.execution_id = execution_id
    existing.currency = currency
    existing.items = normalized_items
    existing.totals = totals
    existing.calculation_trace = trace
    existing.validation_errors = errors
    existing.content_hash = content_hash
    existing.status = "ready" if not errors else "awaiting_approval"
    existing.updated_at = utc_now()
    db.add(existing)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="bid.commercial_built",
            resource_type="tender",
            resource_id=tender.id,
            details={"hash": content_hash, "grand_total": str(grand), "error_count": len(errors)},
        )
    )
    db.commit()
    db.refresh(existing)
    return existing
