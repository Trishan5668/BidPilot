def register(client, email="owner@example.com", password="correct-horse-battery"):
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Company Owner", "password": password},
    )
    assert response.status_code == 201
    return email, password


def login(client, email, password):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def auth_header(token):
    return {"Authorization": f"Bearer {token}"}


def test_registration_login_and_company_isolation(client):
    first_email, password = register(client)
    first_token = login(client, first_email, password)
    first_company = client.post(
        "/api/v1/companies",
        headers=auth_header(first_token),
        json={"name": "Northwind Supplies"},
    )
    assert first_company.status_code == 201
    company_id = first_company.json()["id"]

    second_email, second_password = register(client, "other@example.com")
    second_token = login(client, second_email, second_password)
    assert client.get(
        f"/api/v1/companies/{company_id}",
        headers=auth_header(second_token),
    ).status_code == 404
    assert client.get(
        "/api/v1/companies",
        headers=auth_header(second_token),
    ).json() == []


def test_company_dashboard_update_archive_and_access_control(client):
    email, password = register(client)
    token = login(client, email, password)
    headers = auth_header(token)
    company = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "Acme", "legal_name": "Acme Private Limited"},
    ).json()

    summary = client.get("/api/v1/dashboard/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["company_count"] == 1
    assert summary.json()["document_count"] == 0
    assert summary.json()["active_tender_count"] is None

    updated = client.patch(
        f"/api/v1/companies/{company['id']}",
        headers=headers,
        json={"name": "Acme India"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Acme India"
    invalid_name = client.patch(
        f"/api/v1/companies/{company['id']}",
        headers=headers,
        json={"name": None},
    )
    assert invalid_name.status_code == 422

    archived = client.post(f"/api/v1/companies/{company['id']}/archive", headers=headers)
    assert archived.status_code == 200
    assert client.get("/api/v1/companies", headers=headers).json() == []


def test_refresh_rotates_and_logout_revokes_the_current_session(client):
    email, password = register(client)
    token = login(client, email, password)
    old_refresh_cookie = client.cookies.get("bidpilot_refresh")

    refreshed = client.post(
        "/api/v1/auth/refresh",
        headers={"X-Requested-With": "BidPilot"},
    )
    assert refreshed.status_code == 200
    new_token = refreshed.json()["access_token"]
    assert client.cookies.get("bidpilot_refresh") != old_refresh_cookie
    assert client.get("/api/v1/auth/me", headers=auth_header(token)).status_code == 401
    assert client.get("/api/v1/auth/me", headers=auth_header(new_token)).status_code == 200

    assert client.post("/api/v1/auth/logout", headers=auth_header(new_token)).status_code == 200
    assert client.get("/api/v1/auth/me", headers=auth_header(new_token)).status_code == 401


def test_password_policy_and_validation_error_shape(client):
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "weak@example.com", "full_name": "Weak", "password": "short"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.json()["error"]["request_id"]


def test_company_write_requires_owner_or_admin(client):
    owner_email, password = register(client)
    owner_token = login(client, owner_email, password)
    company = client.post(
        "/api/v1/companies",
        headers=auth_header(owner_token),
        json={"name": "Owner Company"},
    ).json()

    viewer_email, viewer_password = register(client, "viewer@example.com")
    viewer_token = login(client, viewer_email, viewer_password)
    from app.db.models import CompanyMember, CompanyRole, User
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        member = CompanyMember(
            company_id=company["id"],
            user_id=db.query(User).filter_by(email=viewer_email).one().id,
            role=CompanyRole.viewer,
        )
        db.add(member)
        db.commit()

    denied = client.patch(
        f"/api/v1/companies/{company['id']}",
        headers=auth_header(viewer_token),
        json={"name": "Should not change"},
    )
    assert denied.status_code == 403
    assert client.get(
        f"/api/v1/companies/{company['id']}",
        headers=auth_header(viewer_token),
    ).status_code == 200
