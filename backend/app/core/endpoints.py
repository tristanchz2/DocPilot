from urllib.parse import urlparse


def openai_compatible_url(base_url: str, resource: str) -> str:
    base = base_url.strip().rstrip("/")
    if base.endswith(f"/{resource}"):
        return base
    if urlparse(base).path in ("", "/"):
        base = f"{base}/v1"
    return f"{base}/{resource}"
