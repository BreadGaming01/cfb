"""Application security helpers: CSRF, rate limiting, uploads and auditing."""

from __future__ import annotations

import hmac
import logging
import os
import secrets
import threading
import time
import uuid
from datetime import datetime
from functools import wraps
from typing import Any, Dict, Iterable, Optional

from flask import current_app, flash, jsonify, redirect, request, session, url_for
from flask_login import current_user
from PIL import Image, UnidentifiedImageError

from utils.db import db

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
CSRF_SESSION_KEY = "_csrf_token"
CSRF_HEADER = "X-CSRF-Token"
CSRF_EXEMPT_ENDPOINTS = {
    "static",
    # Merchant API requests are authenticated by their API token, not a browser session.
    "payment_api.initiate_payment",
    "payment_api.cancel_payment",
    "payment_api.refund_merchant_payment",
}


# ── CSRF ────────────────────────────────────────────────────────────────────
def generate_csrf_token() -> str:
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def validate_csrf() -> bool:
    expected = session.get(CSRF_SESSION_KEY)
    supplied = request.headers.get(CSRF_HEADER) or request.form.get("csrf_token")
    if not expected or not supplied:
        return False
    return hmac.compare_digest(expected, supplied)


def init_csrf(app) -> None:
    @app.before_request
    def _csrf_protect():
        if request.method in {"GET", "HEAD", "OPTIONS", "TRACE"}:
            generate_csrf_token()
            return None
        if request.endpoint in CSRF_EXEMPT_ENDPOINTS:
            return None
        if not current_app.config.get("CSRF_ENABLED", True):
            return None
        if not validate_csrf():
            logger.warning("Rejected request with missing/invalid CSRF token: %s %s", request.method, request.path)
            if request.is_json or request.accept_mimetypes.best == "application/json":
                return jsonify({"error": "Invalid or missing CSRF token"}), 400
            flash("Your session expired or the form was invalid. Please try again.", "error")
            return redirect(safe_redirect_target(request.referrer) or url_for("dashboard"))
        return None

    @app.context_processor
    def _inject_csrf():
        return {"csrf_token": generate_csrf_token}


# ── Rate limiting ───────────────────────────────────────────────────────────
class _RateLimiter:
    def __init__(self) -> None:
        self._hits: Dict[str, list] = {}
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            hits = [stamp for stamp in self._hits.get(key, []) if stamp >= cutoff]
            if len(hits) >= limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            if len(self._hits) > 5000:
                for old_key in [k for k, v in self._hits.items() if not v or v[-1] < cutoff]:
                    self._hits.pop(old_key, None)
            return True


_limiter = _RateLimiter()


def rate_limit(scope: str, limit: int, window_seconds: int, by_user: bool = True,
               methods: tuple = ("POST",)):
    """Reject repeated calls. Returns JSON 429 for AJAX and redirects otherwise."""

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if request.method not in methods:
                return view(*args, **kwargs)
            identity = f"user:{current_user.id}" if by_user and current_user.is_authenticated else f"ip:{request.remote_addr}"
            key = f"{scope}:{identity}"
            if not _limiter.check(key, limit, window_seconds):
                if request.is_json or request.accept_mimetypes.best == "application/json":
                    return jsonify({"success": False, "error": "Too many requests. Please slow down."}), 429
                flash("Too many attempts. Please wait a moment and try again.", "error")
                return redirect(safe_redirect_target(request.referrer) or url_for("dashboard"))
            return view(*args, **kwargs)

        return wrapped

    return decorator


# ── Authorization ───────────────────────────────────────────────────────────
def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login", next=request.full_path))
        if not getattr(current_user, "is_admin", False):
            logger.warning("Blocked non-admin access to %s by user %s", request.path, current_user.id)
            if request.is_json or request.accept_mimetypes.best == "application/json":
                return jsonify({"success": False, "error": "Admin privileges required"}), 403
            flash("Access denied. Administrator privileges required.", "error")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)

    return wrapped


def safe_redirect_target(target: Optional[str]) -> Optional[str]:
    if not target:
        return None
    if not target.startswith("/") or target.startswith("//") or "\\" in target:
        return None
    return target


def safe_external_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    lowered = url.strip().lower()
    if lowered.startswith("http://") or lowered.startswith("https://"):
        return url.strip()
    return None


# ── Auditing ────────────────────────────────────────────────────────────────
def audit(action: str, target: Optional[Any] = None, **details) -> None:
    """Persist an administrative/security event. Never raises."""
    try:
        safe_details = {}
        for key, value in details.items():
            text = str(value)
            safe_details[key] = text[:500]
        db.insert(
            "audit_log",
            {
                "action": action,
                "actor_id": getattr(current_user, "id", None) if current_user else None,
                "actor_username": getattr(current_user, "username", None) if current_user else None,
                "target": str(target)[:200] if target is not None else None,
                "details": safe_details,
                "ip": request.remote_addr if request else None,
                "timestamp": datetime.utcnow().isoformat(),
            },
        )
    except Exception as exc:  # pragma: no cover - auditing must not break requests
        logger.error("Failed to write audit event %s: %s", action, exc)


# ── Uploads ─────────────────────────────────────────────────────────────────
class UploadError(ValueError):
    pass


def save_upload(
    file_storage,
    subdir: str,
    allowed_extensions: Iterable[str] = IMAGE_EXTENSIONS,
    max_bytes: int = 5 * 1024 * 1024,
    verify_image: bool = True,
) -> str:
    """Validate and store an upload under static/<subdir>; return relative path."""
    if not file_storage or not file_storage.filename:
        raise UploadError("No file selected")

    filename = os.path.basename(file_storage.filename)
    if "." not in filename:
        raise UploadError("File has no extension")
    extension = filename.rsplit(".", 1)[1].lower()
    allowed = {item.lower() for item in allowed_extensions}
    if extension not in allowed:
        raise UploadError(f"Unsupported file type. Allowed: {', '.join(sorted(allowed))}")

    stream = file_storage.stream
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    if size <= 0:
        raise UploadError("File is empty")
    if size > max_bytes:
        raise UploadError(f"File is too large (maximum {max_bytes // (1024 * 1024)} MB)")

    if verify_image and extension in IMAGE_EXTENSIONS:
        try:
            with Image.open(stream) as image:
                image.verify()
        except (UnidentifiedImageError, OSError) as exc:
            raise UploadError("Uploaded file is not a valid image") from exc
        finally:
            stream.seek(0)

    folder = os.path.join(current_app.static_folder, subdir)
    os.makedirs(folder, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}.{extension}"
    destination = os.path.join(folder, stored_name)
    file_storage.save(destination)
    return f"{subdir}/{stored_name}"
