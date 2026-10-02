import pytest

from conftest import TEST_PASSWORD, register_and_verify, set_nickname, sign_in


def test_register_creates_account_without_sending_email(client, mailbox):
    response = client.post(
        "/api/auth/register",
        json={"email": "new@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 201
    assert len(mailbox) == 0


def test_registered_user_can_sign_in_immediately(client, mailbox):
    response = client.post(
        "/api/auth/register",
        json={"email": "new@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 201
    login_response = client.post("/api/auth/login", json={"email": "new@example.com", "password": TEST_PASSWORD})
    assert login_response.status_code == 200


def test_verified_user_can_sign_in_and_starts_without_a_nickname(client, mailbox):
    register_and_verify(client, mailbox, "new@example.com")
    sign_in(client, "new@example.com")
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "new@example.com"
    assert body["username"] == ""
    assert body["phone"] is None
    assert body["birthday"] is None


def test_wrong_password_is_rejected(client, mailbox):
    register_and_verify(client, mailbox, "new@example.com")
    response = client.post("/api/auth/login", json={"email": "new@example.com", "password": "WrongPass123"})
    assert response.status_code == 401


@pytest.mark.parametrize("password", ["short1A", "alllowercase1", "ALLUPPERCASE1", "NoDigitsHere"])
def test_weak_passwords_are_rejected(client, password):
    response = client.post(
        "/api/auth/register",
        json={"email": "weak@example.com", "password": password},
    )
    assert response.status_code == 422


def test_registration_does_not_ask_for_a_username(client, mailbox):
    response = client.post(
        "/api/auth/register",
        json={"username": "ignored", "email": "extra@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 201
    sign_in(client, "extra@example.com")
    assert client.get("/api/auth/me").json()["username"] == ""


def test_email_cannot_be_registered_twice(client, mailbox):
    register_and_verify(client, mailbox, "taken@example.com")
    response = client.post(
        "/api/auth/register",
        json={"email": "taken@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 409


def test_email_lookup_ignores_case(client, mailbox):
    register_and_verify(client, mailbox, "mixed@example.com")
    response = client.post("/api/auth/login", json={"email": "MIXED@example.com", "password": TEST_PASSWORD})
    assert response.status_code == 200


def test_password_can_be_reset_without_code(client, mailbox):
    register_and_verify(client, mailbox, "reset@example.com")
    response = client.post(
        "/api/auth/reset-password",
        json={"email": "reset@example.com", "password": "Brandnew123!"},
    )
    assert response.status_code == 200
    assert client.post("/api/auth/login", json={"email": "reset@example.com", "password": TEST_PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "reset@example.com", "password": "Brandnew123!"}).status_code == 200


def test_reset_password_unknown_email_rejected(client):
    response = client.post(
        "/api/auth/reset-password",
        json={"email": "nonexistent@example.com", "password": "Brandnew123!"},
    )
    assert response.status_code == 404


def test_me_requires_a_session(client):
    assert client.get("/api/auth/me").status_code == 401


def test_logout_clears_the_session(client, mailbox):
    register_and_verify(client, mailbox, "new@example.com")
    sign_in(client, "new@example.com")
    set_nickname(client, "Tester")
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401
