import io
import os
from urllib.parse import quote

import psycopg
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.upload_limit import RequestSizeLimit


def test_delete_cleanup_failure_rolls_back_document_and_chunks(signed_in, monkeypatch):
    from app import database as db

    project_id = create_project(signed_in)
    document = upload_markdown(signed_in, project_id)
    before = fetch_chunks(signed_in, project_id, document['id'])
    assert before

    def fail_cleanup(connection, project_id):
        raise RuntimeError('injected cleanup failure')

    monkeypatch.setattr(db, '_apply_decisions', fail_cleanup)
    with pytest.raises(RuntimeError, match='injected cleanup failure'):
        db.delete_project_document(document['id'], document['user_id'])

    assert fetch_document(signed_in, project_id, document['id'])['status'] == 'ready'
    assert fetch_chunks(signed_in, project_id, document['id']) == before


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

    other_project = signed_in.post("/api/projects", json={"title": "Elsewhere"}).json()["id"]
    assert signed_in.delete(f"/api/projects/{other_project}/documents/{doc_id}").status_code == 404
    assert signed_in.get(f"/api/projects/{p1_id}/documents/{doc_id}").status_code == 200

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


def create_project(client) -> int:
    return client.post("/api/projects", json={"title": "Docs"}).json()["id"]


def upload_markdown(client, project_id: int, filename: str = "notes.md", body: bytes = b"# Notes\n\nSome body text."):
    response = client.post(
        f"/api/projects/{project_id}/documents",
        files={"file": (filename, io.BytesIO(body), "text/markdown")},
    )
    assert response.status_code == 201, response.text
    return response.json()["document"]


def fetch_document(client, project_id: int, document_id: int) -> dict:
    return client.get(f"/api/projects/{project_id}/documents/{document_id}").json()


def fetch_chunks(client, project_id: int, document_id: int) -> list[dict]:
    return client.get(f"/api/projects/{project_id}/documents/{document_id}/chunks").json()


def test_files_over_the_limit_are_rejected(signed_in, monkeypatch):
    monkeypatch.setattr("app.routers.documents.MAX_UPLOAD_BYTES", 32)
    project_id = create_project(signed_in)

    res = signed_in.post(
        f"/api/projects/{project_id}/documents",
        files={"file": ("big.md", io.BytesIO(b"x" * 33), "text/markdown")},
    )

    assert res.status_code == 413
    assert "big.md" in res.json()["detail"]
    assert "50 MB" in res.json()["detail"]
    assert signed_in.get(f"/api/projects/{project_id}/documents").json() == []
    assert upload_markdown(signed_in, project_id, body=b"x" * 32)["file_size"] == 32


def test_oversized_requests_are_refused_before_the_body_is_read(client):
    res = client.post(
        "/api/projects/1/documents",
        content=b"",
        headers={
            "content-type": "multipart/form-data; boundary=x",
            "content-length": str(60 * 1024 * 1024),
            "origin": "http://localhost:5173",
        },
    )

    assert res.status_code == 413
    assert res.json() == {"detail": "Files can be at most 50 MB."}
    assert res.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_request_size_limit_also_counts_streamed_bodies():
    seen = []
    app = FastAPI()
    app.add_middleware(RequestSizeLimit, max_bytes=8, detail="Too big.")

    @app.post("/echo")
    async def echo(request: Request):
        seen.append(await request.body())
        return {}

    with TestClient(app) as test_client:
        assert test_client.post("/echo", content=b"12345678").status_code == 200
        declared = test_client.post("/echo", content=b"123456789")
        streamed = test_client.post("/echo", content=iter([b"12345", b"6789"]))

    assert declared.status_code == streamed.status_code == 413
    assert declared.json() == streamed.json() == {"detail": "Too big."}
    assert seen == [b"12345678"]


def test_storage_keys_ignore_folders_in_the_filename(signed_in):
    project_id = create_project(signed_in)

    doc = upload_markdown(signed_in, project_id, filename="../../app/notes.md")

    assert doc["filename"] == "../../app/notes.md"
    assert doc["storage_key"].startswith(f"projects/{project_id}/")
    assert doc["storage_key"].endswith("_notes.md")
    assert ".." not in doc["storage_key"]
    assert signed_in.get(f"/api/projects/{project_id}/documents/{doc['id']}/download").status_code == 200


def test_a_failed_file_can_be_retried(signed_in, chat_model):
    project_id = create_project(signed_in)
    chat_model.error = "model offline"
    doc = upload_markdown(signed_in, project_id)
    assert fetch_document(signed_in, project_id, doc["id"])["status"] == "failed"

    chat_model.error = None
    res = signed_in.post(f"/api/projects/{project_id}/documents/{doc['id']}/retry")

    assert res.status_code == 202
    assert res.json()["status"] == "processing"
    assert res.json()["processing_stage"] == "preprocessing"
    assert res.json()["error_message"] is None
    retried = fetch_document(signed_in, project_id, doc["id"])
    assert retried["status"] == "ready"
    assert retried["error_message"] is None
    assert len(fetch_chunks(signed_in, project_id, doc["id"])) == retried["total_chunks"] >= 1


def test_only_failed_files_can_be_retried(signed_in):
    project_id = create_project(signed_in)
    doc = upload_markdown(signed_in, project_id)

    res = signed_in.post(f"/api/projects/{project_id}/documents/{doc['id']}/retry")

    assert res.status_code == 409
    assert fetch_document(signed_in, project_id, doc["id"])["status"] == "ready"


def test_retry_is_limited_to_the_owner(signed_in, other_user, chat_model):
    project_id = create_project(signed_in)
    chat_model.error = "model offline"
    doc = upload_markdown(signed_in, project_id)

    other_user()

    assert signed_in.post(f"/api/projects/{project_id}/documents/{doc['id']}/retry").status_code == 404


def test_processing_cut_off_by_a_shutdown_fails_on_the_next_start(signed_in):
    from app.main import app

    project_id = create_project(signed_in)
    doc = upload_markdown(signed_in, project_id)
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        connection.execute(
            "UPDATE project_documents SET status = 'processing', processing_stage = 'embedding' WHERE id = %s",
            (doc["id"],),
        )

    with TestClient(app):
        pass

    interrupted = fetch_document(signed_in, project_id, doc["id"])
    assert interrupted["status"] == "failed"
    assert interrupted["processing_stage"] == "embedding"
    assert "shut down" in interrupted["error_message"]

    assert signed_in.post(f"/api/projects/{project_id}/documents/{doc['id']}/retry").status_code == 202
    retried = fetch_document(signed_in, project_id, doc["id"])
    assert retried["status"] == "ready"
    assert len(fetch_chunks(signed_in, project_id, doc["id"])) == retried["total_chunks"]


def test_retry_explains_when_the_original_file_is_gone(signed_in, chat_model):
    from app.services.documents.storage_service import storage_service

    project_id = create_project(signed_in)
    chat_model.error = "model offline"
    doc = upload_markdown(signed_in, project_id)
    storage_service.delete_file(doc["storage_key"])
    chat_model.error = None

    assert signed_in.post(f"/api/projects/{project_id}/documents/{doc['id']}/retry").status_code == 202

    failed = fetch_document(signed_in, project_id, doc["id"])
    assert failed["status"] == "failed"
    assert failed["processing_stage"] == "preprocessing"
    assert "missing from storage" in failed["error_message"]


def test_unexpected_errors_never_leave_a_file_processing(signed_in, monkeypatch):
    project_id = create_project(signed_in)

    def broken_settings(user_id):
        raise RuntimeError("settings table is locked")

    monkeypatch.setattr("app.services.documents.ingestion_service.get_user_settings", broken_settings)
    doc = upload_markdown(signed_in, project_id)

    failed = fetch_document(signed_in, project_id, doc["id"])
    assert failed["status"] == "failed"
    assert "settings table is locked" in failed["error_message"]
