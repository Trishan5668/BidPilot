from app.db.models import CompanyInvitation
from app.db.session import SessionLocal
from app.services.invitations import InvitationDeliveryError


def _register_and_login(client, email, full_name="Team Member"):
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


def _create_company(client, headers):
    response = client.post(
        "/api/v1/companies",
        headers=headers,
        json={"name": "Inviting Company"},
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_unregistered_user_invitation_is_emailed_hashed_and_accepted(client, monkeypatch):
    owner = _register_and_login(client, "invite-owner@example.com", "Company Owner")
    company_id = _create_company(client, owner)
    sent = []
    monkeypatch.setattr(
        "app.api.routes.invitations.send_company_invitation",
        lambda **kwargs: sent.append(kwargs),
    )

    created = client.post(
        f"/api/v1/companies/{company_id}/invitations",
        headers=owner,
        json={"email": "new-member@example.com", "role": "editor"},
    )
    assert created.status_code == 201, created.text
    invitation = created.json()
    assert invitation["email"] == "new-member@example.com"
    assert invitation["status"] == "pending"
    assert "token" not in invitation
    assert len(sent) == 1
    token = sent[0]["token"]
    assert token

    with SessionLocal() as db:
        stored = db.query(CompanyInvitation).filter_by(id=invitation["id"]).one()
        assert stored.token_hash != token

    invitee = _register_and_login(client, "new-member@example.com")
    accepted = client.post(
        "/api/v1/invitations/accept",
        headers=invitee,
        json={"token": token},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["role"] == "editor"
    members = client.get(
        f"/api/v1/companies/{company_id}/members",
        headers=invitee,
    )
    assert members.status_code == 403
    assert client.get(
        f"/api/v1/companies/{company_id}",
        headers=invitee,
    ).status_code == 200

    duplicate_accept = client.post(
        "/api/v1/invitations/accept",
        headers=invitee,
        json={"token": token},
    )
    assert duplicate_accept.status_code == 404


def test_invitation_email_failure_is_visible_and_retryable(client, monkeypatch):
    owner = _register_and_login(client, "invite-failure-owner@example.com", "Company Owner")
    company_id = _create_company(client, owner)

    def fail_delivery(**_kwargs):
        raise InvitationDeliveryError("mail server unavailable")

    monkeypatch.setattr(
        "app.api.routes.invitations.send_company_invitation",
        fail_delivery,
    )
    failed = client.post(
        f"/api/v1/companies/{company_id}/invitations",
        headers=owner,
        json={"email": "pending-member@example.com", "role": "viewer"},
    )
    assert failed.status_code == 503

    invitations = client.get(
        f"/api/v1/companies/{company_id}/invitations",
        headers=owner,
    )
    assert invitations.status_code == 200
    assert invitations.json()[0]["status"] == "delivery_failed"

    monkeypatch.setattr(
        "app.api.routes.invitations.send_company_invitation",
        lambda **_kwargs: None,
    )
    retried = client.post(
        f"/api/v1/companies/{company_id}/invitations",
        headers=owner,
        json={"email": "pending-member@example.com", "role": "viewer"},
    )
    assert retried.status_code == 201, retried.text
    assert retried.json()["status"] == "pending"


def test_invitation_cannot_be_accepted_by_another_email_or_role_escalated(client, monkeypatch):
    owner = _register_and_login(client, "invite-owner-2@example.com", "Company Owner")
    company_id = _create_company(client, owner)
    invited_admin = _register_and_login(client, "invite-admin@example.com", "Company Admin")
    added_admin = client.post(
        f"/api/v1/companies/{company_id}/members",
        headers=owner,
        json={"email": "invite-admin@example.com", "role": "admin"},
    )
    assert added_admin.status_code == 201

    forbidden = client.post(
        f"/api/v1/companies/{company_id}/invitations",
        headers=invited_admin,
        json={"email": "new-admin@example.com", "role": "admin"},
    )
    assert forbidden.status_code == 403

    sent = []
    monkeypatch.setattr(
        "app.api.routes.invitations.send_company_invitation",
        lambda **kwargs: sent.append(kwargs),
    )
    invitation = client.post(
        f"/api/v1/companies/{company_id}/invitations",
        headers=owner,
        json={"email": "right-person@example.com", "role": "viewer"},
    )
    assert invitation.status_code == 201
    wrong_user = _register_and_login(client, "wrong-person@example.com")
    wrong_accept = client.post(
        "/api/v1/invitations/accept",
        headers=wrong_user,
        json={"token": sent[0]["token"]},
    )
    assert wrong_accept.status_code == 403
