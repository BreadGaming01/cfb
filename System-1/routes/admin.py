"""Administrative dashboard, user management, hidden money and database reset."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import secrets
from datetime import datetime

from flask import (Blueprint, flash, jsonify, redirect, render_template,
                   request, session, url_for)
from flask_login import current_user, login_required
from werkzeug.security import generate_password_hash

from models import (APIToken, CardRequest, GameResult, LoanApplication, Notice,
                    PaymentRequest, Product, Report, User, _append_transaction)
from utils.ai_support import openai_available
from utils.db import db
from utils.security import admin_required, audit

logger = logging.getLogger(__name__)
admin_bp = Blueprint("admin", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_ .-]{3,40}$")
GAME_TYPES = {"business_empire", "bank_tycoon"}


def get_recent_notifications():
    """Aggregate recent events for the admin dashboard."""
    notifications = []
    try:
        for card_req in CardRequest.get_pending()[:5]:
            user = User.get_by_id(card_req.user_id)
            notifications.append({
                "type": "card_request",
                "title": f"New Card Request - {user.username if user else 'Unknown'}",
                "message": (
                    f"{card_req.card_type.title()} card request "
                    f"({'initial' if card_req.card_type == 'prepaid' else 'limit'} "
                    f"{(card_req.initial_balance if card_req.card_type == 'prepaid' else card_req.credit_limit):.2f} BRAD)"
                ),
                "time": card_req.created_at,
                "priority": "high",
                "icon": "bi-credit-card",
                "link": "/admin/cards",
            })
    except Exception:
        logger.exception("Could not load card requests for notifications")

    try:
        for loan in LoanApplication.get_pending()[:5]:
            user = loan.get_user()
            notifications.append({
                "type": "loan_application",
                "title": f"New Loan Application - {user.username if user else 'Unknown'}",
                "message": f"Amount: {loan.amount:.2f} BRAD",
                "time": loan.get_creation_time_ist(),
                "priority": "high",
                "icon": "bi-bank",
                "link": f"/loans/admin/applications/{loan.id}",
            })
    except Exception:
        logger.exception("Could not load loan applications for notifications")

    try:
        for report in [r for r in Report.get_all() if r.status == "pending"][:5]:
            user = User.get_by_id(report.user_id) if report.user_id else None
            notifications.append({
                "type": "user_report",
                "title": f"User Report - {report.subject}",
                "message": f"From: {user.username if user else 'Unknown'}",
                "time": report.created_at,
                "priority": "medium",
                "icon": "bi-envelope-exclamation",
                "link": f"/admin/reports/reply/{report.id}",
            })
    except Exception:
        logger.exception("Could not load reports for notifications")

    notifications.sort(key=lambda item: item.get("time") or "1970-01-01", reverse=True)
    return notifications[:10]


@admin_bp.route("/admin/passbook")
@login_required
@admin_required
def admin_passbook():
    """Universal passbook across all users with server-side filters."""
    user_id = request.args.get("user_id", "").strip()
    entry_type = request.args.get("type", "").strip()
    method = request.args.get("method", "").strip()
    start = request.args.get("start", "").strip()
    end = request.args.get("end", "").strip()
    entries = db.find_all("transactions")
    users = {u.id: u for u in User.get_all()}
    if user_id.isdigit():
        entries = [e for e in entries if e.get("user_id") == int(user_id)]
    if entry_type in {"credit", "debit"}:
        entries = [e for e in entries if e.get("type") == entry_type]
    if method:
        entries = [e for e in entries if e.get("payment_method") == method]
    if start:
        entries = [e for e in entries if str(e.get("timestamp", ""))[:10] >= start]
    if end:
        entries = [e for e in entries if str(e.get("timestamp", ""))[:10] <= end]
    entries.sort(key=lambda e: (e.get("timestamp", ""), e.get("id", 0)), reverse=True)
    credits = round(sum(float(e.get("amount", 0)) for e in entries if e.get("type") == "credit"), 2)
    debits = round(sum(float(e.get("amount", 0)) for e in entries if e.get("type") == "debit"), 2)
    methods = sorted({e.get("payment_method") for e in db.find_all("transactions")
                      if e.get("payment_method")})
    return render_template("admin/passbook.html", entries=entries[:1000], users=users,
                           user_id=user_id, entry_type=entry_type, method=method,
                           start=start, end=end, credits=credits, debits=debits,
                           net=round(credits - debits, 2), methods=methods)


@admin_bp.route("/admin/passbook/pdf")
@login_required
@admin_required
def admin_passbook_pdf():
    import tempfile
    from flask import after_this_request, send_file
    from utils.admin_passbook_pdf import generate_admin_passbook_pdf
    user_id = request.args.get("user_id", "").strip()
    entry_type = request.args.get("type", "").strip()
    method = request.args.get("method", "").strip()
    start = request.args.get("start", "").strip()
    end = request.args.get("end", "").strip()
    entries = db.find_all("transactions")
    users = {u.id: u for u in User.get_all()}
    if user_id.isdigit():
        entries = [e for e in entries if e.get("user_id") == int(user_id)]
    if entry_type in {"credit", "debit"}:
        entries = [e for e in entries if e.get("type") == entry_type]
    if method:
        entries = [e for e in entries if e.get("payment_method") == method]
    if start:
        entries = [e for e in entries if str(e.get("timestamp", ""))[:10] >= start]
    if end:
        entries = [e for e in entries if str(e.get("timestamp", ""))[:10] <= end]
    entries.sort(key=lambda e: (e.get("timestamp", ""), e.get("id", 0)))
    fd = tempfile.NamedTemporaryFile(prefix="cfb-admin-passbook-", suffix=".pdf", delete=False)
    path = fd.name
    fd.close()
    try:
        generate_admin_passbook_pdf(entries, users, path,
                                    title=f"Universal Passbook {start or 'start'} to {end or 'today'}")
        @after_this_request
        def _cleanup(response):
            try:
                os.unlink(path)
            except OSError:
                pass
            return response
        return send_file(path, mimetype="application/pdf", as_attachment=True,
                         download_name="cfb-universal-passbook.pdf", max_age=0,
                         conditional=False, etag=False)
    except Exception:
        logger.exception("Admin passbook PDF failed")
        try:
            os.unlink(path)
        except OSError:
            pass
        flash("Could not generate the universal passbook PDF.", "error")
        return redirect(url_for("admin.admin_passbook"))


@admin_bp.route("/admin")
@login_required
@admin_required
def admin_dashboard():
    users = User.get_all()
    ai_status = {
        "available": openai_available,
        "key_set": bool(__import__("os").environ.get("OPENAI_API_KEY")),
        "key_value": "Configured" if openai_available else "Not configured",
    }
    card_requests = CardRequest.get_all()
    payments = db.find_all("payment_requests")
    audit_entries = db.find_all("audit_log")
    audit_entries.sort(key=lambda item: item.get("timestamp", ""), reverse=True)
    from models_identity import card_stats
    identity_stats = card_stats(users)
    stats = {
        "users": len(users),
        "debit_cards": db.count("debit_cards"),
        "prepaid_cards": db.count("prepaid_cards"),
        "credit_cards": db.count("credit_cards"),
        "pending_cards": sum(1 for r in card_requests if r.status == "pending"),
        "approved_cards": sum(1 for r in card_requests if r.status == "approved"),
        "rejected_cards": sum(1 for r in card_requests if r.status == "rejected"),
        "payments": len(payments),
        "paid_payments": sum(1 for p in payments if p.get("status") == "paid"),
        "pending_payments": sum(1 for p in payments if p.get("status") == "pending"),
        "failed_payments": sum(1 for p in payments if p.get("status") == "failed"),
        "game_saves": db.count("game_saves"),
        "api_tokens": db.count("api_tokens"),
        "audit_events": len(audit_entries),
        "identity_cards": identity_stats["active_cards"],
        "identity_awaiting": identity_stats["awaiting_generation"],
    }
    api_status = {
        "internal_payments": True,
        "external_provider": __import__("os").environ.get("PAYMENT_PROVIDER", "internal"),
        "openai": bool(__import__("os").environ.get("OPENAI_API_KEY")),
        "database_encrypted": True,
    }
    return render_template(
        "admin/dashboard.html",
        users=users,
        ai_status=ai_status,
        stats=stats,
        api_status=api_status,
        recent_audit=audit_entries[:8],
        recent_notifications=get_recent_notifications(),
    )


@admin_bp.route("/admin/ai_status")
@login_required
@admin_required
def get_ai_status():
    return jsonify({
        "available": openai_available,
        "key_set": bool(__import__("os").environ.get("OPENAI_API_KEY")),
    })


@admin_bp.route("/admin/audit-log")
@login_required
@admin_required
def audit_log():
    entries = db.find_all("audit_log")
    entries.sort(key=lambda item: item.get("timestamp", ""), reverse=True)
    return render_template("admin/audit_log.html", entries=entries[:200])


@admin_bp.route("/admin/diagnostics")
@login_required
@admin_required
def diagnostics():
    """Operational diagnostics without exposing secrets."""
    entries = db.find_all("audit_log")
    entries.sort(key=lambda item: item.get("timestamp", ""), reverse=True)
    errors = [e for e in entries if any(
        word in str(e.get("action", "")).lower()
        for word in ("error", "failed", "rejected", "suspended")
    )][:25]
    backups = []
    try:
        backups = sorted(os.listdir(db.backup_dir), reverse=True)[:10]
    except OSError:
        logger.exception("Could not list database backups")
    status = {
        "db_path": db.db_path,
        "key_exists": os.path.exists(db.key_file),
        "backup_count": len(backups),
        "users": db.count("users"),
        "transactions": db.count("transactions"),
        "cards": db.count("prepaid_cards") + db.count("credit_cards"),
        "payments": db.count("payment_requests"),
        "background_tasks": os.environ.get("START_BACKGROUND_TASKS", "1"),
        "payment_provider": os.environ.get("PAYMENT_PROVIDER", "internal"),
        "openai": openai_available,
        "debug": os.environ.get("FLASK_DEBUG", "0"),
    }
    return render_template("admin/diagnostics.html", status=status,
                           backups=backups, errors=errors)


@admin_bp.route("/admin/delete_user/<int:user_id>", methods=["POST"])
@login_required
@admin_required
def delete_user(user_id):
    if user_id == current_user.id:
        flash("You cannot delete your own account.", "error")
        return redirect(url_for("admin.admin_dashboard"))

    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))

    admins = [u for u in User.get_all() if u.is_admin]
    if user.is_admin and len(admins) <= 1:
        flash("Cannot delete the last administrator account.", "error")
        return redirect(url_for("admin.admin_dashboard"))

    user_collections = {
        "transactions": "user_id", "piggy_banks": "user_id", "budgets": "user_id",
        "cart_items": "user_id", "notices": "recipient_id", "chat_messages": "sender_id",
        "debit_cards": "user_id", "prepaid_cards": "user_id", "credit_cards": "user_id",
        "card_requests": "user_id", "autopay_schedules": "user_id",
        "employment_contracts": "employee_id", "job_applications": "applicant_id",
        "movie_bookings": "user_id",
        "share_holdings": "user_id", "sell_orders": "seller_id", "loans": "user_id",
        "loan_applications": "user_id", "course_enrollments": "user_id",
        "user_tickets": "user_id", "vouchers": "created_by", "reports": "user_id",
        "products": "seller_id", "payment_requests": "merchant_user_id",
        "api_tokens": "user_id", "password_reset_tokens": "user_id",
        "game_saves": "user_id", "game_resets": "user_id", "orders": "buyer_id",
        "game_results": "user_id", "api_request_log": "user_id",
        "game_reward_claims": "user_id",
    }
    with db.atomic() as data:
        data["users"] = [u for u in data.get("users", []) if u.get("id") != user_id]
        owned_companies = {c.get("id") for c in data.get("companies", [])
                           if c.get("owner_id") == user_id}
        for collection, field in user_collections.items():
            if collection in data:
                data[collection] = [item for item in data[collection] if item.get(field) != user_id]
        # Messages and orders can also reference the user from the other side.
        if "chat_messages" in data:
            data["chat_messages"] = [m for m in data["chat_messages"] if m.get("receiver_id") != user_id]
        if "orders" in data:
            data["orders"] = [o for o in data["orders"] if o.get("seller_id") != user_id]
        booking_ids = {b.get("id") for b in data.get("movie_bookings", [])
                       if b.get("user_id") == user_id}
        for seat in data.get("movie_seats", []):
            if seat.get("booking_id") in booking_ids:
                seat["status"] = "available"
                seat["booking_id"] = None
        data["autopay_schedules"] = [
            s for s in data.get("autopay_schedules", [])
            if not (s.get("recipient_type") == "user" and s.get("recipient_id") == user_id)
        ]
        if owned_companies:
            data["companies"] = [c for c in data.get("companies", [])
                                 if c.get("id") not in owned_companies]
            data["share_holdings"] = [h for h in data.get("share_holdings", [])
                                      if h.get("company_id") not in owned_companies]
            data["sell_orders"] = [o for o in data.get("sell_orders", [])
                                   if o.get("company_id") not in owned_companies]
            data["company_jobs"] = [j for j in data.get("company_jobs", [])
                                    if j.get("company_id") not in owned_companies]
            data["job_applications"] = [a for a in data.get("job_applications", [])
                                        if a.get("company_id") not in owned_companies]
            data["employment_contracts"] = [c for c in data.get("employment_contracts", [])
                                            if c.get("company_id") not in owned_companies]
            data["salary_payments"] = [p for p in data.get("salary_payments", [])
                                       if p.get("company_id") not in owned_companies]
            data["company_transactions"] = [t for t in data.get("company_transactions", [])
                                            if t.get("company_id") not in owned_companies]

    audit("user_deleted", target=user_id, username=user.username)
    flash(f'User "{user.username}" and their data were deleted.', "success")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/toggle_freeze/<int:user_id>", methods=["POST"])
@login_required
@admin_required
def toggle_freeze(user_id):
    if user_id == current_user.id:
        flash("You cannot freeze your own account.", "error")
        return redirect(url_for("admin.admin_dashboard"))

    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))

    new_state = not user.is_frozen
    status = "frozen" if new_state else "active"
    db.update_one("users", {"id": user_id},
                  {"is_frozen": new_state, "account_status": status})
    audit("user_freeze_toggled", target=user_id, frozen=new_state)
    flash(f'Account has been {"frozen" if new_state else "unfrozen"}.', "success")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/view_password/<int:user_id>")
@login_required
@admin_required
def view_password(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))
    return render_template("admin/password_management.html", user=user)


@admin_bp.route("/admin/change_password/<int:user_id>", methods=["POST"])
@login_required
@admin_required
def change_password(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))

    new_password = request.form.get("new_password") or ""
    if len(new_password) < 8:
        flash("Password must be at least 8 characters long.", "error")
        return redirect(url_for("admin.view_password", user_id=user_id))

    db.update_one("users", {"id": user_id}, {"password_hash": generate_password_hash(new_password)})
    audit("admin_changed_password", target=user_id)
    flash(f"Password changed successfully for {user.username}.", "success")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/edit_user/<int:user_id>")
@login_required
@admin_required
def edit_user(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))
    return render_template("admin/edit_user.html", user=user)


@admin_bp.route("/admin/update_user/<int:user_id>", methods=["POST"])
@login_required
@admin_required
def update_user(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))

    username = (request.form.get("username") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    balance_raw = request.form.get("balance")
    dob = (request.form.get("dob") or "").strip()
    is_admin = "is_admin" in request.form
    is_frozen = "is_frozen" in request.form

    if user_id == current_user.id and not is_admin:
        flash("You cannot remove your own administrator privileges.", "error")
        return redirect(url_for("admin.edit_user", user_id=user_id))
    if user_id == current_user.id and is_frozen:
        flash("You cannot freeze your own account.", "error")
        return redirect(url_for("admin.edit_user", user_id=user_id))
    if username and not USERNAME_RE.match(username):
        flash("Username must be 3-40 characters and use only letters, numbers, spaces, dots, hyphens or underscores.", "error")
        return redirect(url_for("admin.edit_user", user_id=user_id))
    if email and not EMAIL_RE.match(email):
        flash("Invalid email address.", "error")
        return redirect(url_for("admin.edit_user", user_id=user_id))
    if email and User.get_by_email(email) and User.get_by_email(email).id != user_id:
        flash("Email is already used by another account.", "error")
        return redirect(url_for("admin.edit_user", user_id=user_id))
    if username and User.get_by_username(username) and User.get_by_username(username).id != user_id:
        flash("Username is already used by another account.", "error")
        return redirect(url_for("admin.edit_user", user_id=user_id))

    target_balance = None
    if balance_raw not in (None, ""):
        try:
            target_balance = float(balance_raw)
        except ValueError:
            flash("Invalid balance amount.", "error")
            return redirect(url_for("admin.edit_user", user_id=user_id))
        if not math.isfinite(target_balance) or target_balance < 0:
            flash("Balance must be a valid non-negative number.", "error")
            return redirect(url_for("admin.edit_user", user_id=user_id))

    db.update_one("users", {"id": user_id}, {
        "username": username or user.username,
        "email": email or user.email,
        "dob": dob or user.dob,
        "is_admin": is_admin,
        "is_frozen": is_frozen,
        "account_status": ("frozen" if is_frozen else
                           "active" if user.account_status == "frozen" else user.account_status),
    })

    if target_balance is not None:
        fresh = User.get_by_id(user_id)
        delta = round(target_balance - fresh.balance, 2)
        if delta != 0 and not fresh.update_balance(delta, "Administrator balance adjustment"):
            flash("Could not apply the balance adjustment.", "error")
            return redirect(url_for("admin.edit_user", user_id=user_id))
        audit("admin_balance_adjusted", target=user_id, old_balance=user.balance, new_balance=target_balance)

    audit("admin_user_updated", target=user_id)
    flash(f"User {username or user.username} updated successfully.", "success")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/send_notice/<int:user_id>")
@login_required
@admin_required
def send_notice_form(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))
    return render_template("admin/send_notice.html", user=user)


@admin_bp.route("/admin/send_notice/<int:user_id>", methods=["POST"])
@login_required
@admin_required
def send_notice(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))

    title = (request.form.get("title") or "").strip()
    content = (request.form.get("content") or "").strip()
    send_email_flag = "send_email" in request.form
    if not title or not content:
        flash("Title and content are required.", "error")
        return redirect(url_for("admin.send_notice_form", user_id=user_id))

    Notice.create(title, content, user_id, current_user.id)
    if send_email_flag:
        try:
            from utils.email_sender import send_notice_email
            send_notice_email(user.email, user.username, title, content)
        except Exception:
            logger.exception("Notice email failed")
    audit("notice_sent", target=user_id, title=title)
    flash(f"Notice sent to {user.username}.", "success")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/generate_id_card/<int:user_id>")
@login_required
@admin_required
def generate_id_card(user_id):
    """Backward-compatible PDF link for the centralized identity-card system."""
    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))
    from models_identity import IdentityCard
    IdentityCard.ensure_for_user(user.id, current_user.id)
    return redirect(url_for("identity.admin_card_pdf", user_id=user.id))


@admin_bp.route("/admin/reset_system", methods=["POST"])
@login_required
@admin_required
def reset_system():
    """Full reset: requires typed confirmation and the admin's password."""
    confirmation = (request.form.get("confirmation") or "").strip().upper()
    password = request.form.get("password") or ""
    if confirmation != "RESET":
        flash('Type "RESET" in the confirmation field to proceed.', "error")
        return redirect(url_for("admin.admin_dashboard"))
    if not current_user.check_password(password):
        audit("reset_rejected_bad_password", target=current_user.id)
        flash("Incorrect administrator password. Reset cancelled.", "error")
        return redirect(url_for("admin.admin_dashboard"))

    backup_path = db.backup("pre-reset")
    with db.atomic() as data:
        admins = [user for user in data.get("users", []) if user.get("is_admin")]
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
            "id": 1,
            "action": "system_reset",
            "actor_id": current_user.id,
            "actor_username": current_user.username,
            "target": None,
            "details": {"backup": backup_path or ""},
            "ip": request.remote_addr,
            "timestamp": datetime.utcnow().isoformat(),
        }]

    from routes.loans import initialize_loan_types
    initialize_loan_types()
    audit("system_reset", backup=backup_path)
    flash("System reset complete. Administrators were preserved and default configuration restored.", "success")
    if backup_path:
        flash(f"Backup created at {backup_path}", "info")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/marketplace")
@login_required
@admin_required
def admin_marketplace():
    products = [Product(**product) for product in db.find_all("products")]
    return render_template("admin/marketplace.html", products=products)


@admin_bp.route("/admin/remove_product/<int:product_id>", methods=["POST"])
@login_required
@admin_required
def admin_remove_product(product_id):
    product = Product.get_by_id(product_id)
    if not product:
        flash("Product not found.", "error")
    elif product.remove():
        audit("admin_product_removed", target=product_id, name=product.name)
        flash(f'Product "{product.name}" removed from the marketplace.', "success")
    else:
        flash("Error removing product.", "error")
    return redirect(url_for("admin.admin_marketplace"))


@admin_bp.route("/admin/restore_product/<int:product_id>", methods=["POST"])
@login_required
@admin_required
def admin_restore_product(product_id):
    if db.update_one("products", {"id": product_id}, {"is_active": True}):
        audit("admin_product_restored", target=product_id)
        flash("Product restored to the marketplace.", "success")
    else:
        flash("Product not found.", "error")
    return redirect(url_for("admin.admin_marketplace"))


@admin_bp.route("/admin/games")
@login_required
@admin_required
def admin_games_dashboard():
    users = User.get_all()
    saves = db.find_all("game_saves")
    counts = {}
    for save in saves:
        counts[save.get("user_id")] = counts.get(save.get("user_id"), 0) + 1
    return render_template("admin/games_dashboard.html", users=users, save_counts=counts)


@admin_bp.route("/admin/games/user/<int:user_id>")
@login_required
@admin_required
def admin_user_games(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_games_dashboard"))
    states = {
        save.get("game_type"): save.get("data")
        for save in db.find_all("game_saves", {"user_id": user_id})
    }
    return render_template("admin/user_games.html", user=user, game_states=states, game_types=sorted(GAME_TYPES))


@admin_bp.route("/admin/games/reset/<int:user_id>/<game_type>", methods=["POST"])
@login_required
@admin_required
def admin_reset_game(user_id, game_type):
    user = User.get_by_id(user_id)
    if not user or game_type not in GAME_TYPES:
        return jsonify({"success": False, "message": "User or game not found"}), 404
    with db.atomic() as data:
        data["game_saves"] = [
            save for save in data.get("game_saves", [])
            if not (save.get("user_id") == user_id
                    and save.get("game_type") == game_type)]
        resets = data.setdefault("game_resets", [])
        resets.append({
            "id": max([item.get("id", 0) for item in resets] + [0]) + 1,
            "user_id": user_id,
            "game_type": game_type,
            "reset_by": current_user.id,
            "reset_at": datetime.utcnow().isoformat(),
        })
    audit("admin_game_reset", target=user_id, game_type=game_type)
    return jsonify({"success": True, "message": f"{game_type} reset for {user.username}"})


@admin_bp.route("/admin/games/modify/<int:user_id>/<game_type>", methods=["POST"])
@login_required
@admin_required
def admin_modify_game(user_id, game_type):
    user = User.get_by_id(user_id)
    if not user or game_type not in GAME_TYPES:
        return jsonify({"success": False, "message": "User or game not found"}), 404
    payload = request.get_json(silent=True) or {}
    state = payload.get("state", payload)
    if not isinstance(state, dict):
        return jsonify({"success": False, "message": "Game state must be a JSON object"}), 400
    if len(json.dumps(state)) > 200_000:
        return jsonify({"success": False, "message": "Game state is too large"}), 400

    existing = db.find_one("game_saves", {"user_id": user_id, "game_type": game_type})
    if existing:
        db.update_one("game_saves", {"id": existing["id"]}, {"data": state, "updated_at": datetime.utcnow().isoformat()})
    else:
        db.insert("game_saves", {
            "user_id": user_id,
            "game_type": game_type,
            "data": state,
            "updated_at": datetime.utcnow().isoformat(),
        })
    audit("admin_game_modified", target=user_id, game_type=game_type)
    return jsonify({"success": True, "message": f"{game_type} updated for {user.username}"})


@admin_bp.route("/admin/hidden-money", methods=["GET", "POST"])
@login_required
@admin_required
def hidden_money():
    """Administrator-only hidden money console with a full audit trail."""
    users = [user for user in User.get_all() if not user.is_admin]
    if request.method == "POST":
        expected = session.get("hidden_money_nonce")
        provided = (request.form.get("hidden_money_nonce") or "").strip()
        if not expected or not provided or not secrets.compare_digest(expected, provided):
            flash("This form expired. Refresh the page and try again.", "error")
            return redirect(url_for("admin.hidden_money"))
        try:
            target_id = int(request.form.get("user_id", 0))
            amount = float(request.form.get("amount", 0))
        except (TypeError, ValueError):
            flash("Select a user and enter a valid amount.", "error")
            return redirect(url_for("admin.hidden_money"))
        reason = (request.form.get("reason") or "Administrative injection").strip()[:200]

        if not math.isfinite(amount) or amount <= 0 or amount > 10_000_000:
            flash("Amount must be between 0 and 10,000,000 BRAD.", "error")
            return redirect(url_for("admin.hidden_money"))

        target = User.get_by_id(target_id)
        if not target:
            flash("User not found.", "error")
            return redirect(url_for("admin.hidden_money"))

        with db.atomic() as data:
            user = next((u for u in data.get("users", []) if u.get("id") == target.id), None)
            if user is None or user.get("is_frozen"):
                flash("Could not credit the account (it may be frozen).", "error")
                return redirect(url_for("admin.hidden_money"))
            current_balance = float(user.get("balance", 0))
            if not math.isfinite(current_balance):
                flash("Could not credit the account (invalid balance).", "error")
                return redirect(url_for("admin.hidden_money"))
            used = data.setdefault("hidden_money_nonces", [])
            if provided in used:
                flash("This credit was already processed.", "error")
                return redirect(url_for("admin.hidden_money"))
            used.append(provided)
            del used[:-500]
            user["balance"] = round(current_balance + amount, 2)
            target.balance = user["balance"]
            _append_transaction(data, target.id, "credit", amount, user["balance"],
                                "Administrative account credit")
            entries = data.setdefault("hidden_money_audit", [])
            entries.append({
                "id": max([e.get("id", 0) for e in entries] + [0]) + 1,
                "admin_id": current_user.id,
                "admin_username": current_user.username,
                "target_user_id": target.id,
                "target_username": target.username,
                "amount": round(amount, 2),
                "reason": reason,
                "timestamp": datetime.utcnow().isoformat(),
            })
        session.pop("hidden_money_nonce", None)
        audit("hidden_money_credited", target=target.id, amount=amount, reason=reason)
        flash(f"Credited {amount:.2f} BRAD to {target.username}.", "success")
        return redirect(url_for("admin.hidden_money"))

    audits = db.find_all("hidden_money_audit")
    audits.sort(key=lambda item: item.get("timestamp", ""), reverse=True)
    total_injected = 0.0
    for item in audits:
        try:
            amount = float(item.get("amount", 0) or 0)
        except (TypeError, ValueError):
            continue
        if math.isfinite(amount):
            total_injected += amount
    total_injected = round(total_injected, 2)
    nonce = secrets.token_urlsafe(24)
    session["hidden_money_nonce"] = nonce
    return render_template("admin/hidden_money.html", users=users, audits=audits[:100],
                           total_injected=total_injected, hidden_money_nonce=nonce)


@admin_bp.route("/admin/make_rbl_admin", methods=["POST"])
@login_required
@admin_required
def make_rbl_admin():
    """Legacy maintenance action kept for compatibility."""
    data = db.find_all("users")
    for user in data:
        if user.get("id") == 5 or user.get("username") == "Reserve Bank of Lania":
            db.update_one("users", {"id": user["id"]}, {"is_admin": True})
            audit("admin_granted", target=user["id"], username=user.get("username"))
            flash("Reserve Bank of Lania has been made an admin.", "success")
            return redirect(url_for("admin.admin_dashboard"))
    flash("Reserve Bank of Lania account not found.", "info")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/remove_rbl_admin", methods=["POST"])
@login_required
@admin_required
def remove_rbl_admin():
    data = db.find_all("users")
    for user in data:
        if user.get("id") == 5 or user.get("username") == "Reserve Bank of Lania":
            if user.get("id") == current_user.id:
                flash("You cannot remove your own admin status.", "error")
                return redirect(url_for("admin.admin_dashboard"))
            db.update_one("users", {"id": user["id"]}, {"is_admin": False})
            audit("admin_revoked", target=user["id"], username=user.get("username"))
            flash("Admin status removed from Reserve Bank of Lania.", "success")
            return redirect(url_for("admin.admin_dashboard"))
    flash("Reserve Bank of Lania account not found.", "info")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/developer")
@login_required
@admin_required
def admin_developer():
    tokens = db.find_all("api_tokens")
    tokens.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    payments = db.find_all("payment_requests")
    payments.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    logs = db.find_all("api_request_log")
    logs.sort(key=lambda item: item.get("timestamp", ""), reverse=True)
    from utils.webhooks import recent_deliveries
    games = GameResult.leaderboard(limit=25)
    return render_template("admin/developer.html", tokens=tokens, payments=payments[:200],
                           logs=logs[:200], deliveries=recent_deliveries(100),
                           games=games)


@admin_bp.route("/admin/developer/token/<int:token_id>/revoke", methods=["POST"])
@login_required
@admin_required
def admin_revoke_api_token(token_id: int):
    token = APIToken.get_by_id(token_id)
    if not token:
        flash("API key not found.", "error")
        return redirect(url_for("admin.admin_developer"))
    token.revoke()
    audit("admin_api_token_revoked", target=token.id)
    flash("API key revoked.", "success")
    return redirect(url_for("admin.admin_developer"))


@admin_bp.route("/admin/developer/payment/<int:payment_id>/cancel", methods=["POST"])
@login_required
@admin_required
def admin_cancel_payment(payment_id: int):
    payment = PaymentRequest.get_by_id(payment_id)
    if not payment or not payment.mark_status("cancelled"):
        flash("Only pending payments can be cancelled.", "error")
    else:
        from routes.payment_api import _notify_payment
        _notify_payment(payment, "payment.cancelled")
        audit("admin_payment_cancelled", target=payment.id)
        flash("Payment cancelled.", "success")
    return redirect(url_for("admin.admin_developer"))
