from datetime import timedelta
import uuid

import pytest

from app.core.security import hash_password
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User


def test_register_candidate_success(unauthenticated_client, db):
    payload = {
        "email": "new_candidate@example.com",
        "password": "Password123!",
        "full_name": "New Candidate",
    }
    response = unauthenticated_client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "new_candidate@example.com"
    assert data["full_name"] == "New Candidate"
    assert data["role"] == "candidate"
    assert data["is_active"] is True
    assert "id" in data


def test_register_duplicate_email_conflict(unauthenticated_client, db):
    payload = {
        "email": "duplicate@example.com",
        "password": "Password123!",
        "full_name": "User One",
    }
    res1 = unauthenticated_client.post("/api/v1/auth/register", json=payload)
    assert res1.status_code == 201

    res2 = unauthenticated_client.post("/api/v1/auth/register", json=payload)
    assert res2.status_code == 409
    assert "already registered" in res2.json()["error"]["message"].lower()


def test_register_invalid_payload(unauthenticated_client):
    response = unauthenticated_client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "123"},
    )
    assert response.status_code == 422


def test_login_success(unauthenticated_client, db):
    org = Organization(name="DebugArena HQ", slug="debugarena-hq", is_active=True)
    user = User(
        email="login_user@example.com",
        password_hash=hash_password("Secret123"),
        full_name="Login User",
        is_active=True,
    )
    db.add_all([org, user])
    db.flush()
    membership = OrganizationMembership(
        user_id=user.id,
        organization_id=org.id,
        role="candidate",
    )
    db.add(membership)
    db.commit()

    login_res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "login_user@example.com", "password": "Secret123"},
    )
    assert login_res.status_code == 200
    token_data = login_res.json()
    assert "access_token" in token_data
    assert token_data["token_type"] == "bearer"
    assert token_data["user"]["email"] == "login_user@example.com"
    assert token_data["user"]["role"] == "candidate"


def test_login_invalid_password(unauthenticated_client, db):
    user = User(
        email="wrong_pwd@example.com",
        password_hash=hash_password("CorrectPassword"),
        full_name="User",
        is_active=True,
    )
    db.add(user)
    db.commit()

    res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "wrong_pwd@example.com", "password": "WrongPassword"},
    )
    assert res.status_code == 401
    assert "incorrect email or password" in res.json()["error"]["message"].lower()


def test_login_nonexistent_email(unauthenticated_client, db):
    res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "nonexistent@example.com", "password": "Password123"},
    )
    assert res.status_code == 401


def test_login_inactive_user(unauthenticated_client, db):
    user = User(
        email="inactive@example.com",
        password_hash=hash_password("Password123"),
        full_name="Inactive User",
        is_active=False,
    )
    db.add(user)
    db.commit()

    res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "inactive@example.com", "password": "Password123"},
    )
    assert res.status_code == 403
    assert "inactive" in res.json()["error"]["message"].lower()


def test_get_me_success(unauthenticated_client, db):
    org = Organization(name="DebugArena HQ", slug="debugarena-hq", is_active=True)
    user = User(
        email="me_user@example.com",
        password_hash=hash_password("Secret123"),
        full_name="Me User",
        is_active=True,
    )
    db.add_all([org, user])
    db.flush()
    db.add(OrganizationMembership(user_id=user.id, organization_id=org.id, role="recruiter"))
    db.commit()

    login_res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "me_user@example.com", "password": "Secret123"},
    )
    token = login_res.json()["access_token"]

    me_res = unauthenticated_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200
    data = me_res.json()
    assert data["email"] == "me_user@example.com"
    assert data["role"] == "recruiter"


def test_get_me_unauthenticated(unauthenticated_client):
    res = unauthenticated_client.get("/api/v1/auth/me")
    assert res.status_code in (401, 403)


def test_get_me_invalid_token(unauthenticated_client):
    res = unauthenticated_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer invalid.token.payload"},
    )
    assert res.status_code == 401


def test_logout_and_session_revocation(unauthenticated_client, db):
    org = Organization(name="DebugArena HQ", slug="debugarena-hq", is_active=True)
    user = User(
        email="logout_user@example.com",
        password_hash=hash_password("Secret123"),
        full_name="Logout User",
        is_active=True,
    )
    db.add_all([org, user])
    db.flush()
    db.add(OrganizationMembership(user_id=user.id, organization_id=org.id, role="candidate"))
    db.commit()

    login_res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "logout_user@example.com", "password": "Secret123"},
    )
    token = login_res.json()["access_token"]

    # Verify session works
    me_res = unauthenticated_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200

    # Logout
    logout_res = unauthenticated_client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert logout_res.status_code == 200
    assert "logged out" in logout_res.json()["message"].lower()

    # Subsequent request using the revoked token must fail with 401
    me_after_logout = unauthenticated_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_after_logout.status_code == 401
    assert "revoked" in me_after_logout.json()["error"]["message"].lower()


def test_double_logout_rejected(unauthenticated_client, db):
    org = Organization(name="DebugArena HQ", slug="debugarena-hq", is_active=True)
    user = User(
        email="double_logout@example.com",
        password_hash=hash_password("Secret123"),
        full_name="Double Logout",
        is_active=True,
    )
    db.add_all([org, user])
    db.flush()
    db.add(OrganizationMembership(user_id=user.id, organization_id=org.id, role="candidate"))
    db.commit()

    login_res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "double_logout@example.com", "password": "Secret123"},
    )
    token = login_res.json()["access_token"]

    # First logout succeeds
    res1 = unauthenticated_client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res1.status_code == 200

    # Second logout fails
    res2 = unauthenticated_client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res2.status_code == 401
