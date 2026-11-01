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
    from app.services.documents.storage_service import storage_service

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
    monkeypatch.setattr("app.services.academic.concept_service.chat_complete", model)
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
    monkeypatch.setattr("app.services.academic.concept_tree_service.chat_complete", model)
    return model


def requirements_from_prompt(prompt: str) -> str:
    kinds = {"FR": "functional", "NFR": "non_functional", "BR": "business_rule", "C": "constraint"}
    requirements = []
    for match in re.finditer(r'<chunk index="(\d+)">\n(.*?)\n</chunk>', prompt, re.S):
        index, text = int(match.group(1)), match.group(2)
        for section in re.finditer(r"^#+\s*([A-Z]+-?\d+)\s*-\s*(.+?)\s*$\n(.*?)(?=^#+\s|\Z)", text, re.S | re.M):
            code, title, body = section.group(1), section.group(2), section.group(3)
            priority = re.search(r"Priority:\s*(\w+)", body)
            statement = next((line.strip() for line in body.splitlines() if line.strip() and not line.startswith("Priority")), "")
            if not statement:
                continue
            prefix = re.match(r"[A-Z]+", code).group(0)
            requirements.append({
                "code": code, "title": title, "text": statement, "kind": kinds.get(prefix, "other"),
                "priority": priority.group(1) if priority else "", "feature": title, "chunks": [index],
            })
    return json.dumps({"requirements": requirements})


class FakeRequirementModel:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.replies: list[str] = []
        self.extract = requirements_from_prompt
        self.error: str | None = None

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180) -> str:
        self.calls.append(user)
        if self.error:
            raise RuntimeError(self.error)
        if self.replies:
            return self.replies.pop(0)
        return self.extract(user)


@pytest.fixture(autouse=True)
def requirement_model(monkeypatch):
    model = FakeRequirementModel()
    monkeypatch.setattr("app.services.requirements.requirement_service.chat_complete", model)
    return model


def links_from_prompt(prompt: str) -> str:
    pairs = []
    for match in re.finditer(r'<pair a="(\d+)" b="(\d+)">(.*?)</pair>', prompt, re.S):
        first, second = re.findall(r"<requirement[^>]*>\n(.*?)\n</requirement>", match.group(3), re.S)
        seconds = [re.search(r"within (\w+) seconds", text) for text in (first, second)]
        if first.strip() == second.strip():
            relation, explanation = "duplicate", "Same statement in both files."
        elif all(seconds) and seconds[0].group(1) != seconds[1].group(1):
            relation = "contradiction"
            explanation = f"One says within {seconds[0].group(1)} seconds, the other within {seconds[1].group(1)} seconds."
        elif first.strip().startswith(second.strip().rstrip(".")):
            relation, explanation = "refinement", "The first adds detail to the second."
        else:
            relation, explanation = "consistent", ""
        pairs.append({"a": int(match.group(1)), "b": int(match.group(2)), "relation": relation, "explanation": explanation})
    return json.dumps({"pairs": pairs})


class FakeLinkModel:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.replies: list[str] = []
        self.extract = links_from_prompt
        self.error: str | None = None

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180) -> str:
        self.calls.append(user)
        if self.error:
            raise RuntimeError(self.error)
        if self.replies:
            return self.replies.pop(0)
        return self.extract(user)


@pytest.fixture(autouse=True)
def link_model(monkeypatch):
    model = FakeLinkModel()
    monkeypatch.setattr("app.services.requirements.requirement_link_service.chat_complete", model)
    from app.services import analysis_service

    analysis_service.LINKING.clear()
    analysis_service.LINK_ERRORS.clear()
    return model


class FakeRuleModel:
    """Fake triage + FR<->rule judgement model used by the matching LangGraph workflow."""

    GLOBAL_TERMS = ("encrypt", "gdpr", "personally identifiable", "audit trail")

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.replies: list[str] = []
        self.error: str | None = None

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180) -> str:
        self.calls.append(user)
        if self.error:
            raise RuntimeError(self.error)
        if self.replies:
            return self.replies.pop(0)
        if "applies to every functional requirement" in system:
            return self.triage(user)
        return self.judge(user)

    def triage(self, prompt: str) -> str:
        verdicts = []
        for match in re.finditer(r'<rule id="(\d+)"[^>]*>\n(.*?)\n</rule>', prompt, re.S):
            rule_id, text = int(match.group(1)), match.group(2)
            if any(term in text.casefold() for term in self.GLOBAL_TERMS):
                verdicts.append({"id": rule_id, "scope": "global", "why": "Applies across the project."})
            else:
                verdicts.append({"id": rule_id, "scope": "scoped", "why": "Concerns one capability."})
        return json.dumps({"rules": verdicts})

    def judge(self, prompt: str) -> str:
        fr_text = re.search(r"<functional_requirement[^>]*>\n(.*?)\n</functional_requirement>", prompt, re.S).group(1)
        fr_terms = set(re.findall(r"[a-z]{5,}", fr_text.casefold()))
        rules = []
        for match in re.finditer(r'<rule id="(\d+)"[^>]*>(.*?)</rule>', prompt, re.S):
            rule_id, text = int(match.group(1)), match.group(2)
            terms = set(re.findall(r"[a-z]{5,}", text.casefold()))
            relevant = bool(fr_terms & terms)
            strength = "must" if ("shall" in text.casefold() or "must" in text.casefold()) else "should"
            rules.append({"id": rule_id, "relevant": relevant, "strength": strength,
                          "why": "Shares a key term with the requirement." if relevant else ""})
        return json.dumps({"rules": rules})


@pytest.fixture(autouse=True)
def rule_model(monkeypatch):
    model = FakeRuleModel()
    monkeypatch.setattr("app.services.requirements.requirement_rule_service.chat_complete", model)
    from app.services import analysis_service

    analysis_service.RULE_MATCHING.clear()
    analysis_service.RULE_ERRORS.clear()
    return model


class FakeAskModel:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.replies: list[str] = []
        self.error: str | None = None

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180) -> str:
        self.calls.append(user)
        if self.error:
            raise RuntimeError(self.error)
        if self.replies:
            return self.replies.pop(0)
        refs = [f"[{code}]" if code else f"[#{rid}]" for rid, code in re.findall(r'<requirement id="(\d+)"(?: code="([^"]*)")?', user)]
        return "Relevant requirements: " + ", ".join(refs) + "."


@pytest.fixture(autouse=True)
def ask_model(monkeypatch):
    model = FakeAskModel()
    monkeypatch.setattr("app.services.requirements.requirement_chat_service.chat_complete", model)
    return model


class FakeChartModel:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.replies: list[str] = []
        self.error: str | None = None

    def __call__(self, system: str, user: str, user_settings: dict | None, timeout: float = 180) -> str:
        self.calls.append(user)
        if self.error:
            raise RuntimeError(self.error)
        if self.replies:
            return self.replies.pop(0)
        numeric = re.search(r"^Numeric columns: (.*)$", user, re.M).group(1)
        series = [name.strip() for name in numeric.split(",") if name.strip() and name.strip() != "none"][:2]
        header = user.split("\n\n", 2)[2].splitlines()[0].split("\t")
        x = next((name for name in header if name not in series), header[0])
        title = re.search(r"^Table from [^:\n]*(?:: (.*?))? \(\d+ rows\)$", user, re.M).group(1) or "Table"
        return json.dumps({"title": f"{title} chart", "form": "bar", "x": x, "series": series, "note": "Values from the table."})


@pytest.fixture(autouse=True)
def chart_model(monkeypatch):
    model = FakeChartModel()
    monkeypatch.setattr("app.services.visualization.chart_service.chat_complete", model)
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
    monkeypatch.setattr("app.services.academic.study_service.chat_complete", model)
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
    monkeypatch.setattr("app.services.academic.assessment_service.chat_complete", model)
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
    monkeypatch.setattr("app.services.academic.review_service.chat_complete", model)
    return model


@pytest.fixture()
def mailbox():
    return []


@pytest.fixture()
def fr_factory():
    """Insert confirmed functional requirements straight into the database.

    Documents now yield FR drafts that a human confirms; tests that need a *confirmed*
    FR without exercising extraction use this helper, which then runs relation and rule
    analysis the way the confirm endpoint would. Pass ``confirm=False`` to keep a draft.
    """
    import app.database as db
    from app.services.requirements.requirement_link_service import analyse_links, sync_fr_rule_conflicts
    from app.services.requirements.requirement_rule_service import match_rules

    def make(client, project_id, items, confirm=True):
        with db.connect() as connection:
            user_id = connection.execute(
                "SELECT user_id FROM projects WHERE id = %s", (project_id,)
            ).fetchone()["user_id"]
        settings = db.get_user_settings(user_id)
        created = []
        ids = []
        with db.connect() as connection:
            position = connection.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 AS next FROM requirements WHERE project_id = %s",
                (project_id,),
            ).fetchone()["next"]
            for offset, item in enumerate(items):
                payload = {"text": item} if isinstance(item, str) else item
                text = payload["text"]
                record = connection.execute(
                    """INSERT INTO requirements
                         (project_id, document_id, source, code, title, text, kind, priority, feature, position, confirmed_at)
                       VALUES (%s, NULL, 'manual', %s, %s, %s, 'functional', %s, %s, %s,
                               CASE WHEN %s THEN CURRENT_TIMESTAMP ELSE NULL END)
                       RETURNING id, code, title, text, kind, priority, feature, confirmed_at, created_at""",
                    (
                        project_id,
                        payload.get("code", ""),
                        payload.get("title") or text[:120].rstrip(" .,;:"),
                        text,
                        payload.get("priority", ""),
                        payload.get("feature", ""),
                        position + offset,
                        confirm,
                    ),
                ).fetchone()
                ids.append(record["id"])
                created.append({**record, "project_id": project_id, "source": "manual", "status": "active", "rule_count": 0})
        if confirm and ids:
            analyse_links(project_id, user_id, settings, only_ids=ids)
            match_rules(project_id, user_id, settings)
            sync_fr_rule_conflicts(project_id)
        return created

    return make


@pytest.fixture()
def document_model_transport(monkeypatch):
    """Only replace provider I/O; ingestion still builds/parses/bounds real summaries."""
    calls = []
    def send(endpoint, body, headers, timeout, **kwargs):
        calls.append(body)
        prompt = body["messages"][-1]["content"]
        indices = re.findall(r'<chunk index="(\d+)"', prompt)
        content = json.dumps({index: f"Context {index}" for index in indices})
        return {"message": {"content": content}, "choices": [{"message": {"content": content}}]}
    monkeypatch.setattr("app.services.documents.summary_service.post_json", send)
    monkeypatch.setattr("app.services.documents.summary_service.get_json",
                        lambda *args, **kwargs: {"models": [{"name": "llama3.2:latest"}]})
    return calls


@pytest.fixture()
def client(document_model_transport):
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


@pytest.fixture
def rag_model_transport(monkeypatch):
    calls = []
    def send(endpoint, body, headers, timeout, **kwargs):
        calls.append(body)
        return {"done": True, "done_reason": "stop", "message": {"content": "Grounded test answer [deep_learning.md]"},
                "choices": [{"finish_reason": "stop", "message": {"content": "Grounded test answer [deep_learning.md]"}}]}
    async def async_send(*args, **kwargs):
        return send(*args, **kwargs)
    monkeypatch.setattr("app.services.rag.rag_service.post_json", send)
    monkeypatch.setattr("app.services.llm.bounded_llm_service.post_json", send)
    monkeypatch.setattr("app.services.llm.cancellable_chat_service.async_post_json", async_send)
    return calls
