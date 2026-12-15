def _register_and_login(client, email, full_name):
    password = "correct-horse-battery"
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": full_name, "password": password},
    )
    assert response.status_code == 201
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_company_owner_can_grant_and_revoke_member_roles(client):
    owner = _register_and_login(client, "team-owner@example.com", "Company Owner")
    viewer = _register_and_login(client, "team-viewer@example.com", "Read Only")
    company = client.post(
        "/api/v1/companies",
        headers=owner,
        json={"name": "Team Company"},
    ).json()

    added = client.post(
        f"/api/v1/companies/{company['id']}/members",
        headers=owner,
        json={"email": "TEAM-VIEWER@example.com", "role": "viewer"},
    )
    assert added.status_code == 201, added.text
    assert added.json()["role"] == "viewer"
    assert added.json()["email"] == "team-viewer@example.com"

    duplicate = client.post(
        f"/api/v1/companies/{company['id']}/members",
        headers=owner,
        json={"email": "team-viewer@example.com", "role": "editor"},
    )
    assert duplicate.status_code == 409
    assert client.get(
        f"/api/v1/companies/{company['id']}/members",
        headers=viewer,
    ).status_code == 403

    members = client.get(
        f"/api/v1/companies/{company['id']}/members",
        headers=owner,
    )
    assert members.status_code == 200
    assert {member["role"] for member in members.json()} == {"owner", "viewer"}

    removed = client.delete(
        f"/api/v1/companies/{company['id']}/members/{added.json()['user_id']}",
        headers=owner,
    )
    assert removed.status_code == 204
    assert client.get(
        f"/api/v1/companies/{company['id']}",
        headers=viewer,
    ).status_code == 404


def test_admin_cannot_grant_admin_or_remove_owner(client):
    owner = _register_and_login(client, "team-owner-2@example.com", "Company Owner")
    admin = _register_and_login(client, "team-admin@example.com", "Company Admin")
    company = client.post(
        "/api/v1/companies",
        headers=owner,
        json={"name": "Admin Company"},
    ).json()
    added = client.post(
        f"/api/v1/companies/{company['id']}/members",
        headers=owner,
        json={"email": "team-admin@example.com", "role": "admin"},
    )
    assert added.status_code == 201
    not_allowed = client.post(
        f"/api/v1/companies/{company['id']}/members",
        headers=admin,
        json={"email": "team-owner-2@example.com", "role": "admin"},
    )
    assert not_allowed.status_code == 403
    owner_removal = client.delete(
        f"/api/v1/companies/{company['id']}/members/{client.get('/api/v1/auth/me', headers=owner).json()['id']}",
        headers=admin,
    )
    assert owner_removal.status_code == 409
