def _register_company_tender(client, email="execution@example.com"):
    password = "correct-horse-battery"
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Execution User", "password": password},
    )
    assert registered.status_code == 201
    logged_in = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert logged_in.status_code == 200
    headers = {"Authorization": f"Bearer {logged_in.json()['access_token']}"}
    company = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "Execution Test Company"},
    )
    assert company.status_code == 201
    tender = client.post(
        f"/api/v1/companies/{company.json()['id']}/tenders",
        headers=headers,
        json={
            "external_id": "GEM-EXEC-1",
            "title": "Execution state machine tender",
        },
    )
    assert tender.status_code == 201
    return headers, company.json()["id"], tender.json()["id"]


def test_persistent_execution_state_transitions_pause_resume_and_retry(client):
    headers, company_id, tender_id = _register_company_tender(client)
    base = f"/api/v1/companies/{company_id}/tenders/{tender_id}/executions"

    started = client.post(base, headers=headers)
    assert started.status_code == 200, started.text
    execution_id = started.json()["id"]
    assert started.json()["stage"] == "TENDER_SELECTED"
    assert started.json()["status"] == "active"

    repeated = client.post(base, headers=headers)
    assert repeated.status_code == 200
    assert repeated.json()["id"] == execution_id

    analyzed = client.post(
        f"{base}/{execution_id}/transition",
        headers=headers,
        json={
            "to_stage": "TENDER_ANALYSIS_PENDING",
            "current_operation": "Extract tender requirements",
        },
    )
    assert analyzed.status_code == 200, analyzed.text
    assert analyzed.json()["previous_stage"] == "TENDER_SELECTED"
    assert len(analyzed.json()["checkpoints"]) == 1

    invalid = client.post(
        f"{base}/{execution_id}/transition",
        headers=headers,
        json={"to_stage": "COMMERCIAL_BID_READY"},
    )
    assert invalid.status_code == 409

    paused = client.post(
        f"{base}/{execution_id}/pause",
        headers=headers,
        json={"reason": "Waiting for portal session"},
    )
    assert paused.status_code == 200
    assert paused.json()["stage"] == "PAUSED"
    assert paused.json()["status"] == "paused"
    assert paused.json()["paused_at"] is not None

    blocked = client.post(
        f"{base}/{execution_id}/transition",
        headers=headers,
        json={"to_stage": "TENDER_ANALYZED"},
    )
    assert blocked.status_code == 409

    resumed = client.post(
        f"{base}/{execution_id}/resume",
        headers=headers,
        json={"reason": "Browser session available"},
    )
    assert resumed.status_code == 200
    assert resumed.json()["stage"] == "TENDER_ANALYSIS_PENDING"
    assert resumed.json()["status"] == "active"

    retried = client.post(
        f"{base}/{execution_id}/retry",
        headers=headers,
        json={"reason": "Retry document extraction"},
    )
    assert retried.status_code == 200
    assert retried.json()["retry_count"] == 1

    fetched = client.get(f"{base}/{execution_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["id"] == execution_id
    assert len(fetched.json()["checkpoints"]) >= 4


def test_execution_is_cancelled_and_isolated_between_companies(client):
    headers, company_id, tender_id = _register_company_tender(client)
    base = f"/api/v1/companies/{company_id}/tenders/{tender_id}/executions"
    started = client.post(base, headers=headers)
    assert started.status_code == 200
    execution_id = started.json()["id"]

    cancelled = client.post(
        f"{base}/{execution_id}/cancel",
        headers=headers,
        json={"reason": "User cancelled preparation"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["stage"] == "CANCELLED"
    assert cancelled.json()["status"] == "cancelled"

    retry = client.post(
        f"{base}/{execution_id}/retry",
        headers=headers,
        json={"reason": "Should not retry"},
    )
    assert retry.status_code == 409

    password = "other-horse-battery"
    other_register = client.post(
        "/api/v1/auth/register",
        json={
            "email": "other-execution@example.com",
            "full_name": "Other Execution User",
            "password": password,
        },
    )
    assert other_register.status_code == 201
    other_login = client.post(
        "/api/v1/auth/login",
        json={"email": "other-execution@example.com", "password": password},
    )
    other_headers = {"Authorization": f"Bearer {other_login.json()['access_token']}"}
    forbidden = client.get(f"{base}/{execution_id}", headers=other_headers)
    assert forbidden.status_code in {403, 404}
