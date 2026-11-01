import io

import pytest
from botocore.client import Config

from app.services.documents import storage_service as storage_module
from app.services.documents.storage_service import StorageService, StorageUnavailableError

UNREACHABLE = "http://127.0.0.1:9"


@pytest.fixture(autouse=True)
def connection_attempts(monkeypatch):
    attempts = []
    real_client = storage_module.boto3.client

    def client_without_retries(*args, **kwargs):
        attempts.append(kwargs.get("endpoint_url"))
        kwargs["config"] = kwargs["config"].merge(Config(retries={"max_attempts": 0}))
        return real_client(*args, **kwargs)

    monkeypatch.setattr(storage_module.boto3, "client", client_without_retries)
    return attempts


def unreachable_storage(local_dir) -> StorageService:
    return StorageService(backend="s3", endpoint_url=UNREACHABLE, local_dir=local_dir)


@pytest.fixture()
def offline_storage(monkeypatch, tmp_path):
    service = unreachable_storage(tmp_path)
    monkeypatch.setattr("app.routers.documents.storage_service", service)
    monkeypatch.setattr("app.services.documents.ingestion_service.storage_service", service)
    monkeypatch.setattr("app.routers.health.storage_service", service)
    return service


def create_project(client) -> int:
    return client.post("/api/projects", json={"title": "Storage"}).json()["id"]


def upload(client, project_id: int, filename: str = "notes.md"):
    return client.post(
        f"/api/projects/{project_id}/documents",
        files={"file": (filename, io.BytesIO(b"# Notes\n\nBody."), "text/markdown")},
    )


def test_uploads_fail_clearly_while_storage_is_down(signed_in, offline_storage, connection_attempts):
    project_id = create_project(signed_in)

    first = upload(signed_in, project_id, "first.md")
    second = upload(signed_in, project_id, "second.md")

    assert first.status_code == second.status_code == 503
    assert UNREACHABLE in first.json()["detail"]
    assert "first.md" in first.json()["detail"]
    assert connection_attempts == [UNREACHABLE]
    assert signed_in.get(f"/api/projects/{project_id}/documents").json() == []
    assert list(offline_storage.local_dir.iterdir()) == []


def test_storage_is_tried_again_after_the_wait(signed_in, offline_storage, connection_attempts, monkeypatch):
    monkeypatch.setattr(storage_module, "RECONNECT_AFTER_SECONDS", 0)
    project_id = create_project(signed_in)

    upload(signed_in, project_id)
    upload(signed_in, project_id)

    assert connection_attempts == [UNREACHABLE, UNREACHABLE]


def test_uploads_work_again_once_storage_is_back(signed_in, offline_storage, monkeypatch):
    project_id = create_project(signed_in)
    assert upload(signed_in, project_id).status_code == 503

    monkeypatch.setattr(storage_module, "RECONNECT_AFTER_SECONDS", 0)
    offline_storage.endpoint_url = storage_module.S3_ENDPOINT_URL

    response = upload(signed_in, project_id)
    assert response.status_code == 201
    document_id = response.json()["document"]["id"]
    assert signed_in.get(f"/api/projects/{project_id}/documents/{document_id}").json()["status"] == "ready"


def test_downloads_report_a_storage_outage(signed_in, monkeypatch, tmp_path):
    project_id = create_project(signed_in)
    document_id = upload(signed_in, project_id).json()["document"]["id"]
    monkeypatch.setattr("app.routers.documents.storage_service", unreachable_storage(tmp_path))

    response = signed_in.get(f"/api/projects/{project_id}/documents/{document_id}/download")

    assert response.status_code == 503
    assert UNREACHABLE in response.json()["detail"]


def test_processing_explains_a_storage_outage(signed_in, chat_model, monkeypatch, tmp_path):
    project_id = create_project(signed_in)
    chat_model.error = "model offline"
    document_id = upload(signed_in, project_id).json()["document"]["id"]
    chat_model.error = None
    monkeypatch.setattr("app.services.documents.ingestion_service.storage_service", unreachable_storage(tmp_path))

    assert signed_in.post(f"/api/projects/{project_id}/documents/{document_id}/retry").status_code == 202

    document = signed_in.get(f"/api/projects/{project_id}/documents/{document_id}").json()
    assert document["status"] == "failed"
    assert document["processing_stage"] == "preprocessing"
    assert UNREACHABLE in document["error_message"]
    assert "Retry" in document["error_message"]


def test_files_can_be_removed_while_storage_is_down(signed_in, monkeypatch, tmp_path):
    project_id = create_project(signed_in)
    document_id = upload(signed_in, project_id).json()["document"]["id"]
    monkeypatch.setattr("app.routers.documents.storage_service", unreachable_storage(tmp_path))

    assert signed_in.delete(f"/api/projects/{project_id}/documents/{document_id}").status_code == 204
    assert signed_in.get(f"/api/projects/{project_id}/documents").json() == []


def test_health_includes_storage(client):
    assert client.get("/api/health").json()["services"]["storage"] is True


def test_health_shows_a_storage_outage(client, offline_storage):
    body = client.get("/api/health").json()

    assert body["services"]["storage"] is False
    assert body["status"] == "degraded"


def test_local_storage_keeps_files_in_its_folder(tmp_path):
    service = StorageService(backend="local", local_dir=tmp_path)

    service.upload_file(io.BytesIO(b"hello"), "projects/1/abc_notes.md")

    assert (tmp_path / "projects/1/abc_notes.md").read_bytes() == b"hello"
    assert service.download_file("projects/1/abc_notes.md") == b"hello"
    assert service.is_available()
    service.delete_file("projects/1/abc_notes.md")
    with pytest.raises(FileNotFoundError):
        service.download_file("projects/1/abc_notes.md")


def test_local_storage_refuses_keys_outside_its_folder(tmp_path):
    service = StorageService(backend="local", local_dir=tmp_path / "uploads")

    with pytest.raises(ValueError):
        service.upload_file(io.BytesIO(b"x"), "../outside.md")

    assert not (tmp_path / "outside.md").exists()


def test_s3_storage_does_not_read_from_local_disk(tmp_path):
    service = unreachable_storage(tmp_path)
    legacy = tmp_path / "projects/1/abc_old.md"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"old")

    with pytest.raises(StorageUnavailableError):
        service.download_file("projects/1/abc_old.md")


def test_unknown_storage_backends_are_rejected():
    with pytest.raises(ValueError, match="STORAGE_BACKEND"):
        StorageService(backend="ftp")
