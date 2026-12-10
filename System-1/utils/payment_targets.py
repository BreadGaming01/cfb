"""Resolve QR/account targets and move money to them through the ledger."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from models import (CreditCard, DebitCard, PrepaidCard, User, find_card_by_number,
                    find_card_by_token)
from utils.db import db
from utils.ledger import (LedgerError, _card_ledger, _find_card, credit, debit,
                          pay_to_card)


@dataclass
class PaymentTarget:
    kind: str
    card_type: str | None = None
    user: Any = None
    card: Any = None

    @property
    def user_id(self) -> int:
        return self.user.id if self.kind == "user" else self.card.user_id

    @property
    def display_name(self) -> str:
        if self.kind == "user":
            return self.user.username
        owner = User.get_by_id(self.card.user_id)
        holder = getattr(self.card, "card_holder_name", None)
        return holder or (owner.username if owner else "Cardholder")

    def summary(self) -> dict:
        if self.kind == "user":
            return {
                "type": "user",
                "id": self.user.id,
                "username": self.user.username,
                "display_name": self.user.username,
                "account_number": "****" + str(self.user.account_number)[-4:],
            }
        owner = User.get_by_id(self.card.user_id)
        return {
            "type": "card",
            "card_type": self.card_type,
            "card_number": "****" + str(self.card.card_number)[-4:],
            "holder_name": getattr(self.card, "card_holder_name", None) or "Cardholder",
            "username": owner.username if owner else "Cardholder",
        }


def card_from_source_qr(raw: str):
    """Resolve a scanned card QR used as the funding source.

    Unlike a recipient target, the card may belong to another user. The PIN is
    still verified by the ledger before any money moves.
    """
    raw = (raw or "").strip()
    if not raw.startswith("CFB-CARD:"):
        raise LedgerError("Scan a CFB card QR to pay from a card")
    card_type, card = find_card_by_token(raw.split(":", 1)[1])
    if card is None:
        raise LedgerError("Card QR was not found")
    if not card.is_active or getattr(card, "status", "active") != "active":
        raise LedgerError("This card is not active")
    return card_type, card


def parse_target(raw: str) -> PaymentTarget:
    raw = (raw or "").strip()
    if not raw:
        raise LedgerError("Scan or enter a recipient QR, account, or card")
    if raw.lower().startswith("upi://"):
        from utils.payment_links import parse_upi_uri, resolve_cfb_upi_id
        parsed = parse_upi_uri(raw)
        user = resolve_cfb_upi_id(parsed["upi_id"]) if parsed else None
        if not user:
            raise LedgerError("This UPI ID is not a supported CFB merchant")
        return _user_target(user)
    if raw.startswith("CFB-CARD:"):
        card_type, card = find_card_by_token(raw.split(":", 1)[1])
        if card:
            return _card_target(card_type, card)
    if raw.startswith("CFB-PAY:"):
        try:
            user_id = int(raw.split(":", 3)[1])
        except (IndexError, TypeError, ValueError):
            user_id = 0
        user = User.get_by_id(user_id)
        if user:
            return _user_target(user)
    if raw.startswith("CFB-ACCOUNT:"):
        raw = raw.split(":", 1)[1]
    user = User.get_by_username(raw)
    if user:
        return _user_target(user)
    user_data = db.find_one("users", {"account_number": raw})
    if user_data:
        return _user_target(User(**user_data))
    card_type, card = find_card_by_number(raw)
    if card:
        return _card_target(card_type, card)
    raise LedgerError("Recipient QR, account, or card was not found")


def _user_target(user: User) -> PaymentTarget:
    if user.is_frozen:
        raise LedgerError("The recipient account is frozen")
    return PaymentTarget("user", user=user)


def _card_target(card_type: str, card) -> PaymentTarget:
    if not card.is_active or getattr(card, "status", "active") != "active":
        raise LedgerError("The recipient card is not active")
    return PaymentTarget("card", card_type=card_type, card=card)


def target_from_owner(owner_id: int, preferred: str = "") -> PaymentTarget:
    """Choose an active card for a merchant, falling back to their bank account."""
    preferred = (preferred or "").strip().lower()
    if preferred in {"prepaid", "debit", "credit"}:
        from models import CreditCard, DebitCard, PrepaidCard
        model = {"prepaid": PrepaidCard, "debit": DebitCard, "credit": CreditCard}[preferred]
        card = next((c for c in model.get_user_cards(owner_id) if c.is_active), None)
        if card:
            return PaymentTarget("card", card_type=preferred, card=card)
    user = User.get_by_id(owner_id)
    if not user:
        raise LedgerError("Recipient account not found")
    return _user_target(user)


def pay_target(data: dict, target: PaymentTarget, amount: float, description: str,
               *, idempotency_key: str | None = None) -> dict:
    if target.kind == "user":
        return credit(data, target.user.id, amount, description, payment_method="qr")
    return pay_to_card(data, target.card_type, target.card.card_number, amount,
                       description, idempotency_key=idempotency_key)


def target_from_record(kind: str, user_id: int, card_type: str | None = None,
                       card_number: str | None = None) -> PaymentTarget:
    if kind == "user":
        user = User.get_by_id(user_id)
        if not user:
            raise LedgerError("Recipient account not found")
        return PaymentTarget("user", user=user)
    if not card_type or not card_number:
        raise LedgerError("Recipient card details are missing")
    model = {"debit": DebitCard, "prepaid": PrepaidCard, "credit": CreditCard}[card_type]
    card = model.get_by_card_number(card_number)
    if not card:
        raise LedgerError("Recipient card not found")
    return PaymentTarget("card", card_type=card_type, card=card)


def reverse_target(data: dict, target: PaymentTarget, amount: float,
                   description: str) -> dict:
    """Take back a QR payment that was credited to a recipient."""
    amount = round(float(amount), 2)
    if not amount or amount <= 0:
        raise LedgerError("Refund amount is invalid")
    if target.kind == "user":
        return debit(data, target.user.id, amount, description, payment_method="qr_refund")
    card = _find_card(data, target.card_type, target.card.card_number)
    if target.card_type == "prepaid":
        balance = float(card.get("balance", 0))
        if balance < amount:
            raise LedgerError("Recipient prepaid card has already spent this payment")
        card["balance"] = round(balance - amount, 2)
        return _card_ledger(data, card, "prepaid", "debit", amount, card["balance"],
                            description, "qr_refund")
    if target.card_type == "credit":
        outstanding = float(card.get("outstanding_balance", 0))
        available = float(card.get("available_credit", 0))
        card["outstanding_balance"] = round(outstanding + amount, 2)
        card["available_credit"] = round(max(0.0, available - amount), 2)
        return _card_ledger(data, card, "credit", "debit", amount,
                            card["outstanding_balance"], description, "qr_refund")
    return debit(data, card.get("user_id"), amount, description, payment_method="qr_refund")
