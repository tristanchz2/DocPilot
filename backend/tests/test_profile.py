from conftest import register_and_verify, sign_in


def test_profile_starts_empty(signed_in):
    body = signed_in.get("/api/auth/me").json()
    assert body["username"] == "Owner"
    assert body["phone"] is None
    assert body["birthday"] is None


def test_nickname_phone_and_birthday_can_be_saved(signed_in):
    response = signed_in.patch(
        "/api/auth/me",
        json={"username": "Oscar", "phone": "+61 400 123 456", "birthday": "2001-05-14"},
    )
    assert response.status_code == 200
    assert response.json() == {
        **response.json(),
        "username": "Oscar",
        "phone": "+61 400 123 456",
        "birthday": "2001-05-14",
    }
    assert signed_in.get("/api/auth/me").json()["phone"] == "+61 400 123 456"


def test_optional_fields_can_be_cleared(signed_in):
    signed_in.patch("/api/auth/me", json={"username": "Oscar", "phone": "0400000000", "birthday": "2001-05-14"})
    response = signed_in.patch("/api/auth/me", json={"username": "Oscar", "phone": "", "birthday": None})
    assert response.status_code == 200
    assert response.json()["phone"] is None
    assert response.json()["birthday"] is None


def test_nickname_is_trimmed(signed_in):
    assert signed_in.patch("/api/auth/me", json={"username": "  Oscar  "}).json()["username"] == "Oscar"


def test_blank_nickname_is_rejected(signed_in):
    assert signed_in.patch("/api/auth/me", json={"username": "   "}).status_code == 422
    assert signed_in.patch("/api/auth/me", json={"username": ""}).status_code == 422


def test_nickname_length_is_capped(signed_in):
    assert signed_in.patch("/api/auth/me", json={"username": "x" * 61}).status_code == 422


def test_nickname_is_required(signed_in):
    assert signed_in.patch("/api/auth/me", json={"phone": "0400000000"}).status_code == 422


def test_phone_only_accepts_number_characters(signed_in):
    assert signed_in.patch("/api/auth/me", json={"username": "Oscar", "phone": "call me"}).status_code == 422
    assert signed_in.patch("/api/auth/me", json={"username": "Oscar", "phone": "123"}).status_code == 422
    assert signed_in.patch("/api/auth/me", json={"username": "Oscar", "phone": "(02) 9351-2222"}).status_code == 200


def test_birthday_must_be_a_realistic_past_date(signed_in):
    assert signed_in.patch("/api/auth/me", json={"username": "Oscar", "birthday": "2099-01-01"}).status_code == 422
    assert signed_in.patch("/api/auth/me", json={"username": "Oscar", "birthday": "1875-01-01"}).status_code == 422
    assert signed_in.patch("/api/auth/me", json={"username": "Oscar", "birthday": "not-a-date"}).status_code == 422


def test_profile_requires_a_session(client):
    assert client.patch("/api/auth/me", json={"username": "Hacker"}).status_code == 401


def test_nicknames_do_not_have_to_be_unique(signed_in, other_user, client, mailbox):
    signed_in.patch("/api/auth/me", json={"username": "Oscar"})
    other_user()
    assert signed_in.patch("/api/auth/me", json={"username": "Oscar"}).status_code == 200


def test_one_user_cannot_change_another_profile(signed_in, other_user):
    signed_in.patch("/api/auth/me", json={"username": "Owner", "phone": "0400000000"})
    other_user()
    signed_in.patch("/api/auth/me", json={"username": "Intruder", "phone": "0499999999"})

    signed_in.cookies.clear()
    sign_in(signed_in, "owner@example.com")
    assert signed_in.get("/api/auth/me").json()["phone"] == "0400000000"
