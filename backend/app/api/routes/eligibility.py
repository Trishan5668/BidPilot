import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_company_role
from app.db.models import (
    AuditLog,
    Company,
    CompanyRole,
    EligibilityCheck,
    Requirement,
    Tender,
    User,
    new_id,
)
from app.db.session import get_db
from app.schemas.eligibility import EligibilityCheckRead, EvaluationRule
from app.services.eligibility import evaluate_rule

router = APIRouter(tags=["eligibility"])
logger = logging.getLogger(__name__)
READ_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer}
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}


def _require_company(
    db: Session,
    company_id: str,
    user: User,
    *,
    write: bool = False,
) -> None:
    allowed = WRITE_ROLES if write else READ_ROLES
    require_company_role(db, company_id, user.id, allowed)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _get_tender(db: Session, company_id: str, tender_id: str) -> Tender:
    tender = (
        db.query(Tender)
        .filter_by(id=tender_id, company_id=company_id)
        .one_or_none()
    )
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")
    return tender


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/eligibility/evaluate",
    response_model=EligibilityCheckRead,
    status_code=status.HTTP_201_CREATED,
)
def evaluate_tender_eligibility(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EligibilityCheck:
    _require_company(db, company_id, user, write=True)
    tender = _get_tender(db, company_id, tender_id)
    requirements = (
        db.query(Requirement)
        .filter_by(tender_id=tender.id)
        .order_by(Requirement.id)
        .all()
    )
    requirement_results: list[dict[str, object]] = []
    for requirement in requirements:
        rule: EvaluationRule | None = None
        rule_error = False
        if requirement.evaluation_rule is not None:
            try:
                rule = EvaluationRule.model_validate(requirement.evaluation_rule)
            except ValidationError:
                logger.exception(
                    "Stored eligibility rule is invalid",
                    extra={
                        "company_id": company_id,
                        "tender_id": tender.id,
                        "requirement_id": requirement.id,
                    },
                )
                rule_error = True
        if rule_error:
            evaluated = {
                "outcome": "UNKNOWN",
                "explanation": "The stored rule is invalid; correct it before evaluating this requirement.",
                "evidence": [],
                "product_comparisons": [],
            }
        else:
            evaluated = evaluate_rule(
                db,
                company_id,
                rule,
                datetime.now(timezone.utc).date(),
            )
        requirement_results.append(
            {
                "requirement_id": requirement.id,
                "kind": requirement.kind,
                "description": requirement.description,
                "is_mandatory": requirement.is_mandatory,
                "rule_type": rule.type.value if rule is not None else "manual_review",
                "outcome": evaluated["outcome"],
                "explanation": evaluated["explanation"],
                "evidence": evaluated["evidence"],
                "product_comparisons": evaluated["product_comparisons"],
                "tender_source_document_id": requirement.source_document_id,
                "tender_source_evidence": requirement.source_evidence,
            }
        )

    mandatory_results = [
        item for item in requirement_results if item["is_mandatory"]
    ]
    if not requirement_results or any(
        item["outcome"] == "NOT_MET" for item in mandatory_results
    ):
        report_status = "NOT_READY" if mandatory_results else "REVIEW_REQUIRED"
    elif any(item["outcome"] == "UNKNOWN" for item in mandatory_results):
        report_status = "REVIEW_REQUIRED"
    else:
        report_status = "READY_FOR_HUMAN_REVIEW"
    generated_at = datetime.now(timezone.utc).isoformat()
    results = {
        "generated_at": generated_at,
        "rule_engine": "deterministic_rules_v1",
        "mandatory_requirement_count": len(mandatory_results),
        "requirement_count": len(requirement_results),
        "requirements": requirement_results,
        "status_explanation": (
            "This report evaluates only configured rules and currently valid, human-reviewed evidence. "
            "It is not a legal eligibility decision; a human must verify the tender and final bid."
        ),
    }
    check = EligibilityCheck(
        id=new_id(),
        company_id=company_id,
        tender_id=tender.id,
        status=report_status,
        results=results,
        created_by=user.id,
    )
    db.add(check)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="eligibility_check.created",
            resource_type="eligibility_check",
            resource_id=check.id,
            details={"tender_id": tender.id, "status": report_status},
        )
    )
    db.commit()
    db.refresh(check)
    return check


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/eligibility/checks",
    response_model=list[EligibilityCheckRead],
)
def list_eligibility_checks(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[EligibilityCheck]:
    _require_company(db, company_id, user)
    tender = _get_tender(db, company_id, tender_id)
    return (
        db.query(EligibilityCheck)
        .filter_by(company_id=company_id, tender_id=tender.id)
        .order_by(EligibilityCheck.created_at.desc())
        .all()
    )

