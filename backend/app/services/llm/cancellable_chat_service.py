"""Async HTTP and cooperative synchronous orchestration; cancellation is joined."""
import asyncio
import concurrent.futures
import json
import os
import threading
import weakref
from contextvars import ContextVar

import httpx

from ...core.document_chat import fits_budget
from ...core.endpoints import openai_compatible_url
from ...core.security import get_ssl_context

CURRENT_TRANSPORT = ContextVar('document_async_transport', default=None)
CURRENT_MODEL_ADMISSION = ContextVar('model_admission', default=None)
CURRENT_MODEL_SETTLEMENT = ContextVar('model_settlement', default=None)
_SLOTS = weakref.WeakKeyDictionary()
MAX_REPLY_BYTES = 2*1024*1024


class ModelServiceError(RuntimeError):
    """Recoverable provider failure, distinct from cancellation and access errors."""

    def __init__(self, message, *, code="provider_error", status_code=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def request_parts(messages, settings, limits):
    provider = (settings.get('chat_provider') or 'ollama').strip().lower()
    model = (settings.get('chat_model') or '').strip()
    base = (settings.get('chat_base_url') or '').strip().rstrip('/')
    if not model or not base or model == 'unconfigured' or base == 'http://unconfigured':
        raise RuntimeError('Configure the chat model and endpoint in Settings.')
    headers = {'Content-Type': 'application/json', 'User-Agent': 'KnowledgeHub/1.0'}
    if provider == 'ollama':
        return provider, base+'/api/chat', headers, {
            'model': model, 'messages': messages, 'stream': False,
            'options': {'temperature': 0, 'num_ctx': limits.context_tokens,
                        'num_predict': limits.max_output_tokens}}, True
    if provider not in ('online', 'openai', 'custom'):
        raise RuntimeError('Unsupported chat provider.')
    key = (settings.get('chat_api_key') or os.environ.get('OPENAI_API_KEY', '')).strip()
    if not key:
        raise RuntimeError('Configure the chat API key in Settings.')
    headers['Authorization'] = f'Bearer {key}'
    return provider, openai_compatible_url(base, 'chat/completions'), headers, {
        'model': model, 'messages': messages, 'temperature': 0, 'max_tokens': limits.max_output_tokens}, get_ssl_context()


def completion(payload, provider):
    if provider == 'ollama':
        if payload.get('done') is not True or payload.get('done_reason') != 'stop':
            raise RuntimeError('The chat model did not finish normally (possibly truncated).')
        text = (payload.get('message') or {}).get('content')
    else:
        choices = payload.get('choices') or []
        if not choices or choices[0].get('finish_reason') != 'stop':
            raise RuntimeError('The chat model did not finish normally (possibly truncated).')
        text = (choices[0].get('message') or {}).get('content')
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError('The chat model returned an empty answer.')
    return text.strip()


async def async_bounded_chat(messages, settings, limits, tools=None):
    if not fits_budget(messages, limits):
        raise RuntimeError('The complete input exceeds the configured context budget.')
    provider, endpoint, headers, body, verify = request_parts(messages, settings, limits)
    if tools:
        body['tools'] = tools
    loop = asyncio.get_running_loop()
    slot = _SLOTS.setdefault(loop, asyncio.Semaphore(1))
    try:
        async with asyncio.timeout(limits.timeout_seconds):
            async with slot:
                async with httpx.AsyncClient(verify=verify, timeout=limits.timeout_seconds, follow_redirects=False) as client:
                    async with client.stream('POST', endpoint, headers=headers, json=body) as response:
                        if response.status_code >= 300:
                            raise ModelServiceError(f'The chat model returned HTTP {response.status_code}.',
                                                    code='provider_http_error', status_code=response.status_code)
                        data = bytearray()
                        async for part in response.aiter_bytes():
                            data.extend(part)
                            if len(data) > MAX_REPLY_BYTES:
                                raise ModelServiceError('The chat model response is too large.', code='invalid_response_structure')
                payload = json.loads(data)
                if not isinstance(payload, dict):
                    raise ModelServiceError('The chat model returned an invalid response.', code='invalid_response_structure')
                if payload.get('error') is not None:
                    raise ModelServiceError('The chat provider reported an error.', code='provider_error')
                settlement = CURRENT_MODEL_SETTLEMENT.get()
                if settlement is not None:
                    settlement(limits, payload, provider)
                if tools is not None:
                    # Native tool-call responses are validated by the agent adapter.
                    return payload
                text = completion(payload, provider)
                from ...core.document_hierarchy import CURRENT_BUDGET
                budget = CURRENT_BUDGET.get()
                if budget is not None:
                    usage = payload.get('usage') if provider != 'ollama' else {
                        'prompt_tokens': payload.get('prompt_eval_count'),
                        'completion_tokens': payload.get('eval_count')}
                    budget.usage.append({k: v for k, v in (usage or {}).items()
                                         if k in ('prompt_tokens', 'completion_tokens', 'total_tokens')
                                         and type(v) is int and v >= 0})
                return text
    except (TimeoutError, httpx.TimeoutException):
        raise ModelServiceError('The chat model timed out.', code='provider_timeout') from None
    except httpx.HTTPError:
        raise ModelServiceError('The chat model could not be reached.', code='provider_connection_error') from None
    except (ValueError, TypeError, AttributeError):
        raise ModelServiceError('The chat model returned an invalid response.', code='invalid_response_structure') from None


class RequestTransport:
    def __init__(self, loop):
        self.loop = loop
        self.stopped = threading.Event()
        self.lock = threading.Lock()
        self.futures = set()
        self.tasks = set()
        self.connections = []

    async def run(self, messages, settings, limits, tools=None):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            if self.stopped.is_set():
                raise asyncio.CancelledError()
            if tools is not None:
                return await async_bounded_chat(messages, settings, limits, tools=tools)
            return await async_bounded_chat(messages, settings, limits)
        finally:
            self.tasks.discard(task)

    def call(self, messages, settings, limits, tools=None):
        admission = CURRENT_MODEL_ADMISSION.get()
        if admission is not None:
            limits = admission(messages, limits, tools)
        with self.lock:
            if self.stopped.is_set():
                raise RuntimeError('Document chat was cancelled; no complete answer was returned.')
            future = asyncio.run_coroutine_threadsafe(self.run(messages, settings, limits, tools), self.loop)
            self.futures.add(future)
        try:
            return future.result()
        except concurrent.futures.CancelledError:
            raise RuntimeError('Document chat was cancelled; no complete answer was returned.') from None
        finally:
            with self.lock:
                self.futures.discard(future)

    def register_connection(self, connection):
        with self.lock:
            if self.stopped.is_set():
                connection.close()
                raise RuntimeError('Document chat was cancelled.')
            self.connections.append(connection)

    async def stop(self):
        self.stopped.set()
        with self.lock:
            for future in tuple(self.futures):
                future.cancel()
        # Join actual asyncio tasks, not just thread-safe Future cancellation flags.
        await asyncio.sleep(0)
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        # psycopg cancellation is separate from closing the model socket.
        with self.lock:
            connections = tuple(c for c in self.connections if not c.closed)
        if connections:
            await asyncio.gather(*(asyncio.to_thread(c.cancel_safe, timeout=1) for c in connections),
                                 return_exceptions=True)


async def execute_cancellable(operation, disconnected, timeout=180):
    transport = RequestTransport(asyncio.get_running_loop())
    token = CURRENT_TRANSPORT.set(transport)
    worker = asyncio.create_task(asyncio.to_thread(operation))
    async def watch():
        while True:
            if await disconnected():
                return
            await asyncio.sleep(.1)
    watcher = asyncio.create_task(watch())
    try:
        done, _ = await asyncio.wait((worker, watcher), timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        if worker in done:
            return await worker
        await transport.stop()
        # The orchestration thread unwinds its cancelled model call. Never abandon it.
        await asyncio.gather(worker, return_exceptions=True)
        raise RuntimeError('Document chat was cancelled or reached its total deadline.')
    except asyncio.CancelledError:
        await transport.stop()
        await asyncio.shield(asyncio.gather(worker, return_exceptions=True))
        raise
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        await transport.stop()
        CURRENT_TRANSPORT.reset(token)
