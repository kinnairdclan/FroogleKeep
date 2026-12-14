import os
from datetime import timedelta


def _bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_config():
    """Build the Flask config dict from environment variables."""
    return {
        "SECRET_KEY": os.environ.get("SECRET_KEY"),
        "FROOGLEKEEP_ROOT": os.environ.get("FROOGLEKEEP_ROOT", "/data"),
        "FROOGLEKEEP_USERNAME": os.environ.get("FROOGLEKEEP_USERNAME"),
        "FROOGLEKEEP_PASSWORD_HASH": os.environ.get("FROOGLEKEEP_PASSWORD_HASH"),
        # Optional text shown in parentheses after the name in the header
        "FROOGLEKEEP_SUBTITLE": os.environ.get("FROOGLEKEEP_SUBTITLE", ""),
        "DATABASE": os.environ.get("DATABASE"),  # defaults to <instance>/notes.db
        # Number of reverse proxies in front of the app (0 = trust no X-Forwarded-* headers)
        "TRUST_PROXY": int(os.environ.get("FROOGLEKEEP_TRUST_PROXY") or 0),
        "SESSION_COOKIE_SECURE": _bool("FROOGLEKEEP_SECURE_COOKIES"),
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "PERMANENT_SESSION_LIFETIME": timedelta(days=7),
        "WTF_CSRF_TIME_LIMIT": None,  # token lives as long as the session
        # A saved note arrives as one form field; Flask's default cap is 500 KB
        "MAX_FORM_MEMORY_SIZE": 10 * 1024 * 1024,
        "MAX_CONTENT_LENGTH": 11 * 1024 * 1024,
    }
