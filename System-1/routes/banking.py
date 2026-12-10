"""Core banking: deposits, withdrawals, transfers, passbook."""

from __future__ import annotations

import logging
import math
import os
import secrets
import tempfile
from datetime import datetime

import pytz

from flask import (Blueprint, abort, after_this_request, flash, jsonify, redirect,
                   render_template, request, send_file, session, url_for)
from flask_login import current_user, login_required

from models import User, _append_transaction
from utils.db import db
from utils.passbook import filter_transactions, parse_date, period_label, summarize
from utils.pdf_generator import generate_passbook_pdf
from utils.qr_generator import generate_payment_qr
from utils.security import admin_required, audit, rate_limit

logger = logging.getLogger(__name__)
banking_bp = Blueprint("banking", __name__)


def _parse_amount(raw, label="amount"):
    try:
        amount = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"Please enter a valid {label}")
    if not math.isfinite(amount):
        raise ValueError(f"Please enter a valid {label}")
    if amount <= 0:
        raise ValueError(f"{label.title()} must be greater than 0")
    if amount > 1_000_000_000:
        raise ValueError(f"{label.title()} is too large")
    return round(amount, 2)


def _parse_payment_qr(qr_data: str):
    """Parse CFB-PAY QR data. The amount in a QR code is only a hint, never trusted."""
    qr_data = (qr_data or "").strip()
    if not qr_data.startswith("CFB-PAY:"):
        raise ValueError("Invalid QR code format")
    parts = qr_data.split(":", 3)
    if len(parts) < 2:
        raise ValueError("Invalid QR code data format")
    try:
        recipient_id = int(parts[1])
    except (TypeError, ValueError):
        raise ValueError("Invalid recipient ID in QR code")
    suggested_amount = 0.0
    if len(parts) >= 3:
        try:
            parsed_amount = float(parts[2])
            if math.isfinite(parsed_amount):
                suggested_amount = max(0.0, round(parsed_amount, 2))
        except (TypeError, ValueError):
            suggested_amount = 0.0
    description = parts[3].strip() if len(parts) >= 4 else ""
    return recipient_id, suggested_amount, description


def _mask_account(account_number: str) -> str:
    account_number = str(account_number or "")
    return f"****{account_number[-4:]}" if len(account_number) > 4 else account_number


def _require_transfer_nonce() -> str:
    """Return the one-time form nonce, rejecting missing or mismatched values."""
    expected = session.get("transfer_nonce")
    provided = (request.form.get("transfer_nonce") or request.form.get("qr_nonce") or "").strip()
    if not expected or not provided or not secrets.compare_digest(expected, provided):
        raise ValueError("This transfer form expired. Refresh the page and try again.")
    return provided


def _issue_operation_nonce(scope: str) -> str:
    nonce = secrets.token_urlsafe(24)
    session[f"{scope}_nonce"] = nonce
    return nonce


def _require_operation_nonce(scope: str) -> str:
    """Reject a reused operation nonce while staying compatible with direct API posts."""
    expected = session.get(f"{scope}_nonce")
    provided = (request.form.get(f"{scope}_nonce") or "").strip()
    if expected:
        if not provided or not secrets.compare_digest(expected, provided):
            raise ValueError("This form expired. Refresh the page and try again.")
        return provided
    if provided:
        raise ValueError("This operation was already processed.")
    return ""


def _transfer(sender_id: int, recipient_id: int, amount: float,
              sender_description: str, recipient_description: str,
              nonce: str | None = None) -> tuple[bool, str, int | None]:
    """Atomically move money between two users exactly once per form nonce."""
    if not math.isfinite(amount) or amount <= 0:
        return False, "Invalid transfer amount", None
    with db.atomic() as data:
        users = data.get("users", [])
        sender = next((u for u in users if u.get("id") == sender_id), None)
        recipient = next((u for u in users if u.get("id") == recipient_id), None)
        if sender is None or recipient is None:
            return False, "Account not found", None
        if sender.get("is_frozen"):
            return False, "Your account is frozen", None
        if recipient.get("is_frozen"):
            return False, "Recipient account is frozen", None
        if sender_id == recipient_id:
            return False, "Cannot transfer to your own account", None
        if nonce:
            used_nonces = data.setdefault("transfer_nonces", [])
            if nonce in used_nonces:
                return False, "This transfer was already processed", None
        sender_balance = float(sender.get("balance", 0))
        recipient_balance = float(recipient.get("balance", 0))
        if not math.isfinite(sender_balance) or not math.isfinite(recipient_balance):
            return False, "Account balance is invalid. Contact bank staff.", None
        if sender_balance < amount:
            return False, "Insufficient balance for transfer", None

        sender["balance"] = round(sender_balance - amount, 2)
        recipient["balance"] = round(recipient_balance + amount, 2)
        transaction_id = _append_transaction(data, sender_id, "debit", amount,
                                             sender["balance"], sender_description)
        _append_transaction(data, recipient_id, "credit", amount,
                            recipient["balance"], recipient_description)
        if nonce:
            used_nonces = data.setdefault("transfer_nonces", [])
            used_nonces.append(nonce)
            del used_nonces[:-500]
        current_user.balance = sender["balance"]
    return True, "Transfer successful", transaction_id


@banking_bp.route("/deposit", methods=["GET", "POST"])
@login_required
@rate_limit("bank_deposit", limit=5, window_seconds=60)
def deposit():
    if request.method == "POST":
        if not current_user.is_admin:
            flash("Self-service deposits are disabled. Contact bank staff to add funds.", "error")
            return redirect(url_for("dashboard"))
        try:
            nonce = _require_operation_nonce("deposit")
            amount = _parse_amount(request.form.get("amount"))
            if current_user.update_balance(amount, f"Deposited {amount} BRAD to account",
                                           idempotency_key=f"deposit:{current_user.id}:{nonce}" if nonce else None):
                session.pop("deposit_nonce", None)
                audit("deposit", amount=amount)
                flash(f"Successfully deposited {amount:.2f} BRAD", "success")
                return redirect(url_for("dashboard") + f"?deposit_success=true&amount={amount}")
            flash("Error processing deposit", "error")
        except ValueError as exc:
            flash(str(exc), "error")
        return redirect(url_for("dashboard"))
    return render_template("banking/deposit.html", deposit_nonce=_issue_operation_nonce("deposit"))


@banking_bp.route("/withdraw", methods=["GET", "POST"])
@login_required
@rate_limit("bank_withdraw", limit=10, window_seconds=60)
def withdraw():
    if request.method == "POST":
        try:
            nonce = _require_operation_nonce("withdraw")
            amount = _parse_amount(request.form.get("amount"))
            if current_user.update_balance(-amount, f"Withdrew {amount} BRAD from account",
                                           idempotency_key=f"withdraw:{current_user.id}:{nonce}" if nonce else None):
                session.pop("withdraw_nonce", None)
                audit("withdraw", amount=amount)
                flash(f"Successfully withdrew {amount:.2f} BRAD", "success")
                return redirect(url_for("dashboard") + f"?payment_success=true&details=You have successfully withdrawn {amount} BRAD")
            flash("Insufficient balance for withdrawal", "error")
        except ValueError as exc:
            flash(str(exc), "error")
        return redirect(url_for("dashboard"))
    return render_template("banking/withdraw.html", withdraw_nonce=_issue_operation_nonce("withdraw"))


@banking_bp.route("/transfer", methods=["GET"])
@login_required
def transfer():
    qr_code = generate_payment_qr(
        amount=0.0,
        recipient_id=current_user.id,
        description=f"Payment to {current_user.username}",
    )
    transfer_nonce = secrets.token_urlsafe(24)
    session["transfer_nonce"] = transfer_nonce
    return render_template("banking/transfer.html", qr_code=qr_code,
                           qr_nonce=transfer_nonce, transfer_nonce=transfer_nonce)


@banking_bp.route("/transfer_by_account", methods=["POST"])
@login_required
@rate_limit("bank_transfer", limit=20, window_seconds=60)
def transfer_by_account():
    try:
        nonce = _require_transfer_nonce()
        amount = _parse_amount(request.form.get("amount"))
        recipient_account = (request.form.get("recipient_account") or "").strip()
        if not recipient_account:
            raise ValueError("Recipient account number is required")
        recipient_data = db.find_one("users", {"account_number": recipient_account})
        if not recipient_data:
            flash("Recipient account not found", "error")
            return redirect(url_for("banking.transfer"))
        recipient = User(**recipient_data)
        ok, message, transaction_id = _transfer(
            current_user.id, recipient.id, amount,
            f"Transfer of {amount:.2f} BRAD to account {recipient_account} ({recipient.username})",
            f"Received {amount:.2f} BRAD from account {current_user.account_number} ({current_user.username})",
            nonce=nonce,
        )
        if ok:
            session.pop("transfer_nonce", None)
            audit("transfer", amount=amount, recipient=recipient.id, method="account")
            flash(f"Successfully transferred {amount:.2f} BRAD to account {recipient_account}", "success")
            return redirect(url_for("dashboard") + f"?transfer_success=true&amount={amount}&recipient={recipient.username}")
        flash(message, "error")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("banking.transfer"))


@banking_bp.route("/transfer_by_username", methods=["POST"])
@login_required
@rate_limit("bank_transfer", limit=20, window_seconds=60)
def transfer_by_username():
    try:
        nonce = _require_transfer_nonce()
        amount = _parse_amount(request.form.get("amount"))
        recipient_username = (request.form.get("recipient_username") or "").strip()
        if not recipient_username:
            raise ValueError("Recipient username is required")
        recipient = User.get_by_username(recipient_username)
        if not recipient:
            flash("Recipient username not found", "error")
            return redirect(url_for("banking.transfer"))
        ok, message, transaction_id = _transfer(
            current_user.id, recipient.id, amount,
            f"Transfer to {recipient.username}",
            f"Transfer from {current_user.username}",
            nonce=nonce,
        )
        if ok:
            session.pop("transfer_nonce", None)
            audit("transfer", amount=amount, recipient=recipient.id, method="username")
            flash(f"Successfully transferred {amount:.2f} BRAD to {recipient.username}", "success")
            return redirect(url_for("dashboard") + f"?transfer_success=true&amount={amount}&recipient={recipient.username}")
        flash(message, "error")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("banking.transfer"))


@banking_bp.route("/qr/resolve", methods=["POST"])
@login_required
def resolve_qr():
    """Resolve a scanned QR code to a verified recipient without moving money."""
    qr_data = (request.form.get("qr_data") or "").strip()
    try:
        recipient_id, suggested_amount, description = _parse_payment_qr(qr_data)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    recipient = User.get_by_id(recipient_id)
    if not recipient:
        return jsonify({"success": False, "error": "Recipient account not found"}), 404
    if recipient.is_frozen:
        return jsonify({"success": False, "error": "Recipient account is frozen"}), 400
    if recipient.id == current_user.id:
        return jsonify({"success": False, "error": "You cannot pay your own QR code"}), 400
    return jsonify({
        "success": True,
        "recipient": {
            "id": recipient.id,
            "username": recipient.username,
            "display_name": recipient.username,
            "account_number": _mask_account(recipient.account_number),
        },
        "suggested_amount": suggested_amount,
        "description": description,
    })


@banking_bp.route("/transfer_by_qr", methods=["POST"])
@login_required
@rate_limit("bank_transfer", limit=20, window_seconds=60)
def transfer_by_qr():
    try:
        qr_data = (request.form.get("qr_data") or "").strip()
        nonce = _require_transfer_nonce()
        amount = _parse_amount(request.form.get("amount"))
        recipient_id, _, _ = _parse_payment_qr(qr_data)
        recipient = User.get_by_id(recipient_id)
        if not recipient:
            flash("Recipient not found", "error")
            return redirect(url_for("banking.transfer"))
        ok, message, transaction_id = _transfer(
            current_user.id, recipient.id, amount,
            f"Transfer to {recipient.username}",
            f"Transfer from {current_user.username}",
            nonce=nonce,
        )
        if ok:
            session.pop("transfer_nonce", None)
            audit("transfer", amount=amount, recipient=recipient.id, method="qr",
                  transaction_id=transaction_id)
            flash(f"Successfully transferred {amount:.2f} BRAD to {recipient.username}", "success")
            if transaction_id:
                return redirect(url_for("banking.transfer_receipt", transaction_id=transaction_id))
            return redirect(url_for("dashboard"))
        flash(message, "error")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("banking.transfer"))


@banking_bp.route("/receipt/<int:transaction_id>")
@login_required
def transfer_receipt(transaction_id):
    transaction = db.find_one("transactions", {"id": transaction_id})
    if not transaction or transaction.get("user_id") != current_user.id:
        abort(404)
    return render_template("banking/receipt.html", transaction=transaction)


@banking_bp.route("/passbook")
@login_required
def passbook():
    start_raw = (request.args.get("start") or "").strip()
    end_raw = (request.args.get("end") or "").strip()
    start = parse_date(start_raw)
    end = parse_date(end_raw)
    if start and end and start > end:
        flash("Start date must be on or before the end date.", "error")
        start = end = None
        start_raw = end_raw = ""

    transactions = filter_transactions(current_user.get_passbook(), start, end)
    summary = summarize(transactions, current_user.balance)
    return render_template(
        "banking/passbook.html",
        transactions=summary["transactions"],
        summary=summary,
        period=period_label(summary["transactions"], start, end),
        start=start_raw,
        end=end_raw,
        generated_at=datetime.now(pytz.timezone("Asia/Kolkata")),
    )


@banking_bp.route("/download_passbook")
@login_required
def download_passbook():
    tmp_path = None
    try:
        start = parse_date((request.args.get("start") or "").strip())
        end = parse_date((request.args.get("end") or "").strip())
        if start and end and start > end:
            start = end = None
        transactions = filter_transactions(current_user.get_passbook(), start, end)
        summary = summarize(transactions, current_user.balance)
        ordered = summary["transactions"]
        handle = tempfile.NamedTemporaryFile(prefix="passbook_", suffix=".pdf", delete=False)
        tmp_path = handle.name
        handle.close()
        generate_passbook_pdf(
            current_user,
            ordered,
            tmp_path,
            statement_period=period_label(ordered, start, end),
        )
        if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) < 10:
            raise ValueError("Generated PDF is empty")

        @after_this_request
        def _cleanup(response):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            return response

        return send_file(
            tmp_path,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"passbook_{current_user.account_number}.pdf",
            max_age=0,
            conditional=False,
            etag=False,
        )
    except Exception:
        logger.exception("Passbook generation failed")
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        flash("Could not generate the passbook PDF. Please try again.", "error")
        return redirect(url_for("banking.passbook"))


@banking_bp.route("/admin/deposit/<int:user_id>", methods=["GET", "POST"])
@login_required
@admin_required
def admin_deposit_page(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))
    if request.method == "POST":
        try:
            nonce = _require_operation_nonce("admin_deposit")
            amount = _parse_amount(request.form.get("amount"))
            if user.update_balance(amount, "Administrator deposit",
                                   idempotency_key=f"admin-deposit:{current_user.id}:{nonce}" if nonce else None):
                session.pop("admin_deposit_nonce", None)
                audit("admin_deposit", target=user_id, amount=amount)
                flash(f"Deposited {amount:.2f} BRAD to {user.username}.", "success")
                return redirect(url_for("admin.admin_dashboard"))
            flash("Error processing deposit.", "error")
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("admin/deposit.html", user=user,
                           admin_deposit_nonce=_issue_operation_nonce("admin_deposit"))


@banking_bp.route("/admin/withdraw/<int:user_id>", methods=["GET", "POST"])
@login_required
@admin_required
def admin_withdraw_page(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin.admin_dashboard"))
    if request.method == "POST":
        try:
            nonce = _require_operation_nonce("admin_withdraw")
            amount = _parse_amount(request.form.get("amount"))
            if user.update_balance(-amount, "Administrator withdrawal",
                                   idempotency_key=f"admin-withdraw:{current_user.id}:{nonce}" if nonce else None):
                session.pop("admin_withdraw_nonce", None)
                audit("admin_withdraw", target=user_id, amount=amount)
                flash(f"Withdrew {amount:.2f} BRAD from {user.username}.", "success")
                return redirect(url_for("admin.admin_dashboard"))
            flash("Insufficient balance for withdrawal.", "error")
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("admin/withdraw.html", user=user,
                           admin_withdraw_nonce=_issue_operation_nonce("admin_withdraw"))


@banking_bp.route("/notifications/poll")
@login_required
def notifications_poll():
    try:
        after_id = int(request.args.get("after_id", 0))
    except (TypeError, ValueError):
        after_id = 0

    transactions = db.find_all("transactions", {"user_id": current_user.id})
    credits = [t for t in transactions if t.get("type") == "credit"]
    latest_id = max([t.get("id", 0) for t in credits] + [0])
    new_credits = [
        {"id": t["id"], "amount": t["amount"], "description": t.get("description", "")}
        for t in credits
        if t.get("id", 0) > after_id
    ]
    new_credits.sort(key=lambda item: item["id"])
    return jsonify({"credits": new_credits, "latest_id": latest_id})
