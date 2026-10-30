"""Real database integration; run only with the isolated tests/conftest.py DB."""
import io
import json
import pytest

from unittest.mock import Mock

from app import database as db


@pytest.fixture(autouse=True)
def offline_verification_model(monkeypatch):
    monkeypatch.setenv("QUERY_EXPANSION_ENABLED", "false")
    monkeypatch.setenv("RETRIEVAL_GRADER_ENABLED", "false")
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


def test_expansion_retrieves_english_evidence_for_chinese_question(signed_in, monkeypatch):
    from app.agents import runtime
    from app.services.rag import retrieval_service
    from app.services.rag.query_expansion_service import expand_query

    monkeypatch.setenv("AGENTS_ENABLED", "true")
    monkeypatch.setenv("QUERY_EXPANSION_ENABLED", "true")
    project_id, document_id = project_with_document(signed_in)
    question = "正则化是什么？"
    assert db.sparse_query(question) == ""
    def expansion_model(ctx, messages, tools):
        assert ctx.phase == "expansion" and tools == []
        ctx.charge(messages, ctx.phase_limits(), tools)
        return {"role": "assistant", "content": '{"terms":["regularization"]}'}
    expansion = Mock(side_effect=lambda ctx, query: expand_query(ctx, query, expansion_model))
    monkeypatch.setattr(runtime, "expand_query", expansion)
    search = Mock(wraps=retrieval_service.hybrid_search_chunks)
    monkeypatch.setattr(retrieval_service, "hybrid_search_chunks", search)
    def answer(ctx, messages, tools):
        assert any(message.get("content") == question for message in messages)
        evidence = json.loads(messages[-1]["content"])["sources"]
        assert evidence[0]["document_id"] == document_id
        return {"role": "assistant", "content": "Regularization reduces overfitting [regularization.md]."}
    monkeypatch.setattr("app.agents.graph.invoke_model", answer)
    result = signed_in.post(f"/api/projects/{project_id}/chat", json={"query": question, "mode": "sparse"})
    assert result.status_code == 200, result.text
    assert result.json()["sources"][0]["document_id"] == document_id
    assert result.json()["verification"]["status"] == "pass"
    expansion.assert_called_once()
    search.assert_called_once()
    assert search.call_args.kwargs["limit"] == 5
    assert search.call_args.kwargs["expansion_terms"] == ("regularization",)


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


def test_expansion_concepts_are_scoped_and_exclude_unready_documents(signed_in, other_user):
    project_id, document_id = project_with_document(signed_in, "academic")
    owner_id = signed_in.get("/api/auth/me").json()["id"]
    hints = db.list_expansion_concepts(project_id, owner_id)
    assert hints and all(hint["document_id"] == document_id for hint in hints)
    other_project = signed_in.post("/api/projects", json={"title": "Other", "expert": "basic"}).json()["id"]
    assert db.list_expansion_concepts(other_project, owner_id) == []
    other_user()
    intruder_id = signed_in.get("/api/auth/me").json()["id"]
    assert db.list_expansion_concepts(project_id, intruder_id) == []
    db.update_project_document_status(document_id, 0, status="failed", processing_stage="preprocessing")
    assert db.list_expansion_concepts(project_id, owner_id) == []


def test_retrieval_grader_uses_real_passage_ids(signed_in, monkeypatch):
    from app.services.rag.retrieval_grader_service import grade_retrieval
    monkeypatch.setenv("AGENTS_ENABLED", "true")
    monkeypatch.setenv("RETRIEVAL_GRADER_ENABLED", "true")
    project_id, document_id = project_with_document(signed_in)
    def grader(ctx, messages, tools):
        payload = json.loads(messages[1]["content"])
        assert payload["question"] == "Explain regularization"
        assert all(p["document_id"] == document_id for p in payload["passages"])
        return {"role": "assistant", "content": json.dumps({
            "coverage": "sufficient", "summary": "The passage defines regularization.",
            "passages": [{"document_id": p["document_id"], "chunk_index": p["chunk_index"],
                          "relevance": "relevant"} for p in payload["passages"]],
            "missing_aspects": [], "suggested_query": ""})}
    monkeypatch.setattr("app.agents.nodes.grade_retrieval", lambda ctx: grade_retrieval(ctx, grader))
    monkeypatch.setattr("app.agents.graph.invoke_model", lambda *args: {
        "role": "assistant", "content": "Regularization reduces overfitting [regularization.md | Chunk #0]."})
    result = signed_in.post(f"/api/projects/{project_id}/chat", json={"query": "Explain regularization"})
    assert result.status_code == 200, result.text
    grade = result.json()["retrieval_grading"]
    assert grade["coverage"] == "sufficient"
    assert grade["passages"][0]["document_id"] == document_id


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


def test_requirement_agent_lists_rules_for_a_functional_requirement(signed_in, monkeypatch, fr_factory):
    monkeypatch.setenv("AGENTS_ENABLED", "true")
    project = signed_in.post("/api/projects", json={"title": "Requirement agent", "expert": "requirement"}).json()
    result = signed_in.post(f"/api/projects/{project['id']}/documents", files={"file": (
        "srs.md", io.BytesIO(b"# Payments SRS\n\n## NFR1 - Checkout latency\n\nThe checkout shall complete within two seconds.\n\n"
                  b"## NFR2 - Data protection\n\nAll stored card data must be encrypted at rest.\n"), "text/markdown")})
    assert result.status_code == 201, result.text
    fr = fr_factory(signed_in, project["id"], [{
        "code": "FR1",
        "text": "The system shall charge the customer's card when the checkout completes.",
        "feature": "Checkout",
    }])[0]
    observed = []

    def model(ctx, messages, schemas):
        if messages[-1].get("name") != "rules_for_requirement":
            return tool_call("rules_for_requirement", {"requirement_id": fr["id"]})
        observed.append(json.loads(messages[-1]["content"]))
        return {"role": "assistant", "content": "Card payment must respect checkout latency [FR1] [NFR1]."}

    monkeypatch.setattr("app.agents.graph.invoke_model", model)
    response = signed_in.post(f"/api/projects/{project['id']}/chat", json={"query": "What rules apply to FR1?"})
    assert response.status_code == 200, response.text
    assert response.json()["expert"] == "requirement"
    assert response.json()["answer_path"] == "agent"
    assert "verification" in response.json()
    scopes = {rule["code"]: rule["scope"] for rule in observed[0]["rules"]}
    assert "NFR1" in scopes
    assert scopes["NFR2"] == "global"
