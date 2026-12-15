from io import BytesIO

import pymupdf
import pytest
from pydantic import ValidationError

from app.schemas.eligibility import (
    ComparisonOperator,
    EligibilityRuleType,
    EvaluationRule,
)
from app.services.eligibility import MISSING, compare_values, resolve_value


def _register_and_login(client, email):
    password = "correct-horse-battery"
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Eligibility User", "password": password},
    )
    assert response.status_code == 201
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_company(client, headers, name):
    response = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": name},
    )
    assert response.status_code == 201
    return response.json()["id"]


def _pdf(text):
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    content = document.tobytes()
    document.close()
    return content


def _verified_document(client, headers, company_id, text):
    uploaded = client.post(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
        data={"category": "product_datasheet"},
        files={"file": ("source.pdf", BytesIO(_pdf(text)), "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()
    reviewed = client.patch(
        f"/api/v1/companies/{company_id}/documents/{document['id']}/review",
        headers=headers,
        json={"status": "verified"},
    )
    assert reviewed.status_code == 200, reviewed.text
    return document


def _create_tender(client, headers, company_id):
    response = client.post(
        f"/api/v1/companies/{company_id}/tenders",
        headers=headers,
        json={"external_id": "TENDER-ELIG-1", "title": "Supply of test equipment"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_comparison_operators_and_rule_validation():
    assert resolve_value({"spec": {"capacity": 24}}, "spec.capacity") == 24
    assert resolve_value({"spec": {}}, "spec.capacity") is MISSING
    assert compare_values(" 125.0 ", ComparisonOperator.gte, 125) is True
    assert compare_values(True, ComparisonOperator.gt, 0) is None
    assert compare_values(None, ComparisonOperator.exists, None) is False
    assert compare_values(["steel", "alloy"], ComparisonOperator.contains, "alloy") is True

    with pytest.raises(ValidationError):
        EvaluationRule(
            type=EligibilityRuleType.company_fact,
            fact_key="turnover",
            value_path="amount..inr",
            operator=ComparisonOperator.gte,
            expected_value=100,
        )
    with pytest.raises(ValidationError):
        EvaluationRule(
            type=EligibilityRuleType.product_specification,
            value_path="capacity",
        )


def test_product_review_requires_evidence_and_updates_invalidate_review(client):
    headers = _register_and_login(client, "products-owner@example.com")
    company_id = _create_company(client, headers, "Product Company")
    product_response = client.post(
        f"/api/v1/companies/{company_id}/products",
        headers=headers,
        json={"name": "Precision Sensor", "sku": "PS-1", "specifications": {"range": {"mm": 25}}},
    )
    assert product_response.status_code == 201, product_response.text
    product = product_response.json()
    assert product["review_status"] == "UNVERIFIED"

    no_evidence = client.patch(
        f"/api/v1/companies/{company_id}/products/{product['id']}/review",
        headers=headers,
        json={"status": "HUMAN_VERIFIED"},
    )
    assert no_evidence.status_code == 422

    source = _verified_document(client, headers, company_id, "Sensor range: 25 mm")
    linked = client.post(
        f"/api/v1/companies/{company_id}/products/{product['id']}/documents",
        headers=headers,
        json={"document_id": source["id"]},
    )
    assert linked.status_code == 201, linked.text
    duplicate = client.post(
        f"/api/v1/companies/{company_id}/products/{product['id']}/documents",
        headers=headers,
        json={"document_id": source["id"]},
    )
    assert duplicate.status_code == 409

    verified = client.patch(
        f"/api/v1/companies/{company_id}/products/{product['id']}/review",
        headers=headers,
        json={"status": "HUMAN_VERIFIED", "review_note": "Matched to the source datasheet."},
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["review_status"] == "HUMAN_VERIFIED"
    assert verified.json()["reviewed_by"]

    changed = client.patch(
        f"/api/v1/companies/{company_id}/products/{product['id']}",
        headers=headers,
        json={"specifications": {"range": {"mm": 30}}},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["review_status"] == "UNVERIFIED"
    assert changed.json()["reviewed_by"] is None

    outsider = _register_and_login(client, "products-outsider@example.com")
    hidden = client.get(
        f"/api/v1/companies/{company_id}/products/{product['id']}",
        headers=outsider,
    )
    assert hidden.status_code == 404


def test_eligibility_reports_use_verified_facts_and_keep_history(client):
    headers = _register_and_login(client, "eligibility-facts@example.com")
    company_id = _create_company(client, headers, "Facts Company")
    source = _verified_document(client, headers, company_id, "Annual turnover amount: 125")
    fact_response = client.post(
        f"/api/v1/companies/{company_id}/facts",
        headers=headers,
        json={
            "document_id": source["id"],
            "fact_key": "annual_turnover",
            "fact_value": {"amount": 125},
            "page_number": 1,
            "source_locator": "page:1",
            "supporting_text": "amount: 125",
        },
    )
    assert fact_response.status_code == 201, fact_response.text
    fact = fact_response.json()
    reviewed_fact = client.patch(
        f"/api/v1/companies/{company_id}/facts/{fact['id']}",
        headers=headers,
        json={"verification_status": "HUMAN_VERIFIED"},
    )
    assert reviewed_fact.status_code == 200, reviewed_fact.text

    tender = _create_tender(client, headers, company_id)
    requirement = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/requirements",
        headers=headers,
        json={
            "kind": "financial",
            "description": "Annual turnover must be at least 100",
            "evaluation_rule": {
                "type": "company_fact",
                "fact_key": "annual_turnover",
                "value_path": "amount",
                "operator": "gte",
                "expected_value": 100,
            },
        },
    )
    assert requirement.status_code == 201, requirement.text

    evaluated = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/eligibility/evaluate",
        headers=headers,
    )
    assert evaluated.status_code == 201, evaluated.text
    report = evaluated.json()
    assert report["status"] == "READY_FOR_HUMAN_REVIEW"
    result = report["results"]["requirements"][0]
    assert result["outcome"] == "MET"
    assert result["evidence"][0]["fact_id"] == fact["id"]
    assert result["evidence"][0]["document_id"] == source["id"]
    assert "not a legal eligibility decision" in report["results"]["status_explanation"]

    second = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/eligibility/evaluate",
        headers=headers,
    )
    assert second.status_code == 201
    history = client.get(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/eligibility/checks",
        headers=headers,
    )
    assert history.status_code == 200
    assert len(history.json()) == 2
    assert all(check["created_by"] for check in history.json())

    outsider = _register_and_login(client, "eligibility-outsider@example.com")
    hidden = client.get(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/eligibility/checks",
        headers=outsider,
    )
    assert hidden.status_code == 404


def test_product_comparison_requires_reviewed_product_and_current_evidence(client):
    headers = _register_and_login(client, "eligibility-products@example.com")
    company_id = _create_company(client, headers, "Product Evaluation Company")
    source = _verified_document(client, headers, company_id, "Capacity: 24 units")
    product_response = client.post(
        f"/api/v1/companies/{company_id}/products",
        headers=headers,
        json={"name": "Capacity Unit", "specifications": {"capacity": 24}},
    )
    assert product_response.status_code == 201, product_response.text
    product = product_response.json()
    linked = client.post(
        f"/api/v1/companies/{company_id}/products/{product['id']}/documents",
        headers=headers,
        json={"document_id": source["id"]},
    )
    assert linked.status_code == 201
    reviewed = client.patch(
        f"/api/v1/companies/{company_id}/products/{product['id']}/review",
        headers=headers,
        json={"status": "HUMAN_VERIFIED"},
    )
    assert reviewed.status_code == 200

    tender = _create_tender(client, headers, company_id)
    requirement = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/requirements",
        headers=headers,
        json={
            "kind": "technical",
            "description": "Capacity must be at least 20",
            "evaluation_rule": {
                "type": "product_specification",
                "value_path": "capacity",
                "operator": "gte",
                "expected_value": 20,
            },
        },
    )
    assert requirement.status_code == 201, requirement.text
    evaluated = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/eligibility/evaluate",
        headers=headers,
    )
    assert evaluated.status_code == 201, evaluated.text
    result = evaluated.json()["results"]["requirements"][0]
    assert result["outcome"] == "MET"
    assert result["product_comparisons"][0]["product_id"] == product["id"]
    assert result["product_comparisons"][0]["source_document_ids"] == [source["id"]]

    client.patch(
        f"/api/v1/companies/{company_id}/products/{product['id']}",
        headers=headers,
        json={"specifications": {"capacity": 10}},
    )
    rechecked = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender['id']}/eligibility/evaluate",
        headers=headers,
    )
    assert rechecked.status_code == 201
    rechecked_result = rechecked.json()["results"]["requirements"][0]
    assert rechecked_result["outcome"] == "UNKNOWN"
    assert rechecked_result["product_comparisons"] == []

