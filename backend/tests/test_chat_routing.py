import io
import json

import pytest

from app.core.document_chat import ModelLimits
from app.database import sparse_query

DEEP = b"""# Deep learning

Deep learning uses multi-layer neural networks. Backpropagation optimises the weights with gradient descent.
"""
PARKING = b"""# Campus parking

Permit holders may reserve a bay up to seven days in advance. Casual users pay by the hour at the meter.
"""


def create_project(client) -> int:
    return client.post("/api/projects", json={"title": "Routing"}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def retrieve(client, project_id: int, query: str, mode: str = "sparse", top_k: int = 3) -> dict:
    response = client.post(f"/api/projects/{project_id}/retrieval", json={"query": query, "top_k": top_k, "mode": mode})
    assert response.status_code == 200, response.text
    return response.json()


def test_sparse_queries_are_or_matched_on_meaningful_terms():
    assert sparse_query("How do I reserve a parking bay in advance?") == "reserve | parking | bay | advance"
    assert sparse_query("the of and") == ""
    assert "|" not in sparse_query("Raft")


def test_natural_questions_still_match_sparse_and_nothing_is_padded(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "deep.md", DEEP)
    upload(signed_in, project_id, "parking.md", PARKING)

    found = retrieve(signed_in, project_id, "How do I reserve a parking bay a few days ahead?")
    assert found["total_retrieved"] >= 1
    assert found["chunks"][0]["filename"] == "parking.md"
    assert "sparse_keyword" in found["chunks"][0]["match_sources"]

    nothing = retrieve(signed_in, project_id, "zebra giraffe volcano")
    assert nothing["total_retrieved"] == 0 and nothing["chunks"] == []


@pytest.fixture(autouse=True)
def legacy_chat_path(monkeypatch, rag_model_transport):
    monkeypatch.setenv("AGENTS_ENABLED", "false")


@pytest.fixture
def routing(monkeypatch):
    monkeypatch.setenv("AGENTS_ENABLED", "false")
    monkeypatch.setenv("DOCUMENT_CHAT_ROUTING_ENABLED", "true")
    monkeypatch.setattr("app.services.documents.document_chat_service.model_limits", lambda settings: ModelLimits(32768, 1200, 40))
    state = {"route": {"intent": "local", "scope": "project", "document_ids": []}, "calls": []}

    def fake_router(messages, settings, limits):
        state["calls"].append(messages)
        return json.dumps(state["route"])

    monkeypatch.setattr("app.services.documents.document_chat_service.bounded_chat", fake_router)
    return state


def chat(client, project_id: int, query: str) -> dict:
    response = client.post(f"/api/projects/{project_id}/chat", json={"query": query, "top_k": 3, "mode": "hybrid"})
    assert response.status_code == 200, response.text
    return response.json()


def test_a_wrongly_routed_file_cannot_starve_the_context(signed_in, routing):
    project_id = create_project(signed_in)
    deep = upload(signed_in, project_id, "deep.md", DEEP)
    upload(signed_in, project_id, "parking.md", PARKING)

    routing["route"] = {"intent": "local", "scope": "files", "document_ids": [deep["id"]]}
    answer = chat(signed_in, project_id, "How far ahead can a permit holder reserve a bay?")
    files = [source["filename"] for source in answer["sources"]]
    assert "parking.md" in files
    assert answer["answer_path"] == "rag"

    routing["route"] = {"intent": "local", "scope": "files", "document_ids": [deep["id"]]}
    both = chat(signed_in, project_id, "Which neural network weights and which parking bay rules are described?")
    assert {source["filename"] for source in both["sources"]} == {"deep.md", "parking.md"}
    assert both["sources"][0]["filename"] == "deep.md"


def test_a_file_named_in_the_question_keeps_the_answer_to_that_file(signed_in, routing):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "deep.md", DEEP)
    parking = upload(signed_in, project_id, "parking.md", PARKING)

    routing["route"] = {"intent": "local", "scope": "project", "document_ids": []}
    answer = chat(signed_in, project_id, "In parking.md, how do casual users pay?")
    assert {source["filename"] for source in answer["sources"]} == {"parking.md"}
    assert answer["sources"][0]["document_id"] == parking["id"]


def test_unclear_scope_and_whole_file_requests_are_answered_from_passages(signed_in, routing):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "deep.md", DEEP)
    upload(signed_in, project_id, "parking.md", PARKING)

    routing["route"] = {"intent": "clarify", "scope": "unclear", "document_ids": []}
    answer = chat(signed_in, project_id, "How are weights optimised?")
    assert answer["sources"] and answer["answer_path"] == "rag"
    assert "请明确" not in answer["answer"]

    routing["route"] = {"intent": "overview", "scope": "project", "document_ids": []}
    overview = chat(signed_in, project_id, "Summarise everything about parking")
    assert overview["answer"].startswith("This answer is built from the best-matching passages")
    assert overview["sources"]
