"""Universal QR / card payment page and receipt."""

from __future__ import annotations

import math
import secrets

from flask import (Blueprint, flash, jsonify, redirect, render_template, request,
                   session, url_for)
from flask_login import current_user, login_required

from models import (CreditCard, DebitCard, PrepaidCard, User,
                    find_card_by_number)
from utils.db import db
from utils.ledger import LedgerError, charge_card, credit, debit, pay_to_card
from utils.payment_targets import card_from_source_qr, parse_target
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
    target = parse_target(raw)
    return target.kind, target.card_type, (target.user if target.kind == "user" else target.card)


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
        source_qr = (request.form.get("source_qr") or "").strip()
        purpose = (request.form.get("purpose") or "Card payment").strip()[:200]
        try:
            if source_type == "other":
                source_type = (request.form.get("other_card_type") or "").strip().lower()
                source_id = (request.form.get("other_card_number") or "").strip()
                pin = (request.form.get("other_card_pin") or pin).strip()
                if source_type not in {"debit", "prepaid", "credit"}:
                    raise LedgerError("Choose the card type you are paying from")
                if not source_id:
                    raise LedgerError("Enter the card number you are paying from")
            if source_type not in {"balance", "debit", "prepaid", "credit"}:
                raise LedgerError("Choose a valid payment source")
            recipient_kind, card_type, recipient = _parse_recipient(
                request.form.get("recipient_qr") or request.form.get("recipient") or "")
            recipient_owner_id = (recipient.id if recipient_kind == "user"
                                  else recipient.user_id)
            if recipient_kind == "user" and recipient.id == current_user.id:
                raise LedgerError("You cannot pay yourself")
            if recipient_kind == "card" and recipient.user_id == current_user.id:
                raise LedgerError("You cannot pay your own card")
            if recipient_kind == "card" and card_type == "credit":
                if float(recipient.outstanding_balance) < amount:
                    raise LedgerError("Payment exceeds the recipient card's outstanding balance")
            if source_qr:
                source_card_type, source_card = card_from_source_qr(source_qr)
                source_type = source_card_type
                source_id = source_card.card_number
                if source_card.user_id == recipient_owner_id:
                    raise LedgerError("The funding card belongs to the recipient")
                if (recipient_kind == "card" and card_type == source_type
                        and str(recipient.card_number) == str(source_id)):
                    raise LedgerError("You cannot pay a card from itself")
            elif source_type != "balance" and source_id:
                found_type, source_card = find_card_by_number(source_id)
                if source_card is None or found_type != source_type:
                    raise LedgerError("Funding card not found")
                if source_card.user_id == recipient_owner_id:
                    raise LedgerError("The funding card belongs to the recipient")
                if (recipient_kind == "card" and card_type == source_type
                        and str(recipient.card_number) == str(source_id)):
                    raise LedgerError("You cannot pay a card from itself")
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
                                          idempotency_key=f"pay:{current_user.id}:{nonce}:source",
                                          allow_any_owner=True)
                    debit_ref = charged["reference"]
                if recipient_kind == "user":
                    credit(data, recipient.id, amount,
                           f"Payment from {current_user.username}: {purpose}",
                           payment_method="qr")
                    credit_ref = data["transactions"][-1]["reference"]
                else:
                    credited = pay_to_card(data, card_type, recipient.card_number, amount,
                                           f"Payment from {current_user.username}: {purpose}",
                                           idempotency_key=f"pay:{current_user.id}:{nonce}:recipient")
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
        if recipient.id == current_user.id:
            return jsonify({"success": False, "error": "You cannot pay yourself"}), 400
        return jsonify({"success": True, "recipient": {
            "type": "user", "id": recipient.id, "username": recipient.username,
            "display_name": recipient.username,
            "account_number": "****" + str(recipient.account_number)[-4:],
        }})
    if recipient.user_id == current_user.id:
        return jsonify({"success": False, "error": "You cannot pay your own card"}), 400
    owner = User.get_by_id(recipient.user_id)
    holder = getattr(recipient, "card_holder_name", None) or (owner.username if owner else "Cardholder")
    return jsonify({"success": True, "recipient": {
        "type": "card", "card_type": card_type,
        "card_number": "****" + str(recipient.card_number)[-4:],
        "holder_name": holder, "display_name": holder,
        "username": owner.username if owner else "Cardholder",
    }})
