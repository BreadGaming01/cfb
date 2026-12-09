"""Extended models: debit cards, recruitment, salaries, autopay, and movies.

Imported at the bottom of :mod:`models` so existing imports keep working while
the base module stays focused on the original application.
"""

from __future__ import annotations

import math
import random
import secrets
from datetime import datetime, timedelta

from werkzeug.security import check_password_hash, generate_password_hash

from models import (Company, CreditCard, PrepaidCard, User, _next_id,
                    decrypt_card_pin, validate_card_pin)
from utils.db import db


class DebitCard:
    """A virtual debit card linked directly to the owner's bank account."""

    VALID_STATUSES = {"active", "inactive", "suspended", "locked", "archived"}

    def __init__(self, id: int, card_number: str, user_id: int,
                 card_holder_name: str = None, created_at: str = None,
                 is_active: bool = True, pin_hash: str = None,
                 expiry_date: str = None, status: str = None,
                 archived_at: str = None, card_token: str = None,
                 daily_limit: float = 50000.0,
                 per_transaction_limit: float = 25000.0,
                 spent_today: float = 0.0, last_spend_date: str = None,
                 card_reference: str = None, design: str = "classic",
                 is_premium: bool = False, activation_status: str = "active",
                 pin_set: bool = True, issued_batch_id: str = None,
                 **kwargs):
        self.id = id
        self.card_number = str(card_number)
        self.user_id = user_id
        self.card_holder_name = card_holder_name
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.status = status or ("active" if is_active else "inactive")
        if self.status not in self.VALID_STATUSES:
            self.status = "inactive"
        self.is_active = self.status == "active"
        self.pin_hash = pin_hash
        self.pin_print_enc = kwargs.get('pin_print_enc')
        self.expiry_date = expiry_date or (datetime.utcnow() + timedelta(days=365 * 4)).strftime("%m/%y")
        self.archived_at = archived_at
        self.card_token = card_token
        self.daily_limit = float(daily_limit or 0)
        self.per_transaction_limit = float(per_transaction_limit or 0)
        self.spent_today = float(spent_today or 0)
        self.last_spend_date = last_spend_date
        self.card_reference = card_reference or f"CFB-D-{int(id):06d}"
        self.design = (design or "classic").strip().lower()
        self.is_premium = bool(is_premium)
        self.activation_status = (activation_status or "active").strip().lower()
        if self.activation_status not in {"active", "pending", "blocked"}:
            self.activation_status = "active"
        self.pin_set = bool(pin_set)
        self.issued_batch_id = issued_batch_id

    @property
    def balance(self) -> float:
        user = User.get_by_id(self.user_id)
        return round(float(user.balance), 2) if user else 0.0

    @property
    def pin_display(self) -> str | None:
        if self.activation_status == "pending" or not self.pin_set:
            return None
        return decrypt_card_pin(self)

    @staticmethod
    def generate_card_number() -> str:
        for _ in range(200):
            number = str(random.randint(4_000_000_000_000_000, 4_999_999_999_999_999))
            if not find_card_by_number(number)[1]:
                return number
        raise RuntimeError("Unable to allocate a unique card number")

    @staticmethod
    def create(user_id: int, card_holder_name: str = None,
               daily_limit: float = 50000.0,
               per_transaction_limit: float = 25000.0,
               pin: str | None = None, *,
               card_number: str | None = None,
               card_token: str | None = None,
               card_reference: str | None = None,
               expiry_date: str | None = None,
               design: str = "classic",
               is_premium: bool = False,
               activation_status: str = "active",
               pin_set: bool | None = None,
               issued_batch_id: str | None = None) -> 'DebitCard':
        user = User.get_by_id(user_id)
        if not user:
            raise ValueError("Card owner not found")
        pin = validate_card_pin(pin) if pin is not None else f"{random.randint(1000, 9999)}"
        if pin_set is None:
            pin_set = activation_status == "active"
        document = {
            "card_number": card_number or DebitCard.generate_card_number(),
            "user_id": user_id,
            "card_holder_name": card_holder_name or user.display_name,
            "created_at": datetime.utcnow().isoformat(),
            "is_active": True,
            "status": "active",
            "pin_hash": generate_password_hash(pin),
            "pin_print_enc": db.fernet.encrypt(pin.encode()).decode(),
            "expiry_date": expiry_date or (datetime.utcnow() + timedelta(days=365 * 4)).strftime("%m/%y"),
            "card_token": card_token or secrets.token_urlsafe(24),
            "card_reference": card_reference or "",
            "design": (design or "classic").strip().lower(),
            "is_premium": bool(is_premium),
            "activation_status": activation_status,
            "pin_set": bool(pin_set),
            "issued_batch_id": issued_batch_id,
            "daily_limit": round(float(daily_limit or 0), 2),
            "per_transaction_limit": round(float(per_transaction_limit or 0), 2),
            "spent_today": 0.0,
            "last_spend_date": None,
        }
        result = db.insert("debit_cards", document)
        card = DebitCard(**result)
        card.plain_pin = pin
        return card

    @staticmethod
    def get_by_card_number(card_number: str):
        data = db.find_one("debit_cards", {"card_number": str(card_number)})
        return DebitCard(**data) if data else None

    @staticmethod
    def get_by_token(token: str):
        if not token:
            return None
        data = db.find_one("debit_cards", {"card_token": str(token)})
        return DebitCard(**data) if data else None

    @staticmethod
    def get_user_cards(user_id: int):
        return [DebitCard(**c) for c in db.find_all("debit_cards", {"user_id": user_id})]

    @staticmethod
    def get_all():
        return [DebitCard(**c) for c in db.find_all("debit_cards")]

    def get_user(self):
        return User.get_by_id(self.user_id)

    def verify_pin(self, pin: str) -> bool:
        try:
            return bool(self.pin_hash and check_password_hash(self.pin_hash, str(pin)))
        except (ValueError, TypeError):
            return False

    def update_details(self, card_holder_name: str = None, pin: str = None,
                       daily_limit: float = None,
                       per_transaction_limit: float = None) -> bool:
        with db.atomic() as data:
            card = next((c for c in data.get("debit_cards", []) if c.get("id") == self.id), None)
            if card is None:
                return False
            if card_holder_name:
                card["card_holder_name"] = self.card_holder_name = card_holder_name[:100]
            if pin:
                if len(str(pin)) != 4 or not str(pin).isdigit():
                    return False
                card["pin_hash"] = generate_password_hash(str(pin))
                card["pin_print_enc"] = db.fernet.encrypt(str(pin).encode()).decode()
                card["pin_set"] = True
                card["activation_status"] = "active"
                self.pin_hash = card["pin_hash"]
                self.pin_print_enc = card["pin_print_enc"]
                self.pin_set = True
                self.activation_status = "active"
            if daily_limit is not None:
                if not math.isfinite(float(daily_limit)) or float(daily_limit) < 0:
                    return False
                card["daily_limit"] = self.daily_limit = round(float(daily_limit), 2)
            if per_transaction_limit is not None:
                if not math.isfinite(float(per_transaction_limit)) or float(per_transaction_limit) < 0:
                    return False
                card["per_transaction_limit"] = self.per_transaction_limit = round(float(per_transaction_limit), 2)
            return True

    def _set_status(self, status: str) -> bool:
        if status not in self.VALID_STATUSES:
            return False
        with db.atomic() as data:
            card = next((c for c in data.get("debit_cards", []) if c.get("id") == self.id), None)
            if card is None:
                return False
            card["status"] = status
            card["is_active"] = status == "active"
            if status == "archived":
                card["archived_at"] = datetime.utcnow().isoformat()
            self.status = status
            self.is_active = status == "active"
            return True

    def activate(self) -> bool:
        return self._set_status("active")

    def suspend(self) -> bool:
        return self._set_status("suspended")

    def lock(self) -> bool:
        return self._set_status("locked")

    def unlock(self) -> bool:
        return self._set_status("active")

    def archive(self) -> bool:
        return self._set_status("archived")


def find_card_by_number(card_number: str):
    """Return (type, card) for any card number."""
    for card_type, model in (("debit", DebitCard), ("prepaid", PrepaidCard), ("credit", CreditCard)):
        card = model.get_by_card_number(card_number)
        if card:
            return card_type, card
    return None, None


def find_card_by_token(token: str):
    """Return (type, card) for a QR card token, never exposing credentials."""
    if not token:
        return None, None
    for card_type, model in (("debit", DebitCard), ("prepaid", PrepaidCard), ("credit", CreditCard)):
        card = model.get_by_token(token)
        if card:
            return card_type, card
    return None, None


def ensure_card_tokens() -> int:
    """Backfill QR tokens for cards created before token support existed."""
    changed = 0
    with db.atomic() as data:
        for collection in ("debit_cards", "prepaid_cards", "credit_cards"):
            for card in data.get(collection, []):
                if not card.get("card_token"):
                    card["card_token"] = secrets.token_urlsafe(24)
                    changed += 1
    return changed


class CompanyJob:
    def __init__(self, id: int, company_id: int, title: str, description: str = "",
                 positions: int = 1, salary_min: float = 0.0, salary_max: float = 0.0,
                 created_at: str = None, is_active: bool = True, **kwargs):
        self.id = id
        self.company_id = company_id
        self.title = title
        self.description = description or ""
        self.positions = int(positions or 1)
        self.salary_min = float(salary_min or 0)
        self.salary_max = float(salary_max or 0)
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active

    @staticmethod
    def create(company_id: int, title: str, description: str = "", positions: int = 1,
               salary_min: float = 0.0, salary_max: float = 0.0) -> 'CompanyJob':
        if not title or len(title.strip()) < 2:
            raise ValueError("Job title is required")
        if Company.get_by_id(company_id) is None:
            raise ValueError("Company not found")
        try:
            salary_min = max(0.0, float(salary_min or 0))
            salary_max = max(0.0, float(salary_max or 0))
        except (TypeError, ValueError) as exc:
            raise ValueError("Enter valid salary amounts") from exc
        if salary_max and salary_max < salary_min:
            raise ValueError("Maximum salary must be at least the minimum salary")
        document = {
            "company_id": company_id,
            "title": title.strip()[:120],
            "description": (description or "")[:4000],
            "positions": max(1, int(positions or 1)),
            "salary_min": salary_min,
            "salary_max": salary_max,
            "created_at": datetime.utcnow().isoformat(),
            "is_active": True,
        }
        return CompanyJob(**db.insert("company_jobs", document))

    @staticmethod
    def get_by_id(job_id: int):
        data = db.find_one("company_jobs", {"id": job_id})
        return CompanyJob(**data) if data else None

    @staticmethod
    def get_by_company(company_id: int, active_only: bool = True):
        jobs = [CompanyJob(**j) for j in db.find_all("company_jobs", {"company_id": company_id})]
        return [j for j in jobs if j.is_active] if active_only else jobs

    def close(self) -> bool:
        return db.update_one("company_jobs", {"id": self.id}, {"is_active": False})


class JobApplication:
    STATUSES = {"submitted", "under_review", "shortlisted", "accepted", "rejected"}

    def __init__(self, id: int, job_id: int, company_id: int, applicant_id: int,
                 position: str, skills: str = "", qualifications: str = "",
                 experience: str = "", message: str = "", cv_path: str = None,
                 status: str = "submitted", created_at: str = None,
                 reviewed_at: str = None, admin_notes: str = None, **kwargs):
        self.id = id
        self.job_id = job_id
        self.company_id = company_id
        self.applicant_id = applicant_id
        self.position = position
        self.skills = skills or ""
        self.qualifications = qualifications or ""
        self.experience = experience or ""
        self.message = message or ""
        self.cv_path = cv_path
        self.status = status if status in self.STATUSES else "submitted"
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.reviewed_at = reviewed_at
        self.admin_notes = admin_notes

    @staticmethod
    def create(job_id: int, applicant_id: int, position: str = "", skills: str = "",
               qualifications: str = "", experience: str = "", message: str = "",
               cv_path: str = None) -> 'JobApplication':
        job = CompanyJob.get_by_id(job_id)
        if not job or not job.is_active:
            raise ValueError("This job is no longer accepting applications")
        if Company.get_by_id(job.company_id) is None:
            raise ValueError("Company not found")
        existing = [a for a in JobApplication.get_for_job(job_id)
                    if a.applicant_id == applicant_id and a.status not in {"rejected", "accepted"}]
        if existing:
            raise ValueError("You already have an active application for this job")
        document = {
            "job_id": job_id,
            "company_id": job.company_id,
            "applicant_id": applicant_id,
            "position": (position or job.title)[:120],
            "skills": (skills or "")[:2000],
            "qualifications": (qualifications or "")[:2000],
            "experience": (experience or "")[:2000],
            "message": (message or "")[:3000],
            "cv_path": cv_path,
            "status": "submitted",
            "created_at": datetime.utcnow().isoformat(),
            "reviewed_at": None,
            "admin_notes": None,
        }
        return JobApplication(**db.insert("job_applications", document))

    @staticmethod
    def get_by_id(application_id: int):
        data = db.find_one("job_applications", {"id": application_id})
        return JobApplication(**data) if data else None

    @staticmethod
    def get_for_job(job_id: int):
        return [JobApplication(**a) for a in db.find_all("job_applications", {"job_id": job_id})]

    @staticmethod
    def get_for_company(company_id: int):
        return [JobApplication(**a) for a in db.find_all("job_applications", {"company_id": company_id})]

    @staticmethod
    def get_for_user(user_id: int):
        return [JobApplication(**a) for a in db.find_all("job_applications", {"applicant_id": user_id})]

    def set_status(self, status: str, notes: str = None) -> bool:
        if status not in self.STATUSES:
            return False
        updated = db.update_one("job_applications", {"id": self.id}, {
            "status": status,
            "reviewed_at": datetime.utcnow().isoformat(),
            "admin_notes": (notes or "")[:1000],
        })
        if updated:
            self.status = status
            self.admin_notes = notes
        return updated


class EmploymentContract:
    STATUSES = {"active", "paused", "terminated", "completed"}

    def __init__(self, id: int, company_id: int, employee_id: int, position: str,
                 salary_amount: float, interval_days: int = 7,
                 start_at: str = None, end_at: str = None, status: str = "active",
                 next_payment_at: str = None, last_payment_at: str = None,
                 created_at: str = None, failure_count: int = 0,
                 last_error: str = None, **kwargs):
        self.id = id
        self.company_id = company_id
        self.employee_id = employee_id
        self.position = position
        self.salary_amount = float(salary_amount or 0)
        self.interval_days = max(1, int(interval_days or 7))
        self.start_at = start_at or datetime.utcnow().isoformat()
        self.end_at = end_at
        self.status = status if status in self.STATUSES else "active"
        self.next_payment_at = next_payment_at or self.start_at
        self.last_payment_at = last_payment_at
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.failure_count = int(failure_count or 0)
        self.last_error = last_error

    @staticmethod
    def create(company_id: int, employee_id: int, position: str, salary_amount: float,
               interval_days: int = 7, start_at: str = None,
               end_at: str = None) -> 'EmploymentContract':
        try:
            salary_amount = float(salary_amount)
        except (TypeError, ValueError) as exc:
            raise ValueError("Salary must be positive") from exc
        if salary_amount <= 0 or not math.isfinite(salary_amount):
            raise ValueError("Salary must be positive")
        try:
            interval_days = int(interval_days or 7)
        except (TypeError, ValueError) as exc:
            raise ValueError("Interval must be between 1 and 365 days") from exc
        if interval_days < 1 or interval_days > 365:
            raise ValueError("Interval must be between 1 and 365 days")
        if Company.get_by_id(company_id) is None:
            raise ValueError("Company not found")
        if User.get_by_id(employee_id) is None:
            raise ValueError("Employee not found")
        existing = [c for c in EmploymentContract.get_for_company(company_id)
                    if c.employee_id == employee_id and c.status in {"active", "paused"}]
        if existing:
            raise ValueError("This employee already has an active contract")
        start = start_at or datetime.utcnow().isoformat()
        if end_at:
            try:
                if datetime.fromisoformat(end_at) <= datetime.fromisoformat(start):
                    raise ValueError("End date must be after the start date")
            except (TypeError, ValueError) as exc:
                raise ValueError("Enter valid start and end dates") from exc
        document = {
            "company_id": company_id,
            "employee_id": employee_id,
            "position": (position or "Employee")[:120],
            "salary_amount": round(float(salary_amount), 2),
            "interval_days": max(1, int(interval_days or 7)),
            "start_at": start,
            "end_at": end_at,
            "status": "active",
            "next_payment_at": start,
            "last_payment_at": None,
            "created_at": datetime.utcnow().isoformat(),
            "failure_count": 0,
            "last_error": None,
        }
        return EmploymentContract(**db.insert("employment_contracts", document))

    @staticmethod
    def get_by_id(contract_id: int):
        data = db.find_one("employment_contracts", {"id": contract_id})
        return EmploymentContract(**data) if data else None

    @staticmethod
    def get_for_company(company_id: int):
        return [EmploymentContract(**c) for c in db.find_all("employment_contracts", {"company_id": company_id})]

    @staticmethod
    def get_for_employee(employee_id: int):
        return [EmploymentContract(**c) for c in db.find_all("employment_contracts", {"employee_id": employee_id})]

    @staticmethod
    def get_for_company_all_active():
        return [EmploymentContract(**c) for c in db.find_all("employment_contracts")
                if c.get("status") == "active"]

    def _update(self, updates: dict) -> bool:
        if db.update_one("employment_contracts", {"id": self.id}, updates):
            for key, value in updates.items():
                setattr(self, key, value)
            return True
        return False

    def update_terms(self, salary_amount: float = None, interval_days: int = None,
                     position: str = None) -> bool:
        updates = {}
        if salary_amount is not None:
            amount = float(salary_amount)
            if amount <= 0 or not math.isfinite(amount):
                raise ValueError("Salary must be positive")
            updates["salary_amount"] = round(amount, 2)
        if interval_days is not None:
            days = int(interval_days)
            if days < 1 or days > 365:
                raise ValueError("Interval must be between 1 and 365 days")
            updates["interval_days"] = days
        if position:
            updates["position"] = position[:120]
        return self._update(updates) if updates else True

    def pause(self) -> bool:
        return self._update({"status": "paused"})

    def resume(self) -> bool:
        return self._update({"status": "active", "last_error": None})

    def terminate(self) -> bool:
        return self._update({"status": "terminated"})

    @staticmethod
    def process_due(now: datetime = None) -> dict:
        """Pay every due contract atomically and idempotently."""
        from utils.ledger import LedgerError, transfer
        now = now or datetime.utcnow()
        results = {"paid": 0, "failed": 0, "insufficient": 0, "details": []}
        for contract in EmploymentContract.get_for_company_all_active():
            try:
                due_at = datetime.fromisoformat(contract.next_payment_at)
            except (TypeError, ValueError):
                continue
            if due_at > now:
                continue
            if contract.end_at:
                try:
                    if datetime.fromisoformat(contract.end_at) < now:
                        contract._update({"status": "completed"})
                        continue
                except (TypeError, ValueError):
                    pass
            with db.atomic() as data:
                live = next((c for c in data.get("employment_contracts", [])
                             if c.get("id") == contract.id), None)
                if live is None or live.get("status") != "active":
                    continue
                try:
                    if datetime.fromisoformat(live.get("next_payment_at")) > now:
                        continue
                except (TypeError, ValueError):
                    live["status"] = "paused"
                    live["last_error"] = "Invalid next payment date"
                    continue
                company = next((c for c in data.get("companies", [])
                                if c.get("id") == live.get("company_id")), None)
                owner = next((u for u in data.get("users", [])
                              if company and u.get("id") == company.get("owner_id")), None)
                employee = next((u for u in data.get("users", [])
                                 if u.get("id") == live.get("employee_id")), None)
                if company is None or owner is None or employee is None:
                    live["last_error"] = "Company or employee account is missing"
                    live["next_payment_at"] = (now + timedelta(days=1)).isoformat()
                    results["failed"] += 1
                    continue
                amount = round(float(live.get("salary_amount", 0)), 2)
                key = f"salary:{live.get('id')}:{live.get('next_payment_at')}"
                try:
                    result = transfer(
                        data, owner["id"], employee["id"], amount,
                        f"Salary: {live.get('position')} at {company.get('name')}",
                        idempotency_key=key, payment_method="salary",
                    )
                except LedgerError as exc:
                    live["failure_count"] = int(live.get("failure_count", 0)) + 1
                    live["last_error"] = str(exc)
                    live["next_payment_at"] = (now + timedelta(days=1)).isoformat()
                    payments = data.setdefault("salary_payments", [])
                    payments.append({
                        "id": _next_id(payments), "contract_id": live.get("id"),
                        "company_id": company.get("id"), "owner_id": owner.get("id"),
                        "employee_id": employee.get("id"), "amount": amount,
                        "status": "failed", "error": str(exc),
                        "due_at": live.get("next_payment_at"),
                        "timestamp": now.isoformat(),
                    })
                    notices = data.setdefault("notices", [])
                    notices.append({
                        "id": _next_id(notices),
                        "title": "Salary payment failed",
                        "content": f"Could not pay {employee.get('username')} {amount:.2f} BRAD: {exc}",
                        "user_id": owner.get("id"), "created_by": owner.get("id"),
                        "created_at": now.isoformat(), "is_read": False,
                    })
                    results["insufficient" if "Insufficient" in str(exc) else "failed"] += 1
                    results["details"].append(f"{employee.get('username')}: {exc}")
                    continue
                live["last_payment_at"] = now.isoformat()
                live["next_payment_at"] = (now + timedelta(days=int(live.get("interval_days", 7)))).isoformat()
                live["failure_count"] = 0
                live["last_error"] = None
                payments = data.setdefault("salary_payments", [])
                payments.append({
                    "id": _next_id(payments), "contract_id": live.get("id"),
                    "company_id": company.get("id"), "owner_id": owner.get("id"),
                    "employee_id": employee.get("id"), "amount": amount,
                    "status": "paid", "reference": result.get("debit_reference"),
                    "due_at": live.get("last_payment_at"), "timestamp": now.isoformat(),
                })
                company_ledger = data.setdefault("company_transactions", [])
                company_ledger.append({
                    "id": _next_id(company_ledger), "company_id": company.get("id"),
                    "type": "salary", "amount": amount,
                    "description": f"Salary paid to {employee.get('username')} ({live.get('position')})",
                    "reference": result.get("debit_reference"), "timestamp": now.isoformat(),
                })
                results["paid"] += 1
                results["details"].append(f"Paid {employee.get('username')} {amount:.2f} BRAD")
        return results


class AutopaySchedule:
    STATUSES = {"active", "paused", "cancelled", "completed"}

    def __init__(self, id: int, user_id: int, name: str, recipient_type: str,
                 recipient_id, amount: float, interval_days: int = 7,
                 start_at: str = None, end_at: str = None, next_run_at: str = None,
                 status: str = "active", last_run_at: str = None,
                 failure_count: int = 0, last_error: str = None,
                 created_at: str = None, card_type: str = None, **kwargs):
        self.id = id
        self.user_id = user_id
        self.name = name
        self.recipient_type = recipient_type
        self.recipient_id = recipient_id
        self.amount = float(amount or 0)
        self.interval_days = max(1, int(interval_days or 7))
        self.start_at = start_at or datetime.utcnow().isoformat()
        self.end_at = end_at
        self.next_run_at = next_run_at or self.start_at
        self.status = status if status in self.STATUSES else "active"
        self.last_run_at = last_run_at
        self.failure_count = int(failure_count or 0)
        self.last_error = last_error
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.card_type = card_type

    @staticmethod
    def create(user_id: int, name: str, recipient_type: str, recipient_id,
               amount: float, interval_days: int = 7, start_at: str = None,
               end_at: str = None, card_type: str = None) -> 'AutopaySchedule':
        try:
            amount = float(amount)
        except (TypeError, ValueError) as exc:
            raise ValueError("Autopay amount must be positive") from exc
        if amount <= 0 or not math.isfinite(amount):
            raise ValueError("Autopay amount must be positive")
        if recipient_type not in {"user", "card"}:
            raise ValueError("Choose a supported recipient")
        if recipient_type == "user" and User.get_by_id(int(recipient_id)) is None:
            raise ValueError("Recipient not found")
        if recipient_type == "card":
            found_type, card = find_card_by_number(str(recipient_id))
            if card is None or not card.is_active:
                raise ValueError("Recipient card not found or inactive")
            card_type = found_type
            recipient_id = card.card_number
        start = start_at or datetime.utcnow().isoformat()
        if end_at:
            try:
                if datetime.fromisoformat(end_at) <= datetime.fromisoformat(start):
                    raise ValueError("End date must be after the start date")
            except (TypeError, ValueError) as exc:
                raise ValueError("Enter valid start and end dates") from exc
        document = {
            "user_id": user_id,
            "name": name[:120],
            "recipient_type": recipient_type,
            "recipient_id": recipient_id,
            "card_type": card_type,
            "amount": round(float(amount), 2),
            "interval_days": max(1, int(interval_days or 7)),
            "start_at": start,
            "end_at": end_at,
            "next_run_at": start,
            "status": "active",
            "last_run_at": None,
            "failure_count": 0,
            "last_error": None,
            "created_at": datetime.utcnow().isoformat(),
        }
        return AutopaySchedule(**db.insert("autopay_schedules", document))

    @staticmethod
    def get_by_id(schedule_id: int):
        data = db.find_one("autopay_schedules", {"id": schedule_id})
        return AutopaySchedule(**data) if data else None

    @staticmethod
    def get_for_user(user_id: int):
        return [AutopaySchedule(**s) for s in db.find_all("autopay_schedules", {"user_id": user_id})]

    def pause(self) -> bool:
        return db.update_one("autopay_schedules", {"id": self.id}, {"status": "paused"})

    def resume(self) -> bool:
        return db.update_one("autopay_schedules", {"id": self.id}, {
            "status": "active", "last_error": None,
            "next_run_at": datetime.utcnow().isoformat(),
        })

    def cancel(self) -> bool:
        return db.update_one("autopay_schedules", {"id": self.id}, {"status": "cancelled"})

    @staticmethod
    def process_due(now: datetime = None) -> dict:
        from utils.ledger import LedgerError, pay_to_card, post, transfer
        now = now or datetime.utcnow()
        results = {"paid": 0, "failed": 0, "details": []}
        for schedule in [AutopaySchedule(**s) for s in db.find_all("autopay_schedules")]:
            if schedule.status != "active":
                continue
            try:
                due = datetime.fromisoformat(schedule.next_run_at)
            except (TypeError, ValueError):
                continue
            if due > now:
                continue
            if schedule.end_at:
                try:
                    if datetime.fromisoformat(schedule.end_at) < now:
                        db.update_one("autopay_schedules", {"id": schedule.id},
                                      {"status": "completed"})
                        continue
                except (TypeError, ValueError):
                    pass
            try:
                with db.atomic() as data:
                    live = next((s for s in data.get("autopay_schedules", [])
                                 if s.get("id") == schedule.id), None)
                    if live is None or live.get("status") != "active":
                        continue
                    try:
                        if datetime.fromisoformat(live.get("next_run_at")) > now:
                            continue
                    except (TypeError, ValueError):
                        live["status"] = "paused"
                        live["last_error"] = "Invalid next run date"
                        continue
                    key = f"autopay:{live.get('id')}:{live.get('next_run_at')}"
                    amount = round(float(live.get("amount", 0)), 2)
                    if not math.isfinite(amount) or amount <= 0:
                        raise LedgerError("Autopay amount is invalid")
                    if live.get("recipient_type") == "user":
                        transfer(data, live.get("user_id"), int(live.get("recipient_id")),
                                 amount, f"Autopay: {live.get('name')}",
                                 idempotency_key=key, payment_method="autopay")
                    else:
                        payer = next((u for u in data.get("users", [])
                                      if u.get("id") == live.get("user_id")), None)
                        if payer is None or payer.get("is_frozen"):
                            raise LedgerError("Payer account unavailable")
                        before = float(payer.get("balance", 0))
                        if not math.isfinite(before) or before < amount:
                            raise LedgerError("Insufficient balance")
                        recipient_type, recipient_card = find_card_by_number(
                            str(live.get("recipient_id")))
                        if recipient_card is None or not recipient_card.is_active:
                            raise LedgerError("Recipient card is unavailable")
                        if recipient_type == "credit" and \
                                float(recipient_card.outstanding_balance) < amount:
                            raise LedgerError("Payment exceeds the card's outstanding balance")
                        if recipient_type == "debit":
                            owner = next((u for u in data.get("users", [])
                                          if u.get("id") == recipient_card.user_id), None)
                            if owner is None or owner.get("is_frozen"):
                                raise LedgerError("Recipient account is unavailable")
                        payer["balance"] = round(before - amount, 2)
                        post(data, payer["id"], "debit", amount, payer["balance"],
                             f"Autopay: {live.get('name')}", payment_method="autopay",
                             opening_balance=before)
                        pay_to_card(data, recipient_type, str(live.get("recipient_id")),
                                    amount, f"Autopay from {payer.get('username')}",
                                    idempotency_key=key + ":card")
                    live["last_run_at"] = now.isoformat()
                    live["next_run_at"] = (now + timedelta(
                        days=int(live.get("interval_days", 7)))).isoformat()
                    live["failure_count"] = 0
                    live["last_error"] = None
            except LedgerError as exc:
                with db.atomic() as data:
                    live = next((s for s in data.get("autopay_schedules", [])
                                 if s.get("id") == schedule.id), None)
                    if live is not None:
                        live["failure_count"] = int(live.get("failure_count", 0)) + 1
                        live["last_error"] = str(exc)
                        live["next_run_at"] = (now + timedelta(days=1)).isoformat()
                results["failed"] += 1
                results["details"].append(str(exc))
                continue
            results["paid"] += 1
            results["details"].append(f"Autopay {schedule.name} paid {schedule.amount:.2f} BRAD")
        return results


class Movie:
    def __init__(self, id: int, title: str, description: str = "", duration_minutes: int = 120,
                 rating: str = "PG", poster_url: str = None, created_at: str = None,
                 is_active: bool = True, **kwargs):
        self.id = id
        self.title = title
        self.description = description or ""
        self.duration_minutes = int(duration_minutes or 120)
        self.rating = rating or "PG"
        self.poster_url = poster_url
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active

    @staticmethod
    def create(title: str, description: str = "", duration_minutes: int = 120,
               rating: str = "PG", poster_url: str = None) -> 'Movie':
        if not title or len(title.strip()) < 2:
            raise ValueError("Movie title is required")
        return Movie(**db.insert("movies", {
            "title": title.strip()[:150], "description": (description or "")[:4000],
            "duration_minutes": max(1, int(duration_minutes or 120)),
            "rating": (rating or "PG")[:10], "poster_url": poster_url,
            "created_at": datetime.utcnow().isoformat(), "is_active": True,
        }))

    @staticmethod
    def get_all():
        return [Movie(**m) for m in db.find_all("movies") if m.get("is_active", True)]

    @staticmethod
    def get_by_id(movie_id: int):
        data = db.find_one("movies", {"id": movie_id})
        return Movie(**data) if data else None


class Showtime:
    def __init__(self, id: int, movie_id: int, starts_at: str, screen: str = "Screen 1",
                 price: float = 250.0, rows: int = 8, cols: int = 10,
                 is_active: bool = True, **kwargs):
        self.id = id
        self.movie_id = movie_id
        self.starts_at = starts_at
        self.screen = screen
        self.price = float(price or 0)
        self.rows = int(rows or 8)
        self.cols = int(cols or 10)
        self.is_active = is_active

    @staticmethod
    def create(movie_id: int, starts_at: str, screen: str = "Screen 1",
               price: float = 250.0, rows: int = 8, cols: int = 10) -> 'Showtime':
        if Movie.get_by_id(movie_id) is None:
            raise ValueError("Movie not found")
        if price <= 0 or not math.isfinite(float(price)):
            raise ValueError("Ticket price must be positive")
        showtime = Showtime(**db.insert("showtimes", {
            "movie_id": movie_id, "starts_at": starts_at, "screen": screen[:60],
            "price": round(float(price), 2), "rows": max(1, min(int(rows or 8), 26)),
            "cols": max(1, min(int(cols or 10), 30)), "is_active": True,
        }))
        showtime.ensure_seats()
        return showtime

    @staticmethod
    def get_by_id(showtime_id: int):
        data = db.find_one("showtimes", {"id": showtime_id})
        return Showtime(**data) if data else None

    @staticmethod
    def get_for_movie(movie_id: int):
        return [Showtime(**s) for s in db.find_all("showtimes", {"movie_id": movie_id})
                if s.get("is_active", True)]

    def ensure_seats(self) -> None:
        with db.atomic() as data:
            seats = data.setdefault("movie_seats", [])
            existing = {s.get("seat_label") for s in seats if s.get("showtime_id") == self.id}
            for row_index in range(self.rows):
                row = chr(65 + row_index)
                for col in range(1, self.cols + 1):
                    label = f"{row}{col}"
                    if label not in existing:
                        seats.append({"id": _next_id(seats), "showtime_id": self.id,
                                      "seat_label": label, "status": "available",
                                      "booking_id": None})

    def seats(self):
        self.ensure_seats()
        seats = [s for s in db.find_all("movie_seats", {"showtime_id": self.id})]
        seats.sort(key=lambda s: (s.get("seat_label", "")[0], int(s.get("seat_label", "A0")[1:] or 0)))
        return seats


class MovieAccessory:
    def __init__(self, id: int, name: str, price: float, category: str = "Snacks",
                 is_active: bool = True, **kwargs):
        self.id = id
        self.name = name
        self.price = float(price or 0)
        self.category = category or "Snacks"
        self.is_active = is_active

    @staticmethod
    def create(name: str, price: float, category: str = "Snacks") -> 'MovieAccessory':
        if not name or price <= 0:
            raise ValueError("Accessory name and positive price are required")
        return MovieAccessory(**db.insert("movie_accessories", {
            "name": name[:100], "price": round(float(price), 2),
            "category": (category or "Snacks")[:50], "is_active": True,
        }))

    @staticmethod
    def get_all():
        return [MovieAccessory(**a) for a in db.find_all("movie_accessories")
                if a.get("is_active", True)]

    @staticmethod
    def get_by_id(accessory_id: int):
        data = db.find_one("movie_accessories", {"id": accessory_id})
        return MovieAccessory(**data) if data else None


class MovieBooking:
    def __init__(self, id: int, booking_code: str, user_id: int, showtime_id: int,
                 seats: list, accessories: list, subtotal: float, total: float,
                 payment_method: str = "balance", payment_reference: str = None,
                 status: str = "confirmed", created_at: str = None,
                 qr_token: str = None, cancelled_at: str = None,
                 payment_source_id: str = None, checked_in_at: str = None,
                 payment_source_type: str = None, payment_target_kind: str = None,
                 payment_target_user_id: int = None, payment_target_card_type: str = None,
                 payment_target_card_number: str = None, **kwargs):
        self.id = id
        self.booking_code = booking_code
        self.user_id = user_id
        self.showtime_id = showtime_id
        self.seats = seats or []
        self.accessories = accessories or []
        self.subtotal = float(subtotal or 0)
        self.total = float(total or 0)
        self.payment_method = payment_method
        self.payment_reference = payment_reference
        self.status = status
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.qr_token = qr_token
        self.cancelled_at = cancelled_at
        self.payment_source_id = payment_source_id
        self.payment_source_type = payment_source_type
        self.payment_target_kind = payment_target_kind
        self.payment_target_user_id = payment_target_user_id
        self.payment_target_card_type = payment_target_card_type
        self.payment_target_card_number = payment_target_card_number
        self.checked_in_at = checked_in_at

    @staticmethod
    def generate_code() -> str:
        return "MOV-" + secrets.token_hex(5).upper()

    @staticmethod
    def get_by_id(booking_id: int):
        data = db.find_one("movie_bookings", {"id": booking_id})
        return MovieBooking(**data) if data else None

    @staticmethod
    def get_by_code(code: str):
        data = db.find_one("movie_bookings", {"booking_code": code})
        return MovieBooking(**data) if data else None

    @staticmethod
    def get_for_user(user_id: int):
        bookings = [MovieBooking(**b) for b in db.find_all("movie_bookings", {"user_id": user_id})]
        return sorted(bookings, key=lambda b: b.created_at, reverse=True)

    @staticmethod
    def get_all():
        return sorted([MovieBooking(**b) for b in db.find_all("movie_bookings")],
                      key=lambda b: b.created_at, reverse=True)
