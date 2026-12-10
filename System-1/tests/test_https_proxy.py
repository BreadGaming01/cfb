"""HTTPS reverse-proxy compatibility tests."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from flask import jsonify, request
from PIL import Image

from app import create_app
from models import User
from tests.conftest import login


def _proxy_app(monkeypatch, **overrides):
    monkeypatch.setenv("TRUST_PROXY", "1")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1/32,::1/128")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://192.168.1.40")
    app = create_app({
        "TESTING": True,
        "CSRF_ENABLED": False,
        "TRUST_PROXY": True,
        "TRUSTED_PROXY_IPS": "127.0.0.1/32,::1/128",
        "SESSION_COOKIE_SECURE": True,
        "REMEMBER_COOKIE_SECURE": True,
        **overrides,
    })

    @app.route("/_https_probe")
    def https_probe():
        return jsonify({
            "scheme": request.scheme,
            "host": request.host,
            "secure": request.is_secure,
            "base_url": app.config["GET_BASE_URL"](),
        })

    return app


def test_trusted_proxy_sets_https_scheme_and_host(monkeypatch):
    app = _proxy_app(monkeypatch)
    client = app.test_client()
    response = client.get(
        "/_https_probe",
        headers={
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "192.168.1.40",
            "X-Forwarded-For": "203.0.113.9",
        },
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
    )
    payload = response.get_json()
    assert payload == {
        "scheme": "https",
        "host": "192.168.1.40",
        "secure": True,
        "base_url": "https://192.168.1.40",
    }
    assert response.headers["Strict-Transport-Security"].startswith("max-age=")


def test_untrusted_peer_cannot_spoof_forwarded_headers(monkeypatch):
    app = _proxy_app(monkeypatch)
    client = app.test_client()
    response = client.get(
        "/_https_probe",
        base_url="http://localhost",
        headers={
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "evil.example",
            "X-Forwarded-For": "203.0.113.9",
        },
        environ_overrides={"REMOTE_ADDR": "198.51.100.7"},
    )
    payload = response.get_json()
    assert payload["scheme"] == "http"
    assert payload["secure"] is False
    assert payload["host"] != "evil.example"


def test_secure_cookie_flags_are_emitted_through_proxy(monkeypatch):
    app = _proxy_app(monkeypatch)
    client = app.test_client()
    response = client.post(
        "/auth/login",
        data={"email": "admin@bank.com", "password": "TestAdminPass123"},
        headers={
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "192.168.1.40",
            "X-Forwarded-For": "203.0.113.9",
        },
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert response.status_code == 302
    cookies = response.headers.getlist("Set-Cookie")
    session_cookie = next(cookie for cookie in cookies if cookie.startswith("cfb_session="))
    assert "Secure" in session_cookie
    assert "HttpOnly" in session_cookie
    assert "SameSite=Lax" in session_cookie


def test_https_only_redirects_but_excludes_health(monkeypatch):
    monkeypatch.delenv("TRUST_PROXY", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    app = create_app({"TESTING": True, "CSRF_ENABLED": False, "HTTPS_ONLY": True})
    client = app.test_client()
    redirect_response = client.get("/dashboard")
    assert redirect_response.status_code == 308
    assert redirect_response.headers["Location"].startswith("https://")
    health = client.get("/health")
    assert health.status_code == 200


def test_no_first_party_plain_http_urls_in_application_code():
    root = Path(__file__).resolve().parents[1]
    forbidden = ("http://localhost", "http://127.", "http://192.168.1.40")
    checked = [root / "app.py", root / "run.py", *root.joinpath("routes").glob("*.py"),
               *root.joinpath("utils").glob("*.py"),
               *root.joinpath("templates").rglob("*.html")]
    offenders = []
    for path in checked:
        text = path.read_text(encoding="utf-8", errors="ignore")
        for marker in forbidden:
            if marker in text:
                offenders.append(f"{path.relative_to(root)}: {marker}")
    assert not offenders, offenders


def test_profile_upload_and_static_download_still_work(client, make_user, app):
    user = make_user("photo_user")
    login(client, "photo_user@example.com")
    image = BytesIO()
    Image.new("RGB", (12, 12), (20, 40, 80)).save(image, format="PNG")
    image.seek(0)
    response = client.post(
        "/auth/profile",
        data={
            "username": "photo_user",
            "email": "photo_user@example.com",
            "dob": "",
            "profile_photo": (image, "avatar.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert response.status_code == 200
    updated = User.get_by_id(user.id)
    assert updated.profile_photo.startswith("profile_photos/")
    static = client.get(f"/static/{updated.profile_photo}")
    assert static.status_code == 200
    assert static.mimetype == "image/png"
    Path(app.static_folder, updated.profile_photo).unlink(missing_ok=True)
