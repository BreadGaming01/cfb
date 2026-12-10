"""Central financial ledger used by every payment surface.

All functions operate on the dictionary yielded by ``db.atomic()`` so a caller
can group several ledger operations into one durable commit.  Every entry gets
a human-readable reference and the idempotency table prevents a retried
request from moving money twice.
"""

from __future__ import annotations

import math
import secrets
from datetime import datetime

from werkzeug.security import check_password_hash


class LedgerError(ValueError):
    """A rejected financial operation. The message is safe to show to a user."""


def _amount(value: float, label: str = "amount") -> float:
    try:
        value = float(value)
    except (TypeError, ValueError) as exc:
        raise LedgerError(f"Please enter a valid {label}") from exc
    if not math.isfinite(value) or value <= 0:
        raise LedgerError(f"{label.title()} must be greater than zero")
    if value > 1_000_000_000:
        raise LedgerError(f"{label.title()} is too large")
    return round(value, 2)


def _user(data: dict, user_id: int):
    user = next((u for u in data.get("users", []) if u.get("id") == user_id), None)
    if user is None:
        raise LedgerError("Account not found")
    if user.get("is_frozen") or user.get("account_status") == "inactive":
        raise LedgerError("This account is frozen or inactive")
    return user


def _balance(user: dict) -> float:
    try:
        value = float(user.get("balance", 0))
    except (TypeError, ValueError) as exc:
        raise LedgerError("Account balance is invalid") from exc
    if not math.isfinite(value):
        raise LedgerError("Account balance is invalid")
    return value


def reference(prefix: str = "CFB") -> str:
    return f"{prefix}-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(4).upper()}"


def _unique_reference(data: dict) -> str:
    used = {str(t.get("reference")) for t in data.get("transactions", []) if t.get("reference")}
    for _ in range(20):
        candidate = reference()
        if candidate not in used:
            return candidate
    raise LedgerError("Could not allocate a transaction reference")


def post(data: dict, user_id: int, direction: str, amount: float, balance: float,
         description: str, *, payment_method: str = "bank_account",
         status: str = "completed", card_number: str | None = None,
         card_type: str | None = None, company_id: int | None = None,
         metadata: dict | None = None, group_reference: str | None = None,
         opening_balance: float | None = None) -> dict:
    """Append one immutable ledger entry and return it."""
    if direction not in {"credit", "debit"}:
        raise LedgerError("Invalid ledger direction")
    amount = round(abs(float(amount)), 2)
    if not math.isfinite(amount) or amount < 0:
        raise LedgerError("Invalid ledger amount")
    if not math.isfinite(float(balance)):
        raise LedgerError("Invalid ledger balance")
    transactions = data.setdefault("transactions", [])
    tx_ref = _unique_reference(data)
    entry = {
        "id": max([t.get("id", 0) for t in transactions if isinstance(t.get("id", 0), int)] + [0]) + 1,
        "reference": tx_ref,
        "transaction_id": tx_ref,
        "user_id": user_id,
        "type": direction,
        "amount": amount,
        "balance": round(float(balance), 2),
        "opening_balance": round(float(opening_balance if opening_balance is not None else balance), 2),
        "closing_balance": round(float(balance), 2),
        "description": (description or "Transaction")[:300],
        "timestamp": datetime.utcnow().isoformat(),
        "payment_method": payment_method,
        "status": status,
        "group_reference": group_reference,
    }
    if card_number:
        entry["card_number"] = str(card_number)
    if card_type:
        entry["card_type"] = card_type
    if company_id is not None:
        entry["company_id"] = int(company_id)
    if metadata:
        entry["metadata"] = metadata
    transactions.append(entry)
    return entry


def debit(data: dict, user_id: int, amount: float, description: str, **kwargs) -> dict:
    amount = _amount(amount)
    user = _user(data, user_id)
    before = _balance(user)
    if before < amount:
        raise LedgerError("Insufficient balance")
    user["balance"] = round(before - amount, 2)
    return post(data, user_id, "debit", amount, user["balance"], description,
                opening_balance=before, **kwargs)


def credit(data: dict, user_id: int, amount: float, description: str, **kwargs) -> dict:
    amount = _amount(amount)
    user = _user(data, user_id)
    before = _balance(user)
    user["balance"] = round(before + amount, 2)
    return post(data, user_id, "credit", amount, user["balance"], description,
                opening_balance=before, **kwargs)


def _idempotent(data: dict, key: str | None):
    if not key:
        return None
    return data.setdefault("ledger_idempotency", {}).get(str(key))


def _remember(data: dict, key: str | None, result: dict) -> None:
    if not key:
        return
    table = data.setdefault("ledger_idempotency", {})
    table[str(key)] = result
    # Keep the table bounded on a long-running local install.
    if len(table) > 2000:
        for old_key in list(table)[:500]:
            table.pop(old_key, None)


def transfer(data: dict, sender_id: int, recipient_id: int, amount: float,
             description: str, *, idempotency_key: str | None = None,
             payment_method: str = "bank_account") -> dict:
    """Move money between two bank accounts exactly once."""
    cached = _idempotent(data, idempotency_key)
    if cached:
        return cached
    amount = _amount(amount)
    if sender_id == recipient_id:
        raise LedgerError("Cannot transfer to the same account")
    sender = _user(data, sender_id)
    recipient = _user(data, recipient_id)
    sender_before = _balance(sender)
    recipient_before = _balance(recipient)
    if sender_before < amount:
        raise LedgerError("Insufficient balance")
    sender["balance"] = round(sender_before - amount, 2)
    recipient["balance"] = round(recipient_before + amount, 2)
    group = reference("TRF")
    debit_entry = post(data, sender_id, "debit", amount, sender["balance"], description,
                       payment_method=payment_method, opening_balance=sender_before,
                       group_reference=group)
    credit_entry = post(data, recipient_id, "credit", amount, recipient["balance"],
                        f"Transfer from {sender.get('username', 'account')}",
                        payment_method=payment_method, opening_balance=recipient_before,
                        group_reference=group)
    result = {
        "success": True,
        "amount": amount,
        "sender_balance": sender["balance"],
        "recipient_balance": recipient["balance"],
        "debit_reference": debit_entry["reference"],
        "credit_reference": credit_entry["reference"],
        "transaction_id": debit_entry["id"],
        "group_reference": group,
    }
    _remember(data, idempotency_key, result)
    return result


def _find_card(data: dict, card_type: str, card_number: str):
    collection = {"debit": "debit_cards", "prepaid": "prepaid_cards",
                  "credit": "credit_cards"}.get(card_type)
    if not collection:
        raise LedgerError("Unsupported card type")
    card = next((c for c in data.get(collection, [])
                 if str(c.get("card_number")) == str(card_number)), None)
    if card is None:
        raise LedgerError("Card not found")
    return card


def _card_status(card: dict) -> str:
    return card.get("status") or ("active" if card.get("is_active", True) else "inactive")


def _check_card(card: dict, card_type: str, pin: str | None, require_pin: bool = True) -> None:
    if _card_status(card) != "active" or not card.get("is_active", True):
        raise LedgerError("This card is not active")
    if card.get("activation_status") == "pending" or card.get("pin_set") is False:
        raise LedgerError("This card must be activated and given a private PIN before use")
    expiry = card.get("expiry_date")
    if expiry:
        try:
            month, year = str(expiry).split("/")
            expiry_dt = datetime(2000 + int(year), int(month), 1)
            next_month = datetime(expiry_dt.year + (1 if expiry_dt.month == 12 else 0),
                                  1 if expiry_dt.month == 12 else expiry_dt.month + 1, 1)
            if datetime.utcnow() >= next_month:
                raise LedgerError("This card has expired")
        except (ValueError, TypeError):
            raise LedgerError("This card has an invalid expiry date")
    if require_pin:
        if not pin:
            raise LedgerError("Card PIN is required")
        pin_hash = card.get("pin_hash")
        if not pin_hash or not check_password_hash(pin_hash, str(pin)):
            raise LedgerError("Invalid card PIN")


def _card_ledger(data: dict, card: dict, card_type: str, direction: str, amount: float,
                 balance: float, description: str, payment_method: str) -> dict:
    entry = post(data, card.get("user_id"), direction, amount, balance, description,
                 payment_method=payment_method, card_number=card.get("card_number"),
                 card_type=card_type)
    card["last_transaction_at"] = entry["timestamp"]
    return entry


def charge_card(data: dict, user_id: int, card_type: str, card_number: str,
                amount: float, description: str, *, pin: str | None = None,
                idempotency_key: str | None = None,
                allow_any_owner: bool = False) -> dict:
    """Charge a debit, prepaid, or credit card through one code path.

    ``allow_any_owner`` is used only after a card QR has been scanned: the
    bearer of the physical/virtual card authorises the charge with its PIN.
    """
    cached = _idempotent(data, idempotency_key)
    if cached:
        return cached
    amount = _amount(amount)
    card = _find_card(data, card_type, card_number)
    owner_id = card.get("user_id")
    if not allow_any_owner and owner_id != user_id:
        raise LedgerError("This card does not belong to your account")
    card_owner = _user(data, owner_id)
    if card_owner.get("is_frozen") or card_owner.get("account_status") == "inactive":
        raise LedgerError("This card owner's account is frozen or inactive")
    _check_card(card, card_type, pin, require_pin=True)

    if card_type == "debit":
        user = _user(data, owner_id)
        before = _balance(user)
        if before < amount:
            raise LedgerError("Insufficient bank balance")
        spent = float(card.get("spent_today", 0) or 0)
        today = datetime.utcnow().date().isoformat()
        if card.get("last_spend_date") != today:
            spent = 0.0
        per_txn = float(card.get("per_transaction_limit", 0) or 0)
        daily = float(card.get("daily_limit", 0) or 0)
        if not all(math.isfinite(value) for value in (spent, per_txn, daily)):
            raise LedgerError("Card spending limits are invalid")
        if per_txn and amount > per_txn:
            raise LedgerError(f"Amount exceeds the per-transaction limit of {per_txn:.2f} BRAD")
        if daily and spent + amount > daily:
            raise LedgerError(f"Amount exceeds the daily limit of {daily:.2f} BRAD")
        user["balance"] = round(before - amount, 2)
        card["spent_today"] = round(spent + amount, 2)
        card["last_spend_date"] = today
        entry = _card_ledger(data, card, card_type, "debit", amount, user["balance"],
                             description, "debit_card")
        result = {"success": True, "amount": amount, "balance": user["balance"],
                  "reference": entry["reference"], "transaction_id": entry["id"]}
    elif card_type == "prepaid":
        before = float(card.get("balance", 0))
        if not math.isfinite(before) or before < amount:
            raise LedgerError("Insufficient prepaid card balance")
        card["balance"] = round(before - amount, 2)
        entry = _card_ledger(data, card, card_type, "debit", amount, card["balance"],
                             description, "prepaid_card")
        result = {"success": True, "amount": amount, "balance": card["balance"],
                  "reference": entry["reference"], "transaction_id": entry["id"]}
    elif card_type == "credit":
        available = float(card.get("available_credit", 0))
        outstanding = float(card.get("outstanding_balance", 0))
        if not math.isfinite(available) or not math.isfinite(outstanding):
            raise LedgerError("Credit card balance is invalid")
        if available < amount:
            raise LedgerError("Insufficient available credit")
        card["available_credit"] = round(available - amount, 2)
        card["outstanding_balance"] = round(outstanding + amount, 2)
        entry = _card_ledger(data, card, card_type, "debit", amount, card["available_credit"],
                             description, "credit_card")
        result = {"success": True, "amount": amount, "balance": card["available_credit"],
                  "outstanding_balance": card["outstanding_balance"],
                  "reference": entry["reference"], "transaction_id": entry["id"]}
    else:
        raise LedgerError("Unsupported card type")
    _remember(data, idempotency_key, result)
    return result


def pay_credit_card(data: dict, user_id: int, card_number: str, amount: float,
                    description: str, *, idempotency_key: str | None = None) -> dict:
    cached = _idempotent(data, idempotency_key)
    if cached:
        return cached
    amount = _amount(amount)
    card = _find_card(data, "credit", card_number)
    if card.get("user_id") != user_id:
        raise LedgerError("This card does not belong to your account")
    _check_card(card, "credit", None, require_pin=False)
    outstanding = float(card.get("outstanding_balance", 0))
    if not math.isfinite(outstanding):
        raise LedgerError("Credit card balance is invalid")
    if outstanding <= 0:
        raise LedgerError("This card has no outstanding balance")
    amount = round(min(amount, outstanding), 2)
    user = _user(data, user_id)
    before = _balance(user)
    if before < amount:
        raise LedgerError("Insufficient bank balance")
    user["balance"] = round(before - amount, 2)
    card["outstanding_balance"] = round(outstanding - amount, 2)
    card["available_credit"] = round(float(card.get("available_credit", 0)) + amount, 2)
    entry = _card_ledger(data, card, "credit", "credit", amount, card["outstanding_balance"],
                         description, "bank_account")
    bank_entry = post(data, user_id, "debit", amount, user["balance"], description,
                      payment_method="bank_account", opening_balance=before)
    result = {"success": True, "amount": amount, "outstanding_balance": card["outstanding_balance"],
              "balance": user["balance"], "reference": bank_entry["reference"],
              "card_reference": entry["reference"], "transaction_id": bank_entry["id"]}
    _remember(data, idempotency_key, result)
    return result


def pay_to_card(data: dict, card_type: str, card_number: str, amount: float,
                description: str, *, idempotency_key: str | None = None) -> dict:
    """Credit a recipient card (used by QR payments)."""
    cached = _idempotent(data, idempotency_key)
    if cached:
        return cached
    amount = _amount(amount)
    card = _find_card(data, card_type, card_number)
    if _card_status(card) != "active" or not card.get("is_active", True):
        raise LedgerError("Recipient card is not active")
    if _user(data, card.get("user_id")).get("is_frozen"):
        raise LedgerError("Recipient card owner's account is frozen")
    if card_type == "prepaid":
        before = float(card.get("balance", 0))
        if not math.isfinite(before):
            raise LedgerError("Prepaid card balance is invalid")
        card["balance"] = round(before + amount, 2)
        entry = _card_ledger(data, card, card_type, "credit", amount, card["balance"],
                             description, "prepaid_card")
        result = {"success": True, "amount": amount, "balance": card["balance"],
                  "reference": entry["reference"], "transaction_id": entry["id"]}
    elif card_type == "credit":
        outstanding = float(card.get("outstanding_balance", 0))
        available = float(card.get("available_credit", 0))
        if not math.isfinite(outstanding) or not math.isfinite(available):
            raise LedgerError("Credit card balance is invalid")
        if outstanding <= 0:
            raise LedgerError("This credit card has no outstanding balance")
        if amount > outstanding:
            raise LedgerError("Payment exceeds the card's outstanding balance")
        card["outstanding_balance"] = round(outstanding - amount, 2)
        card["available_credit"] = round(available + amount, 2)
        entry = _card_ledger(data, card, card_type, "credit", amount,
                             card["outstanding_balance"], description, "credit_card")
        result = {"success": True, "amount": amount, "outstanding_balance": card["outstanding_balance"],
                  "reference": entry["reference"], "transaction_id": entry["id"]}
    elif card_type == "debit":
        user = _user(data, card.get("user_id"))
        before = _balance(user)
        user["balance"] = round(before + amount, 2)
        entry = _card_ledger(data, card, card_type, "credit", amount, user["balance"],
                             description, "debit_card")
        result = {"success": True, "amount": amount, "balance": user["balance"],
                  "reference": entry["reference"], "transaction_id": entry["id"]}
    else:
        raise LedgerError("Unsupported card type")
    _remember(data, idempotency_key, result)
    return result


def refund_payment(data: dict, user_id: int, payment_method: str, amount: float,
                   description: str, *, source_id: str | None = None,
                   idempotency_key: str | None = None) -> dict:
    """Refund a charge to the original payment source."""
    cached = _idempotent(data, idempotency_key)
    if cached:
        return cached
    amount = _amount(amount)
    method = (payment_method or "balance").lower()
    if method in {"credit", "credit_card"} and source_id:
        card = _find_card(data, "credit", source_id)
        if card.get("user_id") != user_id:
            raise LedgerError("Refund card does not belong to this account")
        outstanding = float(card.get("outstanding_balance", 0))
        if not math.isfinite(outstanding):
            raise LedgerError("Credit card balance is invalid")
        if outstanding <= 0:
            entry = credit(data, user_id, amount, description, payment_method="refund")
        else:
            card_refund = round(min(amount, outstanding), 2)
            card["outstanding_balance"] = round(outstanding - card_refund, 2)
            card["available_credit"] = round(float(card.get("available_credit", 0)) + card_refund, 2)
            entry = _card_ledger(data, card, "credit", "credit", card_refund,
                                 card["outstanding_balance"], description, "refund")
            remainder = round(amount - card_refund, 2)
            if remainder > 0:
                credit(data, user_id, remainder, description, payment_method="refund")
    elif method in {"prepaid", "prepaid_card"} and source_id:
        card = _find_card(data, "prepaid", source_id)
        if card.get("user_id") != user_id:
            raise LedgerError("Refund card does not belong to this account")
        if _card_status(card) != "active" or not card.get("is_active", True):
            entry = credit(data, user_id, amount, description, payment_method="refund")
        else:
            balance = float(card.get("balance", 0))
            if not math.isfinite(balance):
                raise LedgerError("Prepaid card balance is invalid")
            card["balance"] = round(balance + amount, 2)
            entry = _card_ledger(data, card, "prepaid", "credit", amount,
                                 card["balance"], description, "refund")
    else:
        entry = credit(data, user_id, amount, description, payment_method="refund")
    result = {"success": True, "amount": amount, "reference": entry["reference"],
              "transaction_id": entry["id"]}
    _remember(data, idempotency_key, result)
    return result
