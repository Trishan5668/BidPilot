import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import (
    CompanyDocument,
    DocumentVersion,
    Product,
    ProductDocument,
    VerifiedFact,
)
from app.schemas.eligibility import ComparisonOperator, EligibilityRuleType, EvaluationRule

MISSING = object()
NUMERIC_TEXT = re.compile(r"^-?\d+(?:\.\d+)?$")


def resolve_value(root: object, path: str) -> object:
    current = root
    for segment in path.split("."):
        if not isinstance(current, dict) or segment not in current:
            return MISSING
        current = current[segment]
    return current


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    if isinstance(value, str) and NUMERIC_TEXT.fullmatch(value.strip()):
        try:
            return Decimal(value.strip())
        except InvalidOperation:
            return None
    return None


def compare_values(
    actual: object,
    operator: ComparisonOperator,
    expected: object,
) -> bool | None:
    if actual is MISSING or actual is None:
        return False if operator == ComparisonOperator.exists else None
    if operator == ComparisonOperator.exists:
        return True
    if operator == ComparisonOperator.eq:
        actual_number = _decimal(actual)
        expected_number = _decimal(expected)
        if actual_number is not None and expected_number is not None:
            return actual_number == expected_number
        if isinstance(actual, str) and isinstance(expected, str):
            return actual.strip().casefold() == expected.strip().casefold()
        if isinstance(actual, bool) or isinstance(expected, bool):
            return type(actual) is type(expected) and actual == expected
        return actual == expected if isinstance(actual, (int, float)) else None
    if operator == ComparisonOperator.contains:
        if isinstance(actual, str) and isinstance(expected, str):
            return expected.casefold() in actual.casefold()
        if isinstance(actual, list):
            return expected in actual
        return None

    actual_number = _decimal(actual)
    expected_number = _decimal(expected)
    if actual_number is None or expected_number is None:
        return None
    if operator == ComparisonOperator.gt:
        return actual_number > expected_number
    if operator == ComparisonOperator.gte:
        return actual_number >= expected_number
    if operator == ComparisonOperator.lt:
        return actual_number < expected_number
    if operator == ComparisonOperator.lte:
        return actual_number <= expected_number
    return None


def is_current_document(document: CompanyDocument, today: date) -> bool:
    return (
        document.status == "verified"
        and document.archived_at is None
        and (document.expiry_date is None or document.expiry_date >= today)
    )


def is_current_verified_fact(
    db: Session,
    fact: VerifiedFact,
    company_id: str,
    today: date,
) -> bool:
    if (
        fact.company_id != company_id
        or fact.verification_status != "HUMAN_VERIFIED"
        or not fact.document_id
    ):
        return False
    document = db.get(CompanyDocument, fact.document_id)
    if (
        document is None
        or document.company_id != company_id
        or not is_current_document(document, today)
        or not fact.source_version_id
    ):
        return False
    latest_version = (
        db.query(DocumentVersion.id)
        .filter_by(company_id=company_id, document_id=document.id)
        .order_by(DocumentVersion.version_number.desc())
        .first()
    )
    return latest_version is not None and latest_version[0] == fact.source_version_id


def _product_source_ids(
    db: Session,
    product: Product,
    company_id: str,
    today: date,
) -> list[str]:
    linked = (
        db.query(CompanyDocument)
        .join(ProductDocument, ProductDocument.document_id == CompanyDocument.id)
        .filter(
            ProductDocument.company_id == company_id,
            ProductDocument.product_id == product.id,
            CompanyDocument.company_id == company_id,
        )
        .all()
    )
    return [
        document.id
        for document in linked
        if is_current_document(document, today)
    ]


def evaluate_rule(
    db: Session,
    company_id: str,
    rule: EvaluationRule | None,
    today: date,
) -> dict[str, Any]:
    if rule is None or rule.type == EligibilityRuleType.manual_review:
        return {
            "outcome": "UNKNOWN",
            "explanation": "No deterministic rule is configured; human review is required.",
            "evidence": [],
            "product_comparisons": [],
        }

    if rule.type == EligibilityRuleType.document_category:
        if rule.document_category is None:
            return {
                "outcome": "UNKNOWN",
                "explanation": "The document-category rule is incomplete and requires human review.",
                "evidence": [],
                "product_comparisons": [],
            }
        documents = (
            db.query(CompanyDocument)
            .filter_by(company_id=company_id, document_type=rule.document_category.value)
            .all()
        )
        active_documents = [document for document in documents if document.archived_at is None]
        current = [
            document
            for document in active_documents
            if is_current_document(document, today)
        ]
        if current:
            return {
                "outcome": "MET",
                "explanation": "A current, human-verified document in this category is available.",
                "evidence": [
                    {
                        "document_id": document.id,
                        "filename": document.filename,
                        "category": document.document_type,
                        "status": document.status,
                        "expires_on": (
                            document.expiry_date.isoformat() if document.expiry_date else None
                        ),
                    }
                    for document in current
                ],
                "product_comparisons": [],
            }
        if active_documents and all(
            document.status == "rejected"
            or (
                document.status == "verified"
                and document.expiry_date is not None
                and document.expiry_date < today
            )
            for document in active_documents
        ):
            return {
                "outcome": "NOT_MET",
                "explanation": "The available verified document has expired.",
                "evidence": [
                    {"document_id": document.id, "status": document.status}
                    for document in documents
                ],
                "product_comparisons": [],
            }
        return {
            "outcome": "UNKNOWN",
            "explanation": (
                "No current verified document is available; upload and review the required evidence."
            ),
            "evidence": [
                {"document_id": document.id, "status": document.status}
                for document in documents
            ],
            "product_comparisons": [],
        }

    if (
        rule.value_path is None
        or rule.operator is None
        or (rule.type == EligibilityRuleType.company_fact and not rule.fact_key)
    ):
        return {
            "outcome": "UNKNOWN",
            "explanation": "The comparison rule is incomplete and requires human review.",
            "evidence": [],
            "product_comparisons": [],
        }
    value_path = rule.value_path
    operator = rule.operator

    if rule.type == EligibilityRuleType.company_fact:
        facts = (
            db.query(VerifiedFact)
            .filter_by(company_id=company_id, fact_key=rule.fact_key)
            .order_by(VerifiedFact.created_at.desc())
            .all()
        )
        current = [
            fact
            for fact in facts
            if is_current_verified_fact(db, fact, company_id, today)
        ]
        comparisons: list[dict[str, Any]] = []
        outcomes: list[bool | None] = []
        for fact in current:
            root = fact.normalized_value or fact.fact_value
            actual = resolve_value(root, value_path)
            outcome = compare_values(actual, operator, rule.expected_value)
            outcomes.append(outcome)
            comparisons.append(
                {
                    "fact_id": fact.id,
                    "document_id": fact.document_id,
                    "source_version_id": fact.source_version_id,
                    "source_locator": fact.source_locator,
                    "page_number": fact.page_number,
                    "outcome": "MET" if outcome is True else "NOT_MET" if outcome is False else "UNKNOWN",
                }
            )
        if True in outcomes:
            return {
                "outcome": "MET",
                "explanation": "At least one current, human-verified fact satisfies the configured rule.",
                "evidence": comparisons,
                "product_comparisons": [],
            }
        if outcomes and all(outcome is False for outcome in outcomes):
            return {
                "outcome": "NOT_MET",
                "explanation": "Current, human-verified fact values do not satisfy the configured rule.",
                "evidence": comparisons,
                "product_comparisons": [],
            }
        return {
            "outcome": "UNKNOWN",
            "explanation": (
                "No current, human-verified fact with a comparable value is available."
            ),
            "evidence": comparisons,
            "product_comparisons": [],
        }

    products = (
        db.query(Product)
        .filter_by(company_id=company_id)
        .order_by(Product.name)
        .all()
    )
    comparisons: list[dict[str, Any]] = []
    outcomes: list[bool | None] = []
    for product in products:
        if product.review_status != "HUMAN_VERIFIED":
            continue
        source_ids = _product_source_ids(db, product, company_id, today)
        if not source_ids:
            continue
        actual = resolve_value(product.specifications, value_path)
        outcome = compare_values(actual, operator, rule.expected_value)
        outcomes.append(outcome)
        comparisons.append(
            {
                "product_id": product.id,
                "product_name": product.name,
                "sku": product.sku,
                "outcome": "MET" if outcome is True else "NOT_MET" if outcome is False else "UNKNOWN",
                "source_document_ids": source_ids,
            }
        )
    if True in outcomes:
        return {
            "outcome": "MET",
            "explanation": "At least one reviewed product matches the configured specification rule.",
            "evidence": [],
            "product_comparisons": comparisons,
        }
    if outcomes and all(outcome is False for outcome in outcomes):
        return {
            "outcome": "NOT_MET",
            "explanation": "Reviewed products do not match the configured specification rule.",
            "evidence": [],
            "product_comparisons": comparisons,
        }
    return {
        "outcome": "UNKNOWN",
        "explanation": "No reviewed product with current source documents and comparable specifications is available.",
        "evidence": [],
        "product_comparisons": comparisons,
    }

