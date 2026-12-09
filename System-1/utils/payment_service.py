"""One payment entry point for balance, card, and QR payments."""

from __future__ import annotations

import secrets

from flask import current_app, session

from models import CreditCard, DebitCard, PrepaidCard
from utils.ledger import LedgerError, charge_card, debit
from utils.payment_targets import parse_target, pay_target


CARD_METHODS = {
    "debit": "debit",
    "debit_card": "debit",
    "prepaid": "prepaid",
    "prepaid_card": "prepaid",
    "credit": "credit",
    "credit_card": "credit",
}
SOURCE_TYPES = {"balance", "debit", "prepaid", "credit"}


def cards_for(user_id: int) -> dict:
    return {
        "debit": [c for c in DebitCard.get_user_cards(user_id) if c.is_active],
        "prepaid": [c for c in PrepaidCard.get_user_cards(user_id) if c.is_active],
        "credit": [c for c in CreditCard.get_user_cards(user_id) if c.is_active],
    }


def issue_nonce() -> str:
    nonce = secrets.token_urlsafe(24)
    session["payment_nonce"] = nonce
    return nonce


def require_nonce(nonce: str | None) -> None:
    expected = session.pop("payment_nonce", None)
    if not nonce and current_app.config.get("TESTING"):
        return
    if not expected or not nonce or not secrets.compare_digest(expected, str(nonce)):
        raise LedgerError("This payment form expired. Refresh and try again.")


def charge_source(data: dict, user_id: int, amount: float, description: str,
                  source_type: str, card_number: str = "", pin: str = "",
                  *, idempotency_key: str | None = None) -> dict:
    source = (source_type or "balance").strip().lower()
    if source in {"balance", "bank", "bank_account", "account_balance"}:
        return debit(data, user_id, amount, description, payment_method="bank_account")
    card_type = CARD_METHODS.get(source)
    if card_type is None:
        raise LedgerError("Choose a valid payment source")
    if not card_number:
        raise LedgerError("Choose a card to pay from")
    return charge_card(data, user_id, card_type, card_number, amount, description,
                       pin=pin, idempotency_key=idempotency_key)


def pay_from_form(data: dict, user_id: int, amount: float, description: str,
                  form, *, idempotency_key: str | None = None,
                  allow_qr: bool = True, expected_user_id: int | None = None) -> dict:
    """Charge the payer. ``payment_method=qr`` also pays a scanned recipient."""
    method = (form.get("payment_method") or "balance").strip().lower()
    if method == "qr":
        if not allow_qr:
            raise LedgerError("QR recipient selection is not available for this purchase")
        target = parse_target(form.get("recipient_qr") or "")
        if target.user_id == user_id:
            raise LedgerError("You cannot pay yourself")
        if expected_user_id is not None and target.user_id != expected_user_id:
            raise LedgerError("Scan the seller's own QR code for this purchase")
        source_type = (form.get("qr_source_type") or "balance").strip().lower()
        if source_type not in SOURCE_TYPES:
            raise LedgerError("Choose a valid QR payment source")
        charged = charge_source(
            data, user_id, amount, description, source_type,
            form.get("qr_card_number") or "", form.get("qr_pin") or "",
            idempotency_key=f"{idempotency_key}:source" if idempotency_key else None,
        )
        paid = pay_target(
            data, target, amount, f"QR payment: {description}",
            idempotency_key=f"{idempotency_key}:target" if idempotency_key else None,
        )
        return {
            "method": "qr", "source_type": source_type, "target": target,
            "source_card_number": form.get("qr_card_number") or None,
            "source_reference": charged.get("reference"),
            "target_reference": paid.get("reference"),
        }
    charged = charge_source(
        data, user_id, amount, description, method,
        form.get("card_number") or "", form.get("card_pin") or "",
        idempotency_key=f"{idempotency_key}:source" if idempotency_key else None,
    )
    return {
        "method": method, "source_type": method, "target": None,
        "source_card_number": form.get("card_number") or None,
        "source_reference": charged.get("reference"), "target_reference": None,
    }
