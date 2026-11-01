import io
import json
import unittest
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

from app.schemas.settings import TestChatRequest as ChatRequest, TestEmbeddingRequest as EmbeddingRequest
from app.services.llm import llm_service as service
from app.services.llm.model_transport import get_json
from app.services.llm.model_errors import ModelServiceError, ModelRequestCancelled
from app.services.rag import rag_service as rag


class DiagnosticTests(unittest.TestCase):
    def test_invalid_endpoint_returns_diagnostic_failure(self):
        for base in ["invalid", "http://host:invalid", "http://[bad"]:
            result = service.test_chat_connection(ChatRequest(model="m", base_url=base))
            self.assertFalse(result["success"])
            self.assertEqual(result["error_code"], "invalid_configuration")

    def test_tags_uses_get_without_body(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b'{"models":[]}')) as send:
            self.assertEqual(get_json("http://mock/api/tags", {}, 1), {"models": []})
        request = send.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)

    def test_chat_rejects_empty_and_malformed_replies(self):
        for reply in [{}, {"choices": []}, {"choices": ["bad"]}, {"choices": [{"message": {"content": []}}]}]:
            with self.subTest(reply=reply), patch.object(service, "post_json", return_value=reply):
                result = service.test_chat_connection(ChatRequest(provider="online", model="m", api_key="key"))
                self.assertFalse(result["success"])
                self.assertEqual(result["error_code"], "invalid_response_structure")

    def test_embedding_rejects_invalid_vectors(self):
        for vector in [[], [True], [float("nan")], ["text"], [float("inf")]]:
            with self.subTest(vector=vector), patch.object(service, "post_json", return_value={"data": [{"embedding": vector}]}):
                result = service.test_embedding_connection(EmbeddingRequest(provider="online", model="m", api_key="key"))
                self.assertFalse(result["success"])

    def test_http_failure_is_safe_and_does_not_retry_rate_limits(self):
        with patch.object(service, "get_json", return_value={"models": [{"name": "m"}]}), patch(
            "urllib.request.urlopen", side_effect=urllib.error.HTTPError("http://mock", 429, "secret", {}, io.BytesIO(b"secret"))
        ) as send:
            result = service.test_embedding_connection(EmbeddingRequest(model="m"))
        self.assertEqual(send.call_count, 1)
        self.assertFalse(result["success"])
        self.assertEqual(result["http_status"], 429)
        self.assertNotIn("secret", json.dumps(result))

    def test_ollama_fallback_reports_actual_endpoint_and_dimension(self):
        error = ModelServiceError("not found", status_code=404)
        with patch.object(service, "get_json", return_value={"models": []}), patch.object(
            service, "post_json", side_effect=[error, {"embeddings": [[0.1, 0.2]]}]
        ) as send:
            result = service.test_embedding_connection(EmbeddingRequest(model="m", dimension=3))
        self.assertEqual(result["status"], "mismatch")
        self.assertIn("/api/embed\n", result["raw_output"])
        self.assertEqual(send.call_count, 2)

    def test_cancellation_propagates(self):
        with patch.object(service, "post_json", side_effect=ModelRequestCancelled("cancelled")):
            with self.assertRaises(ModelRequestCancelled):
                service.test_chat_connection(ChatRequest(model="m"))

    def test_legacy_rag_uses_transport(self):
        for provider, response in [("ollama", {"message": {"content": " answer "}}),
                                   ("online", {"choices": [{"message": {"content": " answer "}}]})]:
            settings = {"chat_provider": provider, "chat_model": "m", "chat_api_key": "key"}
            with self.subTest(provider=provider), patch.object(
                rag, "get_user_settings", return_value=settings
            ), patch.object(rag, "retrieve_project_chunks", return_value=SimpleNamespace(success=True, chunks=[])), patch.object(
                rag, "check_llm_configured", return_value=(True, "")
            ), patch.object(rag, "post_json", return_value=response) as send:
                result = rag.execute_rag_chat(1, 1, "question")
                self.assertEqual(result.answer, "answer")
                self.assertEqual(send.call_args.args[1]["messages"][-1]["content"], "question")
                send.side_effect = ModelServiceError("safe", code="provider_timeout")
                with self.assertRaises(ModelServiceError):
                    rag.execute_rag_chat(1, 1, "question")
