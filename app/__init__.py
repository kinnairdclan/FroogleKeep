import os
from datetime import datetime

from flask import Flask
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from . import db
from .config import load_config

csrf = CSRFProtect()

REQUIRED_SETTINGS = ("SECRET_KEY", "FROOGLEKEEP_USERNAME", "FROOGLEKEEP_PASSWORD_HASH")
MIN_SECRET_KEY_LENGTH = 32
EXAMPLE_SECRET_KEY = "change-me-to-a-long-random-string"

CSP = (
    "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)


def create_app(test_config=None, instance_path=None):
    app = Flask(__name__, instance_relative_config=True, instance_path=instance_path)
    app.config.update(load_config())
    if test_config:
        app.config.update(test_config)

    missing = [key for key in REQUIRED_SETTINGS if not app.config.get(key)]
    if missing:
        raise RuntimeError(
            "Missing required settings: " + ", ".join(missing)
            + ". Generate a password hash with: python -m app.hash_password"
        )
    # Anyone who knows or guesses the key can forge a logged-in session cookie
    key = app.config["SECRET_KEY"]
    if len(key) < MIN_SECRET_KEY_LENGTH or key == EXAMPLE_SECRET_KEY:
        raise RuntimeError(
            f"SECRET_KEY must be a random string of at least {MIN_SECRET_KEY_LENGTH} characters."
            " Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
        )

    os.makedirs(app.instance_path, exist_ok=True)
    if not app.config.get("DATABASE"):
        app.config["DATABASE"] = os.path.join(app.instance_path, "notes.db")
    app.config["FROOGLEKEEP_ROOT"] = os.path.realpath(app.config["FROOGLEKEEP_ROOT"])

    if app.config["TRUST_PROXY"]:
        n = app.config["TRUST_PROXY"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n, x_prefix=n)

    csrf.init_app(app)
    db.init_app(app)

    from . import auth, notes

    app.register_blueprint(auth.bp)
    app.register_blueprint(notes.bp)

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        # Flask-WTF rejects HTTPS form posts that carry no same-origin Referer
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if resp.mimetype == "text/html":
            resp.headers.setdefault("Content-Security-Policy", CSP)
        if app.config.get("SESSION_COOKIE_SECURE"):
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return resp

    @app.context_processor
    def brand():
        # Accept the subtitle with or without its own surrounding parentheses
        subtitle = (app.config.get("FROOGLEKEEP_SUBTITLE") or "").strip()
        if subtitle.startswith("(") and subtitle.endswith(")"):
            subtitle = subtitle[1:-1].strip()
        return {"brand_subtitle": subtitle}

    @app.template_global()
    def split_name(name):
        """(stem, extension), so CSS can truncate the stem and keep the extension."""
        return os.path.splitext(name)

    @app.template_filter("filesize")
    def filesize(num):
        if num < 1024:
            return f"{num} B"
        for unit in ("KB", "MB", "GB"):
            num /= 1024
            if num < 1024:
                return f"{num:.1f} {unit}"
        return f"{num / 1024:.1f} TB"

    @app.template_filter("datetime")
    def format_datetime(value):
        return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M")

    return app
