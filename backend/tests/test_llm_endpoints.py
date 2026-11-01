from app.services.llm.model_errors import ModelServiceError
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.core.endpoints import openai_compatible_url
from app.services.rag.embedding_service import generate_single_embedding
from app.services.llm.llm_service import chat_complete
from app.services.documents.summary_service import (
    _parse_json_dict,
    generate_chunk_summaries,
)


class FakeModelServer:
    def __init__(self) -> None:
        self.reply: dict = {}
        self.raw_reply: bytes | None = None
        self.hang_up = False
        self.requests: list[dict] = []
        self.url = ""


@pytest.fixture()
def fake_model():
    fake = FakeModelServer()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            fake.requests.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
            if fake.hang_up:
                self.close_connection = True
                return
            payload = fake.raw_reply if fake.raw_reply is not None else json.dumps(fake.reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    fake.url = f"http://127.0.0.1:{server.server_address[1]}"
    yield fake
    server.shutdown()
    server.server_close()


def online(fake: FakeModelServer) -> dict:
    return {
        "chat_provider": "online",
        "chat_base_url": f"{fake.url}/v1",
        "chat_model": "gpt-4o-mini",
        "chat_api_key": "sk-test",
    }


@pytest.mark.parametrize(
    "base_url,expected",
    [
        ("https://api.openai.com/v1", "https://api.openai.com/v1/chat/completions"),
        ("https://api.openai.com/v1/", "https://api.openai.com/v1/chat/completions"),
        ("https://api.openai.com", "https://api.openai.com/v1/chat/completions"),
        ("https://openrouter.ai/api/v1", "https://openrouter.ai/api/v1/chat/completions"),
        ("http://localhost:11434", "http://localhost:11434/v1/chat/completions"),
        ("https://example.com/v1/chat/completions", "https://example.com/v1/chat/completions"),
    ],
)
def test_chat_endpoint_never_doubles_the_version(base_url, expected):
    assert openai_compatible_url(base_url, "chat/completions") == expected


def test_embeddings_endpoint_never_doubles_the_version():
    assert openai_compatible_url("https://api.openai.com/v1", "embeddings") == "https://api.openai.com/v1/embeddings"


def test_summary_calls_the_same_url_as_the_settings_test(fake_model):
    fake_model.reply = {"choices": [{"message": {"content": '{"0": "A chunk summary."}'}}]}
    assert generate_chunk_summaries("# Doc\n\nBody.", ["chunk body " * 30], "doc.md", online(fake_model)) == ["A chunk summary."]
    assert fake_model.requests[0]["path"] == "/v1/chat/completions"


def test_online_embedding_provider_is_actually_used(fake_model):
    fake_model.reply = {"data": [{"embedding": [0.1, 0.2, 0.3]}]}
    vector = generate_single_embedding("hello", "online", f"{fake_model.url}/v1", "text-embedding-3-small", "sk-test")
    assert vector == [0.1, 0.2, 0.3]
    assert fake_model.requests[0]["path"] == "/v1/embeddings"


def test_chat_complete_uses_the_ollama_chat_api(fake_model):
    fake_model.reply = {"message": {"content": "# Clean"}}
    settings = {"chat_provider": "ollama", "chat_base_url": fake_model.url, "chat_model": "llama3.2"}
    assert chat_complete("rules", "messy text", settings) == "# Clean"
    request = fake_model.requests[0]
    assert request["path"] == "/api/chat"
    assert request["body"]["stream"] is False
    assert request["body"]["messages"] == [
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "messy text"},
    ]


def test_chat_complete_uses_the_openai_shape_for_online_models(fake_model):
    fake_model.reply = {"choices": [{"message": {"content": "# Clean"}}]}
    assert chat_complete("rules", "messy text", online(fake_model)) == "# Clean"
    assert fake_model.requests[0]["path"] == "/v1/chat/completions"
    assert fake_model.requests[0]["auth"] == "Bearer sk-test"


def test_chat_complete_explains_a_missing_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = {"chat_provider": "online", "chat_base_url": "https://api.openai.com/v1", "chat_api_key": ""}
    with pytest.raises(RuntimeError, match="no API key"):
        chat_complete("rules", "text", settings)


def test_chat_complete_rejects_an_empty_reply(fake_model):
    fake_model.reply = {"message": {"content": "   "}}
    with pytest.raises(RuntimeError, match="empty reply"):
        chat_complete("rules", "text", {"chat_provider": "ollama", "chat_base_url": fake_model.url})


def test_chat_complete_explains_a_dropped_connection(fake_model):
    fake_model.hang_up = True
    with pytest.raises(ModelServiceError) as caught:
        chat_complete("rules", "text", {"chat_provider": "ollama", "chat_base_url": fake_model.url})

    assert caught.value.code == "provider_connection_error"


def test_chat_complete_explains_a_reply_that_is_not_json(fake_model):
    fake_model.raw_reply = b"<html>502 Bad Gateway</html>"
    with pytest.raises(ModelServiceError) as caught:
        chat_complete("rules", "text", {"chat_provider": "ollama", "chat_base_url": fake_model.url})

    assert caught.value.code == "invalid_response_structure"


def test_chat_complete_classifies_an_unreachable_address():
    with pytest.raises(ModelServiceError) as caught:
        chat_complete("rules", "text", {"chat_provider": "ollama", "chat_base_url": "http://127.0.0.1:9"})

    assert caught.value.code == "provider_connection_error"


def test_parse_json_dict():
    # Plain dict
    assert _parse_json_dict('{"0": "summary A", "1": "summary B"}') == {"0": "summary A", "1": "summary B"}
    # Markdown fence
    assert _parse_json_dict('```json\n{"0": "summary A"}\n```') == {"0": "summary A"}
    # Array of dicts
    assert _parse_json_dict('[{"index": 0, "summary": "sum0"}, {"chunk_index": 1, "context": "sum1"}]') == {
        "0": "sum0",
        "1": "sum1",
    }
    # Fallback regex
    assert _parse_json_dict('Here is the result:\n"0": "sum0"\n"1": "sum1"') == {"0": "sum0", "1": "sum1"}


def test_chunk_summaries_parse_provider_output(fake_model):
    chunks = ["chunk 0 text " * 40, "chunk 1 text " * 40]
    fake_model.reply = {"choices": [{"message": {"content": '{"0":"Context zero", "1":"Context one"}'}}]}
    res = generate_chunk_summaries("Full document content", chunks, "test.md", online(fake_model))
    assert res == ["Context zero", "Context one"]
