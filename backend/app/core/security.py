import os
import ssl


def get_ssl_context() -> ssl.SSLContext:
    # 1. Allow developer to explicitly bypass SSL verification in .env if using proxies/self-signed certs
    if os.getenv("SSL_VERIFY", "true").lower() in ("false", "0", "no", "off"):
        ctx = ssl._create_unverified_context()
        return ctx

    # 2. Check if user specified a custom CA bundle in .env
    custom_ca = os.getenv("SSL_CERT_FILE") or os.getenv("REQUESTS_CA_BUNDLE")
    if custom_ca and os.path.exists(custom_ca):
        try:
            return ssl.create_default_context(cafile=custom_ca)
        except Exception:
            pass

    # 3. Default to Mozilla root certificates via certifi
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        try:
            return ssl.create_default_context()
        except Exception:
            return ssl._create_unverified_context()


def validate_password_strength(value: str) -> str:
    if not any(character.islower() for character in value):
        raise ValueError("Password must contain a lowercase letter")
    if not any(character.isupper() for character in value):
        raise ValueError("Password must contain an uppercase letter")
    if not any(character.isdigit() for character in value):
        raise ValueError("Password must contain a number")
    return value
