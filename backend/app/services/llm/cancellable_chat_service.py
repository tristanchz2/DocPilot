"""Async HTTP and cooperative synchronous orchestration; cancellation is joined."""
import asyncio
import concurrent.futures
import threading
import weakref
from contextvars import ContextVar

import httpx

from ...core.document_chat import fits_budget
from .chat_protocol import request_parts, completion
from .model_errors import ModelServiceError, ModelRequestCancelled
from .model_transport import async_post_json, async_request_json

CURRENT_TRANSPORT = ContextVar('document_async_transport', default=None)
CURRENT_MODEL_ADMISSION = ContextVar('model_admission', default=None)
CURRENT_MODEL_SETTLEMENT = ContextVar('model_settlement', default=None)
_SLOTS = weakref.WeakKeyDictionary()
MAX_REPLY_BYTES = 2*1024*1024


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
                payload = await async_post_json(endpoint, body, headers, limits.timeout_seconds,
                                                verify=verify, max_reply_bytes=MAX_REPLY_BYTES)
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
        return self._submit(lambda: self.run(messages, settings, limits, tools))

    async def run_json(self, endpoint, body, headers, timeout, context, max_reply_bytes, method):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            if self.stopped.is_set():
                raise asyncio.CancelledError()
            return await async_request_json(endpoint, body, headers, timeout, method=method,
                                         verify=context if context is not None else True,
                                         max_reply_bytes=max_reply_bytes)
        finally:
            self.tasks.discard(task)

    def call_json(self, endpoint, body, headers, timeout, *, context=None, max_reply_bytes=MAX_REPLY_BYTES, method="POST"):
        # Raw requests (e.g. embedding) share cancellation, not chat admission/settlement.
        return self._submit(lambda: self.run_json(endpoint, body, headers, timeout, context, max_reply_bytes, method))

    def _submit(self, operation):
        with self.lock:
            if self.stopped.is_set():
                raise ModelRequestCancelled('Document chat was cancelled; no complete answer was returned.')
            future = asyncio.run_coroutine_threadsafe(operation(), self.loop)
            self.futures.add(future)
        try:
            return future.result()
        except concurrent.futures.CancelledError:
            raise ModelRequestCancelled('Document chat was cancelled; no complete answer was returned.') from None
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
