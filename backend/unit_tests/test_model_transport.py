"""Shared transport contracts, without network calls or model costs."""
import asyncio
import io
import unittest
import urllib.error
from unittest.mock import patch

import httpx

from app.services.llm import model_transport as transport
from app.services.llm.cancellable_chat_service import execute_cancellable
from app.services.llm.model_errors import ModelRequestCancelled, ModelServiceError
from app.services.rag import embedding_service as embedding
from app.services.documents import summary_service as summary


class SyncTransportTests(unittest.TestCase):
    def test_provider_body_is_not_exposed(self):
        error = urllib.error.HTTPError('https://private.invalid', 429, 'secret', {}, io.BytesIO(b'secret'))
        with patch('urllib.request.urlopen', side_effect=error), self.assertRaises(ModelServiceError) as caught:
            transport.post_json('https://mock.invalid', {}, {}, 1)
        self.assertEqual(caught.exception.code, 'provider_http_error')
        self.assertEqual(caught.exception.status_code, 429)
        self.assertNotIn('secret', str(caught.exception))
        self.assertNotIn('private', str(caught.exception))

    def test_size_and_payload_validation(self):
        for data, limit in [(b'{} ', 2), (b'[]', 20), (b'not json', 20)]:
            with self.subTest(data=data), patch('urllib.request.urlopen', return_value=io.BytesIO(data)):
                with self.assertRaises(ModelServiceError) as caught:
                    transport.post_json('https://mock.invalid', {}, {}, 1, max_reply_bytes=limit)
                self.assertEqual(caught.exception.code, 'invalid_response_structure')

    def test_embedding_cancellation_does_not_retry_or_become_empty(self):
        settings = {'embedding_provider': 'ollama'}
        for operation in [lambda: embedding.generate_query_embedding('query', settings),
                          lambda: embedding.generate_embeddings_for_chunks(['a', 'b'], settings)]:
            with patch.object(embedding, 'post_json', side_effect=ModelRequestCancelled('cancelled')) as send:
                with self.assertRaises(ModelRequestCancelled):
                    operation()
                self.assertEqual(send.call_count, 1)

    def test_summary_fallback_is_limited_to_validation_errors(self):
        for status in [400, 422, 401, 429, 500]:
            error = ModelServiceError('safe', code='provider_http_error', status_code=status)
            bodies = []
            def send(url, body, headers, timeout, **kwargs):
                bodies.append(dict(body))
                if len(bodies) == 1:
                    raise error
                self.assertLessEqual(timeout, 30)
                return {'choices': [{'message': {'content': '{"0":"summary"}'}}]}
            with self.subTest(status=status), patch.object(summary, 'post_json', side_effect=send):
                if status in (400, 422):
                    self.assertEqual(summary._call_llm_for_chunk_json('system', 'user', 'online', 'https://mock.invalid', 'm', 'key', {}), {'0': 'summary'})
                    self.assertNotIn('response_format', bodies[1])
                else:
                    with self.assertRaises(ModelServiceError):
                        summary._call_llm_for_chunk_json('system', 'user', 'online', 'https://mock.invalid', 'm', 'key', {})
                    self.assertEqual(len(bodies), 1)


class AsyncTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_uses_request_scoped_transport_without_body(self):
        real_client = httpx.AsyncClient
        seen = []
        def handle(request):
            seen.append((request.method, request.content))
            return httpx.Response(200, json={"models": []})
        async def disconnected():
            return False
        with patch.object(transport.httpx, 'AsyncClient', side_effect=lambda **kw: real_client(
            transport=httpx.MockTransport(handle), **kw)):
            result = await execute_cancellable(
                lambda: transport.get_json('https://mock.invalid/api/tags', {}, 1), disconnected)
        self.assertEqual(result, {"models": []})
        self.assertEqual(seen, [('GET', b'')])

    async def test_async_error_classification_matches_sync(self):
        real_client = httpx.AsyncClient
        for status, content, code in [(429, b'secret', 'provider_http_error'),
                                      (200, b'[]', 'invalid_response_structure'),
                                      (200, b'{"error":"secret"}', 'provider_error')]:
            with self.subTest(status=status, content=content), patch.object(
                transport.httpx, 'AsyncClient',
                side_effect=lambda **kw: real_client(transport=httpx.MockTransport(
                    lambda request: httpx.Response(status, content=content)), **kw)
            ):
                with self.assertRaises(ModelServiceError) as caught:
                    await transport.async_post_json('https://mock.invalid', {}, {}, 1)
                self.assertEqual(caught.exception.code, code)
                self.assertNotIn('secret', str(caught.exception))

    async def test_raw_embedding_request_is_cancelled_and_joined(self):
        started = asyncio.Event()
        closed = asyncio.Event()
        async def handle(request):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()
        async def disconnected():
            return started.is_set()
        real_client = httpx.AsyncClient
        with patch.object(transport.httpx, 'AsyncClient', side_effect=lambda **kw: real_client(
            transport=httpx.MockTransport(handle), **kw)):
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                await execute_cancellable(lambda: embedding.generate_query_embedding('query',
                    {'embedding_provider': 'ollama'}), disconnected, timeout=2)
        self.assertTrue(closed.is_set())
