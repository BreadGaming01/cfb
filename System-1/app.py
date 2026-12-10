"""Flask application factory for Chaddi Fun Bank."""

from __future__ import annotations

import logging
import os
import secrets
from datetime import timedelta

from flask import (Flask, flash, jsonify, redirect, render_template, request,
                   session, url_for)
from flask_login import LoginManager, current_user, login_required

from models import User
from utils.db import DatabaseError, db
from utils.proxy import SelectiveProxyFix, trusted_proxy_networks
from utils.security import init_csrf

logger = logging.getLogger(__name__)


def _load_or_create_session_secret() -> str:
    configured = os.environ.get("SESSION_SECRET")
    if configured:
        return configured

    secret_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", ".session_secret")
    os.makedirs(os.path.dirname(secret_path), exist_ok=True)
    if os.path.exists(secret_path):
        with open(secret_path, "rb") as handle:
            value = handle.read().strip()
        if value:
            return value.decode()

    value = secrets.token_urlsafe(48)
    with open(secret_path, "w", encoding="utf-8") as handle:
        handle.write(value)
    try:
        os.chmod(secret_path, 0o600)
    except OSError:
        pass
    return value


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def get_base_url() -> str:
    """Absolute base URL used for QR codes, payment callbacks and reset links."""
    configured = (os.environ.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if configured.startswith(("http://", "https://")):
        return configured
    return request.url_root.rstrip("/")


def _ensure_directories() -> None:
    root = os.path.dirname(os.path.abspath(__file__))
    for relative in ("data", "data/backups", "static/profile_photos", "static/product_images",
                     "static/course_uploads", "static/cv_uploads", "receipts"):
        os.makedirs(os.path.join(root, relative), exist_ok=True)


def _ensure_admin() -> None:
    email = os.environ.get("ADMIN_EMAIL", "admin@bank.com").strip().lower()
    existing = User.get_by_email(email)
    if existing:
        if not existing.is_admin:
            db.update_one("users", {"id": existing.id}, {"is_admin": True})
            logger.warning("Promoted existing account %s to administrator", email)
        return

    username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
    password = os.environ.get("ADMIN_PASSWORD")
    generated = False
    if not password:
        password = secrets.token_urlsafe(12)
        generated = True

    User.create(username=username, email=email, password=password, is_admin=True)
    if generated:
        credentials_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "data", "ADMIN_CREDENTIALS.txt")
        try:
            with open(credentials_path, "w", encoding="utf-8") as handle:
                handle.write(f"email={email}\npassword={password}\n")
            os.chmod(credentials_path, 0o600)
        except OSError:
            logger.error("Could not write the initial administrator credentials file")
        logger.warning("Created administrator account %s. Temporary password written to %s "
                       "(delete this file after changing the password).", email, credentials_path)


def _start_background_tasks(app: Flask) -> None:
    if app.config.get("TESTING") or os.environ.get("START_BACKGROUND_TASKS", "1") == "0":
        return
    try:
        from salary_processor import start_salary_processor
        start_salary_processor()
    except Exception as exc:  # pragma: no cover - optional worker
        logger.error("Failed to start salary processor: %s", exc)

    try:
        from price_updater import start_price_recorder
        start_price_recorder()
    except Exception as exc:  # pragma: no cover - optional worker
        logger.error("Failed to start stock price recorder: %s", exc)


def create_app(config: dict | None = None) -> Flask:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    app = Flask(__name__)
    try:
        session_days = max(1, int(os.environ.get("SESSION_LIFETIME_DAYS", "365")))
    except ValueError:
        session_days = 365
    public_base_url = (os.environ.get("PUBLIC_BASE_URL") or "").strip()
    trust_proxy = _env_bool("TRUST_PROXY")
    secure_cookies = _env_bool(
        "SESSION_COOKIE_SECURE",
        default=public_base_url.startswith("https://") or trust_proxy,
    )
    try:
        proxy_hops = max(1, min(int(os.environ.get("TRUSTED_PROXY_HOPS", "1")), 10))
    except ValueError:
        proxy_hops = 1

    app.config.update(
        SECRET_KEY=_load_or_create_session_secret(),
        SESSION_COOKIE_NAME=os.environ.get("SESSION_COOKIE_NAME", "cfb_session"),
        SESSION_COOKIE_DOMAIN=os.environ.get("SESSION_COOKIE_DOMAIN") or None,
        SESSION_COOKIE_PATH="/",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE=os.environ.get("SESSION_COOKIE_SAMESITE", "Lax"),
        SESSION_COOKIE_SECURE=secure_cookies,
        SESSION_REFRESH_EACH_REQUEST=True,
        PERMANENT_SESSION_LIFETIME=timedelta(days=session_days),
        REMEMBER_COOKIE_NAME=os.environ.get("REMEMBER_COOKIE_NAME", "cfb_remember"),
        REMEMBER_COOKIE_DOMAIN=os.environ.get("SESSION_COOKIE_DOMAIN") or None,
        REMEMBER_COOKIE_DURATION=timedelta(days=session_days),
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_SAMESITE=os.environ.get("SESSION_COOKIE_SAMESITE", "Lax"),
        REMEMBER_COOKIE_SECURE=secure_cookies,
        PREFERRED_URL_SCHEME="https" if secure_cookies or public_base_url.startswith("https://") else "http",
        MAX_CONTENT_LENGTH=16 * 1024 * 1024,
        CSRF_ENABLED=_env_bool("CSRF_ENABLED", True),
        HTTPS_ONLY=_env_bool("HTTPS_ONLY"),
        TRUST_PROXY=trust_proxy,
        TRUSTED_PROXY_IPS=os.environ.get("TRUSTED_PROXY_IPS", "127.0.0.1,127.0.0.2,::1"),
        TRUSTED_PROXY_HOPS=proxy_hops,
        TESTING=False,
    )
    if config:
        app.config.update(config)

    # Only trust forwarding headers from the configured local proxy peers.
    # Trusting them on a direct LAN bind lets clients spoof IP, host and scheme.
    if app.config.get("TRUST_PROXY"):
        app.wsgi_app = SelectiveProxyFix(
            app.wsgi_app,
            trusted_networks=trusted_proxy_networks(app.config.get("TRUSTED_PROXY_IPS")),
            hops=app.config.get("TRUSTED_PROXY_HOPS", 1),
        )
    app.config["GET_BASE_URL"] = get_base_url

    @app.before_request
    def _force_https():
        if not app.config.get("HTTPS_ONLY") or request.is_secure:
            return None
        if request.endpoint == "health":
            return None
        configured = (os.environ.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
        if configured.startswith("https://"):
            target = configured + (request.full_path if request.query_string else request.path)
        else:
            target = request.url.replace("http://", "https://", 1)
        return redirect(target, code=308)

    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please log in to continue."
    login_manager.login_message_category = "warning"

    @app.before_request
    def _keep_session_alive():
        if current_user.is_authenticated:
            session.permanent = True

    @app.before_request
    def _require_password_change():
        if not current_user.is_authenticated or current_user.is_admin:
            return None
        if not getattr(current_user, "must_change_password", False):
            return None
        allowed = {"auth.profile", "auth.logout", "static",
                   "api_v1.auth_me", "api_v1.auth_logout",
                   "api_v1.auth_change_password", "api_v1.auth_csrf"}
        if request.endpoint in allowed:
            return None
        if request.endpoint and request.endpoint.startswith(("api_v1.", "api_v1_ext.")):
            return jsonify({"success": False, "error": {
                "code": "password_change_required",
                "message": "Change your temporary password before using the bank.",
            }}), 403
        flash("Please replace your temporary password before using the bank.", "warning")
        return redirect(url_for("auth.profile"))

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return User.get_by_id(int(user_id))
        except (TypeError, ValueError):
            return None

    # Blueprints
    from routes.admin import admin_bp
    from routes.api_v1 import api_v1_bp
    from routes.api_v1_ext import api_v1_ext_bp
    from routes.auth import auth_bp
    from routes.banking import banking_bp, resolve_qr
    from routes.bulk import bulk_bp
    from routes.autopay import autopay_bp
    from routes.cards import cards_bp
    from routes.companies import companies_bp
    from routes.chat import chat_bp
    from routes.courses import courses_bp
    from routes.email_test import email_test_bp
    from routes.gamification import gamification_bp
    from routes.identity import identity_bp
    from routes.loans import loans_bp
    from routes.mini_games import mini_games_bp
    from routes.movies import movies_bp
    from routes.notices import notices_bp
    from routes.payment_api import payment_api_bp
    from routes.payments import payments_bp
    from routes.products import products_bp
    from routes.reports import reports_bp
    from routes.salary import salary_bp
    from routes.savings import savings_bp
    from routes.stocks import stocks_bp
    from routes.support import support_bp
    from routes.tickets import tickets_bp
    from routes.vouchers import vouchers_bp

    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(api_v1_bp, url_prefix="/api/v1")
    app.register_blueprint(api_v1_ext_bp, url_prefix="/api/v1")
    app.register_blueprint(admin_bp)
    app.register_blueprint(banking_bp, url_prefix="/banking")
    app.register_blueprint(bulk_bp)
    app.register_blueprint(tickets_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(vouchers_bp)
    app.register_blueprint(products_bp)
    app.register_blueprint(stocks_bp)
    app.register_blueprint(savings_bp)
    app.register_blueprint(notices_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(support_bp)
    app.register_blueprint(loans_bp)
    app.register_blueprint(salary_bp)
    app.register_blueprint(cards_bp)
    app.register_blueprint(companies_bp)
    app.register_blueprint(autopay_bp)
    app.register_blueprint(movies_bp)
    app.register_blueprint(gamification_bp)
    app.register_blueprint(identity_bp)
    app.register_blueprint(mini_games_bp)
    app.register_blueprint(courses_bp)
    app.register_blueprint(payment_api_bp)
    app.register_blueprint(payments_bp)
    app.register_blueprint(email_test_bp)

    # Public QR resolver endpoint used by the transfer page camera scanner.
    app.add_url_rule("/api/qr/resolve", endpoint="resolve_qr",
                     view_func=resolve_qr, methods=["POST"])

    init_csrf(app)

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000",
            )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com https://cdn.jsdelivr.net; "
            "img-src 'self' data: https:; "
            "connect-src 'self'; "
            "frame-src 'self' https://www.youtube.com https://youtube.com; "
            "object-src 'self'; base-uri 'self'; form-action 'self'",
        )
        return response

    @app.route("/")
    def index():
        if current_user.is_authenticated:
            if current_user.is_admin:
                return redirect(url_for("admin.admin_dashboard"))
            return redirect(url_for("dashboard"))
        return redirect(url_for("auth.login"))

    @app.route("/login")
    def login_redirect():
        return redirect(url_for("auth.login"))

    @app.route("/dashboard")
    @login_required
    def dashboard():
        from models import CreditCard, DebitCard, PrepaidCard
        dashboard_cards = []
        for card_type, model in (("debit", DebitCard), ("prepaid", PrepaidCard),
                                 ("credit", CreditCard)):
            for card in model.get_user_cards(current_user.id):
                if (card.status or ("active" if card.is_active else "inactive")) != "archived":
                    dashboard_cards.append({"type": card_type, "card": card})
        return render_template("dashboard.html", dashboard_cards=dashboard_cards[:6])

    @app.route("/health")
    def health():
        try:
            users = db.count("users")
            return jsonify({"status": "ok", "database": "ok", "users": users})
        except Exception:
            logger.exception("Health check failed")
            return jsonify({"status": "error", "database": "unavailable"}), 500

    @app.errorhandler(403)
    def forbidden(_error):
        if request.is_json:
            return jsonify({"error": "Forbidden"}), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_error):
        if request.is_json:
            return jsonify({"error": "Not found"}), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def too_large(_error):
        if request.is_json:
            return jsonify({"error": "Upload too large"}), 413
        return render_template("errors/413.html"), 413

    @app.errorhandler(500)
    def server_error(error):
        logger.exception("Unhandled server error: %s", error)
        if request.is_json:
            return jsonify({"error": "Internal server error"}), 500
        return render_template("errors/500.html"), 500

    _ensure_directories()

    try:
        _ensure_admin()
        from models import ensure_card_tokens
        ensure_card_tokens()
        from routes.loans import initialize_loan_types
        initialize_loan_types()
    except DatabaseError:
        raise
    except Exception:
        logger.exception("Application initialisation failed")

    _start_background_tasks(app)
    return app
