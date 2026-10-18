"""Real database integration; run only with the isolated tests/conftest.py DB."""
import io
import json
import pytest

from app import database as db


@pytest.fixture(autouse=True)
def offline_verification_model(monkeypatch):
    monkeypatch.setattr("app.agents.verification.invoke_model", lambda *args: {
        "role": "assistant", "content": json.dumps({
            "classification": "supported", "explanation": "The sources support the answer.",
        })})


def tool_call(name, args):
    return {"role": "assistant", "content": "", "tool_calls": [{"id": "call_test", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}]}


def project_with_document(client, expert="basic"):
    project = client.post("/api/projects", json={"title": "Agent integration", "expert": expert}).json()
    result = client.post(f"/api/projects/{project['id']}/documents", files={"file": (
        "regularization.md", io.BytesIO(b"# Regularization\n\nRegularization reduces overfitting."), "text/markdown")})
    assert result.status_code == 201, result.text
    document = result.json()["document"]
    return project["id"], document["id"]


def test_basic_agent_reads_real_project_sources(signed_in, monkeypatch):
    monkeypatch.setenv("AGENTS_ENABLED", "true")
    project_id, document_id = project_with_document(signed_in)
    replies = iter([tool_call("read_passages", {"document_id": document_id}),
                    {"role": "assistant", "content": "Regularization reduces overfitting [regularization.md]."}])
    monkeypatch.setattr("app.agents.graph.invoke_model", lambda *args: next(replies))
    result = signed_in.post(f"/api/projects/{project_id}/chat", json={"query": "Explain regularization"})
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["expert"] == "basic"
    assert data["answer_path"] == "agent"
    assert data["sources"][0]["document_id"] == document_id
    assert "reduces overfitting" in data["sources"][0]["content"]


def test_academic_draft_uses_real_concepts_without_saving(signed_in, monkeypatch, study_model):
    monkeypatch.setenv("AGENTS_ENABLED", "true")
    monkeypatch.setenv("STUDY_VERIFY", "true")
    project_id, document_id = project_with_document(signed_in, "academic")
    concepts = signed_in.get(f"/api/projects/{project_id}/concepts").json()
    assert concepts
    observed = []
    def model(ctx, messages, tools):
        if messages[-1].get("name") != "draft_practice":
            return tool_call("draft_practice", {"kind": "quiz", "concept_ids": [concepts[0]["id"]], "count": 2})
        observed.append(json.loads(messages[-1]["content"]))
        return {"role": "assistant", "content": "Here are two unsaved practice questions."}
    monkeypatch.setattr("app.agents.graph.invoke_model", model)
    monkeypatch.setattr("app.agents.tools.academic.bounded_chat",
                        lambda messages, settings, limits: study_model(messages[0]["content"], messages[1]["content"], settings))
    result = signed_in.post(f"/api/projects/{project_id}/chat", json={"query": "Make two practice questions"})
    assert result.status_code == 200, result.text
    assert result.json()["expert"] == "academic"
    assert result.json()["sources"][0]["document_id"] == document_id
    assert observed[0]["saved"] is False
    assert len(observed[0]["items"]) == 2
    assert all(item["verified"] for item in observed[0]["items"])
    assert signed_in.get(f"/api/projects/{project_id}/study/items").json() == []


def test_agent_discards_answer_after_document_status_changes(signed_in, monkeypatch):
    monkeypatch.setenv("AGENTS_ENABLED", "true")
    project_id, document_id = project_with_document(signed_in)
    def model(ctx, messages, tools):
        if messages[-1].get("name") != "read_passages":
            return tool_call("read_passages", {"document_id": document_id})
        db.update_project_document_status(document_id, 0, status="failed", processing_stage="preprocessing")
        return {"role": "assistant", "content": "Stale answer"}
    monkeypatch.setattr("app.agents.graph.invoke_model", model)
    result = signed_in.post(f"/api/projects/{project_id}/chat", json={"query": "Explain this file"})
    assert result.status_code == 400
    assert "answer" not in result.json()
