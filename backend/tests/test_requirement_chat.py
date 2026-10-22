import io

from app.schemas.chat import ChatMessageItem, ChatResponse
from app.services.requirements.requirement_chat_service import build_prompt, candidate_requirements, cited_requirements

SRS = b"""# Payments SRS

## FR1 - Card payment

Priority: High

The system shall let a customer pay an order with a credit card.

## NFR1 - Checkout latency

The system shall confirm a payment within two seconds.

## BR1 - Refund window

Refunds are allowed only within 14 days of purchase.
"""


def create_project(client, title: str = "Payments", expert: str = "requirement") -> int:
    return client.post("/api/projects", json={"title": title, "expert": expert}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def ask(client, project_id: int, question: str, **body):
    return client.post(f"/api/projects/{project_id}/requirements/ask", json={"question": question, **body})


def test_questions_are_answered_from_the_matching_requirements(signed_in, ask_model, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)
    fr_factory(signed_in, project_id, [{"code": "FR1", "text": "The system shall let a customer pay an order with a credit card.", "feature": "Card payment"}])

    response = ask(signed_in, project_id, "How fast must a card payment be confirmed?", history=[{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello"}])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer_path"] == "requirements"
    assert body["sources"] == []
    assert {row["code"] for row in body["requirements"]} == {"FR1", "NFR1"}
    assert all(row["title"] for row in body["requirements"])
    assert {row["code"]: row["filename"] for row in body["requirements"]} == {"FR1": "Note", "NFR1": "payments.md"}
    assert body["answer"].startswith("Relevant requirements:")
    prompt = ask_model.calls[0]
    assert "Earlier conversation:\nuser: Hi\nassistant: Hello" in prompt
    assert "Question: How fast must a card payment be confirmed?" in prompt
    assert 'code="NFR1" kind="non_functional"' in prompt
    assert "Refunds are allowed" not in prompt


def test_questions_the_requirements_do_not_touch_go_to_the_document_chat(signed_in, ask_model, monkeypatch):
    seen = {}

    def general(**kwargs):
        seen.update(kwargs)
        return ChatResponse(answer="General answer", sources=[], model="m", provider="p", answer_path="rag")

    monkeypatch.setattr("app.services.requirements.requirement_chat_service.execute_project_chat", general)
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)

    response = ask(signed_in, project_id, "Summarise the uploaded specification")

    assert response.status_code == 200, response.text
    assert response.json() == {"answer": "General answer", "answer_path": "rag", "sources": [], "requirements": [], "model": "m", "provider": "p"}
    assert seen["query"] == "Summarise the uploaded specification" and seen["project_id"] == project_id
    assert ask_model.calls == []


def test_model_problems_are_reported(signed_in, ask_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)
    ask_model.error = "model offline"

    response = ask(signed_in, project_id, "What about card payment?")

    assert response.status_code == 400
    assert response.json()["detail"] == "model offline"


def test_ask_is_private_and_for_requirement_projects_only(signed_in, other_user):
    academic = create_project(signed_in, "Lectures", "academic")
    assert ask(signed_in, academic, "Anything?").status_code == 400
    project_id = create_project(signed_in)
    assert ask(signed_in, project_id, "").status_code == 422

    other_user()

    assert ask(signed_in, project_id, "What about card payment?").status_code == 404


def test_candidates_prefer_feature_names_and_shared_words():
    rows = [
        {"id": 1, "code": "FR1", "title": "Card payment", "text": "The system shall let a customer pay with a card.", "kind": "functional", "feature": "Checkout", "filename": "a.md", "embedded": False},
        {"id": 2, "code": "BR1", "title": "Refund window", "text": "Refunds are allowed within 14 days.", "kind": "business_rule", "feature": "Refunds", "filename": "a.md", "embedded": False},
        {"id": 3, "code": "", "title": "Audit log", "text": "Every change is logged.", "kind": "non_functional", "feature": "Audit", "filename": "a.md", "embedded": False},
    ]

    assert [row["id"] for row in candidate_requirements("What are the refunds rules?", rows, [])] == [2]
    assert [row["id"] for row in candidate_requirements("How can a customer pay?", rows, [3])] == [1, 3]
    assert candidate_requirements("Nothing in common", rows, []) == []


def test_citations_are_matched_by_code_or_id():
    rows = [
        {"id": 7, "code": "FR-1", "title": "A", "text": "", "kind": "functional", "feature": "", "filename": "a.md", "embedded": False},
        {"id": 8, "code": "", "title": "B", "text": "", "kind": "other", "feature": "", "filename": "a.md", "embedded": False},
    ]

    cited = cited_requirements("Use [fr-1] then [#8], again [FR-1], and [NFR-9] isn't listed.", rows)

    assert [row["id"] for row in cited] == [7, 8]
    assert build_prompt("Why?", [ChatMessageItem(role="user", content="  earlier   question ")], rows[:1]).startswith(
        'Earlier conversation:\nuser: earlier question\n\nQuestion: Why?\n\nRequirements:\n<requirement id="7" code="FR-1" kind="functional" file="a.md">'
    )
