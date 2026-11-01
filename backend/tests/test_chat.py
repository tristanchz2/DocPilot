import io
import pytest


@pytest.fixture(autouse=True)
def legacy_chat_path(monkeypatch, rag_model_transport):
    """This suite covers legacy RAG; unit_tests/test_agents.py covers native agents."""
    monkeypatch.setenv("AGENTS_ENABLED", "false")
    return rag_model_transport


def test_rag_chat_requires_auth(client):
    res = client.post("/api/projects/1/chat", json={"query": "test query"})
    assert res.status_code == 401


def test_rag_chat_nonexistent_project(signed_in):
    res = signed_in.post("/api/projects/999999/chat", json={"query": "test query"})
    assert res.status_code == 404


def test_rag_chat_success_with_sources(signed_in, legacy_chat_path):
    # 1. Create project
    create_res = signed_in.post("/api/projects", json={"title": "RAG Chat Project"})
    assert create_res.status_code == 201
    project_id = create_res.json()["id"]

    # 2. Upload document
    doc_content = b"""# Deep Neural Networks
Deep learning utilizes multi-layer artificial neural networks.
Backpropagation optimizes weights using gradient descent.
Convolutional layers are widely used in computer vision.
"""
    files = {"file": ("deep_learning.md", io.BytesIO(doc_content), "text/markdown")}
    upload_res = signed_in.post(f"/api/projects/{project_id}/documents", files=files)
    assert upload_res.status_code == 201

    # 3. Query RAG Chat
    chat_res = signed_in.post(
        f"/api/projects/{project_id}/chat",
        json={
            "query": "How do deep neural networks optimize weights?",
            "top_k": 3,
            "mode": "hybrid",
        },
    )
    assert chat_res.status_code == 200
    data = chat_res.json()
    assert "answer" in data
    assert len(data["answer"]) > 0
    assert "sources" in data
    assert len(data["sources"]) >= 1
    assert data["sources"][0]["filename"] == "deep_learning.md"
    assert "backpropagation" in data["sources"][0]["content"].lower() or "gradient descent" in data["sources"][0]["content"].lower() or "neural" in data["sources"][0]["content"].lower()
    assert data["model"] != ""
    assert data["provider"] != ""
    assert len(legacy_chat_path) == 1
    messages = legacy_chat_path[0]["messages"]
    assert "deep_learning.md" in messages[0]["content"]
    assert "Backpropagation" in messages[0]["content"]
    assert messages[-1]["content"] == "How do deep neural networks optimize weights?"


def test_rag_chat_fails_when_llm_unconfigured(signed_in):
    # 1. Create project
    create_res = signed_in.post("/api/projects", json={"title": "Unconfigured LLM Project"})
    assert create_res.status_code == 201
    project_id = create_res.json()["id"]

    # 2. Configure OpenAI with empty API key
    signed_in.patch("/api/settings", json={
        "chat_provider": "openai",
        "chat_api_key": "",
        "embedding_provider": "openai",
        "embedding_api_key": "",
        "embedding_model": "text-embedding-3-small",
        "embedding_dimension": 1536,
    })

    # 3. Query RAG Chat -> should fail with 400
    chat_res = signed_in.post(
        f"/api/projects/{project_id}/chat",
        json={"query": "test without key"},
    )
    assert chat_res.status_code == 400
    assert "LLM" in chat_res.json()["detail"]
