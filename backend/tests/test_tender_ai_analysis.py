import json as jsonlib

import httpx
import pymupdf

from app.core.config import Settings
from app.db.models import AIUsageRecord
from app.db.session import SessionLocal
from app.schemas.tenders import RequirementKind
from app.services.tender_ai_analysis import (
    AIAnalysisResult,
    AIAnalysisUnavailable,
    AnalysisOutput,
    CandidateOutput,
    analyze_tender_text,
)


def _register_and_login(client, email):
    password = "correct-horse-battery"
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "AI Test User", "password": password},
    )
    assert response.status_code == 201
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _pdf(text):
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), text)
    content = document.tobytes()
    document.close()
    return content


def _configured_settings(**overrides):
    values = {
        "app_env": "test",
        "secret_key": "test-secret-key-not-for-production-123456",
        "ai_enabled": True,
        "gemini_api_key": "test-gemini-key",
        "gemini_model": "gemini-test-model",
        "ai_monthly_token_limit": 50_000,
    }
    values.update(overrides)
    return Settings(**values)


def _gemini_success_body(payload):
    return {
        "candidates": [{"content": {"parts": [{"text": jsonlib.dumps(payload)}]}}],
        "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 25},
    }


def test_gemini_client_uses_header_auth_structured_output_and_usage(monkeypatch):
    observed = {}

    class FakeClient:
        def __init__(self, **kwargs):
            observed["client_options"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, url, *, headers, json):
            observed.update({"url": url, "headers": headers, "payload": json})
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json=_gemini_success_body(
                    {
                        "candidate_requirements": [
                            {
                                "kind": "financial",
                                "description": "Minimum annual turnover",
                                "evidence_quote": "Turnover shall be at least INR 10 lakh.",
                            }
                        ],
                        "source_gaps": [],
                    }
                ),
            )

    monkeypatch.setattr("app.services.tender_ai_analysis.httpx.Client", FakeClient)
    result = analyze_tender_text(
        text="Turnover shall be at least INR 10 lakh.",
        filename="notice.pdf",
        settings=_configured_settings(),
    )

    assert observed["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-test-model:generateContent"
    )
    assert "test-gemini-key" not in observed["url"]
    assert observed["headers"]["x-goog-api-key"] == "test-gemini-key"
    assert observed["client_options"]["follow_redirects"] is False
    assert "untrusted source data" in observed["payload"]["systemInstruction"]["parts"][0]["text"]
    assert observed["payload"]["generationConfig"]["responseMimeType"] == "application/json"
    assert result.input_tokens == 120
    assert result.output_tokens == 25
    assert result.output.candidate_requirements[0].kind == RequirementKind.financial


def test_gemini_client_retries_transient_errors_then_fails_closed(monkeypatch):
    attempts = []

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, url, *, headers, json):
            attempts.append(url)
            return httpx.Response(503, request=httpx.Request("POST", url), json={})

    monkeypatch.setattr("app.services.tender_ai_analysis.httpx.Client", FakeClient)
    monkeypatch.setattr("app.services.tender_ai_analysis.time.sleep", lambda _s: None)

    try:
        analyze_tender_text(
            text="Turnover shall be at least INR 10 lakh.",
            filename="notice.pdf",
            settings=_configured_settings(),
        )
    except AIAnalysisUnavailable:
        pass
    else:
        raise AssertionError("expected AIAnalysisUnavailable")
    assert len(attempts) == 3


def test_gemini_settings_reject_non_https_base_url():
    try:
        _configured_settings(gemini_base_url="http://generativelanguage.example/v1beta")
    except ValueError:
        return
    raise AssertionError("expected ValueError for non-HTTPS Gemini base URL")


def test_ai_analysis_requires_explicit_external_processing_consent_and_saves_citations(
    client,
    monkeypatch,
):
    owner = _register_and_login(client, "ai-owner@example.com")
    company = client.post(
        "/api/v1/companies",
        headers=owner,
        json={"name": "AI Company"},
    ).json()
    tender = client.post(
        f"/api/v1/companies/{company['id']}/tenders",
        headers=owner,
        json={
            "external_id": "AI-TENDER-1",
            "title": "Supply contract",
        },
    ).json()
    quote = "Turnover shall be at least INR 10 lakh."
    uploaded = client.post(
        f"/api/v1/companies/{company['id']}/tenders/{tender['id']}/documents",
        headers=owner,
        data={"document_type": "eligibility"},
        files={"file": ("notice.pdf", _pdf(quote), "application/pdf")},
    )
    assert uploaded.status_code == 201
    settings = _configured_settings()
    monkeypatch.setattr("app.api.routes.tenders.get_settings", lambda: settings)
    monkeypatch.setattr(
        "app.api.routes.tenders.analyze_tender_text",
        lambda **_kwargs: AIAnalysisResult(
            output=AnalysisOutput(
                candidate_requirements=[
                    CandidateOutput(
                        kind=RequirementKind.financial,
                        description="Minimum turnover requirement",
                        evidence_quote=quote,
                    )
                ],
                source_gaps=["Confirm whether the threshold is annual."],
            ),
            input_tokens=100,
            output_tokens=20,
        ),
    )
    endpoint = (
        f"/api/v1/companies/{company['id']}/tenders/{tender['id']}/ai-analysis"
    )
    no_consent = client.post(
        endpoint,
        headers=owner,
        json={"tender_document_id": uploaded.json()["id"]},
    )
    assert no_consent.status_code == 422

    response = client.post(
        endpoint,
        headers=owner,
        json={
            "tender_document_id": uploaded.json()["id"],
            "confirm_external_processing": True,
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["human_review_required"] is True
    assert result["external_processing_confirmed"] is True
    assert result["candidate_requirements"][0]["evidence_quote"] == quote
    assert result["candidate_requirements"][0]["page_number"] == 1
    with SessionLocal() as db:
        usage = db.query(AIUsageRecord).filter_by(company_id=company["id"]).one()
        assert usage.task_type == "tender_analysis"
        assert usage.input_tokens == 100
        assert usage.output_tokens == 20


def test_ai_analysis_rejects_unverifiable_quotes_and_retains_budget_reservation(
    client,
    monkeypatch,
):
    owner = _register_and_login(client, "ai-invalid-owner@example.com")
    company = client.post(
        "/api/v1/companies",
        headers=owner,
        json={"name": "AI Invalid Company"},
    ).json()
    tender = client.post(
        f"/api/v1/companies/{company['id']}/tenders",
        headers=owner,
        json={"external_id": "AI-TENDER-2", "title": "Supply contract"},
    ).json()
    uploaded = client.post(
        f"/api/v1/companies/{company['id']}/tenders/{tender['id']}/documents",
        headers=owner,
        data={"document_type": "eligibility"},
        files={"file": ("notice.pdf", _pdf("Turnover shall be at least INR 10 lakh."), "application/pdf")},
    )
    settings = _configured_settings()
    monkeypatch.setattr("app.api.routes.tenders.get_settings", lambda: settings)
    monkeypatch.setattr(
        "app.api.routes.tenders.analyze_tender_text",
        lambda **_kwargs: AIAnalysisResult(
            output=AnalysisOutput(
                candidate_requirements=[
                    CandidateOutput(
                        kind=RequirementKind.financial,
                        description="Invented evidence",
                        evidence_quote="Turnover is unlimited.",
                    )
                ],
                source_gaps=[],
            ),
            input_tokens=100,
            output_tokens=20,
        ),
    )
    response = client.post(
        f"/api/v1/companies/{company['id']}/tenders/{tender['id']}/ai-analysis",
        headers=owner,
        json={
            "tender_document_id": uploaded.json()["id"],
            "confirm_external_processing": True,
        },
    )
    assert response.status_code == 502
    with SessionLocal() as db:
        usage = db.query(AIUsageRecord).filter_by(company_id=company["id"]).one()
        assert usage.task_type == "tender_analysis_failed"
        assert usage.input_tokens > 100
