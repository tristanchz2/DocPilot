"""Bounded JSON HTTP transport, shared by chat, summaries and embeddings."""
import asyncio
import json
import time
import urllib.error
import urllib.request

import httpx
from .model_errors import ModelServiceError

MAX_REPLY_BYTES = 2 * 1024 * 1024


def decode_payload(data):
    try:
        payload = json.loads(data)
    except (ValueError, TypeError):
        raise ModelServiceError('The model returned an invalid response.', code='invalid_response_structure') from None
    if not isinstance(payload, dict):
        raise ModelServiceError('The model returned an invalid response.', code='invalid_response_structure')
    if payload.get('error') is not None:
        raise ModelServiceError('The model provider reported an error.', code='provider_error')
    return payload


def http_error(status):
    message = (f'The model is rate limiting this account (HTTP {status}). Please retry later.'
               if status == 429 else f'The model returned HTTP {status}.')
    return ModelServiceError(message, code='provider_http_error', status_code=status)


async def async_request_json(endpoint, body, headers, timeout, *, method="POST", verify=True, max_reply_bytes=MAX_REPLY_BYTES):
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(verify=verify, timeout=timeout, follow_redirects=False) as client:
                async with client.stream(method, endpoint, headers=headers, **({'json': body} if method != 'GET' else {})) as response:
                    if response.status_code >= 300:
                        raise http_error(response.status_code)
                    data = bytearray()
                    async for part in response.aiter_bytes():
                        data.extend(part)
                        if len(data) > max_reply_bytes:
                            raise ModelServiceError('The model response is too large.', code='invalid_response_structure')
            return decode_payload(data)
    except (TimeoutError, httpx.TimeoutException):
        raise ModelServiceError('The model timed out.', code='provider_timeout') from None
    except httpx.HTTPError:
        raise ModelServiceError('The model could not be reached.', code='provider_connection_error') from None


def request_json(endpoint, body, headers, timeout, *, method="POST", context=None, deadline=None, max_reply_bytes=MAX_REPLY_BYTES):
    # Lazy import avoids a cycle and preserves the existing request-scoped transport.
    from .cancellable_chat_service import CURRENT_TRANSPORT
    transport = CURRENT_TRANSPORT.get()
    if transport is not None:
        return transport.call_json(endpoint, body, headers, timeout, context=context, max_reply_bytes=max_reply_bytes, method=method)
    deadline = deadline if deadline is not None else time.monotonic() + timeout
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        request = urllib.request.Request(endpoint, data=None if method == 'GET' else json.dumps(body).encode('utf-8'), headers=headers, method=method)
        with urllib.request.urlopen(request, timeout=remaining, context=context) as response:
            data = bytearray()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                sock = getattr(getattr(getattr(response, 'fp', None), 'raw', None), '_sock', None)
                if sock is not None:
                    sock.settimeout(remaining)
                part = response.read1(min(8192, max_reply_bytes + 1 - len(data)))
                if not part:
                    break
                if not isinstance(part, bytes):
                    raise ModelServiceError('The model returned an invalid response.', code='invalid_response_structure')
                data.extend(part)
                if len(data) > max_reply_bytes:
                    raise ModelServiceError('The model response is too large.', code='invalid_response_structure')
        if time.monotonic() > deadline:
            raise TimeoutError()
        return decode_payload(data)
    except urllib.error.HTTPError as exc:
        raise http_error(exc.code) from None
    except TimeoutError:
        raise ModelServiceError('The model timed out.', code='provider_timeout') from None
    except urllib.error.URLError as exc:
        code = 'provider_timeout' if isinstance(exc.reason, TimeoutError) else 'provider_connection_error'
        raise ModelServiceError('The model could not be reached or timed out.', code=code) from None
    except OSError:
        raise ModelServiceError('The model could not be reached.', code='provider_connection_error') from None


async def async_post_json(endpoint, body, headers, timeout, **kwargs):
    return await async_request_json(endpoint, body, headers, timeout, **kwargs)


def post_json(endpoint, body, headers, timeout, **kwargs):
    return request_json(endpoint, body, headers, timeout, **kwargs)


def get_json(endpoint, headers, timeout, **kwargs):
    return request_json(endpoint, None, headers, timeout, method="GET", **kwargs)
