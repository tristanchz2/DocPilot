import io
from unittest.mock import MagicMock
import json
import urllib.request


def test_settings_starts_with_defaults(signed_in):
    response = signed_in.get("/api/settings")
    assert response.status_code == 200
    data = response.json()
    assert data["embedding_provider"] == "ollama"
    assert data["embedding_base_url"] == "http://localhost:11434"
    assert data["embedding_model"] == "nomic-embed-text"
    assert data["embedding_dimension"] == 768
    assert data["chat_provider"] == "ollama"
    assert data["chat_model"] == "llama3.2"


def test_update_settings(signed_in):
    response = signed_in.patch(
        "/api/settings",
        json={
            "embedding_provider": "ollama",
            "embedding_base_url": "http://localhost:11434",
            "embedding_model": "bge-m3",
            "embedding_dimension": 1024,
            "embedding_api_key": "",
            "chat_provider": "openai",
            "chat_base_url": "https://api.openai.com/v1",
            "chat_model": "gpt-4o",
            "chat_api_key": "sk-test",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["embedding_model"] == "bge-m3"
    assert data["embedding_dimension"] == 1024
    assert data["chat_model"] == "gpt-4o"

    # Verify persistent retrieval
    get_res = signed_in.get("/api/settings")
    assert get_res.status_code == 200
    assert get_res.json()["embedding_model"] == "bge-m3"
    assert get_res.json()["embedding_dimension"] == 1024


def test_update_settings_invalid_dimension(signed_in):
    response = signed_in.patch(
        "/api/settings",
        json={
            "embedding_provider": "ollama",
            "embedding_base_url": "http://localhost:11434",
            "embedding_model": "nomic-embed-text",
            "embedding_dimension": 0,
        },
    )
    assert response.status_code == 422


def test_test_embedding_ollama_mocked_success(signed_in, monkeypatch):
    def mock_urlopen(req, timeout=5, context=None):
        url = req.full_url if hasattr(req, "full_url") else req
        mock_resp = MagicMock()
        if "/api/tags" in url:
            mock_resp.read.return_value = json.dumps({
                "models": [{"name": "nomic-embed-text:latest"}, {"name": "llama3.2:latest"}]
            }).encode("utf-8")
        elif "/api/embeddings" in url:
            mock_resp.read.return_value = json.dumps({
                "embedding": [0.1] * 768
            }).encode("utf-8")
        mock_resp.__enter__.return_value = io.BytesIO(mock_resp.read.return_value)
        return mock_resp

    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)

    response = signed_in.post(
        "/api/settings/test-embedding",
        json={
            "provider": "ollama",
            "base_url": "http://localhost:11434",
            "model": "nomic-embed-text:latest",
            "dimension": 768,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["detected_dimension"] == 768
    assert data["dimension_match"] is True
    assert "nomic-embed-text:latest" in data["available_models"]


def test_test_embedding_connection_refused(signed_in):
    # Port 59999 should refuse connection
    response = signed_in.post(
        "/api/settings/test-embedding",
        json={
            "provider": "ollama",
            "base_url": "http://127.0.0.1:59999",
            "model": "nomic-embed-text",
            "dimension": 768,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is False
    assert data["error_code"] == "provider_connection_error"


def test_test_chat_ollama_mocked(signed_in, monkeypatch):
    def mock_urlopen(req, timeout=30, context=None):
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps({
            "response": "Hello from mocked Ollama!"
        }).encode("utf-8")
        mock_resp.__enter__.return_value = io.BytesIO(mock_resp.read.return_value)
        return mock_resp

    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)

    response = signed_in.post(
        "/api/settings/test-chat",
        json={
            "provider": "ollama",
            "base_url": "http://localhost:11434",
            "model": "llama3.2",
            "prompt": "Hello",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["response_text"] == "Hello from mocked Ollama!"
    assert "raw_output" in data
