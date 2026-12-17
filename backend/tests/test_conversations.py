from copy import deepcopy

import pymupdf
from pydantic import SecretStr

from app.core.config import get_settings


def _login_and_company(client, email: str, company_name: str):
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Conversation Tester",
            "password": "correct-horse-battery",
        },
    )
    assert registered.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "correct-horse-battery"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    company = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": company_name},
    )
    assert company.status_code == 201
    return headers, company.json()["id"]


def _conversation(client, headers, company_id):
    response = client.post(
        f"/api/v1/companies/{company_id}/conversations",
        headers=headers,
        json={"title": "New conversation"},
    )
    assert response.status_code == 201
    return response.json()


def test_conversation_lifecycle_is_company_scoped(client):
    headers, company_id = _login_and_company(
        client, "chat-lifecycle@example.com", "Chat Lifecycle Company"
    )
    other_company = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "Separate Client"},
    ).json()["id"]
    conversation = _conversation(client, headers, company_id)
    path = f"/api/v1/companies/{company_id}/conversations/{conversation['id']}"

    renamed = client.patch(path, headers=headers, json={"title": "Tender review"})
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Tender review"

    cross_company = client.get(
        f"/api/v1/companies/{other_company}/conversations/{conversation['id']}/messages",
        headers=headers,
    )
    assert cross_company.status_code == 404

    pdf = pymupdf.open()
    pdf.new_page().insert_text((40, 50), "Other company evidence")
    pdf_bytes = pdf.tobytes()
    pdf.close()
    other_document = client.post(
        f"/api/v1/companies/{other_company}/documents",
        headers=headers,
        data={"category": "other"},
        files={"file": ("other-company.pdf", pdf_bytes, "application/pdf")},
    )
    assert other_document.status_code == 201
    cross_company_attachment = client.post(
        f"/api/v1/companies/{company_id}/conversations/{conversation['id']}/messages",
        headers=headers,
        json={
            "content": "Read this file",
            "attachment_ids": [other_document.json()["id"]],
            "external_ai_consent": True,
        },
    )
    assert cross_company_attachment.status_code == 404

    archived = client.patch(path, headers=headers, json={"archived": True})
    assert archived.status_code == 200
    assert client.get(f"/api/v1/companies/{company_id}/conversations", headers=headers).json() == []
    assert (
        len(
            client.get(
                f"/api/v1/companies/{company_id}/conversations?include_archived=true",
                headers=headers,
            ).json()
        )
        == 1
    )

    deleted = client.delete(path, headers=headers)
    assert deleted.status_code == 204
    assert client.get(f"{path}/messages", headers=headers).status_code == 404


def test_chat_requires_per_request_external_processing_consent(client):
    headers, company_id = _login_and_company(client, "chat-consent@example.com", "Consent Company")
    conversation = _conversation(client, headers, company_id)
    response = client.post(
        f"/api/v1/companies/{company_id}/conversations/{conversation['id']}/messages",
        headers=headers,
        json={"content": "Read my company files", "external_ai_consent": False},
    )
    assert response.status_code == 422
    messages = client.get(
        f"/api/v1/companies/{company_id}/conversations/{conversation['id']}/messages",
        headers=headers,
    )
    assert messages.json() == []


def test_gemini_function_call_chat_persists_messages_and_real_tool_activity(client, monkeypatch):
    headers, company_id = _login_and_company(client, "chat-tools@example.com", "Tool Scope Company")
    conversation = _conversation(client, headers, company_id)

    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((40, 50), "Conversation attachment evidence")
    pdf_bytes = pdf.tobytes()
    pdf.close()
    uploaded = client.post(
        f"/api/v1/companies/{company_id}/documents",
        headers=headers,
        data={"category": "other"},
        files={"file": ("supporting.pdf", pdf_bytes, "application/pdf")},
    )
    assert uploaded.status_code == 201
    document_id = uploaded.json()["id"]

    responses = [
        {
            "candidates": [
                {
                    "content": {
                        "role": "model",
                        "parts": [
                            {
                                "functionCall": {
                                    "name": "search_tenders",
                                    "args": {"query": "missing reference"},
                                }
                            }
                        ],
                    }
                }
            ],
            "usageMetadata": {"promptTokenCount": 80, "candidatesTokenCount": 12},
        },
        {
            "candidates": [
                {
                    "content": {
                        "role": "model",
                        "parts": [{"text": "No saved tender matched that reference."}],
                    }
                }
            ],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 16},
        },
    ]
    requests = []

    class FakeResponse:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, _url, *, headers, json):
            assert headers["x-goog-api-key"] == "test-gemini-key"
            requests.append(deepcopy(json))
            return FakeResponse(responses.pop(0))

    settings = get_settings().model_copy(
        update={
            "ai_enabled": True,
            "gemini_api_key": SecretStr("test-gemini-key"),
            "ai_monthly_token_limit": 200_000,
        }
    )
    monkeypatch.setattr("app.services.agent_runtime.get_settings", lambda: settings)
    monkeypatch.setattr("app.services.chat_agent.httpx.Client", FakeClient)

    response = client.post(
        f"/api/v1/companies/{company_id}/conversations/{conversation['id']}/messages",
        headers=headers,
        json={
            "content": "Find my missing tender reference",
            "attachment_ids": [document_id],
            "external_ai_consent": True,
        },
    )
    assert response.status_code == 202
    execution = response.json()["execution"]
    assert execution["status"] == "queued"
    finished = client.get(
        f"/api/v1/companies/{company_id}/conversations/{conversation['id']}/executions/{execution['id']}",
        headers=headers,
    ).json()
    assert finished["status"] == "completed", finished["error_message"]
    messages = client.get(
        f"/api/v1/companies/{company_id}/conversations/{conversation['id']}/messages",
        headers=headers,
    ).json()
    assert [item["role"] for item in messages] == ["user", "assistant"]
    assert messages[0]["attachments"][0]["id"] == document_id
    assert messages[1]["content"] == "No saved tender matched that reference."
    assert messages[1]["details"]["activity"][0]["tool"] == "search_tenders"
    assert messages[1]["details"]["activity"][0]["status"] == "completed"
    assert len(requests) == 2
    assert requests[1]["contents"][-1]["role"] == "function"
    assert "functionDeclarations" in requests[0]["tools"][0]
