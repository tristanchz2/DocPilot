"""New-path transport: configured model, bounded input/output, explicit completion.
No pytest shortcuts: tests must mock the HTTP boundary.
"""
from dataclasses import replace
import json
import os
import threading
import time
import urllib.error
import urllib.request

from ...core.document_chat import ModelLimits, fits_budget
from ...core.endpoints import openai_compatible_url
from ...core.security import get_ssl_context

_GENERATION_SLOT = threading.BoundedSemaphore(1)
_MAX_REPLY_BYTES = 2 * 1024 * 1024


def _sync_bounded_chat(messages: list[dict], settings: dict, limits: ModelLimits) -> str:
    if not fits_budget(messages, limits):
        raise RuntimeError('The complete input exceeds the configured context budget. Narrow the file or question scope.')
    provider = (settings.get('chat_provider') or 'ollama').strip().lower()
    model = (settings.get('chat_model') or '').strip()
    base_url = (settings.get('chat_base_url') or '').strip().rstrip('/')
    if not model or not base_url or model == 'unconfigured' or base_url == 'http://unconfigured':
        raise RuntimeError('Configure the chat model and endpoint in Settings.')
    headers = {'Content-Type': 'application/json', 'User-Agent': 'KnowledgeHub/1.0'}
    if provider == 'ollama':
        endpoint = f'{base_url}/api/chat'
        body = {'model': model, 'messages': messages, 'stream': False,
                'options': {'temperature': 0, 'num_ctx': limits.context_tokens,
                            'num_predict': limits.max_output_tokens}}
        context = None
    elif provider in ('openai', 'custom', 'online'):
        key = (settings.get('chat_api_key') or os.environ.get('OPENAI_API_KEY', '')).strip()
        if not key:
            raise RuntimeError('Configure the chat API key in Settings.')
        endpoint = openai_compatible_url(base_url, 'chat/completions')
        headers['Authorization'] = f'Bearer {key}'
        body = {'model': model, 'messages': messages, 'temperature': 0,
                'max_tokens': limits.max_output_tokens}
        context = get_ssl_context()
    else:
        raise RuntimeError(f'Unsupported chat provider: {provider}.')
    deadline = time.monotonic() + limits.timeout_seconds
    if not _GENERATION_SLOT.acquire(timeout=limits.timeout_seconds):
        raise RuntimeError('The document chat model is busy. Try again later.')
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('The document chat call timed out while waiting.')
        request = urllib.request.Request(endpoint, data=json.dumps(body).encode('utf-8'), headers=headers)
        with urllib.request.urlopen(request, timeout=remaining, context=context) as response:
            payload_bytes = bytearray()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError('The document chat call exceeded its timeout.')
                # urllib's timeout is otherwise per socket read. Update the socket
                # deadline to prevent a slowly trickling response from running forever.
                sock = getattr(getattr(getattr(response, 'fp', None), 'raw', None), '_sock', None)
                if sock is not None:
                    sock.settimeout(remaining)
                part = response.read1(min(8192, _MAX_REPLY_BYTES + 1 - len(payload_bytes)))
                if not part:
                    break
                if not isinstance(part, bytes):
                    raise RuntimeError('The chat model returned an invalid response.')
                payload_bytes.extend(part)
                if len(payload_bytes) > _MAX_REPLY_BYTES:
                    raise RuntimeError('The chat model response is too large.')
        if time.monotonic() > deadline:
            raise RuntimeError('The document chat call exceeded its timeout.')
        if len(payload_bytes) > _MAX_REPLY_BYTES:
            raise RuntimeError('The chat model response is too large.')
        payload = json.loads(payload_bytes)
        if provider == 'ollama':
            reason = payload.get('done_reason')
            text = (payload.get('message') or {}).get('content')
            if payload.get('done') is not True or reason != 'stop':
                raise RuntimeError('The chat model did not finish normally (possibly truncated); no complete answer was returned.')
        else:
            choices = payload.get('choices') or []
            if not choices or choices[0].get('finish_reason') != 'stop':
                raise RuntimeError('The chat model did not finish normally (possibly truncated); no complete answer was returned.')
            text = (choices[0].get('message') or {}).get('content')
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError('The chat model returned an empty answer.')
        return text.strip()
    except urllib.error.HTTPError as exc:
        # Never echo provider bodies, which can contain secrets or entire inputs.
        raise RuntimeError(f'The chat model returned HTTP {exc.code}.') from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise RuntimeError('The chat model could not be reached or timed out.') from None
    except (ValueError, TypeError, AttributeError):
        raise RuntimeError('The chat model returned an invalid response.') from None
    finally:
        _GENERATION_SLOT.release()


def bounded_chat(messages: list[dict], settings: dict, limits: ModelLimits) -> str:
    from ...core.document_hierarchy import CURRENT_BUDGET
    from .cancellable_chat_service import CURRENT_TRANSPORT
    budget = CURRENT_BUDGET.get()
    if budget is not None:
        limits = replace(limits, timeout_seconds=budget.charge(messages, limits))
    transport = CURRENT_TRANSPORT.get()
    if transport is not None:
        return transport.call(messages, settings, limits)
    return _sync_bounded_chat(messages, settings, limits)
