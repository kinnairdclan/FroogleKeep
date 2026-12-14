import os

import pytest
from werkzeug.security import generate_password_hash

from app import create_app

USERNAME = "admin"
PASSWORD = "s3cret"


@pytest.fixture
def data_root(tmp_path):
    root = tmp_path / "data"
    (root / "sub").mkdir(parents=True)
    (root / "Uncategorized").mkdir()
    (root / ".hidden").mkdir()
    (root / "Uncategorized" / "groceries.txt").write_text("milk\neggs\n")
    (root / "Uncategorized" / "work-ideas.txt").write_text("ship it")
    (root / "sub" / "deep.TXT").write_text("deep")
    (root / "photo.png").write_bytes(b"\x89PNG")
    (root / ".secret.txt").write_text("dotfile")
    (root / ".hidden" / "inside.txt").write_text("hidden dir")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "escape.txt").write_text("top secret")
    os.symlink(outside / "escape.txt", root / "escape.txt")
    os.symlink(root / ".secret.txt", root / "to-hidden.txt")
    return root


@pytest.fixture
def app(tmp_path, data_root):
    return create_app({
        "TESTING": True,
        "SECRET_KEY": "test-" + "k" * 32,
        "FROOGLEKEEP_ROOT": str(data_root),
        "FROOGLEKEEP_USERNAME": USERNAME,
        "FROOGLEKEEP_PASSWORD_HASH": generate_password_hash(PASSWORD),
        "DATABASE": str(tmp_path / "notes.db"),
        "WTF_CSRF_ENABLED": False,
    })


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_client(client):
    resp = client.post("/login", data={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 302
    return client


@pytest.fixture
def note_id(app, auth_client):
    """Id of the note for `rel_path` (listing the notes first registers them)."""
    auth_client.get("/")

    def find(rel_path):
        from app.db import get_db
        with app.app_context():
            row = get_db().execute("SELECT id FROM notes WHERE rel_path = ?", (rel_path,)).fetchone()
        return row["id"]
    return find
