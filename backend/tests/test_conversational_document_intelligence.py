from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace

import pymupdf
import pytest
from openpyxl import Workbook

from app.db.models import ConversationMessage, new_id
from app.db.session import SessionLocal
from app.services.agent_tools import AgentToolRegistry
from app.services.chat_agent import ChatAgent
from app.services.commercial_preparation import preview_commercial_bid
from app.services.document_inspection import inspect_document_bytes
from app.services.document_provenance import validate_source_snapshot
from app.services.tender_intelligence import analyze_tender_sources, search_tender_evidence


def _register_and_create_scope(client, email: str):
    password = "correct-horse-battery"
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Intelligence User", "password": password},
    )
    assert registered.status_code == 201
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    company = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "Intelligence Company"},
    )
    assert company.status_code == 201
    tender = client.post(
        f"/api/v1/companies/{company.json()['id']}/tenders",
        headers=headers,
        json={"external_id": "GEM-INTEL-1", "title": "Intelligence tender"},
    )
    assert tender.status_code == 201
    conversation = client.post(
        f"/api/v1/companies/{company.json()['id']}/conversations",
        headers=headers,
        json={"title": "Commercial review"},
    )
    assert conversation.status_code == 201
    return headers, company.json()["id"], tender.json()["id"], conversation.json()["id"]


def _pdf(text: str) -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((48, 48), text)
    content = document.tobytes()
    document.close()
    return content


def _upload_tender_pdf(client, headers, company_id, tender_id, text: str):
    response = client.post(
        f"/api/v1/companies/{company_id}/tenders/{tender_id}/documents",
        headers=headers,
        data={"document_type": "financial"},
        files={"file": ("financial.pdf", _pdf(text), "application/pdf")},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_tender_analysis_finds_cited_annexure_candidates_and_dynamic_passages(client):
    headers, company_id, tender_id, _ = _register_and_create_scope(
        client, "intel-search@example.com"
    )
    _upload_tender_pdf(
        client,
        headers,
        company_id,
        tender_id,
        "Annexure III: Submit the bidder declaration.\nPrice is INR 1250 for 2 units.",
    )
    db = SessionLocal()
    try:
        analysis = analyze_tender_sources(db, company_id=company_id, tender_id=tender_id)
        candidate = next(
            row for row in analysis["annexure_candidates"] if "Annexure III" in row["quote"]
        )
        assert candidate["review_state"] == "candidate_requires_confirmation"
        assert candidate["source_locator"] == "page:1"
        assert candidate["page_number"] == 1
        result = search_tender_evidence(
            db,
            company_id=company_id,
            tender_id=tender_id,
            query="price units",
        )
        assert any("INR 1250" in row["quote"] for row in result["results"])
        with pytest.raises(ValueError, match="Tender not found"):
            analyze_tender_sources(db, company_id="another-tenant", tender_id=tender_id)
    finally:
        db.close()


def test_tender_sourced_draft_records_quote_and_detects_superseded_source(client):
    headers, company_id, tender_id, _ = _register_and_create_scope(
        client, "intel-draft@example.com"
    )
    quote = "The bidder shall submit signed Annexure III by 30 June."
    source = _upload_tender_pdf(client, headers, company_id, tender_id, quote)
    created = client.post(
        f"/api/v1/companies/{company_id}/generated-documents",
        headers=headers,
        json={
            "title": "Annexure response",
            "tender_id": tender_id,
            "sections": [
                {
                    "heading": "Submission requirement",
                    "body": "Prepare the signed Annexure III response for review.",
                    "tender_sources": [
                        {
                            "document_id": source["id"],
                            "quote": quote,
                            "source_locator": "page:1",
                            "page_number": 1,
                        }
                    ],
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    generated = created.json()
    assert generated["status"] == "draft"
    assert generated["source_snapshot"][0]["quote"] == quote
    downloaded = client.get(
        f"/api/v1/companies/{company_id}/generated-documents/{generated['id']}/download",
        headers=headers,
    )
    assert downloaded.status_code == 200
    from docx import Document

    generated_docx = Document(BytesIO(downloaded.content))
    paragraphs = "\n".join(paragraph.text for paragraph in generated_docx.paragraphs)
    assert quote in paragraphs
    db = SessionLocal()
    try:
        validator = object.__new__(ChatAgent)
        validator.db = db
        validator.company = SimpleNamespace(id=company_id)
        report = validator._validate_generated_document(generated["id"])
        assert report["validation_status"] == "VALID_FOR_HUMAN_REVIEW"
        assert report["hash_valid"] and report["archive_valid"]
    finally:
        db.close()

    invalid_quote = client.post(
        f"/api/v1/companies/{company_id}/generated-documents",
        headers=headers,
        json={
            "title": "Untraceable response",
            "tender_id": tender_id,
            "sections": [
                {
                    "heading": "Unsupported",
                    "body": "An invented condition.",
                    "tender_sources": [
                        {"document_id": source["id"], "quote": "This was never in the tender."}
                    ],
                }
            ],
        },
    )
    assert invalid_quote.status_code == 422

    _upload_tender_pdf(
        client,
        headers,
        company_id,
        tender_id,
        "Corrigendum: The submission date is now 30 July.",
    )
    db = SessionLocal()
    try:
        from app.db.models import GeneratedDocument

        record = db.get(GeneratedDocument, generated["id"])
        provenance = validate_source_snapshot(
            db,
            company_id=company_id,
            document=record,
            today=datetime.now(UTC).date(),
        )
        assert provenance["status"] == "STALE_OR_INVALID"
    finally:
        db.close()


def test_commercial_preview_requires_cited_values_and_does_not_persist(client):
    headers, company_id, tender_id, conversation_id = _register_and_create_scope(
        client, "intel-commercial@example.com"
    )
    db = SessionLocal()
    message_id = new_id()
    try:
        db.add(
            ConversationMessage(
                id=message_id,
                company_id=company_id,
                conversation_id=conversation_id,
                role="user",
                content="Quote 2 units at INR 1,250 each, tax 18 percent, and freight 10.",
                attachments=[],
                details={},
            )
        )
        db.commit()
        item = {
            "item_id": "line-1",
            "description": "Mock equipment",
            "quantity": "2",
            "unit_price": "1250",
            "tax_rate": "18",
            "freight": "10",
            "additional_charges": "0",
            "source_type": "user_message",
            "source_id": message_id,
            "source_quote": "Quote 2 units at INR 1,250 each, tax 18 percent, and freight 10.",
        }
        preview = preview_commercial_bid(
            db,
            company_id=company_id,
            conversation_id=conversation_id,
            tender_id=tender_id,
            currency="INR",
            items=[item],
        )
        assert preview["items"][0]["line_total"] == "2960.00"
        assert preview["persisted"] is False
        bad_price = {**item, "unit_price": "1200"}
        with pytest.raises(ValueError, match="must appear in the cited quote"):
            preview_commercial_bid(
                db,
                company_id=company_id,
                conversation_id=conversation_id,
                tender_id=tender_id,
                currency="INR",
                items=[bad_price],
            )
    finally:
        db.close()


def test_multiformat_inspection_reports_structure():
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Price Schedule"
    worksheet.append(["Item", "Quantity", "Unit price"])
    worksheet.append(["Equipment", 2, 1250])
    xlsx = BytesIO()
    workbook.save(xlsx)
    workbook.close()
    inspection = inspect_document_bytes(filename="boq.xlsx", content=xlsx.getvalue())
    assert inspection["structure"]["kind"] == "spreadsheet"
    assert inspection["structure"]["sheets"][0]["name"] == "Price Schedule"
    assert inspection["structure"]["sheets"][0]["preview_rows"][1][2] == "1250"


def test_conversational_agent_registers_milestone_four_tools():
    agent = object.__new__(ChatAgent)
    agent.registry = AgentToolRegistry()
    agent.browser_context_consent = False
    agent._register_tools()
    names = {tool["name"] for tool in agent.registry.declarations()}
    assert {
        "analyze_tender_sources",
        "search_tender_evidence",
        "inspect_saved_document",
        "check_bid_readiness",
        "create_source_backed_draft",
        "validate_generated_document",
        "preview_commercial_bid",
    }.issubset(names)
