"""Provider failure regressions; HTTP is mocked and no model is billed."""
import json
import unittest
from unittest.mock import patch

import httpx

from app.agents.config import AgentConfig
from app.agents.model import AgentResponseError, parse_completion
from app.services.llm import cancellable_chat_service as transport


SETTINGS = {"chat_provider": "online", "chat_model": "mock", "chat_base_url": "https://mock.invalid/v1", "chat_api_key": "test"}


def response(content="review", finish="stop"):
    return {"choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": content}}]}


class ResponseFailureTests(unittest.TestCase):
    def test_distinguishes_envelope_failures_without_accepting_partial_reviews(self):
        cases = [
            ({"error": {"message": "private provider detail"}}, "provider_error"),
            ({"choices": [{"error": {"message": "private"}}]}, "provider_error"),
            ({"choices": []}, "invalid_response_structure"),
            ([], "invalid_response_structure"),
            (response("", "stop"), "empty_response"),
            (response(None), "empty_response"),
            (response("valid-looking JSON", "length"), "response_truncated"),
            (response("review", "content_filter"), "response_refused"),
            (response("review", None), "invalid_response_structure"),
            (response([{"type": "unknown", "text": "review"}]), "invalid_response_structure"),
        ]
        for payload, code in cases:
            with self.subTest(code=code, payload=payload), self.assertRaises(AgentResponseError) as caught:
                parse_completion(payload, "online")
            self.assertEqual(caught.exception.code, code)

    def test_online_metadata_reads_actual_message_without_logging_content(self):
        with self.assertLogs("app.agents.model", level="WARNING") as logs:
            with self.assertRaises(AgentResponseError):
                parse_completion(response("private-answer", "private-reason"), "online")
        logged = " ".join(logs.output)
        self.assertIn("content_chars=14", logged)
        self.assertIn("content_type=str", logged)
        self.assertIn("finish_reason=missing_or_unknown", logged)
        self.assertNotIn("private-answer", logged)
        self.assertNotIn("private-reason", logged)

    def test_valid_online_and_ollama_completions_remain_accepted(self):
        self.assertEqual(parse_completion(response(), "online")["content"], "review")
        self.assertEqual(parse_completion({"done": True, "done_reason": "stop",
                                          "message": {"content": "review"}}, "ollama")["content"], "review")


class TransportFailureTests(unittest.IsolatedAsyncioTestCase):
    async def send(self, handle, tools=[]):
        real_client = httpx.AsyncClient
        with patch.object(transport.httpx, "AsyncClient", side_effect=lambda **kwargs: real_client(
                transport=httpx.MockTransport(handle), **kwargs)):
            return await transport.async_bounded_chat([], SETTINGS, AgentConfig().limits, tools=tools)

    async def test_no_tools_request_omits_tools_but_keeps_raw_response_mode(self):
        requests = []
        def handle(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json=response())
        self.assertEqual(await self.send(handle), response())
        self.assertNotIn("tools", requests[0])
        self.assertEqual(await self.send(handle, tools=None), "review")
        schema = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}]
        await self.send(handle, tools=schema)
        self.assertEqual(requests[-1]["tools"], schema)

    async def test_http_and_body_errors_have_safe_distinct_codes(self):
        for status, body, code in [
            (429, {"error": "private"}, "provider_http_error"),
            (200, {"error": {"message": "private"}}, "provider_error"),
            (200, [], "invalid_response_structure"),
        ]:
            with self.subTest(code=code), self.assertRaises(transport.ModelServiceError) as caught:
                await self.send(lambda request: httpx.Response(status, json=body))
            self.assertEqual(caught.exception.code, code)
            self.assertNotIn("private", str(caught.exception))
            if status == 429:
                self.assertEqual(caught.exception.status_code, 429)
        with self.assertRaises(transport.ModelServiceError) as caught:
            await self.send(lambda request: httpx.Response(200, text="not-json"))
        self.assertEqual(caught.exception.code, "invalid_response_structure")

    async def test_timeout_and_connection_error_are_distinguished(self):
        for error, code in [(httpx.ReadTimeout("private"), "provider_timeout"),
                            (httpx.ConnectError("private"), "provider_connection_error")]:
            def handle(request):
                raise error
            with self.subTest(code=code), self.assertRaises(transport.ModelServiceError) as caught:
                await self.send(handle)
            self.assertEqual(caught.exception.code, code)
            self.assertNotIn("private", str(caught.exception))
