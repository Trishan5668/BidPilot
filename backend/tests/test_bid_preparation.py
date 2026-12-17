import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func

from app.core.config import Settings, get_settings
from app.db.models import (
    AIUsageRecord,
    AuditLog,
    BidExecution,
    Requirement,
    Tender,
    TenderDocument,
    User,
)
from app.db.session import SessionLocal
from app.services.gemini_orchestration import GeminiOrchestrator


def _register_company_tender(client, email="preparation@example.com"):
    password = "correct-horse-battery"
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Preparation User", "password": password},
    )
    assert registered.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    company = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "Preparation Mock Company"},
    )
    assert company.status_code == 201
    tender = client.post(
        f"/api/v1/companies/{company.json()['id']}/tenders",
        headers=headers,
        json={"external_id": "GEM-PREP-1", "title": "Preparation tender"},
    )
    assert tender.status_code == 201
    return headers, company.json()["id"], tender.json()["id"]


def test_commercial_bid_uses_decimal_calculation_and_requires_approval(client):
    headers, company_id, tender_id = _register_company_tender(client)
    execution = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/executions",
        headers=headers,
    )
    assert execution.status_code == 200

    response = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/commercial-bid",
        headers=headers,
        json={
            "execution_id": execution.json()["id"],
            "currency": "INR",
            "items": [
                {
                    "item_id": "line-1",
                    "description": "Mock hardware",
                    "quantity": "3",
                    "unit": "each",
                    "unit_price": "100.125",
                    "tax_rate": "18",
                    "freight": "10",
                    "additional_charges": "5",
                    "source": "Approved mock commercial value",
                    "approved": True,
                }
            ],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["totals"]["grand_total"] == "369.45"
    assert len(response.json()["content_hash"]) == 64
    assert response.json()["validation_errors"] == []


def test_technical_bid_marks_missing_evidence_and_annexure_reconciliation(client):
    headers, company_id, tender_id = _register_company_tender(
        client,
        email="technical-preparation@example.com",
    )
    execution = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/executions",
        headers=headers,
    )
    assert execution.status_code == 200
    db = SessionLocal()
    try:
        tender = db.get(Tender, tender_id)
        document = TenderDocument(
            id="tender-doc-1",
            tender_id=tender_id,
            filename="Annexure A form.docx",
            storage_key="mock/tender.docx",
            document_type="annexure",
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            size_bytes=12,
            sha256="b" * 64,
            version_number=1,
            extraction_status="READY",
            extraction_method="local",
            extracted_text="The bidder must submit Annexure A.",
            source_map=[{"locator": "p-1", "page_number": 1}],
            character_count=31,
            uploaded_by=tender.created_by,
        )
        db.add(document)
        db.flush()
        requirement = Requirement(
            id="requirement-1",
            tender_id=tender_id,
            kind="technical",
            description="Submit mandatory Annexure A declaration.",
            category="annexure",
            title="Annexure A",
            source_document_id=document.id,
            source_evidence={
                "quote": "The bidder must submit Annexure A.",
                "source_locator": "p-1",
                "page_number": 1,
            },
            evidence_references=[],
            is_mandatory=True,
            completion_status="UNRESOLVED",
        )
        db.add(requirement)
        db.commit()
    finally:
        db.close()

    reconciled = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/requirements/reconcile",
        headers=headers,
    )
    assert reconciled.status_code == 200
    assert reconciled.json()["requirements"][0]["status"] == "TEMPLATE_FOUND"

    technical = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/technical-bid",
        headers=headers,
        params={"execution_id": execution.json()["id"]},
    )
    assert technical.status_code == 200, technical.text
    assert technical.json()["readiness"]["field_count"] == 1
    assert technical.json()["fields"][0]["status"] == "EVIDENCE_MISSING"
    assert technical.json()["readiness"]["ready"] is False


def test_gemini_orchestrator_rejects_unknown_tool_and_disables_by_default(client):
    headers, company_id, tender_id = _register_company_tender(
        client,
        email="orchestration@example.com",
    )
    execution = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/executions",
        headers=headers,
    )
    assert execution.status_code == 200
    response = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/gemini-orchestrate",
        headers=headers,
        json={
            "execution_id": execution.json()["id"],
            "goal": "Reconcile requirements",
            "external_ai_consent": True,
        },
    )
    assert response.status_code == 409
    smoke_test = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/gemini-smoke-test",
        headers=headers,
        json={
            "execution_id": execution.json()["id"],
            "external_ai_consent": True,
        },
    )
    assert smoke_test.status_code == 409

    db = SessionLocal()
    try:
        tender = db.get(Tender, tender_id)
        bid_execution = db.get(BidExecution, execution.json()["id"])
        user = db.get(User, tender.created_by)
        orchestrator = GeminiOrchestrator(
            db,
            company_id=company_id,
            tender=tender,
            execution=bid_execution,
            user=user,
            settings=get_settings(),
        )
        result = orchestrator.execute_tool("delete_database", {})
        assert result["error"] == "INVALID_TOOL_ARGUMENT"
    finally:
        db.close()


def test_gemini_function_call_is_validated_scoped_and_usage_logged(client, monkeypatch):
    headers, company_id, tender_id = _register_company_tender(
        client,
        email="gemini-mock@example.com",
    )
    execution_response = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/executions",
        headers=headers,
    )
    assert execution_response.status_code == 200
    usage_steps = iter(
        [
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "reconcile_tender_requirements",
                                        "args": {},
                                    }
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 30, "candidatesTokenCount": 8},
            },
            {
                "candidates": [
                    {"content": {"parts": [{"text": '{"ok": true}'}]}}
                ],
                "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 6},
            },
        ]
    )
    request_data = []

    def mock_post(_client, url, *, headers, json):
        request_data.append((url, headers, json))
        return httpx.Response(200, json=next(usage_steps))

    monkeypatch.setattr(httpx.Client, "post", mock_post)
    settings = Settings(
        _env_file=None,
        app_env="test",
        secret_key="test-secret-key-not-for-production-123456",
        ai_enabled=True,
        gemini_api_key=SecretStr("mock-gemini-secret"),
        ai_monthly_token_limit=100_000,
        ai_max_output_tokens=256,
    )
    db = SessionLocal()
    try:
        tender = db.get(Tender, tender_id)
        execution = db.get(BidExecution, execution_response.json()["id"])
        user = db.get(User, tender.created_by)
        orchestrator = GeminiOrchestrator(
            db,
            company_id=company_id,
            tender=tender,
            execution=execution,
            user=user,
            settings=settings,
        )
        outcome = orchestrator.run_goal("Reconcile tender requirements")
        assert outcome.tool_calls[0]["name"] == "reconcile_tender_requirements"
        assert outcome.input_tokens == 70
        assert outcome.output_tokens == 14
        assert request_data[0][1]["x-goog-api-key"] == "mock-gemini-secret"
        assert "mock-gemini-secret" not in str(request_data[0][2])
        assert len(request_data) == 2
        usage = (
            db.query(AIUsageRecord)
            .filter_by(company_id=company_id, task_type="gemini_orchestration")
            .one()
        )
        assert usage.input_tokens == 70
        assert usage.output_tokens == 14
    finally:
        db.close()


def test_gemini_smoke_test_is_non_mutating_scoped_and_usage_logged(client, monkeypatch):
    headers, company_id, tender_id = _register_company_tender(
        client,
        email="gemini-smoke@example.com",
    )
    execution_response = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/executions",
        headers=headers,
    )
    assert execution_response.status_code == 200
    settings = Settings(
        _env_file=None,
        app_env="test",
        secret_key="test-secret-key-not-for-production-123456",
        ai_enabled=True,
        gemini_api_key=SecretStr("mock-gemini-secret"),
        ai_monthly_token_limit=100_000,
        ai_max_output_tokens=256,
    )
    monkeypatch.setattr("app.api.routes.bid_preparation.get_settings", lambda: settings)
    requests = []
    smoke_responses = iter(
        [
            "BIDPILOT_GEMINI_SMOKE_OK",
            "unexpected provider response",
        ]
    )

    def mock_post(_client, url, *, headers, json):
        requests.append((url, headers, json))
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": next(smoke_responses)}]}}],
                "usageMetadata": {"promptTokenCount": 28, "candidatesTokenCount": 9},
            },
        )

    monkeypatch.setattr(httpx.Client, "post", mock_post)
    response = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/gemini-smoke-test",
        headers=headers,
        json={
            "execution_id": execution_response.json()["id"],
            "external_ai_consent": True,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "status": "PASS",
        "model": "gemini-2.5-flash",
        "input_tokens": 28,
        "output_tokens": 9,
    }
    assert "tools" not in requests[0][2]
    assert requests[0][1]["x-goog-api-key"] == "mock-gemini-secret"
    assert "mock-gemini-secret" not in str(requests[0][2])
    invalid_response = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/gemini-smoke-test",
        headers=headers,
        json={
            "execution_id": execution_response.json()["id"],
            "external_ai_consent": True,
        },
    )
    assert invalid_response.status_code == 503
    assert "mock-gemini-secret" not in invalid_response.text
    db = SessionLocal()
    try:
        usage = (
            db.query(AIUsageRecord)
            .filter_by(company_id=company_id, task_type="gemini_smoke_test")
            .one()
        )
        assert usage.input_tokens == 28
        assert usage.output_tokens == 9
        assert (
            db.query(AIUsageRecord)
            .filter_by(company_id=company_id, task_type="gemini_smoke_test_failed")
            .count()
            == 1
        )
        assert (
            db.query(AuditLog)
            .filter_by(company_id=company_id, action="gemini.smoke_test.completed")
            .count()
            == 1
        )
        assert (
            db.query(Requirement)
            .filter_by(tender_id=tender_id)
            .count()
            == 0
        )
    finally:
        db.close()


def test_gemini_timeout_is_audited_without_leaking_credentials(client, monkeypatch):
    headers, company_id, tender_id = _register_company_tender(
        client,
        email="gemini-timeout@example.com",
    )
    execution_response = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/executions",
        headers=headers,
    )
    monkeypatch.setattr(
        httpx.Client,
        "post",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(httpx.TimeoutException("timeout")),
    )
    settings = Settings(
        _env_file=None,
        app_env="test",
        secret_key="test-secret-key-not-for-production-123456",
        ai_enabled=True,
        gemini_api_key=SecretStr("never-log-this"),
        ai_monthly_token_limit=100_000,
        ai_max_output_tokens=256,
    )
    db = SessionLocal()
    try:
        tender = db.get(Tender, tender_id)
        execution = db.get(BidExecution, execution_response.json()["id"])
        user = db.get(User, tender.created_by)
        orchestrator = GeminiOrchestrator(
            db,
            company_id=company_id,
            tender=tender,
            execution=execution,
            user=user,
            settings=settings,
        )
        with pytest.raises(RuntimeError, match="failed safely"):
            orchestrator.run_goal("harmless request")
        failed_usage = (
            db.query(AIUsageRecord)
            .filter_by(
                company_id=company_id,
                task_type="gemini_orchestration_failed",
            )
            .one()
        )
        assert failed_usage.input_tokens > 0
        audit = (
            db.query(func.count())
            .select_from(AuditLog)
            .filter_by(
                company_id=company_id,
                action="gemini.orchestration_failed",
            )
            .scalar()
        )
        assert audit == 1
    finally:
        db.close()
