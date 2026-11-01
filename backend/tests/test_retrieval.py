import io

from app.services.documents.summary_service import _extractive_summary


def test_extractive_summary():
    md = """# Microservices Architecture Overview
This document specifies the communication protocol between Payment and Billing services.

## Authentication
Services authenticate using mutual TLS and short-lived JWT tokens.
"""
    summary = _extractive_summary(md, filename="arch.md")
    assert "Microservices Architecture Overview" in summary or "Payment" in summary
    assert len(summary) > 10


def test_retrieval_requires_auth(client):
    res = client.post("/api/projects/1/retrieval", json={"query": "test"})
    assert res.status_code == 401


def test_retrieval_nonexistent_project(signed_in):
    res = signed_in.post("/api/projects/999999/retrieval", json={"query": "test"})
    assert res.status_code == 404


def test_hybrid_retrieval_with_document_summary(signed_in, monkeypatch):
    # Exercise a real stored/query vector pair without requiring a model server.
    monkeypatch.setattr('app.services.rag.embedding_service.generate_single_embedding', lambda *args, **kwargs: [1., 0.])
    # 1. Create project
    create_res = signed_in.post("/api/projects", json={"title": "RAG Project"})
    assert create_res.status_code == 201
    project_id = create_res.json()["id"]

    # 2. Upload two distinct documents
    doc1_content = b"""# Quantum Computing Principles
Quantum computing leverages superposition and quantum entanglement to perform computations.
Qubits represent both 0 and 1 simultaneously.
Applications include cryptography and complex molecular simulations.
"""
    doc2_content = b"""# Distributed Database Replication
Raft consensus algorithm ensures fault-tolerant state machine replication.
Leader election occurs when heartbeats time out. Log replication guarantees consistent commit order across cluster nodes.
"""
    files1 = {"file": ("quantum.md", io.BytesIO(doc1_content), "text/markdown")}
    files2 = {"file": ("distributed.md", io.BytesIO(doc2_content), "text/markdown")}

    u1 = signed_in.post(f"/api/projects/{project_id}/documents", files=files1)
    u2 = signed_in.post(f"/api/projects/{project_id}/documents", files=files2)
    assert u1.status_code == 201
    assert u2.status_code == 201

    # Verify document was processed on upload
    doc1_id = u1.json()["document"]["id"]
    doc1_get = signed_in.get(f"/api/projects/{project_id}/documents/{doc1_id}")
    assert doc1_get.status_code == 200
    doc1_data = doc1_get.json()
    assert doc1_data["status"] == "ready"

    # 3. Test Hybrid Retrieval for quantum concepts
    res_hybrid = signed_in.post(
        f"/api/projects/{project_id}/retrieval",
        json={"query": "quantum superposition entanglement", "top_k": 3, "mode": "hybrid"},
    )
    assert res_hybrid.status_code == 200
    data = res_hybrid.json()
    assert data["success"] is True
    assert data["mode"] == "hybrid"
    assert data["total_retrieved"] >= 1

    top_chunk = data["chunks"][0]
    assert top_chunk["filename"] == "quantum.md"
    assert top_chunk["rrf_score"] > 0
    assert len(top_chunk["match_sources"]) >= 1

    # 4. Test Sparse (Keyword) Retrieval matching raft consensus
    res_sparse = signed_in.post(
        f"/api/projects/{project_id}/retrieval",
        json={"query": "Raft consensus leader", "top_k": 3, "mode": "sparse"},
    )
    assert res_sparse.status_code == 200
    data_sparse = res_sparse.json()
    assert data_sparse["success"] is True
    assert data_sparse["total_retrieved"] >= 1
    assert data_sparse["chunks"][0]["filename"] == "distributed.md"
    assert "sparse_keyword" in data_sparse["chunks"][0]["match_sources"]

    # 5. Test Dense Retrieval mode
    res_dense = signed_in.post(
        f"/api/projects/{project_id}/retrieval",
        json={"query": "atomic particles physics", "top_k": 3, "mode": "dense"},
    )
    assert res_dense.status_code == 200
    assert res_dense.json()["success"] is True
    assert res_dense.json()['chunks']
    monkeypatch.setattr('app.services.rag.embedding_service.generate_single_embedding', lambda *args, **kwargs: None)
    unavailable = signed_in.post(f'/api/projects/{project_id}/retrieval', json={'query': 'physics', 'mode': 'dense'})
    assert unavailable.json()['status'] == 'failed'
    assert unavailable.json()['success'] is False
    assert 'dense_embedding_unavailable' in unavailable.json()['warnings']
