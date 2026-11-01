"""Provider request shapes and completion rules shared by sync/async chat."""
import os
from ...core.endpoints import openai_compatible_url
from ...core.security import get_ssl_context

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


