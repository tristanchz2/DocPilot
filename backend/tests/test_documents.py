import io
from urllib.parse import quote

import pytest


def test_documents_requires_auth(client):
    res = client.get("/api/projects/1/documents")
    assert res.status_code == 401


def test_upload_document_success_and_lifecycle(signed_in):
    # 1. Create a project
    create_res = signed_in.post("/api/projects", json={"title": "Doc Project"})
    assert create_res.status_code == 201
    project_id = create_res.json()["id"]

    # 2. Upload a markdown file
    md_content = b"# Document Title\n\nThis is paragraph one.\n\n## Section 2\n\nThis is paragraph two."
    files = {"file": ("test_doc.md", io.BytesIO(md_content), "text/markdown")}
    upload_res = signed_in.post(f"/api/projects/{project_id}/documents", files=files)
    assert upload_res.status_code == 201
    data = upload_res.json()
    assert data["success"] is True
    assert data["document"]["filename"] == "test_doc.md"
    assert data["document"]["status"] in ("processing", "ready")
    doc_id = data["document"]["id"]

    # 3. List documents for project
    list_res = signed_in.get(f"/api/projects/{project_id}/documents")
    assert list_res.status_code == 200
    docs = list_res.json()
    assert len(docs) == 1
    assert docs[0]["id"] == doc_id
    assert docs[0]["filename"] == "test_doc.md"

    # 4. Fetch document by ID (background processing completed)
    get_res = signed_in.get(f"/api/projects/{project_id}/documents/{doc_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == doc_id
    assert get_res.json()["status"] == "ready"
    assert get_res.json()["total_chunks"] >= 1


    # 5. Fetch chunks
    chunks_res = signed_in.get(f"/api/projects/{project_id}/documents/{doc_id}/chunks")
    assert chunks_res.status_code == 200
    chunks = chunks_res.json()
    assert len(chunks) >= 1
    assert "Section 2" in [c["content"] for c in chunks] or any("paragraph" in c["content"] for c in chunks)

    # 6. Download file
    dl_res = signed_in.get(f"/api/projects/{project_id}/documents/{doc_id}/download")
    assert dl_res.status_code == 200
    assert dl_res.content == md_content

    # 7. Delete document
    del_res = signed_in.delete(f"/api/projects/{project_id}/documents/{doc_id}")
    assert del_res.status_code == 204

    # 8. Verify document is gone
    list_after = signed_in.get(f"/api/projects/{project_id}/documents")
    assert list_after.status_code == 200
    assert len(list_after.json()) == 0


def test_upload_rejects_unsupported_file(signed_in):
    create_res = signed_in.post("/api/projects", json={"title": "Doc Project"})
    project_id = create_res.json()["id"]

    files = {"file": ("archive.zip", io.BytesIO(b"PK\x03\x04"), "application/zip")}
    res = signed_in.post(f"/api/projects/{project_id}/documents", files=files)
    assert res.status_code == 201
    doc_id = res.json()["document"]["id"]

    get_res = signed_in.get(f"/api/projects/{project_id}/documents/{doc_id}")
    assert get_res.status_code == 200
    doc = get_res.json()
    assert doc["status"] == "failed"
    assert doc["processing_stage"] == "preprocessing"
    assert "Preprocessing failed" in (doc.get("error_message") or "")
    assert ".pdf" in doc["error_message"]


@pytest.mark.parametrize("filename", ["讲义 第1周.md", "café notes.md"])
def test_download_keeps_non_ascii_filenames(signed_in, filename):
    project_id = signed_in.post("/api/projects", json={"title": "Names"}).json()["id"]
    content = "# 标题\n\nBody.".encode()
    upload_res = signed_in.post(
        f"/api/projects/{project_id}/documents",
        files={"file": (filename, io.BytesIO(content), "text/markdown")},
    )
    doc_id = upload_res.json()["document"]["id"]

    dl_res = signed_in.get(f"/api/projects/{project_id}/documents/{doc_id}/download")
    assert dl_res.status_code == 200
    assert dl_res.content == content
    assert f"filename*=UTF-8''{quote(filename)}" in dl_res.headers["content-disposition"]


def test_download_header_cannot_be_broken_by_the_filename():
    from app.routers.documents import _content_disposition

    header = _content_disposition('evil"\r\nX-Injected: 1.md')
    assert "\r" not in header and "\n" not in header
    assert header.startswith('inline; filename="evilX-Injected: 1.md"; ')


def test_documents_user_isolation(signed_in, other_user):
    # User 1 creates project & uploads
    res1 = signed_in.post("/api/projects", json={"title": "User 1 Project"})
    p1_id = res1.json()["id"]
    files = {"file": ("secret.md", io.BytesIO(b"# Secret\n\nUser 1 content"), "text/markdown")}
    upload_res = signed_in.post(f"/api/projects/{p1_id}/documents", files=files)
    doc_id = upload_res.json()["document"]["id"]

    # Switch to User 2
    other_user()

    # User 2 tries to access User 1's project documents
    assert signed_in.get(f"/api/projects/{p1_id}/documents").status_code == 404
    assert signed_in.get(f"/api/projects/{p1_id}/documents/{doc_id}").status_code == 404
    assert signed_in.delete(f"/api/projects/{p1_id}/documents/{doc_id}").status_code == 404


def test_upload_fails_when_llm_not_configured(signed_in):
    # Set settings to OpenAI without API key
    signed_in.patch("/api/settings", json={
        "chat_provider": "openai",
        "chat_api_key": "",
        "embedding_provider": "openai",
        "embedding_api_key": "",
        "embedding_model": "text-embedding-3-small",
        "embedding_dimension": 1536,
    })

    create_res = signed_in.post("/api/projects", json={"title": "No LLM Project"})
    project_id = create_res.json()["id"]

    files = {"file": ("test_fail.md", io.BytesIO(b"# Hello\n\nContent without LLM"), "text/markdown")}
    upload_res = signed_in.post(f"/api/projects/{project_id}/documents", files=files)
    assert upload_res.status_code == 201
    doc_id = upload_res.json()["document"]["id"]

    get_res = signed_in.get(f"/api/projects/{project_id}/documents/{doc_id}")
    assert get_res.status_code == 200
    doc = get_res.json()
    assert doc["status"] == "failed"
    assert doc["processing_stage"] == "summary"
    assert "LLM" in (doc.get("error_message") or "")


