import pytest

from conftest import TEST_PASSWORD, latest_code, register_and_verify, set_nickname, sign_in


def test_register_sends_a_six_digit_code(client, mailbox):
    response = client.post(
        "/api/auth/register",
        json={"email": "new@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 201
    assert len(mailbox) == 1
    assert mailbox[0]["to"] == "new@example.com"
    assert latest_code(mailbox).isdigit()


def test_login_is_blocked_until_the_email_is_verified(client, mailbox):
    client.post(
        "/api/auth/register",
        json={"email": "new@example.com", "password": TEST_PASSWORD},
    )
    response = client.post("/api/auth/login", json={"email": "new@example.com", "password": TEST_PASSWORD})
    assert response.status_code == 403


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
    client.post("/api/auth/verify-email", json={"email": "extra@example.com", "code": latest_code(mailbox)})
    sign_in(client, "extra@example.com")
    assert client.get("/api/auth/me").json()["username"] == ""


def test_verified_email_cannot_be_registered_twice(client, mailbox):
    register_and_verify(client, mailbox, "taken@example.com")
    response = client.post(
        "/api/auth/register",
        json={"email": "taken@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 409


def test_unverified_email_can_register_again(client, mailbox):
    payload = {"email": "retry@example.com", "password": TEST_PASSWORD}
    assert client.post("/api/auth/register", json=payload).status_code == 201
    assert client.post("/api/auth/register", json=payload).status_code == 201
    client.post("/api/auth/verify-email", json={"email": "retry@example.com", "code": latest_code(mailbox)})
    sign_in(client, "retry@example.com")
    assert client.get("/api/auth/me").status_code == 200


def test_email_lookup_ignores_case(client, mailbox):
    register_and_verify(client, mailbox, "mixed@example.com")
    response = client.post("/api/auth/login", json={"email": "MIXED@example.com", "password": TEST_PASSWORD})
    assert response.status_code == 200


def test_wrong_verification_code_is_rejected(client, mailbox):
    client.post(
        "/api/auth/register",
        json={"email": "new@example.com", "password": TEST_PASSWORD},
    )
    response = client.post("/api/auth/verify-email", json={"email": "new@example.com", "code": "000000"})
    assert response.status_code == 400


def test_verification_code_can_only_be_used_once(client, mailbox):
    client.post(
        "/api/auth/register",
        json={"email": "new@example.com", "password": TEST_PASSWORD},
    )
    code = latest_code(mailbox)
    assert client.post("/api/auth/verify-email", json={"email": "new@example.com", "code": code}).status_code == 200
    assert client.post("/api/auth/verify-email", json={"email": "new@example.com", "code": code}).status_code == 400


def test_registration_rolls_back_when_the_email_cannot_be_sent(client, monkeypatch):
    def explode(to, subject, body):
        raise OSError("smtp is down")

    monkeypatch.setattr("app.main.send_email", explode)
    response = client.post(
        "/api/auth/register",
        json={"email": "doomed@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 503

    monkeypatch.setattr("app.main.send_email", lambda to, subject, body: None)
    retry = client.post(
        "/api/auth/register",
        json={"email": "doomed@example.com", "password": TEST_PASSWORD},
    )
    assert retry.status_code == 201


def test_me_requires_a_session(client):
    assert client.get("/api/auth/me").status_code == 401


def test_logout_clears_the_session(client, mailbox):
    register_and_verify(client, mailbox, "new@example.com")
    sign_in(client, "new@example.com")
    set_nickname(client, "Tester")
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_forgot_password_does_not_reveal_whether_the_email_exists(client, mailbox):
    response = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert response.status_code == 202
    assert mailbox == []


def test_password_can_be_reset_with_the_emailed_code(client, mailbox):
    register_and_verify(client, mailbox, "reset@example.com")
    client.post("/api/auth/forgot-password", json={"email": "reset@example.com"})
    response = client.post(
        "/api/auth/reset-password",
        json={"email": "reset@example.com", "code": latest_code(mailbox), "password": "Brandnew123!"},
    )
    assert response.status_code == 200
    assert client.post("/api/auth/login", json={"email": "reset@example.com", "password": TEST_PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "reset@example.com", "password": "Brandnew123!"}).status_code == 200


def test_reset_code_cannot_be_reused(client, mailbox):
    register_and_verify(client, mailbox, "reset@example.com")
    client.post("/api/auth/forgot-password", json={"email": "reset@example.com"})
    code = latest_code(mailbox)
    body = {"email": "reset@example.com", "code": code, "password": "Brandnew123!"}
    assert client.post("/api/auth/reset-password", json=body).status_code == 200
    assert client.post("/api/auth/reset-password", json=body).status_code == 400
