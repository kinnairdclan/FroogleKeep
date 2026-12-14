import pytest

from app import create_app


@pytest.mark.parametrize("url", ["/", "/?q=x", "/tags", "/tags?q=x", "/notes/new", "/notes/1", "/notes/1/raw",
                                 "/notes/1/edit"])
def test_login_required(client, url):
    resp = client.get(url)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


def test_delete_requires_login(client):
    assert client.delete("/notes/1").status_code == 302


def test_htmx_gets_hx_redirect(client):
    resp = client.get("/notes/1", headers={"HX-Request": "true"})
    assert resp.status_code == 401
    assert "/login" in resp.headers["HX-Redirect"]


def test_bad_password(client):
    resp = client.post("/login?next=/notes/new", data={"username": "admin", "password": "nope"})
    assert resp.status_code == 302 and resp.headers["Location"] == "/login?next=/notes/new"
    resp = client.get(resp.headers["Location"])
    assert resp.status_code == 401 and b"Invalid" in resp.data
    assert b"Invalid" not in client.get("/login").data  # shown once, not on refresh
    assert client.get("/").status_code == 302


def test_login_redirects_to_next(client):
    resp = client.post("/login?next=/notes/new", data={"username": "admin", "password": "s3cret"})
    assert resp.headers["Location"] == "/notes/new"


@pytest.mark.parametrize("nxt", ["//evil.com", "/%5Cevil.com", "https://evil.com",
                                 "/%09/evil.com", "/%0a/evil.com", "/%0d/evil.com", "/%7f/evil.com"])
def test_open_redirect_blocked(client, nxt):
    resp = client.post(f"/login?next={nxt}", data={"username": "admin", "password": "s3cret"})
    assert resp.headers["Location"] == "/"


def test_throttle(client):
    for _ in range(5):
        client.post("/login", data={"username": "admin", "password": "x"},
                    environ_base={"REMOTE_ADDR": "10.9.9.9"})
    resp = client.post("/login", data={"username": "admin", "password": "s3cret"},
                       environ_base={"REMOTE_ADDR": "10.9.9.9"}, follow_redirects=True)
    assert resp.status_code == 401
    assert b"Too many" in resp.data


def test_missing_settings_fail_fast(tmp_path):
    with pytest.raises(RuntimeError, match="FROOGLEKEEP_USERNAME"):
        create_app({"SECRET_KEY": "x" * 32, "FROOGLEKEEP_USERNAME": None,
                    "FROOGLEKEEP_PASSWORD_HASH": "x", "DATABASE": str(tmp_path / "db")})


@pytest.mark.parametrize("key", ["short", "change-me-to-a-long-random-string"])
def test_weak_secret_key_refused(tmp_path, key):
    with pytest.raises(RuntimeError, match="SECRET_KEY must be"):
        create_app({"SECRET_KEY": key, "FROOGLEKEEP_USERNAME": "u",
                    "FROOGLEKEEP_PASSWORD_HASH": "x", "DATABASE": str(tmp_path / "db")})


def test_csrf_enforced(app, auth_client):
    app.config["WTF_CSRF_ENABLED"] = True
    assert auth_client.post("/notes", data={"name": "x"}).status_code == 400
    assert auth_client.post("/logout").status_code == 400


@pytest.mark.parametrize("asset", ["icons/text-x-generic.svg", "htmx.min.js", "app.js", "app.css",
                                   "fonts/AdwaitaSans-Regular.woff2", "fonts/AdwaitaMono-Regular.woff2"])
def test_static_assets(client, asset):
    assert client.get(f"/static/{asset}").status_code == 200


@pytest.mark.parametrize("value", ["(Jason's Notes)", "Jason's Notes"])
def test_brand_subtitle(app, auth_client, value):
    app.config["FROOGLEKEEP_SUBTITLE"] = value
    page = auth_client.get("/").get_data(as_text=True)
    assert "(Jason&#39;s Notes)</span>" in page
    assert "((" not in page


def test_no_brand_subtitle(auth_client):
    assert b"brand-subtitle" not in auth_client.get("/").data


def test_login_page(client):
    resp = client.get("/login")
    assert resp.status_code == 200 and b'name="password"' in resp.data


def test_logout(auth_client):
    resp = auth_client.post("/logout")
    assert resp.status_code == 302 and resp.headers["Location"] == "/login"
    assert auth_client.get("/").status_code == 302
