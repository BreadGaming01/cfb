"""Bulk account, card, credential and report services.

All writes are grouped into bounded transactions. Plaintext credentials are
returned once to the caller and stored only as a Fernet-encrypted one-time
distribution payload; card PDFs never contain passwords or PINs.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import secrets
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash

from models import CreditCard, User, _append_transaction
from models_extra import DebitCard
from utils.db import db

MAX_BULK_ACCOUNTS = 5000
CHUNK_SIZE = 100
ACCOUNT_TYPES = ("standard", "premium", "student", "business", "savings")
ACCOUNT_CATEGORIES = ("retail", "corporate", "sme", "student", "staff", "vip")
PERMISSIONS = ("transfers", "cards", "payments", "loans", "stocks", "savings")
CARD_DESIGNS = ("classic", "premium", "heritage", "minimal")
CARD_TYPES = ("debit", "credit")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_ .-]{3,40}$")


class BulkError(ValueError):
    """A user-correctable bulk operation error."""


def _now() -> str:
    return datetime.utcnow().isoformat()


def _batch_id(prefix: str) -> str:
    return f"{prefix}-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3)}"


def _hash_password(password: str, method: str | None = None) -> str:
    return generate_password_hash(password, method=method or os.environ.get(
        "BULK_PASSWORD_HASH_METHOD", "pbkdf2:sha256:260000"))


def _hash_pin(pin: str) -> str:
    # PINs are rate-limited at the API layer; a bounded PBKDF2 work factor keeps
    # thousand-card batches usable without storing or emailing plaintext PINs.
    return generate_password_hash(pin, method=os.environ.get(
        "BULK_CARD_PIN_HASH_METHOD", "pbkdf2:sha256:100000"))


def _slug(value: str, fallback: str = "account") -> str:
    value = re.sub(r"[^A-Za-z0-9._ -]+", "", str(value or "")).strip()
    value = re.sub(r"\s+", ".", value).strip(".")
    return (value or fallback)[:32]


def _unique(existing: set, factory, label: str, attempts: int = 250) -> str:
    for _ in range(attempts):
        candidate = factory()
        if candidate not in existing:
            existing.add(candidate)
            return candidate
    raise BulkError(f"Unable to allocate a unique {label}")


def _digits(existing: set, digits: int, label: str) -> str:
    low = 10 ** (digits - 1)
    high = 10 ** digits - 1
    return _unique(existing, lambda: str(secrets.randbelow(high - low + 1) + low), label)


def _parse_permissions(value) -> list:
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = re.split(r"[,;| ]+", str(value or ""))
    return [item.strip().lower() for item in items
            if item and item.strip().lower() in PERMISSIONS]


def _parse_balance(value) -> float:
    try:
        amount = float(value or 0)
    except (TypeError, ValueError) as exc:
        raise BulkError("Opening balance must be a number") from exc
    if not math.isfinite(amount) or amount < 0:
        raise BulkError("Opening balance must be a non-negative number")
    return round(amount, 2)


def _account_type(value) -> str:
    value = str(value or "standard").strip().lower()
    return value if value in ACCOUNT_TYPES else "standard"


def _account_category(value) -> str:
    value = str(value or "retail").strip().lower()
    return value if value in ACCOUNT_CATEGORIES else "retail"


def _temp_password() -> str:
    return f"{secrets.token_urlsafe(9)}{secrets.randbelow(10)}"


def _temp_pin() -> str:
    return f"{secrets.randbelow(9000) + 1000}"


def _card_number(existing: set) -> str:
    def factory():
        return "4" + "".join(str(secrets.randbelow(10)) for _ in range(15))
    return _unique(existing, factory, "card number")


def _store_credentials(batch_id: str, kind: str, records: list, actor_id: int | None) -> None:
    if not records:
        return
    payload = json.dumps(records, separators=(",", ":")).encode("utf-8")
    db.insert("bulk_credentials", {
        "batch_id": batch_id,
        "kind": kind,
        "record_count": len(records),
        "payload": db.fernet.encrypt(payload).decode(),
        "created_at": _now(),
        "created_by": actor_id,
        "downloaded_at": None,
    })


def get_credentials(batch_id: str) -> tuple[dict | None, list]:
    record = db.find_one("bulk_credentials", {"batch_id": str(batch_id)})
    if not record or not record.get("payload"):
        return record, []
    try:
        payload = db.fernet.decrypt(str(record["payload"]).encode()).decode()
        return record, json.loads(payload)
    except Exception as exc:
        raise BulkError("The credential report could not be decrypted") from exc


def mark_credentials_downloaded(batch_id: str) -> None:
    record = db.find_one("bulk_credentials", {"batch_id": str(batch_id)})
    if not record:
        return
    db.update_one("bulk_credentials", {"id": record["id"]}, {
        "payload": None,
        "downloaded_at": _now(),
    })


def _record_batch(record: dict) -> dict:
    return db.insert("bulk_batches", record)


def _existing_identity_sets(data: dict) -> dict:
    users = data.get("users", [])
    cards = (data.get("debit_cards", []) + data.get("credit_cards", [])
             + data.get("prepaid_cards", []))
    return {
        "usernames": {(u.get("username") or "").lower() for u in users if u.get("username")},
        "emails": {(u.get("email") or "").lower() for u in users if u.get("email")},
        "account_numbers": {str(u.get("account_number")) for u in users if u.get("account_number")},
        "cif_numbers": {str(u.get("cif_number")) for u in users if u.get("cif_number")},
        "card_numbers": {str(c.get("card_number")) for c in cards if c.get("card_number")},
        "card_tokens": {str(c.get("card_token")) for c in cards if c.get("card_token")},
        "card_references": {str(c.get("card_reference")) for c in cards if c.get("card_reference")},
    }


def _build_account_records(rows: list, defaults: dict, sets: dict,
                           hash_method: str | None = None) -> tuple[list, list, list]:
    created = []
    failures = []
    duplicates = []
    for index, row in enumerate(rows, start=1):
        try:
            requested_username = (row.get("username") or "").strip()
            requested_email = (row.get("email") or "").strip().lower()
            full_name = (row.get("full_name") or row.get("name") or requested_username
                         or f"Bulk Account {index}").strip()
            if requested_username:
                if not USERNAME_RE.match(requested_username):
                    raise BulkError("Username must be 3-40 characters")
                if requested_username.lower() in sets["usernames"]:
                    duplicates.append({"row": index, "value": requested_username,
                                       "reason": "Duplicate username"})
                    continue
                username = requested_username
            else:
                base = _slug(full_name, defaults.get("prefix") or "bulk")
                username = _unique(sets["usernames"],
                                   lambda base=base: f"{base}{secrets.randbelow(9000) + 1000}".lower(),
                                   "username")
            sets["usernames"].add(username.lower())

            if requested_email:
                if not EMAIL_RE.match(requested_email):
                    raise BulkError("Invalid email address")
                if requested_email in sets["emails"]:
                    duplicates.append({"row": index, "value": requested_email,
                                       "reason": "Duplicate email"})
                    continue
                email = requested_email
            else:
                domain = (defaults.get("email_domain") or "example.com").strip().lower()
                if not EMAIL_RE.match(f"x@{domain}"):
                    domain = "example.com"
                base = _slug(username, "account").lower()
                email = _unique(sets["emails"],
                                lambda base=base, domain=domain: f"{base}{secrets.randbelow(9000) + 1000}@{domain}",
                                "email")
            sets["emails"].add(email)

            account_number = _digits(sets["account_numbers"], 8, "account number")
            cif_number = _digits(sets["cif_numbers"], 11, "CIF number")
            opening_balance = _parse_balance(
                row.get("opening_balance") or defaults.get("opening_balance", 0))
            password = _temp_password()
            now = _now()
            user_data = {
                "username": username,
                "full_name": full_name[:100],
                "email": email,
                "phone": (row.get("phone") or "").strip()[:30],
                "address": (row.get("address") or "").strip()[:300],
                "password_hash": _hash_password(password, hash_method),
                "balance": opening_balance,
                "created_at": now,
                "is_admin": False,
                "account_number": account_number,
                "cif_number": cif_number,
                "dob": (row.get("dob") or "").strip() or None,
                "profile_photo": None,
                "is_frozen": False,
                "account_status": "active",
                "account_type": _account_type(row.get("account_type") or defaults.get("account_type")),
                "account_category": _account_category(row.get("account_category") or defaults.get("account_category")),
                "permissions": _parse_permissions(row.get("permissions") or defaults.get("permissions")),
                "must_change_password": True,
                "credential_issued_at": now,
                "activated_at": None,
                "auto_salary_enabled": False,
                "salary_amount": 0.0,
                "last_salary_time": None,
                "last_spin": None,
            }
            created.append({
                "user": user_data,
                "credential": {
                    "username": username,
                    "full_name": full_name[:100],
                    "email": email,
                    "account_number": account_number,
                    "cif_number": cif_number,
                    "temporary_password": password,
                    "opening_balance": opening_balance,
                    "created_at": now,
                },
            })
        except BulkError as exc:
            failures.append({"row": index, "reason": str(exc)})
        except Exception as exc:
            failures.append({"row": index, "reason": f"{type(exc).__name__}: {exc}"})
    return created, failures, duplicates


def create_accounts(admin_id: int | None, count: int | None = None, *,
                    names: list | None = None, prefix: str = "bulk",
                    email_domain: str = "example.com", account_type: str = "standard",
                    account_category: str = "retail", permissions=None,
                    opening_balance: float = 0.0, rows: list | None = None,
                    hash_method: str | None = None) -> dict:
    """Create accounts in bounded chunks and return a complete summary."""
    if rows is not None:
        requested = len(rows)
        if requested > MAX_BULK_ACCOUNTS:
            raise BulkError(f"A single batch is limited to {MAX_BULK_ACCOUNTS} accounts")
    else:
        names = [name.strip() for name in (names or []) if str(name).strip()]
        requested = len(names) if names else int(count or 0)
        if requested < 1:
            raise BulkError("Enter at least one account to generate")
        if requested > MAX_BULK_ACCOUNTS:
            raise BulkError(f"A single batch is limited to {MAX_BULK_ACCOUNTS} accounts")
        rows = []
        for index in range(requested):
            full_name = names[index] if index < len(names) else f"{prefix.title()} Account {index + 1}"
            rows.append({
                "full_name": full_name,
                "opening_balance": opening_balance,
                "account_type": account_type,
                "account_category": account_category,
                "permissions": permissions,
            })

    started = _now()
    batch_id = _batch_id("ACC")
    with db.atomic() as data:
        sets = _existing_identity_sets(data)
    defaults = {
        "prefix": prefix,
        "email_domain": email_domain,
        "account_type": account_type,
        "account_category": account_category,
        "permissions": permissions,
        "opening_balance": opening_balance,
    }
    candidates, failures, duplicates = _build_account_records(rows, defaults, sets, hash_method)
    created = []
    for start in range(0, len(candidates), CHUNK_SIZE):
        chunk = candidates[start:start + CHUNK_SIZE]
        try:
            with db.atomic() as data:
                users = data.setdefault("users", [])
                next_id = max([u.get("id", 0) for u in users
                               if isinstance(u.get("id", 0), int)] + [0]) + 1
                for item in chunk:
                    user_data = dict(item["user"])
                    user_data["id"] = next_id
                    next_id += 1
                    users.append(user_data)
                    if user_data["balance"] > 0:
                        _append_transaction(data, user_data["id"], "credit",
                                            user_data["balance"], user_data["balance"],
                                            "Opening balance — bulk account creation")
                    created.append({
                        "id": user_data["id"],
                        "username": user_data["username"],
                        "email": user_data["email"],
                        "account_number": user_data["account_number"],
                        "cif_number": user_data["cif_number"],
                        "account_type": user_data["account_type"],
                        "account_category": user_data["account_category"],
                        "opening_balance": user_data["balance"],
                        "created_at": user_data["created_at"],
                    })
        except Exception as exc:
            failures.append({"row": start + 1,
                             "reason": f"Chunk rolled back: {type(exc).__name__}: {exc}"})

    credentials = [item["credential"] for item in candidates
                   if item["credential"]["account_number"] in
                   {row["account_number"] for row in created}]
    finished = _now()
    summary = {
        "batch_id": batch_id,
        "kind": "accounts",
        "requested": requested,
        "created_count": len(created),
        "failed_count": len(failures),
        "duplicate_count": len(duplicates),
        "created": created,
        "failures": failures,
        "duplicates": duplicates,
        "account_numbers": [row["account_number"] for row in created],
        "user_ids": [row["id"] for row in created],
        "started_at": started,
        "finished_at": finished,
        "created_by": admin_id,
    }
    _record_batch({**summary, "created": created[:200]})
    _store_credentials(batch_id, "accounts", credentials, admin_id)
    return {**summary, "credentials_available": bool(credentials)}


def _card_types(value) -> list:
    value = str(value or "debit").strip().lower()
    if value == "both":
        return ["debit", "credit"]
    return [value] if value in CARD_TYPES else ["debit"]


def _card_collection(card_type: str) -> str:
    return "credit_cards" if card_type == "credit" else "debit_cards"


def _resolve_card_users(data: dict, user_ids=None, target: str = "selected",
                        include_admins: bool = False,
                        card_types=("debit",)) -> list:
    users = [u for u in data.get("users", [])
             if include_admins or not u.get("is_admin")]
    if target == "all":
        return users
    if target == "no_card":
        existing = {
            card_type: {c.get("user_id") for c in data.get(_card_collection(card_type), [])
                        if c.get("status") != "archived"}
            for card_type in card_types
        }
        return [u for u in users
                if any(u.get("id") not in existing[card_type]
                       for card_type in card_types)]
    wanted = {int(uid) for uid in (user_ids or []) if str(uid).isdigit()}
    return [u for u in users if u.get("id") in wanted]


def _expiry(months: int | None = None) -> str:
    months = max(1, min(int(months or 48), 120))
    return (datetime.utcnow() + timedelta(days=30 * months)).strftime("%m/%y")


def create_cards(admin_id: int | None, *, target: str = "selected",
                 user_ids=None, allow_multiple: bool = False,
                 design: str = "classic", is_premium: bool = False,
                 expiry_months: int = 48, daily_limit: float = 50000.0,
                 per_transaction_limit: float = 25000.0,
                 name_source: str = "full_name", include_admins: bool = False,
                 card_type: str = "debit", credit_limit: float = 100000.0,
                 interest_rate: float = 18.0,
                 hash_method: str | None = None) -> dict:
    """Issue debit, credit, or both card types in bounded atomic chunks."""
    started = _now()
    card_batch_id = _batch_id("CARD")
    types = _card_types(card_type)
    try:
        credit_limit = float(credit_limit or 0)
        interest_rate = float(interest_rate or 0)
    except (TypeError, ValueError) as exc:
        raise BulkError("Credit limit and interest rate must be numbers") from exc
    if not math.isfinite(credit_limit) or credit_limit <= 0:
        raise BulkError("Credit limit must be a positive number")
    if not math.isfinite(interest_rate) or interest_rate < 0:
        raise BulkError("Interest rate must be a non-negative number")

    with db.atomic() as data:
        sets = _existing_identity_sets(data)
        users = _resolve_card_users(data, user_ids, target, include_admins, types)
        existing_by_type = {
            kind: {c.get("user_id") for c in data.get(_card_collection(kind), [])
                   if c.get("status") == "active"}
            for kind in types
        }

    design = (design or "classic").strip().lower()
    if design not in CARD_DESIGNS:
        design = "classic"
    failures = []
    duplicates = []
    candidates = []
    for user in users:
        for kind in types:
            if not allow_multiple and user.get("id") in existing_by_type[kind]:
                duplicates.append({"user_id": user.get("id"),
                                   "username": user.get("username"),
                                   "card_type": kind,
                                   "reason": f"User already has an active {kind} card"})
                continue
            try:
                card_number = _card_number(sets["card_numbers"])
                token = _unique(sets["card_tokens"],
                                lambda: secrets.token_urlsafe(24), "card token")
                prefix = "CFB-C" if kind == "credit" else "CFB-D"
                reference = _unique(sets["card_references"],
                                    lambda prefix=prefix: f"{prefix}-{secrets.token_hex(4).upper()}",
                                    "card reference")
                pin = _temp_pin()
                expiry_date = _expiry(expiry_months)
                holder = ((user.get("full_name") or user.get("username"))
                          if name_source == "full_name" else user.get("username"))
                common = {
                    "card_number": card_number,
                    "user_id": user.get("id"),
                    "card_holder_name": (holder or user.get("username"))[:100],
                    "created_at": _now(),
                    "is_active": True,
                    "status": "active",
                    "pin_hash": _hash_pin(pin),
                    "pin_print_enc": db.fernet.encrypt(pin.encode()).decode(),
                    "expiry_date": expiry_date,
                    "card_token": token,
                    "card_reference": reference,
                    "design": design,
                    "is_premium": bool(is_premium),
                    "activation_status": "pending",
                    "pin_set": False,
                    "issued_batch_id": card_batch_id,
                    "daily_limit": round(float(daily_limit or 0), 2),
                    "per_transaction_limit": round(float(per_transaction_limit or 0), 2),
                }
                if kind == "credit":
                    common.update({
                        "credit_limit": round(credit_limit, 2),
                        "available_credit": round(credit_limit, 2),
                        "interest_rate": round(interest_rate, 2),
                        "minimum_payment": 0.0,
                        "outstanding_balance": 0.0,
                        "last_statement_date": None,
                        "due_date": (datetime.utcnow() + timedelta(days=30)).strftime("%Y-%m-%d"),
                    })
                else:
                    common.update({"spent_today": 0.0, "last_spend_date": None})
                candidates.append({
                    "user_id": user.get("id"),
                    "username": user.get("username"),
                    "full_name": holder,
                    "card_type": kind,
                    "collection": _card_collection(kind),
                    "card": common,
                    "credential": {
                        "user_id": user.get("id"),
                        "username": user.get("username"),
                        "full_name": holder,
                        "card_type": kind,
                        "card_number": card_number,
                        "card_reference": reference,
                        "expiry_date": expiry_date,
                        "initial_pin": pin,
                        "activation_status": "pending",
                        "created_at": _now(),
                    },
                })
            except Exception as exc:
                failures.append({"user_id": user.get("id"),
                                 "username": user.get("username"),
                                 "card_type": kind,
                                 "reason": f"{type(exc).__name__}: {exc}"})

    created = []
    for start in range(0, len(candidates), CHUNK_SIZE):
        chunk = candidates[start:start + CHUNK_SIZE]
        try:
            with db.atomic() as data:
                for item in chunk:
                    cards = data.setdefault(item["collection"], [])
                    next_id = max([c.get("id", 0) for c in cards
                                   if isinstance(c.get("id", 0), int)] + [0]) + 1
                    card_data = dict(item["card"])
                    card_data["id"] = next_id
                    cards.append(card_data)
                    created.append({
                        "id": card_data["id"],
                        "user_id": item["user_id"],
                        "username": item["username"],
                        "full_name": item["full_name"],
                        "card_type": item["card_type"],
                        "created_at": card_data["created_at"],
                        "card_number": card_data["card_number"],
                        "card_reference": card_data["card_reference"],
                        "expiry_date": card_data["expiry_date"],
                        "design": card_data["design"],
                        "is_premium": card_data["is_premium"],
                    })
        except Exception as exc:
            failures.append({"row": start + 1,
                             "reason": f"Chunk rolled back: {type(exc).__name__}: {exc}"})

    created_numbers = {row["card_number"] for row in created}
    credentials = [item["credential"] for item in candidates
                   if item["credential"]["card_number"] in created_numbers]
    summary = {
        "batch_id": card_batch_id,
        "kind": "cards",
        "card_type": "both" if len(types) > 1 else types[0],
        "card_types": types,
        "requested": len(users),
        "created_count": len(created),
        "failed_count": len(failures),
        "duplicate_count": len(duplicates),
        "created": created,
        "failures": failures,
        "duplicates": duplicates,
        "user_ids": list(dict.fromkeys(row["user_id"] for row in created)),
        "started_at": started,
        "finished_at": _now(),
        "created_by": admin_id,
        "card_batch_id": card_batch_id,
    }
    _record_batch({**summary, "created": created[:200]})
    _store_credentials(card_batch_id, "cards", credentials, admin_id)
    return {**summary, "credentials_available": bool(credentials)}


def ensure_cards_for_users(admin_id: int | None, user_ids: list, **kwargs) -> dict:
    return create_cards(admin_id, target="selected", user_ids=user_ids,
                        allow_multiple=False, **kwargs)


def cards_for_users(user_ids: list, *, ensure: bool = True, admin_id: int | None = None,
                    design: str = "classic", is_premium: bool = False,
                    expiry_months: int = 48, daily_limit: float = 50000.0,
                    per_transaction_limit: float = 25000.0) -> tuple[list, dict | None]:
    ids = [int(uid) for uid in user_ids if str(uid).isdigit()]
    if not ids:
        return [], None
    cards = DebitCard.get_all()
    by_user = {}
    for card in cards:
        if card.user_id in ids and card.status != "archived":
            by_user.setdefault(card.user_id, []).append(card)
    missing = [uid for uid in ids if uid not in by_user]
    summary = None
    if missing and ensure:
        summary = create_cards(admin_id, target="selected", user_ids=missing,
                               allow_multiple=False, design=design,
                               is_premium=is_premium, expiry_months=expiry_months,
                               daily_limit=daily_limit,
                               per_transaction_limit=per_transaction_limit)
        cards = DebitCard.get_all()
        by_user = {}
        for card in cards:
            if card.user_id in ids and card.status != "archived":
                by_user.setdefault(card.user_id, []).append(card)
    selected = []
    for uid in ids:
        user_cards = sorted(by_user.get(uid, []), key=lambda c: (c.status != "active", c.id))
        if user_cards:
            selected.append((uid, user_cards[0]))
    return selected, summary


def cards_for_printing(user_ids: list, card_type: str = "debit", *,
                       ensure: bool = True, admin_id: int | None = None,
                       design: str = "classic", is_premium: bool = False,
                       expiry_months: int = 48, daily_limit: float = 50000.0,
                       per_transaction_limit: float = 25000.0,
                       credit_limit: float = 100000.0,
                       interest_rate: float = 18.0) -> tuple[list, dict | None]:
    """Return every printable card for each user, issuing missing types first."""
    ids = [int(uid) for uid in user_ids if str(uid).isdigit()]
    if not ids:
        return [], None
    types = _card_types(card_type)
    models = {kind: CreditCard if kind == "credit" else DebitCard for kind in types}
    by_type = {}
    missing = set()
    for kind, model in models.items():
        by_user = {}
        for card in model.get_all():
            if card.user_id in ids and card.status != "archived":
                by_user.setdefault(card.user_id, []).append(card)
        by_type[kind] = by_user
        missing.update(uid for uid in ids if uid not in by_user)
    summary = None
    if missing and ensure:
        summary = create_cards(
            admin_id, target="selected", user_ids=sorted(missing),
            allow_multiple=False, design=design, is_premium=is_premium,
            expiry_months=expiry_months, daily_limit=daily_limit,
            per_transaction_limit=per_transaction_limit,
            include_admins=True, card_type=card_type,
            credit_limit=credit_limit, interest_rate=interest_rate)
        by_type = {}
        for kind, model in models.items():
            by_user = {}
            for card in model.get_all():
                if card.user_id in ids and card.status != "archived":
                    by_user.setdefault(card.user_id, []).append(card)
            by_type[kind] = by_user
    selected = []
    for kind in types:
        for uid in ids:
            for card in sorted(by_type.get(kind, {}).get(uid, []),
                               key=lambda item: (item.status != "active", item.id)):
                selected.append((uid, card, kind))
    return selected, summary


def bulk_update_users(admin_id: int, user_ids: list, action: str, *,
                      amount: float = 0.0, description: str = "",
                      title: str = "", message: str = "",
                      account_type: str | None = None,
                      account_category: str | None = None,
                      permissions=None) -> dict:
    ids = {int(uid) for uid in user_ids if str(uid).isdigit()}
    if not ids:
        raise BulkError("Select at least one account")
    if admin_id in ids and action in {"delete", "deactivate", "freeze"}:
        raise BulkError("You cannot apply this action to your own account")
    changed = 0
    skipped = []
    credential_records = []
    with db.atomic() as data:
        users = data.get("users", [])
        admins = [u for u in users if u.get("is_admin")]
        for user in users:
            if user.get("id") not in ids:
                continue
            if user.get("is_admin") and action == "delete" and len(admins) <= 1:
                skipped.append({"user_id": user.get("id"), "reason": "Last administrator"})
                continue
            if action == "activate":
                user["account_status"] = "active"
                user["is_frozen"] = False
            elif action == "deactivate":
                user["account_status"] = "inactive"
                user["is_frozen"] = False
            elif action == "freeze":
                user["account_status"] = "frozen"
                user["is_frozen"] = True
            elif action == "unfreeze":
                user["account_status"] = "active"
                user["is_frozen"] = False
            elif action == "set_type":
                if account_type not in ACCOUNT_TYPES:
                    raise BulkError("Invalid account type")
                user["account_type"] = account_type
            elif action == "set_category":
                if account_category not in ACCOUNT_CATEGORIES:
                    raise BulkError("Invalid account category")
                user["account_category"] = account_category
            elif action == "set_permissions":
                user["permissions"] = _parse_permissions(permissions)
            elif action == "adjust_balance":
                try:
                    delta = float(amount)
                except (TypeError, ValueError) as exc:
                    raise BulkError("Balance adjustment must be a number") from exc
                if not math.isfinite(delta) or delta == 0:
                    raise BulkError("Balance adjustment must be a finite non-zero number")
                before = float(user.get("balance", 0))
                after = round(before + delta, 2)
                if after < 0:
                    skipped.append({"user_id": user.get("id"),
                                    "reason": "Adjustment would make balance negative"})
                    continue
                user["balance"] = after
                _append_transaction(data, user.get("id"),
                                    "credit" if delta > 0 else "debit", abs(delta), after,
                                    description or "Administrator bulk balance adjustment")
            elif action == "notify":
                if not title or not message:
                    raise BulkError("A notice title and message are required")
                notices = data.setdefault("notices", [])
                next_notice = max([n.get("id", 0) for n in notices
                                   if isinstance(n.get("id", 0), int)] + [0]) + 1
                notices.append({
                    "id": next_notice,
                    "title": title[:120],
                    "content": message[:2000],
                    "recipient_id": user.get("id"),
                    "created_at": _now(),
                    "is_read": False,
                    "created_by": admin_id,
                })
            elif action == "reset_credentials":
                password = _temp_password()
                user["password_hash"] = _hash_password(password)
                user["must_change_password"] = True
                user["credential_issued_at"] = _now()
                credential_records.append({
                    "user_id": user.get("id"),
                    "username": user.get("username"),
                    "email": user.get("email"),
                    "account_number": user.get("account_number"),
                    "temporary_password": password,
                    "created_at": _now(),
                })
            elif action == "delete":
                pass
            else:
                raise BulkError("Unsupported bulk account action")
            changed += 1
        if action == "delete":
            changed = _delete_users_from_data(data, ids, admin_id)
    credential_batch = None
    if credential_records:
        credential_batch = _batch_id("RESET")
        _store_credentials(credential_batch, "accounts", credential_records, admin_id)
    return {"changed": changed, "skipped": skipped,
            "credential_batch_id": credential_batch}


def _delete_users_from_data(data: dict, ids: set, actor_id: int) -> int:
    user_collections = {
        "transactions": "user_id", "piggy_banks": "user_id", "budgets": "user_id",
        "cart_items": "user_id", "notices": "recipient_id", "chat_messages": "sender_id",
        "debit_cards": "user_id", "prepaid_cards": "user_id", "credit_cards": "user_id",
        "card_requests": "user_id", "autopay_schedules": "user_id",
        "employment_contracts": "employee_id", "job_applications": "applicant_id",
        "movie_bookings": "user_id", "share_holdings": "user_id",
        "sell_orders": "seller_id", "loans": "user_id", "loan_applications": "user_id",
        "course_enrollments": "user_id", "user_tickets": "user_id",
        "vouchers": "created_by", "reports": "user_id", "products": "seller_id",
        "payment_requests": "merchant_user_id", "api_tokens": "user_id",
        "password_reset_tokens": "user_id", "game_saves": "user_id",
        "game_resets": "user_id", "orders": "buyer_id",
    }
    before = len(data.get("users", []))
    data["users"] = [u for u in data.get("users", []) if u.get("id") not in ids]
    for collection, field in user_collections.items():
        if collection in data:
            data[collection] = [item for item in data[collection]
                                if item.get(field) not in ids]
    if "chat_messages" in data:
        data["chat_messages"] = [m for m in data["chat_messages"]
                                 if m.get("receiver_id") not in ids]
    if "orders" in data:
        data["orders"] = [o for o in data["orders"] if o.get("seller_id") not in ids]
    data["autopay_schedules"] = [
        s for s in data.get("autopay_schedules", [])
        if not (s.get("recipient_type") == "user" and s.get("recipient_id") in ids)
    ]
    return before - len(data["users"])


def bulk_update_cards(admin_id: int, card_ids: list, action: str,
                      card_type: str = "debit") -> dict:
    ids = {int(cid) for cid in card_ids if str(cid).isdigit()}
    if not ids:
        raise BulkError("Select at least one card")
    if action not in {"activate", "deactivate", "suspend", "unlock", "archive",
                      "reset_pin", "replace"}:
        raise BulkError("Unsupported bulk card action")
    changed = 0
    credential_records = []
    replacements = []
    with db.atomic() as data:
        collection = _card_collection(card_type)
        cards = data.get(collection, [])
        for card in cards:
            if card.get("id") not in ids:
                continue
            if action == "activate":
                card["status"] = "active"
                card["is_active"] = True
            elif action == "deactivate":
                card["status"] = "inactive"
                card["is_active"] = False
            elif action == "suspend":
                card["status"] = "suspended"
                card["is_active"] = False
            elif action == "unlock":
                card["status"] = "active"
                card["is_active"] = True
            elif action == "archive":
                card["status"] = "archived"
                card["is_active"] = False
                card["archived_at"] = _now()
            elif action == "reset_pin":
                pin = _temp_pin()
                card["pin_hash"] = _hash_pin(pin)
                card["pin_print_enc"] = db.fernet.encrypt(pin.encode()).decode()
                card["pin_set"] = False
                card["activation_status"] = "pending"
                user = next((u for u in data.get("users", [])
                             if u.get("id") == card.get("user_id")), {})
                credential_records.append({
                    "user_id": card.get("user_id"),
                    "username": user.get("username"),
                    "full_name": card.get("card_holder_name"),
                    "card_number": card.get("card_number"),
                    "card_reference": card.get("card_reference"),
                    "expiry_date": card.get("expiry_date"),
                    "initial_pin": pin,
                    "activation_status": "pending",
                    "card_type": card_type,
                    "created_at": _now(),
                })
            elif action == "replace":
                user = next((u for u in data.get("users", [])
                             if u.get("id") == card.get("user_id")), None)
                if not user:
                    continue
                pin = _temp_pin()
                replacements.append((card, user, pin))
                card["status"] = "archived"
                card["is_active"] = False
                card["archived_at"] = _now()
            changed += 1
        if replacements:
            cards = data.setdefault(collection, [])
            next_id = max([c.get("id", 0) for c in cards
                           if isinstance(c.get("id", 0), int)] + [0]) + 1
            sets = _existing_identity_sets(data)
            prefix = "CFB-C" if card_type == "credit" else "CFB-D"
            for old, user, pin in replacements:
                number = _card_number(sets["card_numbers"])
                token = _unique(sets["card_tokens"], lambda: secrets.token_urlsafe(24), "card token")
                reference = _unique(sets["card_references"],
                                    lambda prefix=prefix: f"{prefix}-{secrets.token_hex(4).upper()}",
                                    "card reference")
                new_card = {
                    "id": next_id,
                    "card_number": number,
                    "user_id": user.get("id"),
                    "card_holder_name": (user.get("full_name") or user.get("username"))[:100],
                    "created_at": _now(),
                    "is_active": True,
                    "status": "active",
                    "pin_hash": _hash_pin(pin),
                    "pin_print_enc": db.fernet.encrypt(pin.encode()).decode(),
                    "expiry_date": old.get("expiry_date"),
                    "card_token": token,
                    "card_reference": reference,
                    "design": old.get("design", "classic"),
                    "is_premium": bool(old.get("is_premium")),
                    "activation_status": "pending",
                    "pin_set": False,
                    "issued_batch_id": _batch_id("REPL"),
                    "daily_limit": old.get("daily_limit", 50000.0),
                    "per_transaction_limit": old.get("per_transaction_limit", 25000.0),
                }
                if card_type == "credit":
                    new_card.update({
                        "credit_limit": old.get("credit_limit", 100000.0),
                        "available_credit": old.get("available_credit", old.get("credit_limit", 100000.0)),
                        "interest_rate": old.get("interest_rate", 18.0),
                        "minimum_payment": old.get("minimum_payment", 0.0),
                        "outstanding_balance": old.get("outstanding_balance", 0.0),
                        "last_statement_date": old.get("last_statement_date"),
                        "due_date": (datetime.utcnow() + timedelta(days=30)).strftime("%Y-%m-%d"),
                    })
                else:
                    new_card.update({"spent_today": 0.0, "last_spend_date": None})
                next_id += 1
                cards.append(new_card)
                credential_records.append({
                    "user_id": user.get("id"),
                    "username": user.get("username"),
                    "full_name": new_card["card_holder_name"],
                    "card_number": number,
                    "card_reference": reference,
                    "expiry_date": new_card["expiry_date"],
                    "initial_pin": pin,
                    "activation_status": "pending",
                    "card_type": card_type,
                    "created_at": _now(),
                })
    credential_batch = None
    if credential_records:
        credential_batch = _batch_id("CARDRESET")
        _store_credentials(credential_batch, "cards", credential_records, admin_id)
    return {"changed": changed, "credential_batch_id": credential_batch}


def parse_import_file(file_storage) -> list:
    filename = (file_storage.filename or "").lower()
    if filename.endswith(".xlsx"):
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise BulkError("Excel import requires the openpyxl package") from exc
        file_storage.stream.seek(0)
        wb = load_workbook(file_storage.stream, read_only=True, data_only=True)
        sheet = wb.active
        values = list(sheet.iter_rows(values_only=True))
        if not values:
            return []
        headers = [str(value or "").strip().lower() for value in values[0]]
        rows = []
        for values_row in values[1:]:
            if not any(value is not None and str(value).strip() for value in values_row):
                continue
            rows.append({headers[index]: values_row[index]
                         for index in range(min(len(headers), len(values_row)))
                         if headers[index]})
        wb.close()
    elif filename.endswith(".csv") or filename.endswith(".txt"):
        raw = file_storage.stream.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        rows = []
        for row in csv.DictReader(io.StringIO(text)):
            rows.append({(key or "").strip().lower(): value for key, value in row.items()})
    else:
        raise BulkError("Upload a CSV or XLSX file")
    if len(rows) > MAX_BULK_ACCOUNTS:
        raise BulkError(f"Import is limited to {MAX_BULK_ACCOUNTS} rows")
    return rows


def _csv_cell(value) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in {"=", "+", "-", "@"} else text


def export_accounts_csv(users: list) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["user_id", "full_name", "username", "email", "account_number",
                     "cif_number", "account_type", "account_category", "balance",
                     "status", "permissions", "created_at"])
    for user in users:
        writer.writerow([
            _csv_cell(user.get("id")), _csv_cell(user.get("full_name") or user.get("username")),
            _csv_cell(user.get("username")), _csv_cell(user.get("email")),
            _csv_cell(user.get("account_number")), _csv_cell(user.get("cif_number")),
            _csv_cell(user.get("account_type", "standard")),
            _csv_cell(user.get("account_category", "retail")),
            _csv_cell(user.get("balance", 0)), _csv_cell(user.get("account_status", "active")),
            _csv_cell(",".join(user.get("permissions") or [])), _csv_cell(user.get("created_at")),
        ])
    return "\ufeff" + buffer.getvalue()


def export_credentials_csv(records: list) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    if records and "temporary_password" in records[0]:
        writer.writerow(["full_name", "username", "email", "account_number",
                         "cif_number", "temporary_password", "opening_balance", "created_at"])
        for row in records:
            writer.writerow([_csv_cell(row.get("full_name")), _csv_cell(row.get("username")),
                             _csv_cell(row.get("email")), _csv_cell(row.get("account_number")),
                             _csv_cell(row.get("cif_number")), _csv_cell(row.get("temporary_password")),
                             _csv_cell(row.get("opening_balance")), _csv_cell(row.get("created_at"))])
    else:
        writer.writerow(["full_name", "username", "user_id", "card_number",
                         "card_reference", "expiry_date", "initial_pin",
                         "activation_status", "created_at"])
        for row in records:
            writer.writerow([_csv_cell(row.get("full_name")), _csv_cell(row.get("username")),
                             _csv_cell(row.get("user_id")), _csv_cell(row.get("card_number")),
                             _csv_cell(row.get("card_reference")), _csv_cell(row.get("expiry_date")),
                             _csv_cell(row.get("initial_pin")), _csv_cell(row.get("activation_status")),
                             _csv_cell(row.get("created_at"))])
    return "\ufeff" + buffer.getvalue()


def bulk_stats() -> dict:
    users = User.get_all()
    cards = DebitCard.get_all()
    today = datetime.utcnow().date().isoformat()
    batches = db.find_all("bulk_batches")
    return {
        "total_users": len(users),
        "total_accounts": len(users),
        "total_cards": len(cards),
        "cards_generated_today": sum(1 for c in cards
                                     if str(c.created_at or "")[:10] == today),
        "accounts_generated_today": sum(1 for u in users
                                        if str(u.created_at or "")[:10] == today),
        "cards_awaiting_activation": sum(
            1 for c in cards if c.activation_status == "pending" or not c.pin_set),
        "failed_generations": sum(int(b.get("failed_count", 0)) for b in batches),
        "total_batches": len(batches),
    }


def recent_batches(limit: int = 10) -> list:
    rows = db.find_all("bulk_batches")
    rows.sort(key=lambda row: row.get("started_at", ""), reverse=True)
    return rows[:limit]
