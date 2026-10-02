import os
import re

import psycopg
import pytest
from fastapi.testclient import TestClient

TEST_DATABASE = "elec5623_test"
TEST_PASSWORD = "Test123456!"


def _database_url(database: str) -> str:
    url = os.environ.get(
        "DATABASE_URL",
        f"postgresql://elec5623:change-me-for-local-development@localhost:{os.environ.get('DB_PORT', '5433')}/elec5623",
    )
    if "@db:5432" in url:
        port = os.environ.get("DB_PORT", "5433")
        url = url.replace("@db:5432", f"@localhost:{port}")
    return url.rsplit("/", 1)[0] + "/" + database


@pytest.fixture(scope="session", autouse=True)
def test_database():
    original = os.environ.get(
        "DATABASE_URL",
        f"postgresql://elec5623:change-me-for-local-development@localhost:{os.environ.get('DB_PORT', '5433')}/elec5623",
    )
    if "@db:5432" in original:
        port = os.environ.get("DB_PORT", "5433")
        original = original.replace("@db:5432", f"@localhost:{port}")
    os.environ["DATABASE_URL"] = original
    with psycopg.connect(original, autocommit=True) as connection:
        connection.execute(f"DROP DATABASE IF EXISTS {TEST_DATABASE}")
        connection.execute(f"CREATE DATABASE {TEST_DATABASE}")

    os.environ["DATABASE_URL"] = _database_url(TEST_DATABASE)
    from app.database import initialize_database

    initialize_database()
    yield
    os.environ["DATABASE_URL"] = original
    with psycopg.connect(original, autocommit=True) as connection:
        connection.execute(f"DROP DATABASE IF EXISTS {TEST_DATABASE}")


@pytest.fixture(autouse=True)
def clean_tables(test_database):
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as connection:
        connection.execute(
            "TRUNCATE collection_projects, collections, projects, auth_tokens, user_settings, users RESTART IDENTITY CASCADE"
        )
    yield


@pytest.fixture()
def mailbox():
    return []


@pytest.fixture()
def client():
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def latest_code(mailbox: list[dict]) -> str:
    match = re.search(r"\b(\d{6})\b", mailbox[-1]["body"])
    assert match, f"no verification code in {mailbox[-1]['body']!r}"
    return match.group(1)


def register_and_verify(client: TestClient, mailbox: list[dict], email: str) -> None:
    response = client.post("/api/auth/register", json={"email": email, "password": TEST_PASSWORD})
    assert response.status_code == 201, response.text


def set_nickname(client: TestClient, nickname: str) -> None:
    response = client.patch("/api/auth/me", json={"username": nickname})
    assert response.status_code == 200, response.text


def sign_in(client: TestClient, email: str) -> None:
    response = client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD})
    assert response.status_code == 200, response.text


@pytest.fixture()
def signed_in(client, mailbox):
    register_and_verify(client, mailbox, "owner@example.com")
    sign_in(client, "owner@example.com")
    set_nickname(client, "Owner")
    return client


@pytest.fixture()
def other_user(client, mailbox):
    def switch() -> None:
        client.cookies.clear()
        register_and_verify(client, mailbox, "intruder@example.com")
        sign_in(client, "intruder@example.com")
        set_nickname(client, "Intruder")

    return switch
