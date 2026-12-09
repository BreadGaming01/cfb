"""Universal QR / card payment page and receipt."""

from __future__ import annotations

import math
import secrets

from flask import (Blueprint, flash, jsonify, redirect, render_template, request,
                   session, url_for)
from flask_login import current_user, login_required

from models import (CreditCard, DebitCard, PrepaidCard, User, find_card_by_number,
                    find_card_by_token)
from utils.db import db
from utils.ledger import LedgerError, charge_card, credit, debit, pay_to_card
from utils.qr_generator import generate_qr_data
from utils.security import rate_limit

payments_bp = Blueprint("payments", __name__)


def _cards():
    return {
        "debit": DebitCard.get_user_cards(current_user.id),
        "prepaid": PrepaidCard.get_user_cards(current_user.id),
        "credit": CreditCard.get_user_cards(current_user.id),
    }


def _parse_recipient(raw: str):
    raw = (raw or "").strip()
    if raw.startswith("CFB-CARD:"):
        card_type, card = find_card_by_token(raw.split(":", 1)[1])
        if card:
            return "card", card_type, card
    if raw.startswith("CFB-PAY:"):
        try:
            user_id = int(raw.split(":", 3)[1])
        except (IndexError, TypeError, ValueError):
            user_id = 0
        user = User.get_by_id(user_id)
        if user:
            return "user", None, user
    if raw.startswith("CFB-ACCOUNT:"):
        raw = raw.split(":", 1)[1]
    user = User.get_by_username(raw)
    if user:
        return "user", None, user
    user_data = db.find_one("users", {"account_number": raw})
    if user_data:
        return "user", None, User(**user_data)
    card_type, card = find_card_by_number(raw)
    if card:
        return "card", card_type, card
    raise LedgerError("Recipient QR, account, or card was not found")


@payments_bp.route("/pay", methods=["GET", "POST"])
@login_required
@rate_limit("universal_pay", limit=30, window_seconds=60)
def universal_pay():
    if request.method == "POST":
        nonce = (request.form.get("payment_nonce") or "").strip()
        expected = session.get("payment_nonce")
        if not expected or not nonce or not secrets.compare_digest(expected, nonce):
            flash("This payment form expired. Refresh and try again.", "error")
            return redirect(url_for("payments.universal_pay"))
        try:
            amount = round(float(request.form.get("amount", 0)), 2)
        except (TypeError, ValueError):
            flash("Enter a valid payment amount.", "error")
            return redirect(url_for("payments.universal_pay"))
        if not math.isfinite(amount) or amount <= 0:
            flash("Enter a valid payment amount.", "error")
            return redirect(url_for("payments.universal_pay"))
        source_type = (request.form.get("source_type") or "balance").strip().lower()
        source_id = (request.form.get("source_id") or "").strip()
        pin = (request.form.get("pin") or "").strip()
        purpose = (request.form.get("purpose") or "Card payment").strip()[:200]
        try:
            recipient_kind, card_type, recipient = _parse_recipient(
                request.form.get("recipient_qr") or request.form.get("recipient") or "")
            if recipient_kind == "user" and recipient.id == current_user.id:
                raise LedgerError("You cannot pay yourself")
            if recipient_kind == "card" and recipient.user_id == current_user.id:
                raise LedgerError("You cannot pay your own card")
            if recipient_kind == "card" and card_type == "credit":
                if float(recipient.outstanding_balance) < amount:
                    raise LedgerError("Payment exceeds the recipient card's outstanding balance")
            with db.atomic() as data:
                used_nonces = data.setdefault("payment_nonces", [])
                if nonce in used_nonces:
                    raise LedgerError("This payment was already processed")
                used_nonces.append(nonce)
                del used_nonces[:-500]
                if source_type == "balance":
                    debit(data, current_user.id, amount, f"QR payment: {purpose}",
                          payment_method="qr")
                    debit_ref = data["transactions"][-1]["reference"]
                else:
                    charged = charge_card(data, current_user.id, source_type, source_id,
                                          amount, f"QR payment: {purpose}", pin=pin,
                                          idempotency_key=f"pay:{nonce}:source")
                    debit_ref = charged["reference"]
                if recipient_kind == "user":
                    credit(data, recipient.id, amount,
                           f"Payment from {current_user.username}: {purpose}",
                           payment_method="qr")
                    credit_ref = data["transactions"][-1]["reference"]
                else:
                    credited = pay_to_card(data, card_type, recipient.card_number, amount,
                                           f"Payment from {current_user.username}: {purpose}",
                                           idempotency_key=f"pay:{nonce}:recipient")
                    credit_ref = credited["reference"]
                current_user.balance = next(
                    u["balance"] for u in data.get("users", []) if u.get("id") == current_user.id)
            session.pop("payment_nonce", None)
            flash(f"Payment of {amount:.2f} BRAD completed successfully.", "success")
            return render_template("payments/receipt.html", amount=amount,
                                   recipient=recipient, recipient_kind=recipient_kind,
                                   purpose=purpose, debit_ref=debit_ref,
                                   credit_ref=credit_ref, source_type=source_type)
        except LedgerError as exc:
            flash(str(exc), "error")
            return redirect(url_for("payments.universal_pay"))

    nonce = secrets.token_urlsafe(24)
    session["payment_nonce"] = nonce
    cards = _cards()
    return render_template("payments/pay.html", cards=cards, payment_nonce=nonce,
                           my_qr=generate_qr_data(f"CFB-PAY:{current_user.id}:0:Payment"))


@payments_bp.route("/api/pay/resolve", methods=["POST"])
@login_required
def resolve_payment_qr():
    payload = request.get_json(silent=True) or request.form
    try:
        kind, card_type, recipient = _parse_recipient(
            payload.get("qr_data") or payload.get("recipient") or "")
    except LedgerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    if kind == "user":
        return jsonify({"success": True, "recipient": {
            "type": "user", "id": recipient.id, "username": recipient.username,
            "display_name": recipient.username,
            "account_number": "****" + str(recipient.account_number)[-4:],
        }})
    if recipient.user_id == current_user.id:
        return jsonify({"success": False, "error": "You cannot pay your own card"}), 400
    owner = User.get_by_id(recipient.user_id)
    return jsonify({"success": True, "recipient": {
        "type": "card", "card_type": card_type,
        "card_number": "****" + str(recipient.card_number)[-4:],
        "holder_name": getattr(recipient, "card_holder_name", None) or "Cardholder",
        "username": owner.username if owner else "Cardholder",
    }})
