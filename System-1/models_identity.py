"""Identity-card records and generation history.

Cards are deliberately separate from debit/credit cards: this collection stores
the private application credential shown on the user's identity card, its
verification token, lifecycle status and administrative history.
"""

from __future__ import annotations

import copy
import secrets
from datetime import date, datetime

from models import User
from utils.db import db

CARD_COLLECTION = "identity_cards"
EVENT_COLLECTION = "identity_card_events"
BULK_COLLECTION = "identity_bulk_jobs"
VALID_STATUSES = ("active", "inactive", "suspended", "revoked")
DEFAULT_EXPIRY_YEARS = 5


def _now() -> str:
    return datetime.utcnow().isoformat()


def _today() -> str:
    return date.today().isoformat()


def _add_years(value: str, years: int = DEFAULT_EXPIRY_YEARS) -> str:
    try:
        parsed = datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        parsed = date.today()
    try:
        return parsed.replace(year=parsed.year + years).isoformat()
    except ValueError:
        return parsed.replace(year=parsed.year + years, day=28).isoformat()


def _clean(value, limit: int = 120) -> str:
    return " ".join(str(value or "").split())[:limit]


def _next_id(records: list) -> int:
    return max([item.get("id", 0) for item in records
                if isinstance(item.get("id", 0), int)] + [0]) + 1


def _append_event(data: dict, card: dict, action: str, actor_id: int | None = None,
                  details: dict | None = None) -> None:
    events = data.setdefault(EVENT_COLLECTION, [])
    events.append({
        "id": _next_id(events),
        "card_id": card.get("id"),
        "user_id": card.get("user_id"),
        "card_number": card.get("card_number"),
        "action": action,
        "actor_id": actor_id,
        "details": details or {},
        "timestamp": _now(),
    })


def _unique_token(data: dict) -> str:
    used = {str(item.get("verification_token")) for item in data.get(CARD_COLLECTION, [])}
    for _ in range(25):
        token = secrets.token_urlsafe(24)
        if token not in used:
            return token
    raise RuntimeError("Unable to allocate a unique identity-card token")


def _unique_card_number(data: dict, version: int) -> str:
    used = {str(item.get("card_number")) for item in data.get(CARD_COLLECTION, [])}
    while True:
        candidate = (f"CFB-ID-{datetime.utcnow():%Y%m}-"
                     f"{secrets.token_hex(3).upper()}-V{version:02d}")
        if candidate not in used:
            return candidate


class IdentityCard:
    """Current identity card for one user."""

    def __init__(self, **data):
        self.id = int(data.get("id") or 0)
        self.user_id = int(data.get("user_id") or 0)
        self.card_number = str(data.get("card_number") or "")
        self.verification_token = str(data.get("verification_token") or "")
        self.status = str(data.get("status") or "active").lower()
        if self.status not in VALID_STATUSES:
            self.status = "inactive"
        self.issued_at = str(data.get("issued_at") or _today())
        self.expires_at = str(data.get("expires_at") or _add_years(self.issued_at))
        self.department = _clean(data.get("department"), 80)
        self.designation = _clean(data.get("designation"), 80)
        self.version = int(data.get("version") or 1)
        self.generation_count = int(data.get("generation_count") or 1)
        self.generated_at = data.get("generated_at") or data.get("created_at") or _now()
        self.generated_by = data.get("generated_by")
        self.created_at = data.get("created_at") or self.generated_at
        self.updated_at = data.get("updated_at") or self.generated_at
        self.notes = _clean(data.get("notes"), 300)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "card_number": self.card_number,
            "verification_token": self.verification_token,
            "status": self.status,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "department": self.department,
            "designation": self.designation,
            "version": self.version,
            "generation_count": self.generation_count,
            "generated_at": self.generated_at,
            "generated_by": self.generated_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "notes": self.notes,
        }

    @classmethod
    def get_for_user(cls, user_id: int):
        record = db.find_one(CARD_COLLECTION, {"user_id": int(user_id)})
        return cls(**record) if record else None

    @classmethod
    def get_by_token(cls, token: str):
        if not token:
            return None
        record = db.find_one(CARD_COLLECTION, {"verification_token": str(token)})
        return cls(**record) if record else None

    @classmethod
    def ensure_for_user(cls, user_id: int, actor_id: int | None = None, *,
                        regenerate: bool = False, department: str | None = None,
                        designation: str | None = None) -> tuple["IdentityCard", str]:
        """Create or reuse one card atomically.

        The user_id is unique in practice; checking inside db.atomic() prevents
        two concurrent requests from creating duplicate cards.
        """
        user = User.get_by_id(int(user_id))
        if not user:
            raise ValueError("User not found")
        with db.atomic() as data:
            cards = data.setdefault(CARD_COLLECTION, [])
            existing = next((item for item in cards
                             if int(item.get("user_id") or 0) == user.id), None)
            if existing and not regenerate:
                return cls(**copy.deepcopy(existing)), "existing"

            if existing:
                version = int(existing.get("version") or 1) + 1
                existing.update({
                    "card_number": _unique_card_number(data, version),
                    "verification_token": _unique_token(data),
                    "status": "active",
                    "issued_at": _today(),
                    "expires_at": _add_years(_today()),
                    "version": version,
                    "generation_count": int(existing.get("generation_count") or 1) + 1,
                    "generated_at": _now(),
                    "generated_by": actor_id,
                    "updated_at": _now(),
                })
                if department is not None:
                    existing["department"] = _clean(department, 80)
                if designation is not None:
                    existing["designation"] = _clean(designation, 80)
                card = existing
                action = "regenerated"
            else:
                card = {
                    "id": _next_id(cards),
                    "user_id": user.id,
                    "card_number": _unique_card_number(data, 1),
                    "verification_token": _unique_token(data),
                    "status": "active",
                    "issued_at": _today(),
                    "expires_at": _add_years(_today()),
                    "department": _clean(department, 80),
                    "designation": _clean(designation, 80),
                    "version": 1,
                    "generation_count": 1,
                    "generated_at": _now(),
                    "generated_by": actor_id,
                    "created_at": _now(),
                    "updated_at": _now(),
                    "notes": "",
                }
                cards.append(card)
                action = "generated"
            _append_event(data, card, action, actor_id)
            return cls(**copy.deepcopy(card)), action

    @classmethod
    def update_card(cls, user_id: int, actor_id: int | None = None, **fields) -> "IdentityCard":
        allowed = {"department", "designation", "issued_at", "expires_at",
                   "status", "notes"}
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            raise ValueError("No card fields were supplied")
        if "status" in updates:
            status = str(updates["status"] or "").lower()
            if status not in VALID_STATUSES:
                raise ValueError("Invalid card status")
            updates["status"] = status
        for key in ("department", "designation"):
            if key in updates:
                updates[key] = _clean(updates[key], 80)
        if "notes" in updates:
            updates["notes"] = _clean(updates["notes"], 300)
        for key in ("issued_at", "expires_at"):
            if key in updates:
                raw = str(updates[key] or "").strip()
                try:
                    updates[key] = datetime.strptime(raw[:10], "%Y-%m-%d").date().isoformat()
                except ValueError as exc:
                    raise ValueError(f"{key.replace('_', ' ').title()} must be YYYY-MM-DD") from exc
        with db.atomic() as data:
            card = next((item for item in data.get(CARD_COLLECTION, [])
                         if int(item.get("user_id") or 0) == int(user_id)), None)
            if not card:
                raise ValueError("Identity card has not been generated")
            effective_issued = updates.get("issued_at", card.get("issued_at"))
            effective_expires = updates.get("expires_at", card.get("expires_at"))
            if effective_issued and effective_expires and effective_expires < effective_issued:
                raise ValueError("Expiry date cannot be before the issue date")
            card.update(updates)
            card["updated_at"] = _now()
            _append_event(data, card, "updated", actor_id, {"fields": sorted(updates)})
            return cls(**copy.deepcopy(card))

    @classmethod
    def set_status(cls, user_id: int, status: str, actor_id: int | None = None) -> "IdentityCard":
        return cls.update_card(user_id, actor_id, status=status)


def card_stats(users: list | None = None) -> dict:
    users = users if users is not None else User.get_all()
    cards = db.find_all(CARD_COLLECTION)
    by_user = {int(card.get("user_id") or 0): card for card in cards}
    active = sum(1 for card in cards if card.get("status") == "active")
    inactive = sum(1 for card in cards if card.get("status") != "active")
    generated = sum(int(card.get("generation_count") or 1) for card in cards)
    awaiting = sum(1 for user in users if user.id not in by_user)
    jobs = db.find_all(BULK_COLLECTION)
    stamps = [card.get("generated_at") or card.get("updated_at") or "" for card in cards]
    return {
        "total_users": len(users),
        "active_cards": active,
        "inactive_cards": inactive,
        "total_cards_generated": generated,
        "awaiting_generation": awaiting,
        "bulk_operations": len(jobs),
        "last_generation": max(stamps) if stamps else "",
    }


def recent_events(user_id: int | None = None, limit: int = 30) -> list:
    events = db.find_all(EVENT_COLLECTION)
    if user_id is not None:
        events = [event for event in events if int(event.get("user_id") or 0) == int(user_id)]
    events.sort(key=lambda event: event.get("timestamp", ""), reverse=True)
    return events[:limit]


def create_bulk_job(actor_id: int, user_ids: list, options: dict, summary: dict) -> dict:
    with db.atomic() as data:
        jobs = data.setdefault(BULK_COLLECTION, [])
        job_id = f"IDB-{datetime.utcnow():%Y%m%d%H%M%S}-{secrets.token_hex(3).upper()}"
        while any(item.get("job_id") == job_id for item in jobs):
            job_id = f"IDB-{datetime.utcnow():%Y%m%d%H%M%S}-{secrets.token_hex(3).upper()}"
        record = {
            "id": _next_id(jobs),
            "job_id": job_id,
            "created_by": actor_id,
            "user_ids": [int(uid) for uid in user_ids],
            "options": dict(options),
            "summary": dict(summary),
            "created_at": _now(),
        }
        jobs.append(record)
        return copy.deepcopy(record)


def get_bulk_job(job_id: str):
    record = db.find_one(BULK_COLLECTION, {"job_id": str(job_id)})
    return copy.deepcopy(record) if record else None


def recent_bulk_jobs(limit: int = 10) -> list:
    jobs = db.find_all(BULK_COLLECTION)
    jobs.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return jobs[:limit]


def format_date(value) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "NOT SET"
    try:
        return datetime.strptime(raw[:10], "%Y-%m-%d").strftime("%d %b %Y").upper()
    except ValueError:
        return raw[:24].upper()


def build_card_view(user: User, card: IdentityCard | None, base_url: str = "") -> dict:
    """Build only display-safe fields; never expose passwords, PINs or balances."""
    raw_user = db.find_one("users", {"id": user.id}) or {}
    category = _clean(user.account_category or raw_user.get("account_category") or "", 40)
    department = _clean((card.department if card else "") or raw_user.get("department"), 80)
    designation = _clean((card.designation if card else "") or raw_user.get("designation"), 80)
    role = designation or ("ADMINISTRATOR" if user.is_admin else "MEMBER")
    token = card.verification_token if card else ""
    qr_payload = f"{base_url.rstrip('/')}/identity/verify/{token}" if token and base_url else f"CFB-ID:{token or 'PENDING'}"
    status = (card.status if card else "not generated").upper()
    if card and status == "ACTIVE" and card.expires_at < date.today().isoformat():
        status = "EXPIRED"
    return {
        "user_id": user.id,
        "card_id": card.id if card else None,
        "card_number": card.card_number if card else "PENDING",
        "verification_token": token,
        "qr_payload": qr_payload,
        "full_name": user.display_name or user.username,
        "username": user.username,
        "identity_number": user.cif_number,
        "account_number": user.account_number,
        "category": category.title() if category else "",
        "department": department,
        "designation": role,
        "issued_at": format_date(card.issued_at) if card else "NOT ISSUED",
        "expires_at": format_date(card.expires_at) if card else "NOT SET",
        "status": status,
        "version": card.version if card else 0,
        "photo_path": user.profile_photo or "",
        "initials": "".join(part[0] for part in (user.display_name or user.username or "CFB").split()[:2]).upper() or "CFB",
        "notes": card.notes if card else "",
    }
