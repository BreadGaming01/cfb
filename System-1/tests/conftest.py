import os
import tempfile

_TEST_DIR = tempfile.mkdtemp(prefix="cfb-tests-")
os.environ.setdefault("DB_PATH", os.path.join(_TEST_DIR, "db.json"))
os.environ.setdefault("DB_KEY_FILE", os.path.join(_TEST_DIR, ".key"))
os.environ.setdefault("SESSION_SECRET", "test-session-secret")
os.environ.setdefault("ADMIN_EMAIL", "admin@bank.com")
os.environ.setdefault("ADMIN_USERNAME", "admin")
os.environ.setdefault("ADMIN_PASSWORD", "TestAdminPass123")
os.environ.setdefault("START_BACKGROUND_TASKS", "0")
os.environ.setdefault("CSRF_ENABLED", "0")

import pytest

from app import create_app
from models import User
from utils.db import db
from utils.security import _limiter


@pytest.fixture(scope="session")
def flask_app():
    return create_app({"TESTING": True, "CSRF_ENABLED": False})


@pytest.fixture(autouse=True)
def clean_state(flask_app):
    with db.atomic() as data:
        data.clear()
    User.create(username="admin", email="admin@bank.com", password="TestAdminPass123", is_admin=True)
    _limiter._hits.clear()
    yield
    _limiter._hits.clear()


@pytest.fixture
def app(flask_app):
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def make_user():
    def _make(username, email=None, password="UserPass123", balance=0.0, is_admin=False):
        user = User.create(username=username, email=email or f"{username}@example.com",
                           password=password, is_admin=is_admin)
        if balance:
            user.update_balance(balance, "test seed")
        return User.get_by_id(user.id)
    return _make


def login(client, email, password="UserPass123"):
    return client.post("/auth/login", data={"email": email, "password": password})


def transfer_nonce(client):
    page = client.get("/banking/transfer")
    return page.data.decode().split('name="transfer_nonce" value="', 1)[1].split('"', 1)[0]


@pytest.fixture
def admin_client(client):
    login(client, "admin@bank.com", "TestAdminPass123")
    return client
