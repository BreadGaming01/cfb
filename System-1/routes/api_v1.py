"""Versioned JSON API used by the native Android application."""

from __future__ import annotations

import math
import os
import re
import tempfile
import uuid
from datetime import datetime, timedelta
from functools import wraps

from flask import (Blueprint, after_this_request, current_app, g, jsonify,
                   request, send_file, session)
from flask_login import current_user, login_user, logout_user
from werkzeug.exceptions import HTTPException
from werkzeug.security import generate_password_hash

from models import (APIToken, CardRequest, ChatMessage, CreditCard, DebitCard,
                    Loan, LoanApplication, LoanType, Notice, PiggyBank,
                    PrepaidCard, Product, Report, Ticket, User, UserTicket,
                    Voucher, _append_card_ledger, _append_transaction, _next_id,
                    find_card_by_number)
from models_extra import AutopaySchedule
from utils.db import db
from utils.ledger import (LedgerError, charge_card, pay_credit_card,
                          pay_to_card, transfer as ledger_transfer)
from utils.passbook import filter_transactions, parse_date, period_label, summarize
from utils.payment_service import charge_source
from utils.payment_targets import parse_target, pay_target
from utils.pdf_generator import generate_passbook_pdf
from utils.qr_generator import card_qr_payload
from utils.security import audit, generate_csrf_token, rate_limit
from utils.time_utils import utc_to_ist

api_v1_bp = Blueprint("api_v1", __name__)
API_VERSION = "1.0"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_ .-]{3,40}$")


def _request_id() -> str:
    return getattr(g, "api_request_id", uuid.uuid4().hex)


def _ok(data=None, status: int = 200, meta=None):
    payload = {"success": True, "data": data, "request_id": _request_id()}
    if meta is not None:
        payload["meta"] = meta
    return jsonify(payload), status


def _fail(message: str, status: int = 400, code: str = "bad_request", details=None):
    error = {"code": code, "message": str(message)}
    if details is not None:
        error["details"] = details
    return jsonify({"success": False, "error": error,
                    "request_id": _request_id()}), status


def _body() -> dict:
    if request.is_json:
        return request.get_json(silent=True) or {}
    return request.form.to_dict()


def _number(value, label="amount", minimum=0.01, maximum=1_000_000_000) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Enter a valid {label}") from exc
    if not math.isfinite(number) or number < minimum or number > maximum:
        raise ValueError(f"Enter a valid {label}")
    return round(number, 2)


def _page_args(default_size: int = 25, max_size: int = 100) -> tuple[int, int]:
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = min(max_size, max(1, int(request.args.get("per_page", default_size))))
    except (TypeError, ValueError):
        per_page = default_size
    return page, per_page


def _paginated(items: list, page: int, per_page: int, **meta):
    total = len(items)
    start = (page - 1) * per_page
    page_meta = {
        "page": page, "per_page": per_page, "total": total,
        "pages": max(1, math.ceil(total / per_page)),
        "has_more": start + per_page < total,
    }
    page_meta.update(meta)
    return items[start:start + per_page], page_meta


def _idempotency_key() -> str:
    return (request.headers.get("Idempotency-Key")
            or str(_body().get("idempotency_key") or "")).strip()[:128]


def _absolute(path: str | None) -> str | None:
    if not path:
        return None
    if path.startswith(("http://", "https://")):
        return path
    try:
        return current_app.config["GET_BASE_URL"]().rstrip("/") + "/" + path.lstrip("/")
    except Exception:
        return "/" + path.lstrip("/")


def _user_payload(user: User, *, private: bool = False) -> dict:
    data = {
        "id": user.id, "username": user.username, "full_name": user.display_name,
        "account_number": user.account_number, "cif_number": user.cif_number,
        "ifsc_code": user.ifsc_code,
        "is_admin": bool(user.is_admin), "permissions": list(user.permissions or []),
        "account_type": user.account_type, "account_category": user.account_category,
        "account_status": user.account_status, "is_frozen": bool(user.is_frozen),
        "profile_photo": user.profile_photo,
        "profile_photo_url": _absolute(f"static/{user.profile_photo}") if user.profile_photo else None,
        "created_at": user.created_at, "created_at_ist": user.get_creation_time_ist(),
        "must_change_password": bool(user.must_change_password),
    }
    if private:
        data.update({
            "balance": round(float(user.balance or 0), 2),
            "email": user.email, "dob": user.dob, "phone": user.phone,
            "address": user.address,
            "auto_salary_enabled": bool(user.auto_salary_enabled),
            "salary_amount": round(float(user.salary_amount or 0), 2),
        })
    return data


def _transaction_payload(tx: dict, include_user: bool = False) -> dict:
    data = {
        "id": tx.get("id"), "reference": tx.get("reference") or tx.get("transaction_id"),
        "type": tx.get("type"), "amount": round(float(tx.get("amount", 0) or 0), 2),
        "balance": round(float(tx.get("balance", 0) or 0), 2),
        "opening_balance": tx.get("opening_balance"),
        "closing_balance": tx.get("closing_balance"),
        "description": tx.get("description", ""), "timestamp": tx.get("timestamp"),
        "timestamp_ist": tx.get("timestamp_ist") or utc_to_ist(tx.get("timestamp", "")),
        "category": tx.get("category"), "icon": tx.get("icon"),
        "color": tx.get("color"), "payment_method": tx.get("payment_method"),
        "status": tx.get("status", "completed"), "card_number": tx.get("card_number"),
        "card_type": tx.get("card_type"), "group_reference": tx.get("group_reference"),
    }
    if include_user:
        data["user_id"] = tx.get("user_id")
    return data


def _card_status(card) -> str:
    return getattr(card, "status", None) or ("active" if card.is_active else "inactive")


def _card_payload(card_type: str, card, *, detail: bool = False,
                  include_pin: bool = False) -> dict:
    number = str(card.card_number)
    data = {
        "id": card.id, "type": card_type,
        "card_number": number if detail else "**** **** **** " + number[-4:],
        "last4": number[-4:], "holder_name": getattr(card, "card_holder_name", None),
        "expiry": getattr(card, "expiry_date", None), "status": _card_status(card),
        "is_active": bool(getattr(card, "is_active", False)),
        "pin_set": bool(getattr(card, "pin_set", True)),
        "design": getattr(card, "design", "classic"),
        "created_at": getattr(card, "created_at", None),
        "qr_payload": card_qr_payload(card.card_token) if getattr(card, "card_token", None) else None,
    }
    if card_type == "debit":
        data.update({
            "balance": round(float(card.balance or 0), 2),
            "daily_limit": round(float(card.daily_limit or 0), 2),
            "per_transaction_limit": round(float(card.per_transaction_limit or 0), 2),
            "spent_today": round(float(card.spent_today or 0), 2),
        })
    elif card_type == "prepaid":
        data["balance"] = round(float(card.balance or 0), 2)
    elif card_type == "credit":
        data.update({
            "credit_limit": round(float(card.credit_limit or 0), 2),
            "available_credit": round(float(card.available_credit or 0), 2),
            "outstanding_balance": round(float(card.outstanding_balance or 0), 2),
            "interest_rate": round(float(card.interest_rate or 0), 2),
            "minimum_payment": round(float(card.calculate_minimum_payment() or 0), 2),
            "due_date": card.due_date,
        })
    if detail and include_pin:
        try:
            data["pin"] = card.pin_display
        except Exception:
            data["pin"] = None
    return data


def _card_for(card_type: str, card_number: str):
    models = {"debit": DebitCard, "prepaid": PrepaidCard, "credit": CreditCard}
    model = models.get(card_type)
    return model.get_by_card_number(card_number) if model else None


def _all_cards(user_id: int, include_archived: bool = False) -> list[dict]:
    items = []
    for card_type, model in (("debit", DebitCard), ("prepaid", PrepaidCard),
                             ("credit", CreditCard)):
        for card in model.get_user_cards(user_id):
            if include_archived or _card_status(card) != "archived":
                items.append(_card_payload(card_type, card))
    return items


def _notice_payload(notice: Notice) -> dict:
    return {"id": notice.id, "title": notice.title, "content": notice.content,
            "is_read": bool(notice.is_read), "created_at": notice.created_at,
            "created_at_ist": notice.get_creation_time_ist()}


def _message_payload(message: ChatMessage) -> dict:
    return {"id": message.id, "sender_id": message.sender_id,
            "receiver_id": message.receiver_id, "content": message.content,
            "is_read": bool(message.is_read), "created_at": message.created_at,
            "created_at_ist": message.get_creation_time_ist()}


def _require_api_login(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return _fail("Authentication required", 401, "authentication_required")
        if (getattr(current_user, "must_change_password", False)
                and request.endpoint not in {"api_v1.auth_me", "api_v1.auth_logout",
                                             "api_v1.auth_change_password",
                                             "api_v1.auth_csrf"}):
            return _fail("Change your temporary password before using the bank.",
                         403, "password_change_required")
        return view(*args, **kwargs)
    return wrapped


def _require_api_admin(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return _fail("Authentication required", 401, "authentication_required")
        if not getattr(current_user, "is_admin", False):
            return _fail("Administrator privileges required", 403, "admin_required")
        return view(*args, **kwargs)
    return wrapped


def _fresh_user() -> User | None:
    return User.get_by_id(int(current_user.id)) if current_user.is_authenticated else None


@api_v1_bp.before_request
def _api_request_context():
    g.api_request_id = (request.headers.get("X-Request-ID") or uuid.uuid4().hex)[:80]


@api_v1_bp.after_request
def _api_headers(response):
    response.headers["X-Request-ID"] = _request_id()
    response.headers.setdefault("Cache-Control", "no-store")
    return response


@api_v1_bp.errorhandler(HTTPException)
def _api_http_error(error):
    return _fail(error.description or error.name, error.code or 500, "http_error")


@api_v1_bp.errorhandler(Exception)
def _api_unexpected_error(error):
    current_app.logger.exception("Unhandled API error: %s", error)
    return _fail("Internal server error", 500, "internal_error")


@api_v1_bp.route("/health", methods=["GET"])
def health():
    try:
        return _ok({"status": "ok", "database": "ok", "users": db.count("users"),
                    "api_version": API_VERSION,
                    "server_time": datetime.utcnow().isoformat(),
                    "authentication": "session_cookie"})
    except Exception as exc:
        return _fail(f"Database unavailable: {exc}", 503, "database_unavailable")


@api_v1_bp.route("/auth/csrf", methods=["GET"])
def auth_csrf():
    return _ok({"csrf_token": generate_csrf_token(), "api_version": API_VERSION})


@api_v1_bp.route("/auth/login", methods=["POST"])
@rate_limit("api_login", limit=20, window_seconds=300, by_user=False)
def auth_login():
    payload = _body()
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    if not email or not password:
        return _fail("Email and password are required", 400, "missing_credentials")
    user = User.get_by_email(email)
    if not user or not user.check_password(password):
        audit("api_login_failed", target=email)
        return _fail("Invalid email or password", 401, "invalid_credentials")
    if not user.can_login:
        return _fail("This account is frozen or inactive.", 403, "account_unavailable")
    session.clear()
    login_user(user, remember=True)
    session.permanent = True
    token = generate_csrf_token()
    audit("api_login_success", target=user.id)
    return _ok({"user": _user_payload(user, private=True),
                "csrf_token": token, "api_version": API_VERSION})


@api_v1_bp.route("/auth/register", methods=["POST"])
@rate_limit("api_register", limit=10, window_seconds=600, by_user=False)
def auth_register():
    payload = _body()
    username = str(payload.get("username") or "").strip()
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    confirm = str(payload.get("confirm_password") or password)
    if not username or not email or not password:
        return _fail("Username, email and password are required", 400, "missing_fields")
    if not USERNAME_RE.match(username):
        return _fail("Username must be 3-40 characters (letters, numbers, spaces, . _ -)",
                     400, "invalid_username")
    if not EMAIL_RE.match(email):
        return _fail("Enter a valid email address", 400, "invalid_email")
    if len(password) < 8:
        return _fail("Password must be at least 8 characters", 400, "weak_password")
    if password != confirm:
        return _fail("Passwords do not match", 400, "password_mismatch")
    if User.get_by_email(email):
        return _fail("Email is already registered", 409, "email_taken")
    if User.get_by_username(username):
        return _fail("Username is already taken", 409, "username_taken")
    try:
        user = User.create(username=username, email=email, password=password,
                           dob=str(payload.get("dob") or "").strip())
    except ValueError as exc:
        return _fail(str(exc), 400, "registration_failed")
    audit("api_user_registered", target=user.id, username=user.username)
    return _ok({"user": _user_payload(user, private=True)}, 201)


@api_v1_bp.route("/auth/me", methods=["GET"])
@_require_api_login
def auth_me():
    user = _fresh_user()
    if not user:
        return _fail("Session is no longer valid", 401, "session_expired")
    return _ok({"user": _user_payload(user, private=True),
                "csrf_token": generate_csrf_token(), "api_version": API_VERSION})


@api_v1_bp.route("/auth/logout", methods=["POST"])
@_require_api_login
def auth_logout():
    user_id = current_user.id
    audit("api_logout", target=user_id)
    logout_user()
    session.clear()
    response, status = _ok({"logged_out": True})
    response.delete_cookie(current_app.config.get("REMEMBER_COOKIE_NAME", "cfb_remember"),
                           path="/")
    return response, status


@api_v1_bp.route("/auth/profile", methods=["PATCH", "POST"])
@_require_api_login
def auth_profile():
    payload = _body()
    user = _fresh_user()
    if not user:
        return _fail("Session is no longer valid", 401, "session_expired")
    username = str(payload.get("username") or "").strip()
    email = str(payload.get("email") or "").strip().lower()
    if username and not USERNAME_RE.match(username):
        return _fail("Invalid username", 400, "invalid_username")
    if email and not EMAIL_RE.match(email):
        return _fail("Invalid email address", 400, "invalid_email")
    success, message = user.update_profile(
        username=username or None, email=email or None,
        dob=str(payload.get("dob") or "").strip() or None,
        phone=str(payload.get("phone") or "").strip() or None,
        address=str(payload.get("address") or "").strip() or None,
    )
    if not success:
        return _fail(message, 400, "profile_update_failed")
    return _ok({"user": _user_payload(_fresh_user(), private=True)})


@api_v1_bp.route("/auth/change-password", methods=["POST"])
@_require_api_login
def auth_change_password():
    payload = _body()
    current_password = str(payload.get("current_password") or "")
    new_password = str(payload.get("new_password") or "")
    confirm = str(payload.get("confirm_password") or new_password)
    if len(new_password) < 8:
        return _fail("New password must be at least 8 characters", 400, "weak_password")
    if new_password != confirm:
        return _fail("New passwords do not match", 400, "password_mismatch")
    user = _fresh_user()
    success, message = user.update_profile(
        current_password=current_password, new_password=new_password)
    if not success:
        return _fail(message, 400, "password_change_failed")
    audit("api_password_changed", target=user.id)
    return _ok({"user": _user_payload(_fresh_user(), private=True),
                "csrf_token": generate_csrf_token()})


@api_v1_bp.route("/auth/forgot-password", methods=["POST"])
@rate_limit("api_forgot_password", limit=5, window_seconds=600, by_user=False)
def auth_forgot_password():
    from models import PasswordResetToken
    from utils.email_sender import send_password_reset_email
    email = str(_body().get("email") or "").strip().lower()
    user = User.get_by_email(email) if email else None
    if user:
        try:
            PasswordResetToken.cleanup_expired()
            token = PasswordResetToken.create(user.id)
            base = current_app.config["GET_BASE_URL"]()
            send_password_reset_email(user.email, user.username,
                                      f"{base}/auth/reset-password/{token.token}")
        except Exception:
            current_app.logger.exception("API password reset email failed")
    return _ok({"message": "If that email exists, a reset link has been sent."})


@api_v1_bp.route("/auth/reset-password", methods=["POST"])
def auth_reset_password():
    from models import PasswordResetToken
    payload = _body()
    token_value = str(payload.get("token") or "").strip()
    new_password = str(payload.get("new_password") or "")
    confirm = str(payload.get("confirm_password") or new_password)
    reset = PasswordResetToken.get_by_token(token_value)
    if not reset or not reset.is_valid():
        return _fail("Reset link is invalid or expired", 400, "invalid_reset_token")
    if len(new_password) < 8:
        return _fail("Password must be at least 8 characters", 400, "weak_password")
    if new_password != confirm:
        return _fail("Passwords do not match", 400, "password_mismatch")
    user = reset.get_user()
    if not user:
        return _fail("User not found", 404, "user_not_found")
    with db.atomic() as data:
        stored = next((item for item in data.get("password_reset_tokens", [])
                       if item.get("id") == reset.id), None)
        if not stored or stored.get("used"):
            return _fail("This reset link was already used", 409, "reset_token_used")
        target = next((item for item in data.get("users", [])
                       if item.get("id") == user.id), None)
        if not target:
            return _fail("User not found", 404, "user_not_found")
        target["password_hash"] = generate_password_hash(new_password)
        stored["used"] = True
    audit("api_password_reset", target=user.id)
    return _ok({"message": "Password reset successful"})


@api_v1_bp.route("/dashboard", methods=["GET"])
@_require_api_login
def dashboard():
    user = _fresh_user()
    if not user:
        return _fail("Session is no longer valid", 401, "session_expired")
    passbook = user.get_passbook()
    notices = Notice.get_user_notices(user.id)
    cards = _all_cards(user.id)
    data = {
        "user": _user_payload(user, private=True),
        "account": {"id": user.id, "account_number": user.account_number,
                    "balance": round(float(user.balance or 0), 2),
                    "account_type": user.account_type,
                    "account_category": user.account_category,
                    "status": user.account_status, "ifsc_code": user.ifsc_code},
        "cards": cards[:6],
        "recent_transactions": [_transaction_payload(tx) for tx in passbook[:8]],
        "unread_notices": sum(1 for notice in notices if not notice.is_read),
        "stats": {
            "total_credit": round(sum(float(tx.get("amount", 0) or 0)
                                      for tx in passbook if tx.get("type") == "credit"), 2),
            "total_debit": round(sum(float(tx.get("amount", 0) or 0)
                                     for tx in passbook if tx.get("type") == "debit"), 2),
            "transaction_count": len(passbook), "card_count": len(cards),
        },
    }
    if user.is_admin:
        data["admin"] = _admin_summary_payload()
    return _ok(data)


@api_v1_bp.route("/accounts", methods=["GET"])
@_require_api_login
def accounts():
    user = _fresh_user()
    if request.args.get("all") == "1":
        if not user.is_admin:
            return _fail("Administrator privileges required", 403, "admin_required")
        items = [{"user": _user_payload(item), "account_number": item.account_number,
                  "balance": round(float(item.balance or 0), 2),
                  "status": item.account_status} for item in User.get_all()]
        return _ok(items, meta={"total": len(items)})
    return _ok([{"id": user.id, "user_id": user.id,
                 "account_number": user.account_number, "cif_number": user.cif_number,
                 "ifsc_code": user.ifsc_code,
                 "balance": round(float(user.balance or 0), 2),
                 "account_type": user.account_type,
                 "account_category": user.account_category,
                 "status": user.account_status, "created_at": user.created_at}])


@api_v1_bp.route("/accounts/<int:user_id>", methods=["GET"])
@_require_api_login
def account_detail(user_id: int):
    if user_id != current_user.id and not current_user.is_admin:
        return _fail("You cannot view another user's account", 403, "forbidden")
    user = User.get_by_id(user_id)
    if not user:
        return _fail("Account not found", 404, "account_not_found")
    return _ok({"account": {"id": user.id, "account_number": user.account_number,
                            "cif_number": user.cif_number, "ifsc_code": user.ifsc_code,
                            "balance": round(float(user.balance or 0), 2),
                            "account_type": user.account_type,
                            "account_category": user.account_category,
                            "status": user.account_status, "created_at": user.created_at},
                "owner": _user_payload(user, private=user_id == current_user.id or current_user.is_admin),
                "cards": _all_cards(user.id)})


def _transaction_source(user_id: int | None = None) -> list[dict]:
    if user_id:
        user = User.get_by_id(user_id)
        return user.get_passbook() if user else []
    return current_user.get_passbook()


@api_v1_bp.route("/transactions", methods=["GET"])
@_require_api_login
def transactions():
    user_id = request.args.get("user_id")
    if user_id:
        try:
            target_id = int(user_id)
        except ValueError:
            return _fail("user_id must be an integer", 400, "invalid_user_id")
        if target_id != current_user.id and not current_user.is_admin:
            return _fail("You cannot view another user's transactions", 403, "forbidden")
    else:
        target_id = current_user.id
    entries = _transaction_source(target_id)
    start = parse_date(request.args.get("start", ""))
    end = parse_date(request.args.get("end", ""))
    entries = filter_transactions(entries, start, end)
    tx_type = (request.args.get("type") or "").strip()
    if tx_type in {"credit", "debit"}:
        entries = [tx for tx in entries if tx.get("type") == tx_type]
    query = (request.args.get("q") or "").strip().lower()
    if query:
        entries = [tx for tx in entries if query in str(tx.get("description", "")).lower()]
    page, per_page = _page_args()
    items, meta = _paginated(entries, page, per_page)
    return _ok([_transaction_payload(tx) for tx in items], meta=meta)


@api_v1_bp.route("/transactions/<int:transaction_id>", methods=["GET"])
@_require_api_login
def transaction_detail(transaction_id: int):
    tx = db.find_one("transactions", {"id": transaction_id})
    if not tx:
        return _fail("Transaction not found", 404, "transaction_not_found")
    if tx.get("user_id") != current_user.id and not current_user.is_admin:
        return _fail("You cannot view this transaction", 403, "forbidden")
    return _ok(_transaction_payload(tx, include_user=current_user.is_admin))


@api_v1_bp.route("/passbook", methods=["GET"])
@_require_api_login
def passbook():
    user_id = request.args.get("user_id")
    target_id = current_user.id
    if user_id:
        try:
            target_id = int(user_id)
        except ValueError:
            return _fail("user_id must be an integer", 400, "invalid_user_id")
        if target_id != current_user.id and not current_user.is_admin:
            return _fail("You cannot view another user's passbook", 403, "forbidden")
    entries = _transaction_source(target_id)
    start = parse_date(request.args.get("start", ""))
    end = parse_date(request.args.get("end", ""))
    entries = filter_transactions(entries, start, end)
    user = User.get_by_id(target_id)
    summary = summarize(entries, user.balance)
    page, per_page = _page_args(default_size=50, max_size=200)
    items, meta = _paginated(summary["transactions"], page, per_page)
    meta["period"] = period_label(summary["transactions"], start, end)
    return _ok({"summary": {key: value for key, value in summary.items()
                            if key != "transactions"},
                "transactions": [_transaction_payload(tx) for tx in items],
                "period": meta.pop("period")}, meta=meta)


@api_v1_bp.route("/passbook/pdf", methods=["GET"])
@_require_api_login
def passbook_pdf():
    target_id = current_user.id
    user_id = request.args.get("user_id")
    if user_id:
        try:
            target_id = int(user_id)
        except ValueError:
            return _fail("user_id must be an integer", 400, "invalid_user_id")
        if target_id != current_user.id and not current_user.is_admin:
            return _fail("You cannot download another user's passbook", 403, "forbidden")
    user = User.get_by_id(target_id)
    if not user:
        return _fail("Account not found", 404, "account_not_found")
    start = parse_date(request.args.get("start", ""))
    end = parse_date(request.args.get("end", ""))
    entries = filter_transactions(user.get_passbook(), start, end)
    summary = summarize(entries, user.balance)
    handle = tempfile.NamedTemporaryFile(prefix="cfb-api-passbook-", suffix=".pdf",
                                         delete=False)
    path = handle.name
    handle.close()
    try:
        generate_passbook_pdf(user, summary["transactions"], path,
                              statement_period=period_label(summary["transactions"], start, end))
        if not os.path.exists(path) or os.path.getsize(path) < 10:
            raise ValueError("Generated PDF is empty")

        @after_this_request
        def _cleanup(response):
            try:
                os.unlink(path)
            except OSError:
                pass
            return response

        response = send_file(path, mimetype="application/pdf", as_attachment=True,
                             download_name=f"passbook_{user.account_number}.pdf",
                             max_age=0, conditional=False, etag=False)
        response.headers["Cache-Control"] = "no-store"
        return response
    except Exception:
        current_app.logger.exception("API passbook PDF failed")
        try:
            os.unlink(path)
        except OSError:
            pass
        return _fail("Could not generate the passbook PDF", 500, "pdf_generation_failed")


@api_v1_bp.route("/notifications/poll", methods=["GET"])
@_require_api_login
def notifications_poll():
    try:
        after_id = int(request.args.get("after_id", 0))
    except (TypeError, ValueError):
        after_id = 0
    credits = [tx for tx in db.find_all("transactions", {"user_id": current_user.id})
               if tx.get("type") == "credit" and int(tx.get("id", 0) or 0) > after_id]
    credits.sort(key=lambda item: item.get("id", 0))
    return _ok({"credits": [{"id": tx.get("id"), "amount": tx.get("amount"),
                             "description": tx.get("description", ""),
                             "timestamp": tx.get("timestamp")} for tx in credits],
                "latest_id": max([tx.get("id", 0) for tx in credits] + [after_id])})


def _resolve_bank_recipient(payload: dict) -> User:
    recipient_type = str(payload.get("recipient_type") or "username").strip().lower()
    recipient_value = str(payload.get("recipient") or payload.get("recipient_username")
                          or payload.get("recipient_account") or "").strip()
    if not recipient_value:
        raise ValueError("Recipient is required")
    if recipient_type == "username":
        user = User.get_by_username(recipient_value)
    elif recipient_type == "account":
        record = db.find_one("users", {"account_number": recipient_value})
        user = User(**record) if record else None
    elif recipient_type == "qr":
        target = parse_target(recipient_value)
        if target.kind != "user":
            raise ValueError("This QR points to a card. Use QR payment instead.")
        user = target.user
    else:
        raise ValueError("recipient_type must be username, account, or qr")
    if not user:
        raise ValueError("Recipient not found")
    if user.id == current_user.id:
        raise ValueError("You cannot transfer to your own account")
    if user.is_frozen:
        raise ValueError("Recipient account is frozen")
    return user


@api_v1_bp.route("/transfers/resolve-qr", methods=["POST"])
@_require_api_login
def resolve_transfer_qr():
    raw = str(_body().get("qr_data") or "").strip()
    if not raw:
        return _fail("QR data is required", 400, "missing_qr")
    try:
        target = parse_target(raw)
    except LedgerError as exc:
        return _fail(str(exc), 400, "invalid_qr")
    return _ok({"recipient": target.summary()})


@api_v1_bp.route("/transfers", methods=["POST"])
@_require_api_login
@rate_limit("api_transfer", limit=30, window_seconds=60)
def create_transfer():
    payload = _body()
    try:
        amount = _number(payload.get("amount"), "amount")
        recipient = _resolve_bank_recipient(payload)
    except (ValueError, LedgerError) as exc:
        return _fail(str(exc), 400, "transfer_rejected")
    description = str(payload.get("description") or f"Transfer to {recipient.username}").strip()[:200]
    idempotency_key = _idempotency_key() or f"api-transfer:{uuid.uuid4().hex}"
    try:
        with db.atomic() as data:
            result = ledger_transfer(
                data, current_user.id, recipient.id, amount,
                f"Transfer to {recipient.username}: {description}",
                idempotency_key=f"api:{current_user.id}:{idempotency_key}",
                payment_method="api")
        current_user.balance = result["sender_balance"]
        audit("api_transfer", amount=amount, recipient=recipient.id,
              idempotency_key=idempotency_key)
        return _ok({"transfer": result, "recipient": _user_payload(recipient),
                    "new_balance": round(float(result["sender_balance"]), 2),
                    "idempotency_key": idempotency_key}, 201)
    except LedgerError as exc:
        return _fail(str(exc), 409, "transfer_failed")


@api_v1_bp.route("/transfers/receipt/<int:transaction_id>", methods=["GET"])
@_require_api_login
def transfer_receipt(transaction_id: int):
    tx = db.find_one("transactions", {"id": transaction_id})
    if not tx:
        return _fail("Receipt not found", 404, "receipt_not_found")
    if tx.get("user_id") != current_user.id and not current_user.is_admin:
        return _fail("You cannot view this receipt", 403, "forbidden")
    return _ok(_transaction_payload(tx, include_user=current_user.is_admin))


@api_v1_bp.route("/payments/resolve-qr", methods=["POST"])
@_require_api_login
def resolve_payment_qr():
    raw = str(_body().get("qr_data") or _body().get("recipient") or "").strip()
    if not raw:
        return _fail("QR data is required", 400, "missing_qr")
    try:
        target = parse_target(raw)
    except LedgerError as exc:
        return _fail(str(exc), 400, "invalid_qr")
    return _ok({"recipient": target.summary()})


@api_v1_bp.route("/payments/qr", methods=["POST"])
@_require_api_login
@rate_limit("api_qr_payment", limit=30, window_seconds=60)
def create_qr_payment():
    payload = _body()
    raw = str(payload.get("qr_data") or payload.get("recipient") or "").strip()
    if not raw:
        return _fail("QR data is required", 400, "missing_qr")
    try:
        amount = _number(payload.get("amount"), "amount")
        target = parse_target(raw)
    except (ValueError, LedgerError) as exc:
        return _fail(str(exc), 400, "payment_rejected")
    source_type = str(payload.get("source_type") or "balance").strip().lower()
    card_number = str(payload.get("card_number") or payload.get("source_card") or "").strip()
    pin = str(payload.get("pin") or payload.get("card_pin") or "").strip()
    purpose = str(payload.get("purpose") or "QR payment").strip()[:200]
    key = _idempotency_key() or f"api-qr:{uuid.uuid4().hex}"
    try:
        with db.atomic() as data:
            charged = charge_source(
                data, current_user.id, amount, f"QR payment: {purpose}",
                source_type, card_number, pin,
                idempotency_key=f"api-pay:{current_user.id}:{key}:source",
                allow_any_owner=True)
            paid = pay_target(
                data, target, amount, f"QR payment from {current_user.username}: {purpose}",
                idempotency_key=f"api-pay:{current_user.id}:{key}:target")
            user = next((item for item in data.get("users", [])
                         if item.get("id") == current_user.id), None)
            if user:
                current_user.balance = round(float(user.get("balance", 0)), 2)
        audit("api_qr_payment", amount=amount, target=target.summary(),
              idempotency_key=key)
        return _ok({"payment": {"amount": amount, "purpose": purpose,
                                "source_type": source_type,
                                "source_reference": charged.get("reference"),
                                "target_reference": paid.get("reference"),
                                "new_balance": round(float(current_user.balance), 2)},
                    "recipient": target.summary(),
                    "idempotency_key": key}, 201)
    except LedgerError as exc:
        return _fail(str(exc), 409, "payment_failed")


@api_v1_bp.route("/cards", methods=["GET"])
@_require_api_login
def cards():
    include_archived = request.args.get("include_archived") == "1"
    items = _all_cards(current_user.id, include_archived=include_archived)
    return _ok(items, meta={"total": len(items)})


@api_v1_bp.route("/cards/<card_type>/<card_number>", methods=["GET"])
@_require_api_login
def card_detail(card_type: str, card_number: str):
    card = _card_for(card_type, card_number)
    if not card:
        return _fail("Card not found", 404, "card_not_found")
    if card.user_id != current_user.id and not current_user.is_admin:
        return _fail("You cannot view this card", 403, "forbidden")
    return _ok({"card": _card_payload(card_type, card, detail=True,
                                      include_pin=request.args.get("include_pin") == "1")})


@api_v1_bp.route("/cards/requests", methods=["GET"])
@_require_api_login
def card_requests():
    return _ok([{"id": item.id, "card_type": item.card_type, "status": item.status,
                 "initial_balance": item.initial_balance,
                 "credit_limit": item.credit_limit, "daily_limit": item.daily_limit,
                 "per_transaction_limit": item.per_transaction_limit,
                 "created_at": item.created_at, "admin_notes": item.admin_notes}
                for item in CardRequest.get_user_requests(current_user.id)])


@api_v1_bp.route("/cards/request", methods=["POST"])
@_require_api_login
@rate_limit("api_card_request", limit=10, window_seconds=300)
def request_card():
    payload = _body()
    card_type = str(payload.get("card_type") or "").strip().lower()
    pin = str(payload.get("pin") or "").strip()
    if len(pin) != 4 or not pin.isdigit():
        return _fail("Choose a 4-digit card PIN", 400, "invalid_pin")
    try:
        initial_balance = _number(payload.get("initial_balance") or 0,
                                  "initial balance", minimum=0)
        credit_limit = _number(payload.get("credit_limit") or 0,
                               "credit limit", minimum=0)
        daily_limit = _number(payload.get("daily_limit") or 50000,
                              "daily limit", minimum=0)
        per_transaction_limit = _number(payload.get("per_transaction_limit") or 25000,
                                        "per-transaction limit", minimum=0)
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_card_request")
    if card_type not in {"debit", "prepaid", "credit"}:
        return _fail("Choose debit, prepaid, or credit", 400, "invalid_card_type")
    if card_type == "prepaid" and initial_balance > current_user.balance:
        return _fail("Initial balance exceeds your bank balance", 400, "insufficient_balance")
    if card_type == "credit" and credit_limit <= 0:
        return _fail("Enter the credit limit you are requesting", 400, "invalid_credit_limit")
    if card_type == "debit" and (daily_limit <= 0 or per_transaction_limit <= 0):
        return _fail("Enter positive card limits", 400, "invalid_limits")
    try:
        item = CardRequest.create(current_user.id, card_type, initial_balance,
                                  credit_limit, pin=pin, daily_limit=daily_limit,
                                  per_transaction_limit=per_transaction_limit)
    except ValueError as exc:
        return _fail(str(exc), 409, "card_request_failed")
    for admin in [user for user in User.get_all() if user.is_admin]:
        Notice.create(f"New Card Request - {current_user.username}",
                      f"{current_user.username} requested a {card_type.title()} card. "
                      f"Request ID: {item.id}", admin.id, current_user.id)
    audit("api_card_requested", target=item.id, card_type=card_type)
    return _ok({"request": {"id": item.id, "card_type": item.card_type,
                            "status": item.status, "created_at": item.created_at}}, 201)


@api_v1_bp.route("/cards/<card_type>/<card_number>/status", methods=["POST"])
@_require_api_login
def card_status_action(card_type: str, card_number: str):
    card = _card_for(card_type, card_number)
    if not card:
        return _fail("Card not found", 404, "card_not_found")
    if card.user_id != current_user.id and not current_user.is_admin:
        return _fail("You cannot manage this card", 403, "forbidden")
    action = str(_body().get("action") or "").strip().lower()
    actions = {"lock": card.lock, "unlock": card.unlock, "activate": card.activate,
               "suspend": card.suspend, "archive": card.archive}
    if action not in actions:
        return _fail("Action must be lock, unlock, activate, suspend, or archive",
                     400, "invalid_action")
    if action == "archive" and card.user_id == current_user.id and not current_user.is_admin:
        return _fail("Contact an administrator to archive this card", 403, "admin_required")
    if not actions[action]():
        return _fail("Card action failed", 409, "card_action_failed")
    audit("api_card_status", card_type=card_type, card_number=card_number, action=action)
    return _ok({"card": _card_payload(card_type, _card_for(card_type, card_number))})


@api_v1_bp.route("/cards/<card_type>/<card_number>/pin", methods=["POST"])
@_require_api_login
@rate_limit("api_card_pin", limit=10, window_seconds=60)
def change_card_pin(card_type: str, card_number: str):
    card = _card_for(card_type, card_number)
    if not card:
        return _fail("Card not found", 404, "card_not_found")
    if card.user_id != current_user.id and not current_user.is_admin:
        return _fail("You cannot manage this card", 403, "forbidden")
    payload = _body()
    current_pin = str(payload.get("current_pin") or "").strip()
    new_pin = str(payload.get("new_pin") or "").strip()
    if len(new_pin) != 4 or not new_pin.isdigit():
        return _fail("New PIN must be exactly 4 digits", 400, "invalid_pin")
    if not current_user.is_admin and not card.verify_pin(current_pin):
        return _fail("Current PIN is incorrect", 403, "invalid_current_pin")
    if not card.update_details(pin=new_pin):
        return _fail("Could not update the PIN", 409, "pin_update_failed")
    audit("api_card_pin_changed", card_type=card_type, card_number=card_number)
    return _ok({"message": "Card PIN updated"})


@api_v1_bp.route("/cards/<card_type>/<card_number>/load", methods=["POST"])
@_require_api_login
@rate_limit("api_card_load", limit=20, window_seconds=60)
def load_prepaid_card(card_type: str, card_number: str):
    if card_type != "prepaid":
        return _fail("Only prepaid cards can be loaded", 400, "unsupported_card")
    try:
        amount = _number(_body().get("amount"), "amount")
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_amount")
    with db.atomic() as data:
        user = next((item for item in data.get("users", [])
                     if item.get("id") == current_user.id), None)
        card = next((item for item in data.get("prepaid_cards", [])
                     if str(item.get("card_number")) == card_number), None)
        if not user or user.get("is_frozen"):
            return _fail("Account unavailable", 403, "account_unavailable")
        if not card or card.get("user_id") != current_user.id or not card.get("is_active", True):
            return _fail("Invalid prepaid card", 404, "card_not_found")
        balance = float(user.get("balance", 0) or 0)
        card_balance = float(card.get("balance", 0) or 0)
        if balance < amount:
            return _fail("Insufficient bank balance", 409, "insufficient_balance")
        user["balance"] = round(balance - amount, 2)
        card["balance"] = round(card_balance + amount, 2)
        _append_transaction(data, user["id"], "debit", amount, user["balance"],
                            f"Load balance to prepaid card {card_number}")
        _append_card_ledger(data, user["id"], card_number, "prepaid", amount, "credit",
                            "Balance loaded from bank account")
        current_user.balance = user["balance"]
    audit("api_prepaid_load", card_number=card_number, amount=amount)
    return _ok({"amount": amount, "card_balance": card["balance"],
                "bank_balance": current_user.balance})


@api_v1_bp.route("/cards/<card_type>/<card_number>/withdraw", methods=["POST"])
@_require_api_login
@rate_limit("api_card_withdraw", limit=20, window_seconds=60)
def withdraw_prepaid_card(card_type: str, card_number: str):
    if card_type != "prepaid":
        return _fail("Only prepaid cards can be withdrawn from", 400, "unsupported_card")
    try:
        amount = _number(_body().get("amount"), "amount")
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_amount")
    with db.atomic() as data:
        user = next((item for item in data.get("users", [])
                     if item.get("id") == current_user.id), None)
        card = next((item for item in data.get("prepaid_cards", [])
                     if str(item.get("card_number")) == card_number), None)
        if not user or user.get("is_frozen"):
            return _fail("Account unavailable", 403, "account_unavailable")
        if not card or card.get("user_id") != current_user.id or not card.get("is_active", True):
            return _fail("Invalid prepaid card", 404, "card_not_found")
        card_balance = float(card.get("balance", 0) or 0)
        if card_balance < amount:
            return _fail("Insufficient card balance", 409, "insufficient_balance")
        card["balance"] = round(card_balance - amount, 2)
        user["balance"] = round(float(user.get("balance", 0) or 0) + amount, 2)
        _append_transaction(data, user["id"], "credit", amount, user["balance"],
                            f"Withdraw from prepaid card {card_number}")
        _append_card_ledger(data, user["id"], card_number, "prepaid", amount, "debit",
                            "Withdrawal to bank account")
        current_user.balance = user["balance"]
    audit("api_prepaid_withdraw", card_number=card_number, amount=amount)
    return _ok({"amount": amount, "card_balance": card["balance"],
                "bank_balance": current_user.balance})


@api_v1_bp.route("/cards/pay-credit", methods=["POST"])
@_require_api_login
@rate_limit("api_credit_payment", limit=20, window_seconds=60)
def pay_credit():
    payload = _body()
    card_number = str(payload.get("card_number") or "").strip()
    try:
        amount = _number(payload.get("amount"), "amount")
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_amount")
    key = _idempotency_key() or f"api-credit:{uuid.uuid4().hex}"
    try:
        with db.atomic() as data:
            result = pay_credit_card(
                data, current_user.id, card_number, amount,
                f"Credit card bill payment ({card_number[-4:]})",
                idempotency_key=f"api:{current_user.id}:{key}")
            user = next((item for item in data.get("users", [])
                         if item.get("id") == current_user.id), None)
            if user:
                current_user.balance = round(float(user.get("balance", 0)), 2)
        audit("api_credit_payment", card_number=card_number, amount=amount)
        return _ok({"payment": result, "new_balance": current_user.balance}, 201)
    except LedgerError as exc:
        return _fail(str(exc), 409, "credit_payment_failed")


@api_v1_bp.route("/cards/transfer", methods=["POST"])
@_require_api_login
@rate_limit("api_card_transfer", limit=20, window_seconds=60)
def card_transfer():
    payload = _body()
    sender_card = str(payload.get("sender_card") or "").strip()
    receiver_card = str(payload.get("receiver_card") or "").strip()
    pin = str(payload.get("pin") or payload.get("card_pin") or "").strip()
    try:
        amount = _number(payload.get("amount"), "amount")
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_amount")
    sender_type, sender = find_card_by_number(sender_card)
    receiver_type, receiver = find_card_by_number(receiver_card)
    if not sender or not receiver:
        return _fail("Sender or receiver card not found", 404, "card_not_found")
    if sender_card == receiver_card:
        return _fail("Sender and receiver cards must differ", 400, "same_card")
    if len(pin) != 4 or not pin.isdigit():
        return _fail("Enter the sender card's 4-digit PIN", 400, "invalid_pin")
    key = _idempotency_key() or f"api-card-transfer:{uuid.uuid4().hex}"
    try:
        with db.atomic() as data:
            charged = charge_card(
                data, current_user.id, sender_type, sender.card_number, amount,
                f"Card transfer to {receiver_card}", pin=pin, allow_any_owner=True,
                idempotency_key=f"api-cardtransfer:{current_user.id}:{key}:out")
            paid = pay_to_card(
                data, receiver_type, receiver.card_number, amount,
                f"Card transfer from {sender_card}",
                idempotency_key=f"api-cardtransfer:{current_user.id}:{key}:in")
            user = next((item for item in data.get("users", [])
                         if item.get("id") == current_user.id), None)
            if user:
                current_user.balance = round(float(user.get("balance", 0)), 2)
        audit("api_card_transfer", sender=sender_card, receiver=receiver_card,
              amount=amount)
        return _ok({"transfer": {"amount": amount,
                                 "source_reference": charged.get("reference"),
                                 "target_reference": paid.get("reference")}}, 201)
    except LedgerError as exc:
        return _fail(str(exc), 409, "card_transfer_failed")


@api_v1_bp.route("/cards/<card_type>/<card_number>/pdf", methods=["GET"])
@_require_api_login
def card_pdf(card_type: str, card_number: str):
    from utils.card_pdf import generate_card_pdf
    card = _card_for(card_type, card_number)
    if not card:
        return _fail("Card not found", 404, "card_not_found")
    if card.user_id != current_user.id and not current_user.is_admin:
        return _fail("You cannot download this card", 403, "forbidden")
    include_pin = request.args.get("include_pin") == "1"
    handle = tempfile.NamedTemporaryFile(prefix="cfb-api-card-", suffix=".pdf", delete=False)
    path = handle.name
    handle.close()
    try:
        generate_card_pdf(card, card_type, path, include_pin=include_pin)
        if not os.path.exists(path) or os.path.getsize(path) < 100:
            raise ValueError("Generated card PDF is empty")

        @after_this_request
        def _cleanup(response):
            try:
                os.unlink(path)
            except OSError:
                pass
            return response

        response = send_file(path, mimetype="application/pdf", as_attachment=True,
                             download_name=f"cfb-{card_type}-card-{card_number[-4:]}.pdf",
                             max_age=0, conditional=False, etag=False)
        response.headers["Cache-Control"] = "no-store"
        return response
    except Exception:
        current_app.logger.exception("API card PDF failed")
        try:
            os.unlink(path)
        except OSError:
            pass
        return _fail("Could not generate card PDF", 500, "pdf_generation_failed")


@api_v1_bp.route("/notices", methods=["GET"])
@_require_api_login
def notices():
    items = sorted(Notice.get_user_notices(current_user.id),
                   key=lambda item: item.created_at, reverse=True)
    return _ok([_notice_payload(item) for item in items],
               meta={"unread": sum(1 for item in items if not item.is_read)})


@api_v1_bp.route("/notices/<int:notice_id>/read", methods=["POST"])
@_require_api_login
def mark_notice_read(notice_id: int):
    notice = next((item for item in Notice.get_user_notices(current_user.id)
                   if item.id == notice_id), None)
    if not notice:
        return _fail("Notice not found", 404, "notice_not_found")
    notice.mark_as_read()
    return _ok({"notice": _notice_payload(notice)})


@api_v1_bp.route("/messages/conversations", methods=["GET"])
@_require_api_login
def conversations():
    items = []
    for entry in ChatMessage.get_user_conversations(current_user.id):
        other = entry.get("user")
        last = entry.get("last_message")
        items.append({"user": _user_payload(other) if other else None,
                      "last_message": _message_payload(last) if last else None,
                      "unread_count": entry.get("unread_count", 0),
                      "created_at": entry.get("created_at")})
    return _ok(items)


@api_v1_bp.route("/messages/<int:user_id>", methods=["GET", "POST"])
@_require_api_login
def messages(user_id: int):
    other = User.get_by_id(user_id)
    if not other:
        return _fail("User not found", 404, "user_not_found")
    if request.method == "POST":
        content = str(_body().get("content") or "").strip()
        if not content:
            return _fail("Message cannot be empty", 400, "empty_message")
        if len(content) > 2000:
            return _fail("Message is too long", 400, "message_too_long")
        message = ChatMessage.create(current_user.id, user_id, content)
        return _ok({"message": _message_payload(message)}, 201)
    items = ChatMessage.get_conversation(current_user.id, user_id)
    for message in items:
        if message.sender_id == user_id and not message.is_read:
            message.mark_as_read()
    return _ok({"other_user": _user_payload(other),
                "messages": [_message_payload(message) for message in items]})


@api_v1_bp.route("/reports", methods=["GET", "POST"])
@_require_api_login
def reports():
    if request.method == "POST":
        payload = _body()
        subject = str(payload.get("subject") or "").strip()
        message = str(payload.get("message") or "").strip()
        if not subject or not message:
            return _fail("Subject and message are required", 400, "missing_fields")
        report = Report.create(current_user.id, subject[:200], message[:4000])
        return _ok({"report": {"id": report.id, "subject": report.subject,
                               "status": report.status,
                               "created_at": report.created_at}}, 201)
    return _ok([{"id": item.id, "subject": item.subject, "message": item.message,
                 "status": item.status, "admin_reply": item.admin_reply,
                 "created_at": item.created_at, "replied_at": item.replied_at}
                for item in Report.get_user_reports(current_user.id)])


@api_v1_bp.route("/leaderboard", methods=["GET"])
@_require_api_login
def leaderboard():
    users = sorted(User.get_all(), key=lambda user: float(user.balance or 0),
                   reverse=True)[:25]
    return _ok([{"rank": index + 1, "username": user.username,
                 "balance": round(float(user.balance or 0), 2)}
                for index, user in enumerate(users)])


def _token_api_payload(token: APIToken, include_secret: bool = False) -> dict:
    payload = {
        "id": token.id, "label": token.label, "merchant_name": token.merchant_name,
        "app_name": token.app_name, "environment": token.environment,
        "token": token.token if include_secret else token.masked_token,
        "token_prefix": token.token_prefix, "created_at": token.created_at,
        "expires_at": token.expires_at, "last_used_at": token.last_used_at,
        "is_active": token.is_active, "request_count": token.request_count,
        "success_count": token.success_count, "failure_count": token.failure_count,
        "last_error": token.last_error, "webhook_url": token.webhook_url,
        "callback_url": token.callback_url,
    }
    if include_secret:
        payload["webhook_secret"] = token.webhook_secret
    return payload


@api_v1_bp.route("/developer/overview", methods=["GET"])
@_require_api_login
def developer_overview():
    from models import PaymentRequest
    tokens = APIToken.get_all_by_user(current_user.id, include_revoked=True)
    payments = PaymentRequest.get_by_merchant(current_user.id)
    stats = {
        "requests": sum(t.request_count for t in tokens),
        "successful_requests": sum(t.success_count for t in tokens),
        "failed_requests": sum(t.failure_count for t in tokens),
        "successful_payments": sum(1 for p in payments if p.status == "paid"),
        "pending_payments": sum(1 for p in payments if p.status == "pending"),
        "failed_payments": sum(1 for p in payments if p.status in {"failed", "cancelled", "expired"}),
        "revenue": round(sum(p.amount for p in payments if p.status == "paid"), 2),
    }
    return _ok({"stats": stats, "tokens": [_token_api_payload(t) for t in tokens],
                "upi_id": f"{current_user.id}@cfb"})


@api_v1_bp.route("/developer/tokens", methods=["GET", "POST"])
@_require_api_login
def developer_tokens():
    if request.method == "POST":
        payload = _body()
        label = str(payload.get("label") or "Android key").strip()[:80]
        merchant_name = str(payload.get("merchant_name") or "").strip()[:120]
        app_name = str(payload.get("app_name") or "").strip()[:120]
        environment = str(payload.get("environment") or "production").strip().lower()
        expires_at = None
        if payload.get("expires_days"):
            try:
                from datetime import datetime, timedelta
                days = max(1, min(int(payload["expires_days"]), 3650))
                expires_at = (datetime.utcnow() + timedelta(days=days)).isoformat()
            except (TypeError, ValueError):
                expires_at = None
        token = APIToken.create(current_user.id, label=label,
                                merchant_name=merchant_name,
                                environment=environment, app_name=app_name,
                                expires_at=expires_at)
        audit("api_token_created", target=token.id, label=label)
        return _ok({"token": _token_api_payload(token, include_secret=True)}, 201)
    include_revoked = request.args.get("include_revoked") in {"1", "true", "yes"}
    return _ok([_token_api_payload(t) for t in
                APIToken.get_all_by_user(current_user.id, include_revoked=include_revoked)])


@api_v1_bp.route("/developer/tokens/<int:token_id>", methods=["DELETE"])
@_require_api_login
def revoke_developer_token(token_id: int):
    token = APIToken.get_by_id(token_id)
    if not token or token.user_id != current_user.id:
        return _fail("Token not found", 404, "token_not_found")
    token.revoke()
    audit("api_token_revoked", target=token.id)
    return _ok({"revoked": True, "id": token.id})


@api_v1_bp.route("/developer/tokens/<int:token_id>/regenerate", methods=["POST"])
@_require_api_login
def regenerate_developer_token(token_id: int):
    token = APIToken.get_by_id(token_id)
    if not token or token.user_id != current_user.id:
        return _fail("Token not found", 404, "token_not_found")
    plain = token.regenerate()
    audit("api_token_regenerated", target=token.id)
    return _ok({"token": _token_api_payload(token, include_secret=True),
                "secret": plain})


@api_v1_bp.route("/developer/tokens/<int:token_id>/webhook", methods=["POST"])
@_require_api_login
def configure_developer_webhook(token_id: int):
    from utils.webhooks import validate_webhook_url
    from utils.security import safe_external_url
    token = APIToken.get_by_id(token_id)
    if not token or token.user_id != current_user.id:
        return _fail("Token not found", 404, "token_not_found")
    payload = _body()
    webhook_url = str(payload.get("webhook_url") or "").strip()
    callback_url = str(payload.get("callback_url") or "").strip()
    if webhook_url and not validate_webhook_url(webhook_url):
        return _fail("webhook_url must be a public http(s) URL", 400, "invalid_webhook")
    if callback_url and not safe_external_url(callback_url):
        return _fail("callback_url must be an absolute http(s) URL", 400, "invalid_callback")
    generated_secret = None
    with db.atomic() as data:
        row = next((t for t in data.get("api_tokens", []) if t.get("id") == token.id), None)
        if row is not None:
            row["webhook_url"] = webhook_url
            row["callback_url"] = callback_url
            if not row.get("webhook_secret"):
                import secrets
                row["webhook_secret"] = secrets.token_urlsafe(32)
                generated_secret = row["webhook_secret"]
    audit("api_webhook_updated", target=token.id)
    result = {"token": _token_api_payload(APIToken.get_by_id(token.id))}
    if generated_secret:
        result["webhook_secret"] = generated_secret
    return _ok(result)


@api_v1_bp.route("/developer/docs", methods=["GET"])
@_require_api_login
def developer_docs():
    base = _absolute("")
    return _ok({
        "title": "CFB Developer Payment API", "base_url": base,
        "authentication": "X-API-Key header, token query parameter, or token form field",
        "payment_methods": ["balance", "debit_card", "credit_card", "prepaid_card", "qr", "upi"],
        "endpoints": [
            {"method": "POST", "path": "/api/pay/initiate", "description": "Create a payment request",
             "parameters": ["token", "requiredamount", "session_key", "final_url", "idempotency_key",
                            "description", "callback_url", "webhook_url", "expires_in", "metadata"]},
            {"method": "GET", "path": "/api/pay/verify", "description": "Verify a payment by session_key, txn, or ref"},
            {"method": "GET", "path": "/api/pay/status", "description": "Alias of verify"},
            {"method": "POST", "path": "/api/pay/cancel", "description": "Cancel a pending payment"},
            {"method": "POST", "path": "/api/pay/refund", "description": "Refund a paid payment"},
            {"method": "GET", "path": "/api/pay/docs", "description": "Machine-readable endpoint index"},
        ],
        "webhooks": {"events": ["payment.paid", "payment.cancelled", "payment.refunded"],
                     "signature_header": "X-CFB-Signature",
                     "algorithm": "HMAC-SHA256 of raw JSON body"},
        "error_codes": ["missing_parameters", "invalid_amount", "invalid_redirect",
                        "invalid_token", "forbidden", "not_found", "idempotency_conflict",
                        "not_pending", "refund_failed"],
    })


@api_v1_bp.route("/developer/payments", methods=["GET"])
@_require_api_login
def developer_payments():
    from models import PaymentRequest
    items = PaymentRequest.get_by_merchant(current_user.id)
    items.sort(key=lambda item: item.created_at, reverse=True)
    return _ok([{"id": item.id, "amount": round(float(item.amount), 2),
                 "status": item.status, "txn_code": item.txn_code,
                 "session_key": item.session_key, "merchant_name": item.merchant_name,
                 "description": item.description, "created_at": item.created_at,
                 "paid_at": item.paid_at, "expires_at": item.expires_at,
                 "payment_method": item.payment_method,
                 "refund_amount": item.refund_amount,
                 "payment_url": _absolute(f"pay?q={item.txn_code}")
                 if item.status == "pending" else None} for item in items])


@api_v1_bp.route("/developer/payments/<txn>/cancel", methods=["POST"])
@_require_api_login
def cancel_developer_payment(txn: str):
    from models import PaymentRequest
    payment = PaymentRequest.get_by_txn(txn)
    if not payment or payment.merchant_user_id != current_user.id:
        return _fail("Payment not found", 404, "not_found")
    if not payment.mark_status("cancelled"):
        return _fail("Only pending payments can be cancelled", 409, "not_pending")
    from routes.payment_api import _notify_payment
    _notify_payment(payment, "payment.cancelled")
    audit("api_payment_cancelled", target=payment.id)
    return _ok({"cancelled": True, "txn": txn})


def _admin_summary_payload() -> dict:
    users = User.get_all()
    transactions = db.find_all("transactions")
    hidden = db.find_all("hidden_money_audit")
    return {
        "users": len(users),
        "active_users": sum(1 for user in users if user.can_login),
        "frozen_users": sum(1 for user in users if user.is_frozen),
        "total_balance": round(sum(float(user.balance or 0) for user in users), 2),
        "transactions": len(transactions),
        "transaction_volume": round(sum(float(tx.get("amount", 0) or 0)
                                        for tx in transactions), 2),
        "pending_card_requests": len(CardRequest.get_pending()),
        "pending_loan_applications": len(LoanApplication.get_pending()),
        "pending_reports": len([item for item in Report.get_all()
                                if item.status == "pending"]),
        "hidden_money_entries": len(hidden),
        "hidden_money_total": round(sum(float(item.get("amount", 0) or 0)
                                        for item in hidden), 2),
    }


@api_v1_bp.route("/admin/summary", methods=["GET"])
@_require_api_admin
def admin_summary():
    return _ok(_admin_summary_payload())


@api_v1_bp.route("/admin/users", methods=["GET"])
@_require_api_admin
def admin_users():
    query = (request.args.get("q") or "").strip().lower()
    status = (request.args.get("status") or "").strip().lower()
    users = User.get_all()
    if query:
        users = [user for user in users
                 if query in user.username.lower() or query in user.email.lower()
                 or query in str(user.account_number)]
    if status:
        users = [user for user in users if user.account_status == status]
    users.sort(key=lambda user: user.id)
    page, per_page = _page_args()
    items, meta = _paginated(users, page, per_page)
    return _ok([_user_payload(user, private=True) for user in items], meta=meta)


@api_v1_bp.route("/admin/users/<int:user_id>", methods=["GET", "PATCH", "DELETE"])
@_require_api_admin
def admin_user_detail(user_id: int):
    user = User.get_by_id(user_id)
    if not user:
        return _fail("User not found", 404, "user_not_found")
    if request.method == "GET":
        return _ok({"user": _user_payload(user, private=True),
                    "cards": _all_cards(user.id, include_archived=True)})
    if request.method == "DELETE":
        if user_id == current_user.id:
            return _fail("You cannot delete your own account", 400, "self_delete")
        admins = [item for item in User.get_all() if item.is_admin]
        if user.is_admin and len(admins) <= 1:
            return _fail("Cannot delete the last administrator", 400, "last_admin")
        collections = {
            "transactions": "user_id", "piggy_banks": "user_id", "budgets": "user_id",
            "cart_items": "user_id", "notices": "recipient_id", "chat_messages": "sender_id",
            "debit_cards": "user_id", "prepaid_cards": "user_id", "credit_cards": "user_id",
            "card_requests": "user_id", "autopay_schedules": "user_id",
            "employment_contracts": "employee_id", "job_applications": "applicant_id",
            "movie_bookings": "user_id", "share_holdings": "user_id",
            "sell_orders": "seller_id", "loans": "user_id",
            "loan_applications": "user_id", "course_enrollments": "user_id",
            "user_tickets": "user_id", "vouchers": "created_by",
            "reports": "user_id", "products": "seller_id",
            "payment_requests": "merchant_user_id", "api_tokens": "user_id",
            "password_reset_tokens": "user_id", "game_saves": "user_id",
            "game_resets": "user_id", "orders": "buyer_id",
            "game_results": "user_id", "api_request_log": "user_id",
            "game_reward_claims": "user_id",
        }
        with db.atomic() as data:
            data["users"] = [item for item in data.get("users", [])
                             if item.get("id") != user_id]
            for collection, field in collections.items():
                if collection in data:
                    data[collection] = [item for item in data[collection]
                                        if item.get(field) != user_id]
            if "chat_messages" in data:
                data["chat_messages"] = [item for item in data["chat_messages"]
                                         if item.get("receiver_id") != user_id]
            if "orders" in data:
                data["orders"] = [item for item in data["orders"]
                                  if item.get("seller_id") != user_id]
            booking_ids = {b.get("id") for b in data.get("movie_bookings", [])
                           if b.get("user_id") == user_id}
            for seat in data.get("movie_seats", []):
                if seat.get("booking_id") in booking_ids:
                    seat["status"] = "available"
                    seat["booking_id"] = None
            data["autopay_schedules"] = [
                item for item in data.get("autopay_schedules", [])
                if not (item.get("recipient_type") == "user"
                        and item.get("recipient_id") == user_id)]
            owned_companies = {c.get("id") for c in data.get("companies", [])
                               if c.get("owner_id") == user_id}
            if owned_companies:
                data["companies"] = [c for c in data.get("companies", [])
                                     if c.get("id") not in owned_companies]
                for collection in ("share_holdings", "sell_orders", "company_jobs",
                                   "job_applications", "employment_contracts",
                                   "salary_payments", "company_transactions"):
                    if collection in data:
                        data[collection] = [item for item in data[collection]
                                            if item.get("company_id") not in owned_companies]
        audit("api_admin_user_deleted", target=user_id, username=user.username)
        return _ok({"deleted": True, "user_id": user_id})
    payload = _body()
    username = str(payload.get("username") or "").strip()
    email = str(payload.get("email") or "").strip().lower()
    if username and not USERNAME_RE.match(username):
        return _fail("Invalid username", 400, "invalid_username")
    if email and not EMAIL_RE.match(email):
        return _fail("Invalid email address", 400, "invalid_email")
    if email and User.get_by_email(email) and User.get_by_email(email).id != user_id:
        return _fail("Email already used", 409, "email_taken")
    if username and User.get_by_username(username) and User.get_by_username(username).id != user_id:
        return _fail("Username already used", 409, "username_taken")
    updates = {}
    for key in ("username", "email", "dob", "phone", "address", "account_type",
                "account_category"):
        if key in payload:
            updates[key] = str(payload.get(key) or "").strip()
    if "permissions" in payload and isinstance(payload["permissions"], list):
        updates["permissions"] = [str(item)[:80] for item in payload["permissions"]]
    if "is_admin" in payload:
        if user_id == current_user.id and not payload["is_admin"]:
            return _fail("You cannot remove your own administrator role", 400, "self_demotion")
        updates["is_admin"] = bool(payload["is_admin"])
    if "is_frozen" in payload:
        if user_id == current_user.id and payload["is_frozen"]:
            return _fail("You cannot freeze your own account", 400, "self_freeze")
        updates["is_frozen"] = bool(payload["is_frozen"])
        updates["account_status"] = "frozen" if payload["is_frozen"] else "active"
    if updates:
        db.update_one("users", {"id": user_id}, updates)
        audit("api_admin_user_updated", target=user_id)
    return _ok({"user": _user_payload(User.get_by_id(user_id), private=True)})


@api_v1_bp.route("/admin/users/<int:user_id>/freeze", methods=["POST"])
@_require_api_admin
def admin_freeze_user(user_id: int):
    if user_id == current_user.id:
        return _fail("You cannot freeze your own account", 400, "self_freeze")
    user = User.get_by_id(user_id)
    if not user:
        return _fail("User not found", 404, "user_not_found")
    new_state = not user.is_frozen
    db.update_one("users", {"id": user_id},
                  {"is_frozen": new_state,
                   "account_status": "frozen" if new_state else "active"})
    audit("api_admin_freeze", target=user_id, frozen=new_state)
    return _ok({"user": _user_payload(User.get_by_id(user_id), private=True)})


@api_v1_bp.route("/admin/users/<int:user_id>/deposit", methods=["POST"])
@_require_api_admin
def admin_deposit(user_id: int):
    try:
        amount = _number(_body().get("amount"), "amount")
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_amount")
    user = User.get_by_id(user_id)
    if not user:
        return _fail("User not found", 404, "user_not_found")
    key = _idempotency_key() or f"api-admin-deposit:{uuid.uuid4().hex}"
    if not user.update_balance(
            amount, "Administrator deposit",
            idempotency_key=f"api-admin-deposit:{current_user.id}:{user_id}:{key}"):
        return _fail("Deposit failed", 409, "deposit_failed")
    audit("api_admin_deposit", target=user_id, amount=amount, idempotency_key=key)
    return _ok({"user": _user_payload(User.get_by_id(user_id), private=True),
                "idempotency_key": key})


@api_v1_bp.route("/admin/users/<int:user_id>/withdraw", methods=["POST"])
@_require_api_admin
def admin_withdraw(user_id: int):
    try:
        amount = _number(_body().get("amount"), "amount")
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_amount")
    user = User.get_by_id(user_id)
    if not user:
        return _fail("User not found", 404, "user_not_found")
    key = _idempotency_key() or f"api-admin-withdraw:{uuid.uuid4().hex}"
    if not user.update_balance(
            -amount, "Administrator withdrawal",
            idempotency_key=f"api-admin-withdraw:{current_user.id}:{user_id}:{key}"):
        return _fail("Withdrawal failed; check the balance", 409, "withdrawal_failed")
    audit("api_admin_withdraw", target=user_id, amount=amount, idempotency_key=key)
    return _ok({"user": _user_payload(User.get_by_id(user_id), private=True),
                "idempotency_key": key})


@api_v1_bp.route("/admin/users/<int:user_id>/notice", methods=["POST"])
@_require_api_admin
def admin_send_notice(user_id: int):
    payload = _body()
    title = str(payload.get("title") or "").strip()
    content = str(payload.get("content") or "").strip()
    if not title or not content:
        return _fail("Title and content are required", 400, "missing_fields")
    if not User.get_by_id(user_id):
        return _fail("User not found", 404, "user_not_found")
    notice = Notice.create(title[:200], content[:4000], user_id, current_user.id)
    audit("api_admin_notice", target=user_id, title=title)
    return _ok({"notice": _notice_payload(notice)}, 201)


@api_v1_bp.route("/admin/users/<int:user_id>/password", methods=["POST"])
@_require_api_admin
def admin_change_password(user_id: int):
    password = str(_body().get("new_password") or "")
    if len(password) < 8:
        return _fail("Password must be at least 8 characters", 400, "weak_password")
    if not User.get_by_id(user_id):
        return _fail("User not found", 404, "user_not_found")
    db.update_one("users", {"id": user_id},
                  {"password_hash": generate_password_hash(password)})
    audit("api_admin_password_changed", target=user_id)
    return _ok({"message": "Password changed"})


@api_v1_bp.route("/admin/card-requests", methods=["GET"])
@_require_api_admin
def admin_card_requests():
    return _ok([{"id": item.id, "user_id": item.user_id,
                 "card_type": item.card_type, "status": item.status,
                 "initial_balance": item.initial_balance,
                 "credit_limit": item.credit_limit, "daily_limit": item.daily_limit,
                 "per_transaction_limit": item.per_transaction_limit,
                 "created_at": item.created_at,
                 "username": (item.get_user().username if item.get_user() else None)}
                for item in CardRequest.get_all()])


@api_v1_bp.route("/admin/card-requests/<int:request_id>/<action>", methods=["POST"])
@_require_api_admin
def admin_card_request_action(request_id: int, action: str):
    item = CardRequest.get_by_id(request_id)
    if not item:
        return _fail("Card request not found", 404, "request_not_found")
    notes = str(_body().get("admin_notes") or "").strip()[:500]
    if action == "approve":
        ok = item.approve(current_user.id, notes)
    elif action == "reject":
        ok = item.reject(current_user.id, notes)
    else:
        return _fail("Action must be approve or reject", 400, "invalid_action")
    if not ok:
        return _fail("Card request action failed", 409, "card_request_action_failed")
    audit("api_admin_card_request", target=request_id, action=action)
    return _ok({"request": {"id": item.id, "status": item.status}})


@api_v1_bp.route("/admin/loans", methods=["GET"])
@_require_api_admin
def admin_loans():
    items = LoanApplication.get_all()
    items.sort(key=lambda item: item.created_at, reverse=True)
    return _ok([{"id": item.id, "user_id": item.user_id,
                 "loan_type_id": item.loan_type_id, "amount": item.amount,
                 "status": item.status, "credit_score": item.credit_score,
                 "created_at": item.created_at,
                 "username": (item.get_user().username if item.get_user() else None)}
                for item in items])


@api_v1_bp.route("/admin/loans/<int:application_id>/<action>", methods=["POST"])
@_require_api_admin
def admin_loan_action(application_id: int, action: str):
    item = LoanApplication.get_by_id(application_id)
    if not item:
        return _fail("Loan application not found", 404, "loan_not_found")
    payload = _body()
    if action == "approve":
        try:
            amount = _number(payload.get("approved_amount") or item.amount,
                             "approved amount")
        except ValueError as exc:
            return _fail(str(exc), 400, "invalid_amount")
        ok = item.approve(current_user.id, amount,
                          admin_notes=str(payload.get("admin_notes") or "").strip()[:500] or None)
    elif action == "reject":
        ok = item.reject(current_user.id,
                         str(payload.get("admin_notes") or "").strip()[:500] or None)
    else:
        return _fail("Action must be approve or reject", 400, "invalid_action")
    if not ok:
        return _fail("Loan action failed", 409, "loan_action_failed")
    audit("api_admin_loan", target=application_id, action=action)
    return _ok({"application": {"id": item.id, "status": item.status}})


@api_v1_bp.route("/admin/reset", methods=["POST"])
@_require_api_admin
def admin_reset():
    payload = _body()
    confirmation = str(payload.get("confirmation") or "").strip().upper()
    password = str(payload.get("password") or "")
    if confirmation != "RESET":
        return _fail('Type "RESET" to confirm', 400, "confirmation_required")
    if not current_user.check_password(password):
        audit("api_reset_rejected_bad_password", target=current_user.id)
        return _fail("Incorrect administrator password", 403, "invalid_password")
    backup_path = db.backup("pre-reset")
    with db.atomic() as data:
        admins = [item for item in data.get("users", []) if item.get("is_admin")]
        for admin in admins:
            admin["balance"] = 0.0
            admin["is_frozen"] = False
            admin["account_status"] = "active"
            admin["must_change_password"] = False
            admin["auto_salary_enabled"] = False
            admin["salary_amount"] = 0.0
            admin["last_salary_time"] = None
            admin["last_spin"] = None
        data.clear()
        data["users"] = admins
        data["audit_log"] = [{
            "id": 1, "action": "system_reset", "actor_id": current_user.id,
            "actor_username": current_user.username, "target": None,
            "details": {"backup": backup_path or ""},
            "ip": request.remote_addr, "timestamp": datetime.utcnow().isoformat(),
        }]
    from routes.loans import initialize_loan_types
    initialize_loan_types()
    audit("api_system_reset", backup=backup_path)
    return _ok({"reset": True, "backup": backup_path,
                "administrators_preserved": len(admins)})


@api_v1_bp.route("/admin/audit", methods=["GET"])
@_require_api_admin
def admin_audit():
    items = db.find_all("audit_log")
    items.sort(key=lambda item: item.get("timestamp", ""), reverse=True)
    page, per_page = _page_args(default_size=50, max_size=200)
    entries, meta = _paginated(items, page, per_page)
    return _ok(entries, meta=meta)


@api_v1_bp.route("/admin/diagnostics", methods=["GET"])
@_require_api_admin
def admin_diagnostics():
    data = db._read_encrypted()
    collections = {name: len(value) if isinstance(value, list) else 1
                   for name, value in data.items()}
    return _ok({"database": "ok", "collections": collections,
                "api_version": API_VERSION,
                "server_time": datetime.utcnow().isoformat()})


@api_v1_bp.route("/admin/hidden-money", methods=["GET", "POST"])
@_require_api_admin
def admin_hidden_money():
    if request.method == "POST":
        payload = _body()
        try:
            target_id = int(payload.get("user_id"))
            amount = _number(payload.get("amount"), "amount", maximum=10_000_000)
        except (TypeError, ValueError) as exc:
            return _fail(str(exc) or "Select a user and amount", 400, "invalid_input")
        target = User.get_by_id(target_id)
        if not target:
            return _fail("User not found", 404, "user_not_found")
        reason = str(payload.get("reason") or "Administrative injection").strip()[:200]
        idem = _idempotency_key()
        with db.atomic() as data:
            user = next((item for item in data.get("users", [])
                         if item.get("id") == target_id), None)
            if not user or user.get("is_frozen"):
                return _fail("Account unavailable", 409, "account_unavailable")
            cache_key = f"hidden-money:{current_user.id}:{target_id}:{idem}" if idem else None
            if cache_key:
                cached = data.setdefault("ledger_idempotency", {}).get(cache_key)
                if cached:
                    target.balance = float(user.get("balance", 0) or 0)
                    return _ok({"credited": cached.get("amount", amount),
                                "user": _user_payload(target, private=True),
                                "replayed": True}, 200)
            user["balance"] = round(float(user.get("balance", 0) or 0) + amount, 2)
            target.balance = user["balance"]
            _append_transaction(data, target.id, "credit", amount, user["balance"],
                                "Administrative account credit")
            entries = data.setdefault("hidden_money_audit", [])
            entries.append({"id": _next_id(entries), "admin_id": current_user.id,
                            "admin_username": current_user.username,
                            "target_user_id": target.id,
                            "target_username": target.username,
                            "amount": amount, "reason": reason,
                            "timestamp": datetime.utcnow().isoformat()})
            if cache_key:
                table = data.setdefault("ledger_idempotency", {})
                table[cache_key] = {"amount": amount, "balance": user["balance"]}
                if len(table) > 2000:
                    for old_key in list(table)[:500]:
                        table.pop(old_key, None)
        audit("api_hidden_money_credited", target=target.id, amount=amount, reason=reason)
        return _ok({"credited": amount,
                    "user": _user_payload(target, private=True)}, 201)
    entries = db.find_all("hidden_money_audit")
    entries.sort(key=lambda item: item.get("timestamp", ""), reverse=True)
    total = round(sum(float(item.get("amount", 0) or 0) for item in entries), 2)
    return _ok({"entries": entries[:200], "total_injected": total})


# ── marketplace, tickets, vouchers ──────────────────────────────────────────
@api_v1_bp.route("/products", methods=["GET"])
@_require_api_login
def products():
    items = Product.get_all()
    query = (request.args.get("q") or "").strip().lower()
    if query:
        items = [item for item in items if query in item.name.lower()
                 or query in (item.description or "").lower()]
    return _ok([{
        "id": item.id, "name": item.name, "description": item.description,
        "price": round(float(item.price), 2), "quantity": item.quantity,
        "category": item.category, "image_url": _absolute(f"static/{item.image_url}")
        if item.image_url else None,
        "seller_id": item.seller_id,
        "seller": (item.get_seller().username if item.get_seller() else None),
    } for item in items], meta={"total": len(items)})


@api_v1_bp.route("/products/<int:product_id>/buy", methods=["POST"])
@_require_api_login
@rate_limit("api_product_buy", limit=20, window_seconds=60)
def buy_product(product_id: int):
    payload = _body()
    try:
        quantity = max(1, int(payload.get("quantity") or 1))
    except (TypeError, ValueError):
        return _fail("Quantity must be a number", 400, "invalid_quantity")
    method = str(payload.get("payment_method") or "balance").strip().lower()
    ok, total, message = Product.purchase(
        product_id, current_user.id, quantity, method,
        str(payload.get("card_number") or "").strip() or None,
        str(payload.get("card_pin") or "").strip() or None,
    )
    if not ok:
        return _fail(message, 409, "purchase_failed")
    fresh = _fresh_user()
    return _ok({"purchase": {"product_id": product_id, "quantity": quantity,
                             "total": round(total, 2), "message": message,
                             "new_balance": fresh.balance}}, 201)


@api_v1_bp.route("/tickets", methods=["GET"])
@_require_api_login
def tickets():
    return _ok([{"id": item.id, "name": item.name, "description": item.description,
                 "price": round(float(item.price), 2)} for item in Ticket.get_all()])


@api_v1_bp.route("/tickets/<int:ticket_id>/buy", methods=["POST"])
@_require_api_login
@rate_limit("api_ticket_buy", limit=20, window_seconds=60)
def buy_ticket(ticket_id: int):
    ticket = Ticket.get_by_id(ticket_id)
    if not ticket or not ticket.is_active:
        return _fail("Ticket not found", 404, "ticket_not_found")
    price = float(ticket.price)
    if not math.isfinite(price) or price <= 0:
        return _fail("Ticket price is invalid", 409, "invalid_ticket_price")
    payload = _body()
    attendee_name = str(payload.get("attendee_name") or "").strip()[:120]
    attendee_details = str(payload.get("attendee_details") or "").strip()[:500]
    with db.atomic() as data:
        buyer = next((item for item in data.get("users", [])
                      if item.get("id") == current_user.id), None)
        if not buyer or buyer.get("is_frozen") or float(buyer.get("balance", 0)) < price:
            return _fail("Insufficient balance", 409, "insufficient_balance")
        buyer["balance"] = round(float(buyer.get("balance", 0)) - price, 2)
        _append_transaction(data, buyer["id"], "debit", price, buyer["balance"],
                            f"Ticket purchase: {ticket.name}")
        admins = [item for item in data.get("users", []) if item.get("is_admin")]
        if admins and price > 0:
            share = round(price / len(admins), 2)
            for admin in admins:
                admin["balance"] = round(float(admin.get("balance", 0)) + share, 2)
                _append_transaction(data, admin["id"], "credit", share, admin["balance"],
                                    f"Ticket revenue share: {ticket.name}")
        entries = data.setdefault("user_tickets", [])
        record = {
            "id": _next_id(entries), "user_id": buyer["id"], "ticket_id": ticket.id,
            "ticket_code": UserTicket.generate_ticket_code(),
            "purchase_date": datetime.utcnow().isoformat(), "is_used": False,
            "attendee_name": attendee_name, "attendee_details": attendee_details,
        }
        entries.append(record)
        current_user.balance = buyer["balance"]
    audit("api_ticket_purchased", target=ticket.id, amount=price)
    return _ok({"ticket": record, "new_balance": current_user.balance}, 201)


@api_v1_bp.route("/tickets/my", methods=["GET"])
@_require_api_login
def my_tickets():
    return _ok([{
        "id": item.id, "ticket_id": item.ticket_id, "ticket_code": item.ticket_code,
        "purchase_date": item.purchase_date, "is_used": item.is_used,
        "attendee_name": item.attendee_name,
    } for item in UserTicket.get_user_tickets(current_user.id)])


@api_v1_bp.route("/vouchers/my", methods=["GET"])
@_require_api_login
def my_vouchers():
    return _ok([{
        "id": item.id, "code": item.code, "amount": round(float(item.amount), 2),
        "created_at": item.created_at, "expires_at": item.expires_at,
        "is_redeemed": item.is_redeemed, "redeemed_at": item.redeemed_at,
    } for item in Voucher.get_user_vouchers(current_user.id)])


@api_v1_bp.route("/vouchers/create", methods=["POST"])
@_require_api_login
@rate_limit("api_voucher_create", limit=20, window_seconds=60)
def create_voucher():
    payload = _body()
    try:
        amount = _number(payload.get("amount"), "amount")
        days = max(1, int(payload.get("expires_days") or 30))
    except (TypeError, ValueError):
        return _fail("Enter a valid amount and expiry", 400, "invalid_voucher")
    expires = (datetime.utcnow() + __import__("datetime").timedelta(days=days)).isoformat()
    voucher = Voucher.create_from_balance(current_user.id, amount, expires)
    if not voucher:
        return _fail("Insufficient balance", 409, "insufficient_balance")
    return _ok({"voucher": {"id": voucher.id, "code": voucher.code,
                            "amount": voucher.amount, "expires_at": voucher.expires_at}}, 201)


@api_v1_bp.route("/vouchers/redeem", methods=["POST"])
@_require_api_login
def redeem_voucher():
    code = str(_body().get("code") or "").strip().upper()
    voucher = Voucher.get_by_code(code) if code else None
    if not voucher:
        return _fail("Invalid voucher code", 404, "voucher_not_found")
    if voucher.is_redeemed:
        return _fail("Voucher already redeemed", 409, "voucher_redeemed")
    if not voucher.redeem(current_user.id):
        return _fail("Could not redeem voucher", 409, "voucher_redeem_failed")
    return _ok({"amount": voucher.amount, "code": voucher.code,
                "new_balance": _fresh_user().balance})


# ── loans ───────────────────────────────────────────────────────────────────
@api_v1_bp.route("/loans", methods=["GET"])
@_require_api_login
def loans():
    from routes.loans import initialize_loan_types
    initialize_loan_types()
    return _ok({
        "types": [{
            "id": item.id, "name": item.name, "description": item.description,
            "min_amount": item.min_amount, "max_amount": item.max_amount,
            "interest_rate": item.interest_rate, "term_type": item.term_type,
            "min_term_months": item.min_term_months, "max_term_months": item.max_term_months,
            "min_term_days": item.min_term_days, "max_term_days": item.max_term_days,
        } for item in LoanType.get_active()],
        "applications": [{
            "id": item.id, "loan_type_id": item.loan_type_id, "amount": item.amount,
            "status": item.status, "credit_score": item.credit_score,
            "created_at": item.created_at, "admin_notes": item.admin_notes,
        } for item in LoanApplication.get_by_user(current_user.id)],
        "loans": [{
            "id": item.id, "loan_type_id": item.loan_type_id, "amount": item.amount,
            "outstanding_balance": item.outstanding_balance, "status": item.status,
            "total_paid": item.total_paid, "next_due_date": item.next_due_date,
            "created_at": item.created_at,
        } for item in Loan.get_by_user(current_user.id)],
    })


@api_v1_bp.route("/loans/apply", methods=["POST"])
@_require_api_login
@rate_limit("api_loan_apply", limit=10, window_seconds=300)
def apply_loan():
    payload = _body()
    try:
        loan_type_id = int(payload.get("loan_type_id"))
        amount = _number(payload.get("amount"), "amount")
        monthly_income = _number(payload.get("monthly_income"), "monthly income")
    except (TypeError, ValueError):
        return _fail("Enter a valid loan type, amount and income", 400, "invalid_loan")
    loan_type = LoanType.get_by_id(loan_type_id)
    if not loan_type or not loan_type.is_active:
        return _fail("Loan type not found", 404, "loan_type_not_found")
    if amount < loan_type.min_amount or amount > loan_type.max_amount:
        return _fail(f"Amount must be between {loan_type.min_amount:.0f} and "
                     f"{loan_type.max_amount:.0f} BRAD", 400, "amount_out_of_range")
    purpose = str(payload.get("purpose") or "").strip()
    if len(purpose) < 10:
        return _fail("Provide a purpose of at least 10 characters", 400, "purpose_required")
    employment = str(payload.get("employment_status") or "").strip()
    if not employment:
        return _fail("Employment status is required", 400, "employment_required")
    term_days = None
    term_months = 1
    if loan_type.term_type == "days":
        try:
            term_days = int(payload.get("term_days"))
        except (TypeError, ValueError):
            return _fail("Term in days is required", 400, "term_required")
        if term_days < loan_type.min_term_days or term_days > loan_type.max_term_days:
            return _fail("Loan term is outside the allowed range", 400, "term_out_of_range")
        term_months = max(1, term_days // 30)
    else:
        try:
            term_months = int(payload.get("term_months"))
        except (TypeError, ValueError):
            return _fail("Term in months is required", 400, "term_required")
        if term_months < loan_type.min_term_months or term_months > loan_type.max_term_months:
            return _fail("Loan term is outside the allowed range", 400, "term_out_of_range")
    application = LoanApplication.create(
        current_user.id, loan_type_id, amount, term_months, purpose,
        monthly_income, employment, term_days=term_days)
    return _ok({"application": {
        "id": application.id, "status": application.status,
        "credit_score": application.credit_score, "created_at": application.created_at,
    }}, 201)


@api_v1_bp.route("/loans/<int:loan_id>/pay", methods=["POST"])
@_require_api_login
@rate_limit("api_loan_pay", limit=20, window_seconds=60)
def pay_loan(loan_id: int):
    loan = Loan.get_by_id(loan_id)
    if not loan or loan.user_id != current_user.id:
        return _fail("Loan not found", 404, "loan_not_found")
    if loan.status != "active":
        return _fail("Loan is not active", 409, "loan_not_active")
    try:
        amount = _number(_body().get("amount"), "amount")
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_amount")
    if amount > current_user.balance:
        return _fail("Insufficient balance", 409, "insufficient_balance")
    if not loan.make_payment(amount):
        return _fail("Loan payment failed", 409, "loan_payment_failed")
    return _ok({"loan": {"id": loan.id, "outstanding_balance": loan.outstanding_balance,
                         "status": loan.status, "total_paid": loan.total_paid},
                "new_balance": _fresh_user().balance})


# ── savings and autopay ─────────────────────────────────────────────────────
@api_v1_bp.route("/savings/piggy-banks", methods=["GET", "POST"])
@_require_api_login
def piggy_banks():
    if request.method == "POST":
        payload = _body()
        name = str(payload.get("name") or "").strip()[:80]
        try:
            target = _number(payload.get("target_amount"), "target amount")
        except ValueError as exc:
            return _fail(str(exc), 400, "invalid_target")
        if not name:
            return _fail("Name is required", 400, "name_required")
        bank = PiggyBank.create(current_user.id, name, target,
                                str(payload.get("target_date") or "").strip() or None)
        return _ok({"piggy_bank": {"id": bank.id, "name": bank.name,
                                   "target_amount": bank.target_amount,
                                   "balance": bank.balance}}, 201)
    return _ok([{
        "id": item.id, "name": item.name, "target_amount": item.target_amount,
        "balance": item.balance, "target_date": item.target_date,
        "created_at": item.created_at,
    } for item in PiggyBank.get_user_piggy_banks(current_user.id)])


@api_v1_bp.route("/savings/piggy-banks/<int:bank_id>/add", methods=["POST"])
@_require_api_login
def piggy_bank_add(bank_id: int):
    bank = next((item for item in PiggyBank.get_user_piggy_banks(current_user.id)
                 if item.id == bank_id), None)
    if not bank:
        return _fail("Piggy bank not found", 404, "piggy_bank_not_found")
    try:
        amount = _number(_body().get("amount"), "amount")
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_amount")
    if not bank.add_money(amount, "Piggy bank deposit"):
        return _fail("Deposit failed; check your balance", 409, "deposit_failed")
    return _ok({"piggy_bank": {"id": bank.id, "balance": bank.balance},
                "new_balance": _fresh_user().balance})


@api_v1_bp.route("/autopay", methods=["GET"])
@_require_api_login
def autopay_list():
    items = AutopaySchedule.get_for_user(current_user.id)
    return _ok([{
        "id": item.id, "name": item.name, "recipient_type": item.recipient_type,
        "recipient_id": item.recipient_id, "amount": item.amount,
        "interval_days": item.interval_days, "next_run": item.next_run,
        "status": item.status, "source_type": item.source_type,
    } for item in items])


@api_v1_bp.route("/autopay/<int:schedule_id>/<action>", methods=["POST"])
@_require_api_login
def autopay_action(schedule_id: int, action: str):
    schedule = AutopaySchedule.get_by_id(schedule_id)
    if not schedule or schedule.user_id != current_user.id:
        return _fail("Autopay schedule not found", 404, "autopay_not_found")
    actions = {"pause": schedule.pause, "resume": schedule.resume,
               "cancel": schedule.cancel}
    if action not in actions:
        return _fail("Action must be pause, resume, or cancel", 400, "invalid_action")
    if not actions[action]():
        return _fail("Autopay action failed", 409, "autopay_action_failed")
    return _ok({"schedule": {"id": schedule.id, "status": schedule.status}})


@api_v1_bp.route("/cards/id/<int:card_id>", methods=["GET"])
@_require_api_login
def card_detail_by_id(card_id: int):
    requested_type = (request.args.get("type") or "").strip().lower()
    models = {"debit": DebitCard, "prepaid": PrepaidCard, "credit": CreditCard}
    if requested_type and requested_type not in models:
        return _fail("Card type must be debit, prepaid, or credit", 400, "invalid_card_type")
    for card_type, model in models.items():
        if requested_type and card_type != requested_type:
            continue
        for card in model.get_user_cards(current_user.id):
            if card.id == card_id:
                return _ok({"card": _card_payload(card_type, card, detail=True,
                                                  include_pin=request.args.get("include_pin") == "1")})
    return _fail("Card not found", 404, "card_not_found")
