import json
import os
import re
import shutil
import tempfile

import psycopg
import pytest
from fastapi.testclient import TestClient

TEST_DATABASE = "elec5623_test"
TEST_PASSWORD = "Test123456!"

os.environ["S3_BUCKET_NAME"] = "knowledge-hub-test"
os.environ["LOCAL_UPLOAD_DIR"] = tempfile.mkdtemp(prefix="knowledge-hub-test-")


def _reachable_server_url() -> str:
    url = os.environ.get(
        "DATABASE_URL",
        f"postgresql://elec5623:change-me-for-local-development@localhost:{os.environ.get('DB_PORT', '5433')}/elec5623",
    )
    if "@db:5432" not in url:
        return url
    try:
        with psycopg.connect(url, connect_timeout=3):
            return url
    except psycopg.OperationalError:
        return url.replace("@db:5432", f"@localhost:{os.environ.get('DB_PORT', '5433')}")


def _database_url(database: str) -> str:
    return os.environ["DATABASE_URL"].rsplit("/", 1)[0] + "/" + database


@pytest.fixture(scope="session", autouse=True)
def test_database():
    original = _reachable_server_url()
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


@pytest.fixture(scope="session", autouse=True)
def test_storage():
    yield
    shutil.rmtree(os.environ["LOCAL_UPLOAD_DIR"], ignore_errors=True)
    from app.services.storage_service import storage_service

    s3 = storage_service._client
    if s3 is None:
        return
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=storage_service.bucket):
        for item in page.get("Contents", []):
            s3.delete_object(Bucket=storage_service.bucket, Key=item["Key"])
    s3.delete_bucket(Bucket=storage_service.bucket)


@pytest.fixture(autouse=True)
def clean_tables(test_database):
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as connection:
        connection.execute(
            "TRUNCATE collection_projects, collections, projects, auth_tokens, user_settings, users RESTART IDENTITY CASCADE"
        )
    yield


class FakeChatModel:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.rewrite = lambda text: text
        self.error: str | None = None

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180) -> str:
        self.calls.append(user)
        if self.error:
            raise RuntimeError(self.error)
        return self.rewrite(user)


@pytest.fixture(autouse=True)
def chat_model(monkeypatch):
    model = FakeChatModel()
    monkeypatch.setattr("app.services.preprocessing.llm_markdown.chat_complete", model)
    return model


def concepts_from_prompt(prompt: str) -> str:
    concepts = []
    for match in re.finditer(r'<chunk index="(\d+)">\n(.*?)\n</chunk>', prompt, re.S):
        index, text = int(match.group(1)), match.group(2)
        first = next((line.strip().lstrip("#").strip() for line in text.splitlines() if line.strip()), f"Chunk {index}")
        concepts.append({"name": first[:80], "description": f"Explained in chunk {index}.", "chunks": [index]})
    return json.dumps({"concepts": concepts})


class FakeConceptModel:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.replies: list[str] = []
        self.extract = concepts_from_prompt
        self.error: str | None = None

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180, **kwargs) -> str:
        self.calls.append(user)
        if self.error:
            raise RuntimeError(self.error)
        if self.replies:
            return self.replies.pop(0)
        return self.extract(user)


@pytest.fixture(autouse=True)
def concept_model(monkeypatch):
    model = FakeConceptModel()
    monkeypatch.setattr("app.services.concept_service.chat_complete", model)
    return model


def tree_from_prompt(prompt: str) -> str:
    ids = [int(match) for match in re.findall(r"^- (\d+):", prompt, re.M)]
    return json.dumps({"topics": [{"name": "Course topics", "concepts": [{"id": concept_id, "children": []} for concept_id in ids]}]})


class FakeTreeModel:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.replies: list[str] = []
        self.extract = tree_from_prompt
        self.error: str | None = None

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180) -> str:
        self.calls.append(user)
        if self.error:
            raise RuntimeError(self.error)
        if self.replies:
            return self.replies.pop(0)
        return self.extract(user)


@pytest.fixture(autouse=True)
def tree_model(monkeypatch):
    model = FakeTreeModel()
    monkeypatch.setattr("app.services.concept_tree_service.chat_complete", model)
    return model


class FakeStudyModel:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.replies: list[str] = []
        self.error: str | None = None
        self.verify_error: str | None = None
        self.unsupported: set[int] = set()
        self.serial = 0

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180) -> str:
        self.calls.append(user)
        if '"supported"' in system:
            if self.verify_error:
                raise RuntimeError(self.verify_error)
            return self.verify(user)
        if self.error:
            raise RuntimeError(self.error)
        if self.replies:
            return self.replies.pop(0)
        self.serial += 1
        return self.generate("quiz" if '"question"' in system else "flashcard", user)

    @property
    def generation_calls(self) -> list[str]:
        return [call for call in self.calls if not call.startswith("Check each item")]

    def verify(self, prompt: str) -> str:
        indexes = [int(match) for match in re.findall(r'<item index="(\d+)"', prompt)]
        return json.dumps({"items": [
            {"index": index, "supported": index not in self.unsupported,
             "reason": "The passage doesn't say that." if index in self.unsupported else "Supported by the passage."}
            for index in indexes
        ]})

    def generate(self, kind: str, prompt: str) -> str:
        per_concept = int(re.search(r"^Make (\d+)", prompt).group(1))
        items = []
        for match in re.finditer(r'<concept id="(\d+)" name="([^"]*)">(.*?)</concept>', prompt, re.S):
            concept_id, name, block = int(match.group(1)), match.group(2), match.group(3)
            passage = int(re.search(r'<passage id="(\d+)"', block).group(1))
            for number in range(1, per_concept + 1):
                label = f"#{self.serial}-{number}"
                if kind == "flashcard":
                    items.append({"concept_id": concept_id, "front": f"What is {name}? {label}",
                                  "back": f"{name} as explained in passage {passage}.", "sources": [passage]})
                else:
                    items.append({"concept_id": concept_id, "question": f"Which statement describes {name}? {label}",
                                  "options": [f"The passage's definition of {name}", "An unrelated claim",
                                              "The opposite of the passage", "A detail from another topic"],
                                  "answer": 0, "explanation": f"Passage {passage} defines {name}.", "sources": [passage]})
        return json.dumps({"items": items})


@pytest.fixture(autouse=True)
def study_model(monkeypatch):
    model = FakeStudyModel()
    monkeypatch.setattr("app.services.study_service.chat_complete", model)
    return model


class FakeAssessmentModel:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.error: str | None = None
        self.mark_error: str | None = None
        self.template_reply: str | None = None
        self.unsupported: set[int] = set()
        self.serial = 0

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180) -> str:
        self.calls.append((system, user))
        if '"supported"' in system:
            indexes = [int(match) for match in re.findall(r'<item index="(\d+)"', user)]
            return json.dumps({"items": [{"index": index, "supported": index not in self.unsupported, "reason": "Checked."} for index in indexes]})
        if '"awarded"' in system:
            if self.mark_error:
                raise RuntimeError(self.mark_error)
            items = []
            for match in re.finditer(r'<item index="(\d+)" max_marks="(\d+)">(.*?)</item>', user, re.S):
                index, marks, block = int(match.group(1)), int(match.group(2)), match.group(3)
                answer = re.search(r"Student answer: (.*)$", block, re.M).group(1)
                awarded = marks if "gradient" in answer.lower() else marks / 2 if answer.strip() and answer != "(no answer)" else 0
                items.append({"index": index, "awarded": awarded, "feedback": f"Awarded {awarded} of {marks}."})
            return json.dumps({"items": items})
        if '"sections"' in system:
            if self.template_reply is not None:
                return self.template_reply
            return json.dumps({"title": "Parsed paper", "duration_minutes": 45, "sections": [
                {"title": "Part A", "kind": "mcq", "count": 3, "marks": 1, "options": 4, "instructions": "Choose one.", "word_limit": None},
                {"title": "Part B", "kind": "essay", "count": 1, "marks": 10, "options": 4, "instructions": "", "word_limit": 300},
            ], "notes": ["Part B marks were given as a total."]})
        if self.error:
            raise RuntimeError(self.error)
        self.serial += 1
        return self.generate(system, user)

    @property
    def generation_calls(self) -> list[str]:
        return [user for system, user in self.calls if '"supported"' not in system and '"awarded"' not in system and '"sections"' not in system]

    def generate(self, system: str, prompt: str) -> str:
        per_concept = int(re.search(r"^Make (\d+)", prompt).group(1))
        options = int(re.search(r"Options per question: (\d+)", prompt).group(1)) if "Options per question" in prompt else 4
        marks = int(re.search(r"Marks per question: (\d+)", prompt).group(1))
        items = []
        for match in re.finditer(r'<concept id="(\d+)" name="([^"]*)">(.*?)</concept>', prompt, re.S):
            concept_id, name, block = int(match.group(1)), match.group(2), match.group(3)
            passage = int(re.search(r'<passage id="(\d+)"', block).group(1))
            for number in range(1, per_concept + 1):
                label = f"#{self.serial}-{number}"
                if '"statement"' in system:
                    items.append({"concept_id": concept_id, "statement": f"{name} is explained in the passage. {label}", "answer": number % 2 == 1,
                                  "explanation": f"Passage {passage} covers {name}.", "sources": [passage]})
                elif '"rubric"' in system:
                    items.append({"concept_id": concept_id, "question": f"Discuss {name} in depth. {label}", "model_answer": f"{name} works by stepping against the gradient.",
                                  "rubric": [{"point": "Defines it", "marks": marks / 2}, {"point": "Explains why", "marks": marks / 2}], "sources": [passage]})
                elif '"key_points"' in system:
                    items.append({"concept_id": concept_id, "question": f"Explain {name} briefly. {label}", "model_answer": f"{name} as in passage {passage}.",
                                  "key_points": ["Mentions the gradient", "Mentions the loss"], "sources": [passage]})
                else:
                    items.append({"concept_id": concept_id, "question": f"Which statement describes {name}? {label}",
                                  "options": [f"The passage's definition of {name}", "An unrelated claim", "The opposite of the passage", "A detail from another topic", "A fifth option", "A sixth option"][:options],
                                  "answer": 0, "explanation": f"Passage {passage} defines {name}.", "sources": [passage]})
        return json.dumps({"items": items})


@pytest.fixture(autouse=True)
def assessment_model(monkeypatch):
    model = FakeAssessmentModel()
    monkeypatch.setattr("app.services.assessment_service.chat_complete", model)
    return model


class FakeReviewModel:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.reply = "You keep picking the option that describes the opposite direction. The passage says the step goes against the gradient. Next time, ask which way the loss decreases."
        self.error: str | None = None

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180) -> str:
        self.calls.append(user)
        if self.error:
            raise RuntimeError(self.error)
        return self.reply


@pytest.fixture(autouse=True)
def review_model(monkeypatch):
    model = FakeReviewModel()
    monkeypatch.setattr("app.services.review_service.chat_complete", model)
    return model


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
