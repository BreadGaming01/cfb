"""One payment entry point for balance, card, and QR payments."""

from __future__ import annotations

import secrets

from flask import current_app, session

from models import CreditCard, DebitCard, PrepaidCard, find_card_by_number
from utils.ledger import LedgerError, charge_card, debit
from utils.payment_targets import card_from_source_qr, parse_target, pay_target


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
                  *, idempotency_key: str | None = None,
                  allow_any_owner: bool = False) -> dict:
    source = (source_type or "balance").strip().lower()
    if source in {"balance", "bank", "bank_account", "account_balance"}:
        return debit(data, user_id, amount, description, payment_method="bank_account")
    card_type = CARD_METHODS.get(source)
    if card_type is None:
        raise LedgerError("Choose a valid payment source")
    if not card_number:
        raise LedgerError("Choose a card to pay from")
    return charge_card(data, user_id, card_type, card_number, amount, description,
                       pin=pin, idempotency_key=idempotency_key,
                       allow_any_owner=allow_any_owner)


def pay_from_form(data: dict, user_id: int, amount: float, description: str,
                  form, *, idempotency_key: str | None = None,
                  allow_qr: bool = True, expected_user_id: int | None = None) -> dict:
    """Charge the payer, optionally paying a scanned recipient.

    ``source_qr`` may contain a scanned card QR. In that case the card is the
    funding source even when it belongs to another user; its PIN is mandatory.
    """
    method = (form.get("payment_method") or "balance").strip().lower()
    source_qr = (form.get("source_qr") or "").strip()
    source_card_type = None
    source_card = None
    other_card_number = (form.get("other_card_number") or "").strip()
    other_card_type = (form.get("other_card_type") or "").strip().lower()
    other_card_pin = (form.get("other_card_pin") or "").strip()
    use_other_card = method == "other_card"
    if use_other_card:
        if other_card_type not in {"debit", "prepaid", "credit"}:
            raise LedgerError("Choose the card type for the card you are entering")
        if not other_card_number:
            raise LedgerError("Enter the card number you are paying from")
        method = f"{other_card_type}_card"
    if source_qr:
        source_card_type, source_card = card_from_source_qr(source_qr)

    if method == "qr":
        if not allow_qr:
            raise LedgerError("QR recipient selection is not available for this purchase")
        target = parse_target(form.get("recipient_qr") or "")
        if target.user_id == user_id:
            raise LedgerError("You cannot pay yourself")
        if expected_user_id is not None and target.user_id != expected_user_id:
            raise LedgerError("Scan the seller's own QR code for this purchase")
        if source_card is not None and target.user_id == source_card.user_id:
            raise LedgerError("The funding card belongs to the recipient")
        if source_card is not None:
            source_type = source_card_type
            source_card_number = source_card.card_number
            if (target.kind == "card" and target.card_type == source_type
                    and str(target.card.card_number) == str(source_card_number)):
                raise LedgerError("You cannot pay a card from itself")
        else:
            source_type = (form.get("qr_source_type") or "balance").strip().lower()
            source_card_number = form.get("qr_card_number") or ""
            if source_type != "balance" and source_card_number:
                _, entered_source = find_card_by_number(source_card_number)
                if entered_source is not None and entered_source.user_id == target.user_id:
                    raise LedgerError("The funding card belongs to the recipient")
        if source_type not in SOURCE_TYPES:
            raise LedgerError("Choose a valid QR payment source")
        charged = charge_source(
            data, user_id, amount, description, source_type,
            source_card_number, form.get("qr_pin") or "",
            idempotency_key=f"{idempotency_key}:source" if idempotency_key else None,
            allow_any_owner=True,
        )
        paid = pay_target(
            data, target, amount, f"QR payment: {description}",
            idempotency_key=f"{idempotency_key}:target" if idempotency_key else None,
        )
        return {
            "method": "qr", "source_type": source_type, "target": target,
            "source_card_number": source_card_number or None,
            "source_reference": charged.get("reference"),
            "target_reference": paid.get("reference"),
        }

    if source_card is not None:
        method = source_card_type
        card_number = source_card.card_number
        card_pin = form.get("card_pin") or ""
    elif use_other_card:
        card_number = other_card_number
        card_pin = other_card_pin
    else:
        card_number = form.get("card_number") or ""
        card_pin = form.get("card_pin") or ""
    if (expected_user_id is not None and method != "balance" and card_number):
        _, source_owner_card = find_card_by_number(card_number)
        if source_owner_card is not None and source_owner_card.user_id == expected_user_id:
            raise LedgerError("The funding card belongs to the recipient")
    charged = charge_source(
        data, user_id, amount, description, method,
        card_number, card_pin,
        idempotency_key=f"{idempotency_key}:source" if idempotency_key else None,
        allow_any_owner=True,
    )
    return {
        "method": method, "source_type": method, "target": None,
        "source_card_number": card_number or None,
        "source_reference": charged.get("reference"), "target_reference": None,
    }
