from datetime import datetime, timedelta
import hashlib
import math
import random
import secrets
import os
import tempfile
import logging
from typing import Optional, List
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from utils.db import db
from utils.time_utils import utc_to_ist


def _next_id(items) -> int:
    return max([item.get('id', 0) for item in items if isinstance(item.get('id', 0), int)] + [0]) + 1


def validate_card_pin(pin) -> str:
    """Return a valid four-digit card PIN or raise ValueError."""
    value = str(pin or '').strip()
    if len(value) != 4 or not value.isdigit():
        raise ValueError("Card PIN must be exactly 4 digits")
    return value


def decrypt_card_pin(card) -> str | None:
    """Return the recoverable PIN copy for the card owner, if one exists."""
    encrypted = getattr(card, "pin_print_enc", None)
    if not encrypted:
        return None
    try:
        return db.fernet.decrypt(str(encrypted).encode()).decode()
    except Exception:
        logging.getLogger(__name__).warning(
            "Could not decrypt PIN display copy for card %s", getattr(card, "id", "?"),
            exc_info=True)
        return None


def _append_transaction(data: dict, user_id: int, transaction_type: str, amount: float,
                        balance: float, description: str) -> int:
    amount = float(amount)
    balance = float(balance)
    if not math.isfinite(amount) or not math.isfinite(balance):
        raise ValueError("Transaction amount and balance must be finite")
    transactions = data.setdefault('transactions', [])
    transaction_id = _next_id(transactions)
    transactions.append({
        'id': transaction_id,
        'user_id': user_id,
        'type': transaction_type,
        'amount': round(abs(amount), 2),
        'balance': round(balance, 2),
        'description': description,
        'timestamp': datetime.utcnow().isoformat(),
    })
    return transaction_id


class User(UserMixin):
    def __init__(self, id: int, username: str = None, email: str = None,
                 password_hash: str = None, balance: float = 0.0,
                 created_at: str = None, is_admin: bool = False,
                 account_number: str = None, dob: str = None,
                 cif_number: str = None, profile_photo: str = None,
                 is_frozen: bool = False, auto_salary_enabled: bool = False,
                 salary_amount: float = 0.0, last_salary_time: str = None,
                 last_spin: str = None, full_name: str = None, phone: str = None,
                 address: str = None, account_type: str = "standard",
                 account_category: str = "retail", permissions: list = None,
                 account_status: str = None, must_change_password: bool = False,
                 activated_at: str = None, credential_issued_at: str = None,
                 **kwargs):
        self.id = id
        self.username = username or f"user_{id}"
        self.email = email or ""
        self.password_hash = password_hash or ""
        self.balance = float(balance or 0.0)
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_admin = is_admin
        self.account_number = account_number or User.generate_account_number()
        self.dob = dob
        self.cif_number = cif_number or User.generate_cif_number()
        self.profile_photo = profile_photo
        self.ifsc_code = "CFBN0001420"  # Fixed IFSC for Chaddi Fun Bank
        self.is_frozen = is_frozen
        self.auto_salary_enabled = auto_salary_enabled
        self.salary_amount = salary_amount
        self.last_salary_time = last_salary_time
        self.last_spin = last_spin
        self.full_name = (full_name or username or f"user_{id}").strip()
        self.phone = (phone or "").strip()
        self.address = (address or "").strip()
        self.account_type = (account_type or "standard").strip().lower()
        self.account_category = (account_category or "retail").strip().lower()
        self.permissions = list(permissions or [])
        self.account_status = (account_status or
                               ("frozen" if is_frozen else "active")).strip().lower()
        if self.account_status not in {"active", "inactive", "frozen"}:
            self.account_status = "active"
        self.must_change_password = bool(must_change_password)
        self.activated_at = activated_at
        self.credential_issued_at = credential_issued_at

    @property
    def can_login(self) -> bool:
        return self.account_status == "active" and not self.is_frozen

    @property
    def display_name(self) -> str:
        return self.full_name or self.username

    @staticmethod
    def generate_account_number() -> str:
        """Generate a random 8-digit account number"""
        return str(random.randint(10000000, 99999999))

    @staticmethod
    def generate_cif_number() -> str:
        """Generate a random 11-digit CIF number"""
        return str(random.randint(10000000000, 99999999999))

    @staticmethod
    def generate_unique_account_number() -> str:
        existing = {user.get('account_number') for user in db.find_all('users')}
        for _ in range(100):
            candidate = User.generate_account_number()
            if candidate not in existing:
                return candidate
        raise RuntimeError("Unable to allocate a unique account number")

    @staticmethod
    def generate_unique_cif_number() -> str:
        existing = {user.get('cif_number') for user in db.find_all('users')}
        for _ in range(100):
            candidate = User.generate_cif_number()
            if candidate not in existing:
                return candidate
        raise RuntimeError("Unable to allocate a unique CIF number")

    @staticmethod
    def create(username: str, email: str, password: str, dob: str = None,
               profile_photo: str = None, is_admin: bool = False,
               full_name: str = None, phone: str = None, address: str = None,
               account_type: str = "standard", account_category: str = "retail",
               permissions: list = None, account_status: str = "active",
               must_change_password: bool = False, balance: float = 0.0,
               account_number: str = None, cif_number: str = None) -> 'User':
        email = (email or '').strip().lower()
        username = (username or '').strip()
        if not username or not email or not password:
            raise ValueError("Username, email and password are required")
        try:
            opening_balance = float(balance or 0.0)
        except (TypeError, ValueError) as exc:
            raise ValueError("Opening balance must be a number") from exc
        if not math.isfinite(opening_balance) or opening_balance < 0:
            raise ValueError("Opening balance must be a non-negative number")
        with db.atomic() as data:
            if User.get_by_email(email):
                raise ValueError("Email is already registered")
            if User.get_by_username(username):
                raise ValueError("Username is already taken")

            user_data = {
                'username': username,
                'full_name': (full_name or username).strip(),
                'email': email,
                'phone': (phone or '').strip(),
                'address': (address or '').strip(),
                'password_hash': generate_password_hash(password),
                'balance': round(opening_balance, 2),
                'created_at': datetime.utcnow().isoformat(),
                'is_admin': is_admin,
                'account_number': account_number or User.generate_unique_account_number(),
                'cif_number': cif_number or User.generate_unique_cif_number(),
                'dob': dob,
                'profile_photo': profile_photo,
                'is_frozen': account_status == "frozen",
                'account_status': account_status,
                'account_type': (account_type or "standard").strip().lower(),
                'account_category': (account_category or "retail").strip().lower(),
                'permissions': list(permissions or []),
                'must_change_password': bool(must_change_password),
                'credential_issued_at': (datetime.utcnow().isoformat()
                                         if must_change_password else None),
                'activated_at': None,
                'auto_salary_enabled': False,
                'salary_amount': 0.0,
                'last_salary_time': None,
                'last_spin': None,
            }
            result = db.insert('users', user_data)
            if opening_balance > 0:
                _append_transaction(data, result['id'], 'credit', opening_balance,
                                    opening_balance, 'Opening balance — account creation')
        return User(**result)

    @staticmethod
    def get_by_username(username: str) -> Optional['User']:
        if not username:
            return None
        for user_data in db.find_all('users'):
            if (user_data.get('username') or '').lower() == username.lower():
                return User(**user_data)
        return None

    @staticmethod
    def get_by_email(email: str) -> Optional['User']:
        user_data = db.find_one('users', {'email': (email or '').strip().lower()})
        return User(**user_data) if user_data else None

    @staticmethod
    def get_by_id(user_id: int) -> Optional['User']:
        user_data = db.find_one('users', {'id': user_id})
        return User(**user_data) if user_data else None

    def check_password(self, password: str) -> bool:
        if not self.password_hash or not password:
            return False
        try:
            return check_password_hash(self.password_hash, password)
        except (ValueError, TypeError):
            return False

    def update_balance(self, amount: float, description: str = None,
                       idempotency_key: str = None) -> bool:
        """Atomically adjust the balance and append a ledger entry."""
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(amount):
            return False
        if amount == 0 and not description:
            return False

        with db.atomic() as data:
            users = data.get('users', [])
            target = next((user for user in users if user.get('id') == self.id), None)
            if target is None or target.get('is_frozen', False):
                return False
            if idempotency_key:
                cached = data.setdefault('balance_idempotency', {}).get(str(idempotency_key))
                if cached is not None:
                    self.balance = float(target.get('balance', 0.0))
                    return True

            try:
                current_balance = float(target.get('balance', 0.0))
            except (TypeError, ValueError):
                return False
            if not math.isfinite(current_balance):
                return False
            new_balance = current_balance + amount
            if new_balance < 0:
                return False

            target['balance'] = round(new_balance, 2)
            self.balance = target['balance']

            if amount != 0:
                transaction_type = 'credit' if amount > 0 else 'debit'
                if description is None:
                    description = 'Account credit' if amount > 0 else 'Account debit'

                transactions = data.setdefault('transactions', [])
                transactions.append({
                    'id': max([t.get('id', 0) for t in transactions if isinstance(t.get('id', 0), int)] + [0]) + 1,
                    'user_id': self.id,
                    'type': transaction_type,
                    'amount': round(abs(amount), 2),
                    'balance': target['balance'],
                    'description': description,
                    'timestamp': datetime.utcnow().isoformat(),
                })
            if idempotency_key:
                table = data.setdefault('balance_idempotency', {})
                table[str(idempotency_key)] = target['balance']
                if len(table) > 500:
                    for old_key in list(table)[:100]:
                        table.pop(old_key, None)
            return True

    def get_passbook(self) -> List[dict]:
        """Get all transactions for the user with IST timestamps and categories"""
        from utils.transaction_categories import categorize_transaction
        
        data = db._read_encrypted()
        transactions = data.get('transactions', [])
        user_transactions = []
        
        for trans in transactions:
            if trans.get('user_id') != self.id:
                continue
            # Get transaction category and icon info
            category_name, category_info = categorize_transaction(trans.get('description', ''))

            # Add to user transactions with category information
            user_transactions.append({
                **trans,
                'timestamp_ist': utc_to_ist(trans.get('timestamp', '')),
                'category': category_name,
                'icon': category_info['icon'],
                'color': category_info['color'],
                'animation': category_info['animation']
            })
        return sorted(user_transactions, key=lambda x: x.get('timestamp', ''), reverse=True)

    def is_authenticated(self):
        return True

    def is_active(self):
        return True

    def is_anonymous(self):
        return False

    def get_id(self):
        return str(self.id)

    def get_creation_time_ist(self) -> str:
        """Get creation time in IST"""
        return utc_to_ist(self.created_at)
        
    def update_profile(self, username: str = None, email: str = None,
                       dob: str = None, profile_photo: str = None,
                       current_password: str = None, new_password: str = None,
                       phone: str = None, address: str = None) -> tuple[bool, str]:
        """Update profile fields in a single atomic write."""
        try:
            if current_password and new_password and not self.check_password(current_password):
                return False, "Current password is incorrect"
            email = (email or '').strip().lower() or None
            username = (username or '').strip() or None

            with db.atomic() as data:
                users = data.get('users', [])
                user = next((item for item in users if item.get('id') == self.id), None)
                if user is None:
                    return False, "User not found"

                if username and username != self.username:
                    if any((item.get('username') or '').lower() == username.lower() and item.get('id') != self.id for item in users):
                        return False, "Username already in use"
                    user['username'] = username
                    self.username = username

                if email and email != self.email:
                    if any((item.get('email') or '').lower() == email and item.get('id') != self.id for item in users):
                        return False, "Email already in use"
                    user['email'] = email
                    self.email = email

                if dob and dob != self.dob:
                    user['dob'] = dob
                    self.dob = dob

                if phone is not None and phone != self.phone:
                    user['phone'] = phone.strip()
                    self.phone = user['phone']

                if address is not None and address != self.address:
                    user['address'] = address.strip()
                    self.address = user['address']

                if profile_photo and profile_photo != self.profile_photo:
                    user['profile_photo'] = profile_photo
                    self.profile_photo = profile_photo

                if current_password and new_password:
                    user['password_hash'] = generate_password_hash(new_password)
                    user['must_change_password'] = False
                    user['activated_at'] = datetime.utcnow().isoformat()
                    if user.get('account_status') == 'inactive':
                        user['account_status'] = 'active'
                    self.password_hash = user['password_hash']
                    self.must_change_password = False
                    self.activated_at = user['activated_at']
                    self.account_status = user.get('account_status', self.account_status)

            return True, "Profile updated successfully"
        except Exception as exc:
            logging.exception("Profile update failed")
            return False, "Unable to update profile"


    @staticmethod
    def get_all() -> List['User']:
        """Get all users"""
        users_data = db._read_encrypted().get('users', [])
        return [User(**user) for user in users_data]
    
    def get_recent_notices(self) -> List['Notice']:
        """Get recent notices for the user"""
        from models import Notice
        notices = Notice.get_user_notices(self.id)
        # Sort by creation date (newest first) and return recent ones
        notices.sort(key=lambda x: x.created_at, reverse=True)
        return notices
    
    def enable_auto_salary(self, amount: float, admin_id: int) -> bool:
        """Enable auto salary for this user."""
        if not math.isfinite(amount) or amount <= 0:
            return False
        with db.atomic() as data:
            target = next((user for user in data.get('users', []) if user.get('id') == self.id), None)
            if target is None:
                return False
            target['auto_salary_enabled'] = True
            target['salary_amount'] = float(amount)
            target['last_salary_time'] = datetime.utcnow().isoformat()
            self.auto_salary_enabled = True
            self.salary_amount = float(amount)
            self.last_salary_time = target['last_salary_time']
            return True

    def disable_auto_salary(self, admin_id: int) -> bool:
        """Disable auto salary for this user."""
        with db.atomic() as data:
            target = next((user for user in data.get('users', []) if user.get('id') == self.id), None)
            if target is None:
                return False
            target['auto_salary_enabled'] = False
            target['salary_amount'] = 0.0
            self.auto_salary_enabled = False
            self.salary_amount = 0.0
            return True

    def is_salary_due(self) -> bool:
        """Check if salary payment is due (12 hours since last payment)."""
        if not self.auto_salary_enabled or not self.last_salary_time:
            return False
        try:
            last_payment = datetime.fromisoformat(self.last_salary_time)
            return (datetime.utcnow() - last_payment).total_seconds() >= 12 * 60 * 60
        except (TypeError, ValueError):
            return False

    def process_salary_payment(self, admin_user: 'User') -> bool:
        """Atomically transfer one salary payment from the admin account."""
        with db.atomic() as data:
            users = data.get('users', [])
            target = next((user for user in users if user.get('id') == self.id), None)
            admin = next((user for user in users if user.get('id') == admin_user.id), None)
            if target is None or admin is None or target.get('is_admin') or target.get('is_frozen'):
                return False
            if not target.get('auto_salary_enabled') or not target.get('last_salary_time'):
                return False
            try:
                due = (datetime.utcnow() - datetime.fromisoformat(target['last_salary_time'])).total_seconds() >= 12 * 60 * 60
            except (TypeError, ValueError):
                due = False
            amount = float(target.get('salary_amount', 0) or 0)
            if not due or not math.isfinite(amount) or amount <= 0:
                return False
            admin_balance = float(admin.get('balance', 0))
            target_balance = float(target.get('balance', 0))
            if not math.isfinite(admin_balance) or not math.isfinite(target_balance) or admin_balance < amount:
                return False

            admin['balance'] = round(admin_balance - amount, 2)
            target['balance'] = round(target_balance + amount, 2)
            target['last_salary_time'] = datetime.utcnow().isoformat()
            _append_transaction(data, admin['id'], 'debit', amount, admin['balance'],
                                f"Auto-salary payment to {target.get('username')}")
            _append_transaction(data, target['id'], 'credit', amount, target['balance'],
                                f"Auto-salary received from {admin.get('username')}")
            self.balance = target['balance']
            self.last_salary_time = target['last_salary_time']
            admin_user.balance = admin['balance']
            return True

    @staticmethod
    def process_all_salary_payments() -> dict:
        """Process salary payments for all eligible users."""
        results = {'processed': 0, 'failed': 0, 'insufficient_funds': 0, 'details': []}
        try:
            all_users = User.get_all()
            admins = [user for user in all_users if user.is_admin and not user.is_frozen]
            if not admins:
                results['details'].append("No admin user found for salary payments")
                return results
            salary_admin = max(admins, key=lambda user: user.balance)

            for user in all_users:
                if user.auto_salary_enabled and not user.is_admin and user.is_salary_due():
                    fresh_admin = User.get_by_id(salary_admin.id)
                    fresh_user = User.get_by_id(user.id)
                    if fresh_user and fresh_admin and fresh_user.process_salary_payment(fresh_admin):
                        results['processed'] += 1
                        results['details'].append(f"Paid {user.salary_amount:,.0f} BRAD to {user.username}")
                    elif fresh_admin and fresh_admin.balance < user.salary_amount:
                        results['insufficient_funds'] += 1
                        results['details'].append(f"Insufficient funds for {user.username} ({user.salary_amount:,.0f} BRAD)")
                    else:
                        results['failed'] += 1
                        results['details'].append(f"Failed to pay {user.username}")
            return results
        except Exception as exc:
            logging.error("Error in process_all_salary_payments: %s", exc)
            results['details'].append(f"System error: {exc}")
            return results

class Ticket:
    def __init__(self, id: int, name: str, description: str, price: float, 
                 created_at: str = None, is_active: bool = True):
        self.id = id
        self.name = name
        self.description = description
        self.price = price
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active

    @staticmethod
    def create(name: str, description: str, price: float) -> 'Ticket':
        price = float(price)
        if not math.isfinite(price) or price <= 0:
            raise ValueError("Ticket price must be a positive number")
        ticket_data = {
            'name': name,
            'description': description,
            'price': round(price, 2),
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True
        }
        result = db.insert('tickets', ticket_data)
        return Ticket(**result)

    @staticmethod
    def get_all() -> List['Ticket']:
        tickets_data = db._read_encrypted().get('tickets', [])
        return [Ticket(**ticket) for ticket in tickets_data if ticket.get('is_active', True)]

    @staticmethod
    def get_by_id(ticket_id: int) -> Optional['Ticket']:
        ticket_data = db.find_one('tickets', {'id': ticket_id})
        return Ticket(**ticket_data) if ticket_data else None
        
    def update(self, name: str = None, description: str = None, price: float = None,
               is_active: bool = None) -> bool:
        """Update ticket details atomically."""
        if price is not None:
            price = float(price)
            if not math.isfinite(price) or price <= 0:
                return False
        with db.atomic() as data:
            for ticket in data.get('tickets', []):
                if ticket['id'] != self.id:
                    continue
                if name is not None:
                    ticket['name'] = self.name = name
                if description is not None:
                    ticket['description'] = self.description = description
                if price is not None:
                    ticket['price'] = self.price = round(price, 2)
                if is_active is not None:
                    ticket['is_active'] = self.is_active = is_active
                return True
        return False

class UserTicket:
    def __init__(self, id: int, user_id: int, ticket_id: int, ticket_code: str,
                 purchase_date: str = None, is_used: bool = False,
                 attendee_name: str = None, attendee_details: str = None, **kwargs):
        self.id = id
        self.user_id = user_id
        self.ticket_id = ticket_id
        self.ticket_code = ticket_code
        self.purchase_date = purchase_date or datetime.utcnow().isoformat()
        self.is_used = is_used
        self.attendee_name = attendee_name or ''
        self.attendee_details = attendee_details or ''

    @staticmethod
    def generate_ticket_code() -> str:
        """Generate a unique 15-digit ticket code"""
        return ''.join(str(secrets.randbelow(10)) for _ in range(15))

    @staticmethod
    def create(user_id: int, ticket_id: int,
               attendee_name: str = None, attendee_details: str = None) -> 'UserTicket':
        user_ticket_data = {
            'user_id': user_id,
            'ticket_id': ticket_id,
            'ticket_code': UserTicket.generate_ticket_code(),
            'purchase_date': datetime.utcnow().isoformat(),
            'is_used': False,
            'attendee_name': attendee_name or '',
            'attendee_details': attendee_details or ''
        }
        result = db.insert('user_tickets', user_ticket_data)
        return UserTicket(**result)

    @staticmethod
    def get_by_code(ticket_code: str) -> Optional['UserTicket']:
        ticket_data = db.find_one('user_tickets', {'ticket_code': ticket_code})
        return UserTicket(**ticket_data) if ticket_data else None

    @staticmethod
    def get_user_tickets(user_id: int) -> List['UserTicket']:
        tickets_data = db._read_encrypted().get('user_tickets', [])
        return [UserTicket(**ticket) for ticket in tickets_data if ticket['user_id'] == user_id]

    def mark_as_used(self) -> bool:
        """Mark ticket as used"""
        data = db._read_encrypted()
        user_tickets = data.get('user_tickets', [])

        for ticket in user_tickets:
            if ticket['id'] == self.id:
                if ticket['is_used']:
                    return False
                ticket['is_used'] = True
                self.is_used = True
                data['user_tickets'] = user_tickets
                db._write_encrypted(data)
                return True
        return False

class Report:
    def __init__(self, id: int, user_id: int, subject: str, message: str, 
                 created_at: str = None, status: str = 'pending',
                 admin_reply: str = None, replied_at: str = None):
        self.id = id
        self.user_id = user_id
        self.subject = subject
        self.message = message
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.status = status
        self.admin_reply = admin_reply
        self.replied_at = replied_at

    @staticmethod
    def create(user_id: int, subject: str, message: str) -> 'Report':
        report_data = {
            'user_id': user_id,
            'subject': subject,
            'message': message,
            'created_at': datetime.utcnow().isoformat(),
            'status': 'pending',
            'admin_reply': None,
            'replied_at': None
        }
        result = db.insert('reports', report_data)
        return Report(**result)

    @staticmethod
    def get_all() -> List['Report']:
        reports_data = db._read_encrypted().get('reports', [])
        return [Report(**report) for report in reports_data]

    @staticmethod
    def get_user_reports(user_id: int) -> List['Report']:
        reports_data = db._read_encrypted().get('reports', [])
        return [Report(**report) for report in reports_data if report['user_id'] == user_id]

    @staticmethod
    def get_by_id(report_id: int) -> Optional['Report']:
        report_data = db.find_one('reports', {'id': report_id})
        return Report(**report_data) if report_data else None

    def add_reply(self, admin_reply: str) -> bool:
        """Add admin reply to the report"""
        data = db._read_encrypted()
        reports = data.get('reports', [])

        for report in reports:
            if report['id'] == self.id:
                report['admin_reply'] = admin_reply
                report['replied_at'] = datetime.utcnow().isoformat()
                report['status'] = 'resolved'
                self.admin_reply = admin_reply
                self.replied_at = report['replied_at']
                self.status = 'resolved'

                data['reports'] = reports
                db._write_encrypted(data)
                return True
        return False

class Voucher:
    def __init__(self, id: int, code: str, amount: float, created_by: int,
                 created_at: str = None, expires_at: str = None, 
                 is_redeemed: bool = False, redeemed_by: int = None,
                 redeemed_at: str = None):
        self.id = id
        self.code = code
        self.amount = amount
        self.created_by = created_by
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.expires_at = expires_at
        self.is_redeemed = is_redeemed
        self.redeemed_by = redeemed_by
        self.redeemed_at = redeemed_at

    @staticmethod
    def generate_voucher_code() -> str:
        """Generate a unique 12-character voucher code"""
        chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
        return ''.join(secrets.choice(chars) for _ in range(12))

    @staticmethod
    def create(amount: float, created_by: int, expires_at: Optional[str] = None) -> 'Voucher':
        amount = float(amount)
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("Voucher amount must be a positive number")
        voucher_data = {
            'code': Voucher.generate_voucher_code(),
            'amount': round(amount, 2),
            'created_by': created_by,
            'created_at': datetime.utcnow().isoformat(),
            'expires_at': expires_at,
            'is_redeemed': False,
            'redeemed_by': None,
            'redeemed_at': None
        }
        result = db.insert('vouchers', voucher_data)
        return Voucher(**result)

    @staticmethod
    def create_from_balance(user_id: int, amount: float,
                            expires_at: Optional[str] = None) -> Optional['Voucher']:
        """Atomically debit the user and issue a voucher."""
        amount = float(amount)
        if not math.isfinite(amount) or amount <= 0:
            return None
        with db.atomic() as data:
            user = next((item for item in data.get('users', []) if item.get('id') == user_id), None)
            if user is None or user.get('is_frozen', False):
                return None
            user_balance = float(user.get('balance', 0))
            if not math.isfinite(user_balance) or user_balance < amount:
                return None
            user['balance'] = round(user_balance - amount, 2)
            _append_transaction(data, user_id, 'debit', amount, user['balance'],
                                f'Created voucher for {amount} BRAD')
            vouchers = data.setdefault('vouchers', [])
            document = {
                'id': _next_id(vouchers),
                'code': Voucher.generate_voucher_code(),
                'amount': round(amount, 2),
                'created_by': user_id,
                'created_at': datetime.utcnow().isoformat(),
                'expires_at': expires_at,
                'is_redeemed': False,
                'redeemed_by': None,
                'redeemed_at': None,
            }
            vouchers.append(document)
        return Voucher(**document)

    @staticmethod
    def get_by_code(code: str) -> Optional['Voucher']:
        voucher_data = db.find_one('vouchers', {'code': code})
        return Voucher(**voucher_data) if voucher_data else None

    @staticmethod
    def get_all() -> List['Voucher']:
        vouchers_data = db._read_encrypted().get('vouchers', [])
        return [Voucher(**voucher) for voucher in vouchers_data]
    
    @staticmethod
    def get_user_vouchers(user_id: int) -> List['Voucher']:
        """Get all vouchers created by a specific user"""
        vouchers_data = db._read_encrypted().get('vouchers', [])
        return [Voucher(**voucher) for voucher in vouchers_data if voucher['created_by'] == user_id]

    def redeem(self, user_id: int) -> bool:
        """Atomically mark the voucher used and credit the redeemer."""
        with db.atomic() as data:
            voucher = next((item for item in data.get('vouchers', []) if item.get('id') == self.id), None)
            user = next((item for item in data.get('users', []) if item.get('id') == user_id), None)
            if voucher is None or user is None or user.get('is_frozen', False):
                return False
            if voucher.get('is_redeemed'):
                return False
            if voucher.get('expires_at'):
                try:
                    if datetime.fromisoformat(voucher['expires_at']) < datetime.utcnow():
                        return False
                except (TypeError, ValueError):
                    return False

            voucher_amount = float(voucher.get('amount', 0))
            user_balance = float(user.get('balance', 0))
            if not math.isfinite(voucher_amount) or voucher_amount <= 0 or not math.isfinite(user_balance):
                return False
            voucher['is_redeemed'] = True
            voucher['redeemed_by'] = user_id
            voucher['redeemed_at'] = datetime.utcnow().isoformat()
            user['balance'] = round(user_balance + voucher_amount, 2)
            _append_transaction(data, user_id, 'credit', voucher.get('amount', 0), user['balance'],
                                f'Voucher redemption: {voucher.get("code")}')

            self.is_redeemed = True
            self.redeemed_by = user_id
            self.redeemed_at = voucher['redeemed_at']
            return True
    
    def get_redeemer(self) -> Optional['User']:
        """Get the user who redeemed this voucher"""
        if self.redeemed_by:
            return User.get_by_id(self.redeemed_by)
        return None

def _append_card_ledger(data, user_id: int, card_number: str, card_type: str,
                        amount: float, direction: str, description: str) -> None:
    amount = float(amount)
    if not math.isfinite(amount):
        raise ValueError("Card transaction amount must be finite")
    transactions = data.setdefault('transactions', [])
    transactions.append({
        'id': _next_id(transactions),
        'user_id': user_id,
        'amount': round(abs(amount), 2),
        'type': direction,
        'description': description,
        'timestamp': datetime.utcnow().isoformat(),
        'card_number': str(card_number),
        'card_type': card_type,
    })


class Product:
    def __init__(self, id: int, name: str, description: str, price: float, 
                 seller_id: int, created_at: str = None, is_active: bool = True,
                 quantity: int = 1, image_url: str = None, category: str = 'General'):
        self.id = id
        self.name = name
        self.description = description
        self.price = price
        self.seller_id = seller_id
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active
        self.quantity = quantity
        self.image_url = image_url
        self.category = category

    @staticmethod
    def create(name: str, description: str, price: float, seller_id: int, quantity: int = 1, 
               image_url: str = None, category: str = 'General') -> 'Product':
        price = float(price)
        if not math.isfinite(price) or price <= 0:
            raise ValueError("Product price must be a positive number")
        product_data = {
            'name': name,
            'description': description,
            'price': round(price, 2),
            'seller_id': seller_id,
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True,
            'quantity': quantity,
            'image_url': image_url,
            'category': category
        }
        result = db.insert('products', product_data)
        return Product(**result)

    @staticmethod
    def get_all() -> List['Product']:
        products_data = db._read_encrypted().get('products', [])
        return [Product(**product) for product in products_data if product.get('is_active', True)]

    @staticmethod
    def get_by_id(product_id: int) -> Optional['Product']:
        product_data = db.find_one('products', {'id': product_id})
        return Product(**product_data) if product_data else None

    @staticmethod
    def get_user_products(seller_id: int) -> List['Product']:
        products_data = db._read_encrypted().get('products', [])
        return [Product(**product) for product in products_data 
                if product['seller_id'] == seller_id]
                
    def remove(self) -> bool:
        """Remove a product by setting is_active to False"""
        data = db._read_encrypted()
        products = data.get('products', [])
        
        for product in products:
            if product['id'] == self.id:
                product['is_active'] = False
                self.is_active = False
                
                data['products'] = products
                db._write_encrypted(data)
                return True
        return False
        
    @staticmethod
    def purchase(product_id: int, buyer_id: int, quantity: int,
                 payment_method: str = "balance", card_number: str = None,
                 card_pin: str = None, *, skip_payment: bool = False,
                 skip_seller_credit: bool = False) -> tuple:
        """Atomically charge the buyer, credit the seller, reduce stock and record the order."""
        try:
            quantity = int(quantity)
        except (TypeError, ValueError):
            return False, 0.0, "Invalid quantity"
        if quantity <= 0:
            return False, 0.0, "Invalid quantity"
        with db.atomic() as data:
            product = next((p for p in data.get("products", []) if p.get("id") == product_id), None)
            buyer = next((u for u in data.get("users", []) if u.get("id") == buyer_id), None)
            if product is None or buyer is None or not product.get("is_active", True):
                return False, 0.0, "Product is no longer available"
            seller = next((u for u in data.get("users", []) if u.get("id") == product.get("seller_id")), None)
            if seller is None:
                return False, 0.0, "Seller not found"
            if buyer.get("is_frozen") or seller.get("is_frozen"):
                return False, 0.0, "One of the accounts is frozen"
            if int(product.get("quantity", 0)) < quantity:
                return False, 0.0, "Not enough stock"
            price = float(product.get("price", 0))
            if not math.isfinite(price) or price <= 0:
                return False, 0.0, "Product price is invalid"
            total = round(price * quantity, 2)
            if not math.isfinite(total) or total <= 0:
                return False, 0.0, "Order total is invalid"
            description = f'Purchase: {product.get("name")} (x{quantity})'
            seller_balance = float(seller.get("balance", 0))
            if not math.isfinite(seller_balance):
                return False, 0.0, "Seller balance is invalid"

            from utils.ledger import LedgerError, charge_card, credit, debit
            try:
                if not skip_payment:
                    if payment_method == "balance":
                        debit(data, buyer_id, total, description, payment_method="bank_account")
                    else:
                        card_type = {"prepaid_card": "prepaid", "debit_card": "debit",
                                     "credit_card": "credit"}.get(payment_method)
                        if card_type is None:
                            return False, 0.0, "Invalid payment method"
                        charge_card(data, buyer_id, card_type, card_number, total,
                                    description, pin=card_pin, allow_any_owner=True)
                if not skip_seller_credit:
                    credit(data, seller["id"], total,
                           f'Sale: {product.get("name")} (x{quantity})',
                           payment_method=payment_method)
            except LedgerError as exc:
                return False, 0.0, str(exc)
            product["quantity"] = int(product.get("quantity", 0)) - quantity
            orders = data.setdefault("orders", [])
            orders.append({
                "id": _next_id(orders),
                "product_id": product_id,
                "buyer_id": buyer_id,
                "seller_id": seller["id"],
                "amount": total,
                "order_date": datetime.utcnow().isoformat(),
                "status": "completed",
                "quantity": quantity,
            })
        return True, total, "Purchase successful"

    def update_quantity(self, quantity_change: int) -> bool:
        """Atomically reserve or restock inventory; never goes negative."""
        with db.atomic() as data:
            product = next((item for item in data.get('products', []) if item.get('id') == self.id), None)
            if product is None:
                return False
            new_quantity = int(product.get('quantity', 0)) + int(quantity_change)
            if new_quantity < 0:
                return False
            product['quantity'] = new_quantity
            self.quantity = new_quantity
            return True

    def update(self, name: str = None, description: str = None,
               price: float = None, quantity: int = None, image_url: str = None,
               category: str = None) -> bool:
        """Update product details atomically."""
        if price is not None:
            price = float(price)
            if not math.isfinite(price) or price <= 0:
                return False
        if quantity is not None and int(quantity) < 0:
            return False
        with db.atomic() as data:
            for product in data.get('products', []):
                if product['id'] != self.id:
                    continue
                if name is not None:
                    product['name'] = self.name = name
                if description is not None:
                    product['description'] = self.description = description
                if price is not None:
                    product['price'] = self.price = round(price, 2)
                if quantity is not None:
                    product['quantity'] = self.quantity = int(quantity)
                if image_url is not None:
                    product['image_url'] = self.image_url = image_url
                if category is not None:
                    product['category'] = self.category = category
                return True
        return False

    def get_seller(self) -> Optional['User']:
        """Get the seller information for this product"""
        return User.get_by_id(self.seller_id)

class CartItem:
    def __init__(self, id: int, user_id: int, item_type: str, item_id: int, 
                 quantity: int = 1, added_at: str = None, voucher_amount: float = None):
        self.id = id
        self.user_id = user_id
        self.item_type = item_type  # 'product', 'ticket', 'voucher'
        self.item_id = item_id  # product_id, ticket_id, or voucher amount for vouchers
        self.quantity = quantity
        self.added_at = added_at or datetime.utcnow().isoformat()
        self.voucher_amount = voucher_amount  # Only used for voucher items

    @staticmethod
    def create(user_id: int, item_type: str, item_id: int, quantity: int = 1, 
               voucher_amount: float = None) -> 'CartItem':
        cart_item_data = {
            'user_id': user_id,
            'item_type': item_type,
            'item_id': item_id,
            'quantity': quantity,
            'added_at': datetime.utcnow().isoformat(),
            'voucher_amount': voucher_amount
        }
        result = db.insert('cart_items', cart_item_data)
        return CartItem(**result)

    @staticmethod
    def get_user_cart(user_id: int) -> List['CartItem']:
        cart_data = db._read_encrypted().get('cart_items', [])
        return [CartItem(**item) for item in cart_data if item['user_id'] == user_id]

    @staticmethod
    def get_by_user_and_item(user_id: int, item_type: str, item_id: int, voucher_amount: float = None) -> Optional['CartItem']:
        cart_data = db._read_encrypted().get('cart_items', [])
        for item in cart_data:
            if (item['user_id'] == user_id and 
                item['item_type'] == item_type and 
                item['item_id'] == item_id):
                # For vouchers, also check the amount
                if item_type == 'voucher' and voucher_amount is not None:
                    if item.get('voucher_amount') == voucher_amount:
                        return CartItem(**item)
                else:
                    return CartItem(**item)
        return None

    def update_quantity(self, quantity: int) -> bool:
        """Update cart item quantity"""
        data = db._read_encrypted()
        cart_items = data.get('cart_items', [])
        
        for item in cart_items:
            if item['id'] == self.id:
                item['quantity'] = quantity
                self.quantity = quantity
                data['cart_items'] = cart_items
                db._write_encrypted(data)
                return True
        return False

    def remove(self) -> bool:
        """Remove item from cart"""
        data = db._read_encrypted()
        cart_items = data.get('cart_items', [])
        
        cart_items = [item for item in cart_items if item['id'] != self.id]
        data['cart_items'] = cart_items
        db._write_encrypted(data)
        return True

    @staticmethod
    def clear_user_cart(user_id: int) -> bool:
        """Clear all items from user's cart"""
        data = db._read_encrypted()
        cart_items = data.get('cart_items', [])
        
        cart_items = [item for item in cart_items if item['user_id'] != user_id]
        data['cart_items'] = cart_items
        db._write_encrypted(data)
        return True
    
    def get_item_details(self) -> dict:
        """Get detailed information about the cart item"""
        if self.item_type == 'product':
            product = Product.get_by_id(self.item_id)
            if product:
                seller_user = User.get_by_id(product.seller_id)
                return {
                    'name': product.name,
                    'description': product.description,
                    'price': product.price,
                    'image_url': product.image_url,
                    'category': product.category,
                    'seller': seller_user.username if seller_user else 'Unknown'
                }
        elif self.item_type == 'ticket':
            ticket = Ticket.get_by_id(self.item_id)
            if ticket:
                return {
                    'name': ticket.name,
                    'description': ticket.description,
                    'price': ticket.price,
                    'image_url': None,
                    'category': 'Event Ticket',
                    'seller': 'Republic of Lania Events'
                }
        elif self.item_type == 'voucher':
            return {
                'name': f'Gift Voucher - {self.voucher_amount} BRAD',
                'description': f'Digital gift voucher worth {self.voucher_amount} BRAD',
                'price': self.voucher_amount,
                'image_url': None,
                'category': 'Gift Voucher',
                'seller': 'Republic of Lania Bank'
            }
        return {'name': 'Unknown Item', 'description': '', 'price': 0, 'image_url': None, 'category': '', 'seller': ''}
    
    def get_total_price(self) -> float:
        """Get total price for this cart item (price * quantity)"""
        details = self.get_item_details()
        return details['price'] * self.quantity

class Order:
    def __init__(self, id: int, product_id: int, buyer_id: int, seller_id: int,
                 amount: float, order_date: str = None, status: str = 'completed',
                 quantity: int = 1):
        self.id = id
        self.product_id = product_id
        self.buyer_id = buyer_id
        self.seller_id = seller_id
        self.amount = amount
        self.order_date = order_date or datetime.utcnow().isoformat()
        self.status = status
        self.quantity = quantity

    @staticmethod
    def create(product_id: int, buyer_id: int, seller_id: int, amount: float, quantity: int = 1) -> 'Order':
        order_data = {
            'product_id': product_id,
            'buyer_id': buyer_id,
            'seller_id': seller_id,
            'amount': amount,
            'order_date': datetime.utcnow().isoformat(),
            'status': 'completed',
            'quantity': quantity
        }
        result = db.insert('orders', order_data)
        return Order(**result)

    @staticmethod
    def get_user_orders(user_id: int) -> List['Order']:
        """Get orders where user is either buyer or seller"""
        orders_data = db._read_encrypted().get('orders', [])
        return [Order(**order) for order in orders_data 
                if order['buyer_id'] == user_id or order['seller_id'] == user_id]

    @staticmethod
    def get_seller_orders(seller_id: int) -> List['Order']:
        orders_data = db._read_encrypted().get('orders', [])
        return [Order(**order) for order in orders_data if order['seller_id'] == seller_id]

    @staticmethod
    def get_buyer_orders(buyer_id: int) -> List['Order']:
        orders_data = db._read_encrypted().get('orders', [])
        return [Order(**order) for order in orders_data if order['buyer_id'] == buyer_id]

class Stock:
    def __init__(self, id: int, symbol: str, name: str, current_price: float,
                 total_shares: int, available_shares: int,
                 created_at: str = None, is_active: bool = True):
        self.id = id
        self.symbol = symbol
        self.name = name
        self.current_price = current_price
        self.total_shares = total_shares
        self.available_shares = available_shares
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active

    @staticmethod
    def create(symbol: str, name: str, current_price: float, total_shares: int) -> 'Stock':
        stock_data = {
            'symbol': symbol.upper(),
            'name': name,
            'current_price': current_price,
            'total_shares': total_shares,
            'available_shares': total_shares,
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True
        }
        result = db.insert('stocks', stock_data)
        return Stock(**result)

    @staticmethod
    def get_all() -> List['Stock']:
        stocks_data = db._read_encrypted().get('stocks', [])
        return [Stock(**stock) for stock in stocks_data if stock.get('is_active', True)]

    @staticmethod
    def get_by_id(stock_id: int) -> Optional['Stock']:
        stock_data = db.find_one('stocks', {'id': stock_id})
        return Stock(**stock_data) if stock_data else None

    def update_price(self, new_price: float) -> bool:
        """Update stock price"""
        data = db._read_encrypted()
        stocks = data.get('stocks', [])

        for stock in stocks:
            if stock['id'] == self.id:
                stock['current_price'] = new_price
                self.current_price = new_price
                data['stocks'] = stocks
                db._write_encrypted(data)
                return True
        return False

    def update_shares(self, shares_change: int) -> bool:
        """Update available shares when bought or sold"""
        data = db._read_encrypted()
        stocks = data.get('stocks', [])

        for stock in stocks:
            if stock['id'] == self.id:
                new_available = stock['available_shares'] + shares_change
                if 0 <= new_available <= stock['total_shares']:
                    stock['available_shares'] = new_available
                    self.available_shares = new_available
                    data['stocks'] = stocks
                    db._write_encrypted(data)
                    return True
        return False
    
    def update_details(self, symbol: str, name: str, price: float, total_shares: int) -> bool:
        """Update stock details"""
        data = db._read_encrypted()
        stocks = data.get('stocks', [])
        
        for stock in stocks:
            if stock['id'] == self.id:
                stock['symbol'] = symbol
                stock['name'] = name
                stock['current_price'] = price
                stock['total_shares'] = total_shares
                # Ensure available shares don't exceed total shares
                if stock['available_shares'] > total_shares:
                    stock['available_shares'] = total_shares
                
                self.symbol = symbol
                self.name = name
                self.current_price = price
                self.total_shares = total_shares
                self.available_shares = stock['available_shares']
                
                data['stocks'] = stocks
                db._write_encrypted(data)
                return True
        return False
    
    def deactivate(self) -> bool:
        """Deactivate/remove a stock from trading"""
        data = db._read_encrypted()
        stocks = data.get('stocks', [])
        
        for stock in stocks:
            if stock['id'] == self.id:
                stock['is_active'] = False
                self.is_active = False
                data['stocks'] = stocks
                db._write_encrypted(data)
                return True
        return False

class UserStock:
    def __init__(self, id: int, user_id: int, stock_id: int, shares: int,
                 purchase_price: float, purchase_date: str = None):
        self.id = id
        self.user_id = user_id
        self.stock_id = stock_id
        self.shares = shares
        self.purchase_price = purchase_price
        self.purchase_date = purchase_date or datetime.utcnow().isoformat()

    @staticmethod
    def create(user_id: int, stock_id: int, shares: int, purchase_price: float) -> 'UserStock':
        user_stock_data = {
            'user_id': user_id,
            'stock_id': stock_id,
            'shares': shares,
            'purchase_price': purchase_price,
            'purchase_date': datetime.utcnow().isoformat()
        }
        result = db.insert('user_stocks', user_stock_data)
        return UserStock(**result)

    @staticmethod
    def get_user_portfolio(user_id: int) -> List['UserStock']:
        stocks_data = db._read_encrypted().get('user_stocks', [])
        return [UserStock(**stock) for stock in stocks_data if stock['user_id'] == user_id]

    @staticmethod
    def get_user_stock(user_id: int, stock_id: int) -> Optional['UserStock']:
        stocks_data = db._read_encrypted().get('user_stocks', [])
        user_stocks = [UserStock(**stock) for stock in stocks_data 
                      if stock['user_id'] == user_id and stock['stock_id'] == stock_id]
        return user_stocks[0] if user_stocks else None

    def update_shares(self, shares_change: int, current_price: float = None) -> bool:
        """Update shares when buying more or selling"""
        data = db._read_encrypted()
        user_stocks = data.get('user_stocks', [])

        for stock in user_stocks:
            if stock['id'] == self.id:
                new_shares = stock['shares'] + shares_change
                if new_shares >= 0:
                    stock['shares'] = new_shares
                    if current_price and shares_change > 0:
                        # Update average purchase price when buying more
                        total_cost = (stock['shares'] - shares_change) * stock['purchase_price']
                        new_cost = shares_change * current_price
                        stock['purchase_price'] = (total_cost + new_cost) / stock['shares']

                    self.shares = new_shares
                    self.purchase_price = stock['purchase_price']

                    data['user_stocks'] = user_stocks
                    db._write_encrypted(data)
                    return True
        return False

class PiggyBank:
    def __init__(self, id: int, user_id: int, name: str, target_amount: float,
                 current_amount: float = 0.0, created_at: str = None,
                 target_date: str = None, is_completed: bool = False):
        self.id = id
        self.user_id = user_id
        self.name = name
        self.target_amount = target_amount
        self.current_amount = current_amount
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.target_date = target_date
        self.is_completed = is_completed

    @staticmethod
    def create(user_id: int, name: str, target_amount: float, target_date: str = None) -> 'PiggyBank':
        target_amount = float(target_amount)
        if not math.isfinite(target_amount) or target_amount <= 0:
            raise ValueError("Target amount must be a positive number")
        piggy_data = {
            'user_id': user_id,
            'name': name,
            'target_amount': target_amount,
            'current_amount': 0.0,
            'created_at': datetime.utcnow().isoformat(),
            'target_date': target_date,
            'is_completed': False
        }
        result = db.insert('piggy_banks', piggy_data)
        return PiggyBank(**result)

    @staticmethod
    def get_user_piggy_banks(user_id: int) -> List['PiggyBank']:
        banks_data = db._read_encrypted().get('piggy_banks', [])
        return [PiggyBank(**bank) for bank in banks_data if bank['user_id'] == user_id]

    def add_money(self, amount: float, description: str = None) -> bool:
        """Atomically move money from the user's balance into the piggy bank."""
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(amount) or amount <= 0:
            return False

        with db.atomic() as data:
            bank = next((item for item in data.get('piggy_banks', []) if item.get('id') == self.id), None)
            user = next((item for item in data.get('users', []) if item.get('id') == self.user_id), None)
            if bank is None or user is None or user.get('is_frozen', False):
                return False
            user_balance = float(user.get('balance', 0))
            bank_amount = float(bank.get('current_amount', 0))
            if not math.isfinite(user_balance) or not math.isfinite(bank_amount):
                return False
            if user_balance < amount:
                return False

            user['balance'] = round(user_balance - amount, 2)
            bank['current_amount'] = round(bank_amount + amount, 2)
            if bank['current_amount'] >= float(bank.get('target_amount', 0)):
                bank['is_completed'] = True
                self.is_completed = True

            _append_transaction(data, user['id'], 'debit', amount, user['balance'],
                                description or f'Added to piggy bank: {bank.get("name")}')
            self.current_amount = bank['current_amount']
            return True
    def get_creation_time_ist(self) -> str:
        return utc_to_ist(self.created_at)

class Budget:
    def __init__(self, id: int, user_id: int, month: str, total_budget: float,
                 categories: dict, created_at: str = None):
        self.id = id
        self.user_id = user_id
        self.month = month  # Format: YYYY-MM
        self.total_budget = total_budget
        self.categories = categories  # Dict of category_name: budget_amount
        self.created_at = created_at or datetime.utcnow().isoformat()

    @staticmethod
    def create(user_id: int, month: str, total_budget: float, categories: dict) -> 'Budget':
        budget_data = {
            'user_id': user_id,
            'month': month,
            'total_budget': total_budget,
            'categories': categories,
            'created_at': datetime.utcnow().isoformat()
        }
        result = db.insert('budgets', budget_data)
        return Budget(**result)

    @staticmethod
    def get_user_budget(user_id: int, month: str) -> Optional['Budget']:
        budgets_data = db._read_encrypted().get('budgets', [])
        for budget in budgets_data:
            if budget['user_id'] == user_id and budget['month'] == month:
                return Budget(**budget)
        return None

    def get_spending_by_category(self) -> dict:
        """Get spending for each category in the budget month"""
        spending = {category: 0.0 for category in self.categories}

        # Get all transactions in the budget month
        transactions = db._read_encrypted().get('transactions', [])
        month_start = datetime.strptime(self.month, '%Y-%m')
        month_end = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)

        for trans in transactions:
            if trans['user_id'] == self.user_id:
                trans_date = datetime.fromisoformat(trans['timestamp'])
                if month_start <= trans_date < month_end and trans['type'] == 'debit':
                    # Categorize transaction (basic implementation)
                    category = self._categorize_transaction(trans['description'])
                    if category in spending:
                        spending[category] += trans['amount']

        return spending

    def _categorize_transaction(self, description: str) -> str:
        """Simple transaction categorization based on keywords"""
        description = description.lower()
        if 'stock' in description:
            return 'Investments'
        elif 'transfer' in description:
            return 'Transfers'
        elif 'ticket' in description:
            return 'Entertainment'
        else:
            return 'Others'
    def get_creation_time_ist(self) -> str:
        return utc_to_ist(self.created_at)

class ChatMessage:
    def __init__(self, id: int, sender_id: int, receiver_id: int, content: str,
                 created_at: str = None, is_read: bool = False):
        self.id = id
        self.sender_id = sender_id
        self.receiver_id = receiver_id
        self.content = content
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_read = is_read

    @staticmethod
    def create(sender_id: int, receiver_id: int, content: str) -> 'ChatMessage':
        message_data = {
            'sender_id': sender_id,
            'receiver_id': receiver_id,
            'content': content,
            'created_at': datetime.utcnow().isoformat(),
            'is_read': False
        }
        result = db.insert('chat_messages', message_data)
        return ChatMessage(**result)

    @staticmethod
    def get_conversation(user1_id: int, user2_id: int) -> List['ChatMessage']:
        """Get all messages between two users"""
        messages_data = db._read_encrypted().get('chat_messages', [])
        messages = [
            ChatMessage(**msg) for msg in messages_data
            if (msg['sender_id'] == user1_id and msg['receiver_id'] == user2_id) or
               (msg['sender_id'] == user2_id and msg['receiver_id'] == user1_id)
        ]
        return sorted(messages, key=lambda x: x.created_at)

    @staticmethod
    def get_user_conversations(user_id: int) -> List[dict]:
        """Get all conversations for a user with latest message"""
        messages_data = db._read_encrypted().get('chat_messages', [])
        conversations = {}

        for msg in messages_data:
            if msg['sender_id'] == user_id or msg['receiver_id'] == user_id:
                other_user_id = msg['receiver_id'] if msg['sender_id'] == user_id else msg['sender_id']

                if other_user_id not in conversations or \
                   conversations[other_user_id]['created_at'] < msg['created_at']:
                    conversations[other_user_id] = {
                        'user': User.get_by_id(other_user_id),
                        'last_message': ChatMessage(**msg),
                        'created_at': msg['created_at'],
                        'unread_count': sum(
                            1 for m in messages_data
                            if m['sender_id'] == other_user_id and
                            m['receiver_id'] == user_id and
                            not m['is_read']
                        )
                    }

        return sorted(conversations.values(), key=lambda x: x['created_at'], reverse=True)

    def mark_as_read(self) -> bool:
        """Mark message as read"""
        if self.is_read:
            return True

        data = db._read_encrypted()
        messages = data.get('chat_messages', [])

        for msg in messages:
            if msg['id'] == self.id:
                msg['is_read'] = True
                self.is_read = True
                data['chat_messages'] = messages
                db._write_encrypted(data)
                return True
        return False

    def get_creation_time_ist(self) -> str:
        """Get message time in IST"""
        return utc_to_ist(self.created_at)

class Notice:
    def __init__(self, id: int, title: str, content: str, recipient_id: int,
                 created_at: str = None, is_read: bool = False, 
                 created_by: int = None):
        self.id = id
        self.title = title
        self.content = content
        self.recipient_id = recipient_id
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_read = is_read
        self.created_by = created_by

    @staticmethod
    def create(title: str, content: str, recipient_id: int, created_by: int) -> 'Notice':
        notice_data = {
            'title': title,
            'content': content,
            'recipient_id': recipient_id,
            'created_at': datetime.utcnow().isoformat(),
            'is_read': False,
            'created_by': created_by
        }
        result = db.insert('notices', notice_data)
        return Notice(**result)

    @staticmethod
    def get_user_notices(user_id: int) -> List['Notice']:
        notices_data = db._read_encrypted().get('notices', [])
        return [Notice(**notice) for notice in notices_data if notice['recipient_id'] == user_id]

    @staticmethod
    def get_all() -> List['Notice']:
        notices_data = db._read_encrypted().get('notices', [])
        return [Notice(**notice) for notice in notices_data]

    def mark_as_read(self) -> bool:
        """Mark notice as read"""
        data = db._read_encrypted()
        notices = data.get('notices', [])
        
        for notice in notices:
            if notice['id'] == self.id:
                notice['is_read'] = True
                self.is_read = True
                data['notices'] = notices
                db._write_encrypted(data)
                return True
        return False

    def get_creation_time_ist(self) -> str:
        """Get creation time in IST"""
        return utc_to_ist(self.created_at)

class LoanType:
    def __init__(self, id: int, name: str, description: str, min_amount: float,
                 max_amount: float, min_term_months: int, max_term_months: int,
                 interest_rate: float, created_at: str = None, is_active: bool = True,
                 term_type: str = 'days', min_term_days: int = None, max_term_days: int = None):
        self.id = id
        self.name = name
        self.description = description
        self.min_amount = min_amount
        self.max_amount = max_amount
        self.min_term_months = min_term_months
        self.max_term_months = max_term_months
        self.interest_rate = interest_rate
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active
        self.term_type = term_type  # 'days' or 'months'
        self.min_term_days = min_term_days or 7  # Default minimum 7 days
        self.max_term_days = max_term_days or 365  # Default maximum 1 year

    @staticmethod
    def create(name: str, description: str, min_amount: float, max_amount: float,
               min_term_months: int, max_term_months: int, interest_rate: float,
               term_type: str = 'days', min_term_days: int = None, max_term_days: int = None) -> 'LoanType':
        loan_type_data = {
            'name': name,
            'description': description,
            'min_amount': min_amount,
            'max_amount': max_amount,
            'min_term_months': min_term_months,
            'max_term_months': max_term_months,
            'interest_rate': interest_rate,
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True,
            'term_type': term_type,
            'min_term_days': min_term_days or 7,
            'max_term_days': max_term_days or 365
        }
        result = db.insert('loan_types', loan_type_data)
        return LoanType(**result)

    @staticmethod
    def get_all() -> List['LoanType']:
        loan_types_data = db._read_encrypted().get('loan_types', [])
        return [LoanType(**lt) for lt in loan_types_data]

    @staticmethod
    def get_active() -> List['LoanType']:
        loan_types_data = db._read_encrypted().get('loan_types', [])
        return [LoanType(**lt) for lt in loan_types_data if lt.get('is_active', True)]

    @staticmethod
    def get_by_id(loan_type_id: int) -> Optional['LoanType']:
        loan_types_data = db._read_encrypted().get('loan_types', [])
        for lt in loan_types_data:
            if lt['id'] == loan_type_id:
                return LoanType(**lt)
        return None

    def deactivate(self) -> bool:
        """Deactivate a loan type"""
        data = db._read_encrypted()
        loan_types = data.get('loan_types', [])
        
        for lt in loan_types:
            if lt['id'] == self.id:
                lt['is_active'] = False
                self.is_active = False
                data['loan_types'] = loan_types
                db._write_encrypted(data)
                return True
        return False

class LoanApplication:
    def __init__(self, id: int, user_id: int, loan_type_id: int, amount: float,
                 term_months: int, purpose: str, monthly_income: float,
                 employment_status: str, created_at: str = None, status: str = 'pending',
                 credit_score: int = None, approved_by: int = None,
                 approved_at: str = None, approved_amount: float = None,
                 approved_rate: float = None, admin_notes: str = None,
                 term_days: int = None):
        self.id = id
        self.user_id = user_id
        self.loan_type_id = loan_type_id
        self.amount = amount
        self.term_months = term_months
        self.purpose = purpose
        self.monthly_income = monthly_income
        self.employment_status = employment_status
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.status = status  # pending, approved, rejected
        self.credit_score = credit_score or self._calculate_credit_score()
        self.approved_by = approved_by
        self.approved_at = approved_at
        self.approved_amount = approved_amount
        self.approved_rate = approved_rate
        self.admin_notes = admin_notes
        self.term_days = term_days  # For daily-based loans

    def _calculate_credit_score(self) -> int:
        """Calculate a basic credit score based on user data"""
        # Basic credit score calculation
        base_score = 650
        
        # Income factor (higher income = better score)
        if self.monthly_income > 100000:
            base_score += 50
        elif self.monthly_income > 50000:
            base_score += 30
        elif self.monthly_income > 25000:
            base_score += 10
        
        # Employment status factor
        if self.employment_status == 'employed':
            base_score += 30
        elif self.employment_status == 'self_employed':
            base_score += 20
        elif self.employment_status == 'student':
            base_score += 10
        
        # Loan amount to income ratio
        debt_to_income = (self.amount / 12) / self.monthly_income
        if debt_to_income < 0.3:
            base_score += 40
        elif debt_to_income < 0.5:
            base_score += 20
        elif debt_to_income > 0.7:
            base_score -= 30
        
        # Add some randomness
        base_score += random.randint(-50, 50)
        
        # Ensure score is within reasonable bounds
        return max(300, min(850, base_score))

    @staticmethod
    def create(user_id: int, loan_type_id: int, amount: float, term_months: int,
               purpose: str, monthly_income: float, employment_status: str, term_days: int = None) -> 'LoanApplication':
        application_data = {
            'user_id': user_id,
            'loan_type_id': loan_type_id,
            'amount': amount,
            'term_months': term_months,
            'purpose': purpose,
            'monthly_income': monthly_income,
            'employment_status': employment_status,
            'created_at': datetime.utcnow().isoformat(),
            'status': 'pending',
            'term_days': term_days
        }
        result = db.insert('loan_applications', application_data)
        return LoanApplication(**result)

    @staticmethod
    def get_by_id(application_id: int) -> Optional['LoanApplication']:
        applications_data = db._read_encrypted().get('loan_applications', [])
        for app in applications_data:
            if app['id'] == application_id:
                return LoanApplication(**app)
        return None

    @staticmethod
    def get_by_user(user_id: int) -> List['LoanApplication']:
        applications_data = db._read_encrypted().get('loan_applications', [])
        return [LoanApplication(**app) for app in applications_data if app['user_id'] == user_id]

    @staticmethod
    def get_pending() -> List['LoanApplication']:
        applications_data = db._read_encrypted().get('loan_applications', [])
        return [LoanApplication(**app) for app in applications_data if app['status'] == 'pending']

    @staticmethod
    def get_all() -> List['LoanApplication']:
        applications_data = db._read_encrypted().get('loan_applications', [])
        return [LoanApplication(**app) for app in applications_data]

    def approve(self, admin_id: int, approved_amount: float = None,
                approved_rate: float = None, admin_notes: str = None) -> bool:
        """Approve a pending application, disburse funds and create the loan."""
        amount = float(approved_amount or self.amount)
        if not math.isfinite(amount) or amount <= 0:
            return False

        with db.atomic() as data:
            app = next((item for item in data.get('loan_applications', []) if item.get('id') == self.id), None)
            user = next((item for item in data.get('users', []) if item.get('id') == self.user_id), None)
            loan_type = next((item for item in data.get('loan_types', []) if item.get('id') == self.loan_type_id), None)
            if app is None or user is None or loan_type is None:
                return False
            if app.get('status') != 'pending' or user.get('is_frozen', False):
                return False

            rate = float(approved_rate) if approved_rate is not None else float(loan_type.get('interest_rate', 0))
            if not math.isfinite(rate) or rate < 0:
                return False
            now = datetime.utcnow().isoformat()
            app.update({
                'status': 'approved',
                'approved_by': admin_id,
                'approved_at': now,
                'approved_amount': amount,
                'approved_rate': rate,
                'admin_notes': admin_notes,
            })

            loan = Loan.create(
                self.user_id,
                self.loan_type_id,
                amount,
                self.term_months,
                rate,
                self.id,
                term_days=self.term_days,
            )

            user_balance = float(user.get('balance', 0))
            if not math.isfinite(user_balance):
                return False
            user['balance'] = round(user_balance + amount, 2)
            _append_transaction(data, user['id'], 'credit', amount, user['balance'],
                                f'Loan disbursement - {loan_type.get("name")} (Loan #{loan.id})')

            self.status = 'approved'
            self.approved_by = admin_id
            self.approved_at = now
            self.approved_amount = amount
            self.approved_rate = rate
            self.admin_notes = admin_notes
            return True

    def reject(self, admin_id: int, admin_notes: str = None) -> bool:
        """Reject a pending application."""
        with db.atomic() as data:
            app = next((item for item in data.get('loan_applications', []) if item.get('id') == self.id), None)
            if app is None or app.get('status') != 'pending':
                return False
            app.update({
                'status': 'rejected',
                'approved_by': admin_id,
                'approved_at': datetime.utcnow().isoformat(),
                'admin_notes': admin_notes,
            })
            self.status = 'rejected'
            self.approved_by = admin_id
            self.approved_at = app['approved_at']
            self.admin_notes = admin_notes
            return True

    def get_user(self) -> Optional[User]:
        """Get the user who applied for this loan"""
        return User.get_by_id(self.user_id)

    def get_loan_type(self) -> Optional[LoanType]:
        """Get the loan type for this application"""
        return LoanType.get_by_id(self.loan_type_id)

    def get_creation_time_ist(self) -> str:
        """Get creation time in IST"""
        return utc_to_ist(self.created_at)

class Loan:
    def __init__(self, id: int, user_id: int, loan_type_id: int, amount: float,
                 term_months: int, interest_rate: float, application_id: int,
                 created_at: str = None, status: str = 'active',
                 outstanding_balance: float = None, total_paid: float = 0.0,
                 next_due_date: str = None, monthly_emi: float = None,
                 term_days: int = None, **kwargs):
        self.id = id
        self.user_id = user_id
        self.loan_type_id = loan_type_id
        self.amount = float(amount)
        self.term_months = max(1, int(term_months or 1))
        self.term_days = int(term_days) if term_days else None
        self.interest_rate = float(interest_rate or 0)
        self.application_id = application_id
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.status = status
        self.outstanding_balance = float(outstanding_balance) if outstanding_balance is not None else self._calculate_total_amount()
        self.total_paid = float(total_paid or 0)
        self.next_due_date = next_due_date or self._calculate_next_due_date()
        self.monthly_emi = float(monthly_emi) if monthly_emi else self._calculate_emi()

    @property
    def _days(self) -> int:
        if self.term_days:
            return max(1, int(self.term_days))
        return max(1, self.term_months * 30)

    def _calculate_total_amount(self) -> float:
        """Daily-compounded interest over the real loan term."""
        daily_rate = self.interest_rate / (365 * 100)
        return round(self.amount * ((1 + daily_rate) ** self._days), 2)

    def _calculate_emi(self) -> float:
        periods = max(1, self._days // 30) if self.term_days else self.term_months
        return round(self.outstanding_balance / periods, 2)

    def _calculate_next_due_date(self) -> str:
        created_date = datetime.fromisoformat(self.created_at)
        return (created_date + timedelta(days=30)).isoformat()

    @staticmethod
    def create(user_id: int, loan_type_id: int, amount: float, term_months: int,
               interest_rate: float, application_id: int, term_days: int = None) -> 'Loan':
        amount = float(amount)
        interest_rate = float(interest_rate or 0)
        if not math.isfinite(amount) or amount <= 0 or not math.isfinite(interest_rate) or interest_rate < 0:
            raise ValueError("Loan amount and interest rate must be valid positive numbers")
        term_days = int(term_days) if term_days else None
        term_months = max(1, int(term_months or 1))
        days = max(1, term_days or term_months * 30)
        total_due = round(amount * ((1 + interest_rate / (365 * 100)) ** days), 2)
        loan_data = {
            'user_id': user_id,
            'loan_type_id': loan_type_id,
            'amount': float(amount),
            'term_months': term_months,
            'term_days': term_days,
            'interest_rate': round(interest_rate, 2),
            'application_id': application_id,
            'created_at': datetime.utcnow().isoformat(),
            'status': 'active',
            'outstanding_balance': total_due,
            'total_paid': 0.0,
            'next_due_date': (datetime.utcnow() + timedelta(days=30)).isoformat(),
            'monthly_emi': round(total_due / max(1, (days // 30) if term_days else term_months), 2),
        }
        result = db.insert('loans', loan_data)
        return Loan(**result)

    @staticmethod
    def get_by_id(loan_id: int) -> Optional['Loan']:
        loans_data = db._read_encrypted().get('loans', [])
        for loan in loans_data:
            if loan['id'] == loan_id:
                return Loan(**loan)
        return None

    @staticmethod
    def get_by_user(user_id: int) -> List['Loan']:
        loans_data = db._read_encrypted().get('loans', [])
        return [Loan(**loan) for loan in loans_data if loan['user_id'] == user_id]

    @staticmethod
    def get_all() -> List['Loan']:
        loans_data = db._read_encrypted().get('loans', [])
        return [Loan(**loan) for loan in loans_data]

    def make_payment(self, amount: float) -> bool:
        """Atomically debit the borrower and reduce the loan balance."""
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(amount) or amount <= 0:
            return False

        with db.atomic() as data:
            loan = next((item for item in data.get('loans', []) if item.get('id') == self.id), None)
            user = next((item for item in data.get('users', []) if item.get('id') == self.user_id), None)
            if loan is None or user is None or user.get('is_frozen', False):
                return False
            if loan.get('status') != 'active':
                return False
            raw_balance = loan.get('outstanding_balance')
            balance = float(raw_balance) if raw_balance is not None else self._calculate_total_amount()
            if amount > balance:
                amount = balance
            if float(user.get('balance', 0)) < amount:
                return False

            user['balance'] = round(float(user.get('balance', 0)) - amount, 2)
            loan['outstanding_balance'] = round(balance - amount, 2)
            loan['total_paid'] = round(float(loan.get('total_paid', 0)) + amount, 2)
            try:
                next_due = datetime.fromisoformat(loan.get('next_due_date') or self.next_due_date)
            except (TypeError, ValueError):
                next_due = datetime.utcnow()
            loan['next_due_date'] = (next_due + timedelta(days=30)).isoformat()
            if loan['outstanding_balance'] <= 0:
                loan['outstanding_balance'] = 0
                loan['status'] = 'completed'

            _append_transaction(data, user['id'], 'debit', amount, user['balance'],
                                f'Loan Payment - Loan ID {self.id}')

            self.outstanding_balance = loan['outstanding_balance']
            self.total_paid = loan['total_paid']
            self.next_due_date = loan['next_due_date']
            self.status = loan['status']
            return True

    def _record_payment(self, amount: float):
        """Record loan payment in transaction history (standalone use)."""
        with db.atomic() as data:
            user = next((item for item in data.get('users', []) if item.get('id') == self.user_id), None)
            balance = float(user.get('balance', 0)) if user else 0.0
            _append_transaction(data, self.user_id, 'debit', amount, balance,
                                f'Loan Payment - Loan ID {self.id}')

    def get_user(self) -> Optional['User']:
        try:
            return User.get_by_id(self.user_id)
        except Exception:
            return None

    def get_loan_type(self) -> Optional['LoanType']:
        try:
            return LoanType.get_by_id(self.loan_type_id)
        except Exception:
            return None

    def get_payment_history(self) -> List[dict]:
        try:
            transactions = db._read_encrypted().get('transactions', [])
            payments = []
            for trans in transactions:
                if (trans.get('user_id') == self.user_id and
                        trans.get('type') == 'debit' and
                        f'Loan ID {self.id}' in str(trans.get('description', ''))):
                    payments.append({
                        'amount': trans.get('amount', 0),
                        'date': trans.get('timestamp', ''),
                        'description': trans.get('description', '')
                    })
            return sorted(payments, key=lambda x: x.get('date', ''), reverse=True)
        except Exception:
            return []

    def get_creation_time_ist(self) -> str:
        return utc_to_ist(self.created_at)


class PrepaidCard:
    VALID_STATUSES = {"active", "inactive", "suspended", "locked", "archived"}

    def __init__(self, id: int, card_number: str, user_id: int, balance: float = 0.0,
                 card_holder_name: str = None, created_at: str = None,
                 is_active: bool = True, pin: str = None, expiry_date: str = None,
                 pin_hash: str = None, status: str = None, archived_at: str = None,
                 **kwargs):
        self.id = id
        self.card_number = str(card_number)
        self.user_id = user_id
        self.balance = float(balance or 0)
        self.card_holder_name = card_holder_name
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.status = self._normalise_status(status, is_active)
        self.is_active = self.status == "active"
        self.archived_at = archived_at
        self.pin_hash = pin_hash
        self.pin = str(pin) if pin else None
        self.pin_print_enc = kwargs.get('pin_print_enc')
        self.expiry_date = expiry_date or self._calculate_expiry()
        self.card_token = kwargs.get('card_token')

    @classmethod
    def _normalise_status(cls, status: str | None, is_active: bool) -> str:
        value = (status or ("active" if is_active else "inactive")).lower()
        return value if value in cls.VALID_STATUSES else "inactive"

    @staticmethod
    def generate_card_number() -> str:
        for _ in range(200):
            card_number = str(random.randint(4_000_000_000_000_000, 4_999_999_999_999_999))
            if (not PrepaidCard.get_by_card_number(card_number)
                    and not CreditCard.get_by_card_number(card_number)
                    and not db.find_one('debit_cards', {'card_number': card_number})):
                return card_number
        raise RuntimeError("Unable to allocate a unique card number")

    @property
    def pin_display(self) -> str | None:
        return decrypt_card_pin(self)

    def _generate_pin(self) -> str:
        return f"{random.randint(1000, 9999)}"

    def _calculate_expiry(self) -> str:
        return (datetime.utcnow() + timedelta(days=365 * 3)).strftime("%m/%y")

    @staticmethod
    def create(user_id: int, initial_balance: float = 0.0, card_holder_name: str = None,
               pin: str | None = None) -> 'PrepaidCard':
        initial_balance = float(initial_balance or 0)
        if not math.isfinite(initial_balance) or initial_balance < 0:
            raise ValueError("Initial balance must be a non-negative number")
        plain_pin = validate_card_pin(pin) if pin is not None else f"{random.randint(1000, 9999)}"
        card_data = {
            'card_number': PrepaidCard.generate_card_number(),
            'user_id': user_id,
            'balance': round(float(initial_balance or 0), 2),
            'card_holder_name': card_holder_name,
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True,
            'status': 'active',
            'pin_hash': generate_password_hash(plain_pin),
            'pin_print_enc': db.fernet.encrypt(plain_pin.encode()).decode(),
            'expiry_date': (datetime.utcnow() + timedelta(days=365 * 3)).strftime("%m/%y"),
            'card_token': secrets.token_urlsafe(24),
        }
        result = db.insert('prepaid_cards', card_data)
        card = PrepaidCard(**result)
        card.plain_pin = plain_pin
        return card

    @staticmethod
    def get_by_card_number(card_number: str) -> Optional['PrepaidCard']:
        data = db.find_one('prepaid_cards', {'card_number': str(card_number)})
        return PrepaidCard(**data) if data else None

    @staticmethod
    def get_by_token(token: str) -> Optional['PrepaidCard']:
        if not token:
            return None
        data = db.find_one('prepaid_cards', {'card_token': str(token)})
        return PrepaidCard(**data) if data else None

    @staticmethod
    def get_user_cards(user_id: int) -> List['PrepaidCard']:
        return [PrepaidCard(**card) for card in db.find_all('prepaid_cards', {'user_id': user_id})]

    @staticmethod
    def get_all() -> List['PrepaidCard']:
        return [PrepaidCard(**card) for card in db.find_all('prepaid_cards')]

    def add_balance(self, amount: float, description: str = None) -> bool:
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(amount) or amount <= 0:
            return False
        with db.atomic() as data:
            card = next((c for c in data.get('prepaid_cards', []) if str(c.get('card_number')) == self.card_number), None)
            if card is None or not card.get('is_active', True):
                return False
            card_balance = float(card.get('balance', 0))
            if not math.isfinite(card_balance):
                return False
            card['balance'] = round(card_balance + amount, 2)
            self.balance = card['balance']
            self._append_card_transaction(data, amount, 'credit', description or f'Balance added to prepaid card {self.card_number}')
            return True

    def deduct_balance(self, amount: float, description: str = None) -> bool:
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(amount) or amount <= 0:
            return False
        with db.atomic() as data:
            card = next((c for c in data.get('prepaid_cards', []) if str(c.get('card_number')) == self.card_number), None)
            if card is None or not card.get('is_active', True):
                return False
            card_balance = float(card.get('balance', 0))
            if not math.isfinite(card_balance) or card_balance < amount:
                return False
            card['balance'] = round(card_balance - amount, 2)
            self.balance = card['balance']
            self._append_card_transaction(data, amount, 'debit', description or f'Payment from prepaid card {self.card_number}')
            return True

    def _append_card_transaction(self, data, amount, transaction_type, description):
        transactions = data.setdefault('transactions', [])
        transactions.append({
            'id': _next_id(transactions),
            'user_id': self.user_id,
            'amount': round(abs(float(amount)), 2),
            'type': transaction_type,
            'description': description,
            'timestamp': datetime.utcnow().isoformat(),
            'card_number': self.card_number,
            'card_type': 'prepaid',
        })

    def _set_status(self, status: str) -> bool:
        if status not in self.VALID_STATUSES:
            return False
        with db.atomic() as data:
            card = next((c for c in data.get('prepaid_cards', []) if str(c.get('card_number')) == self.card_number), None)
            if card is None:
                return False
            card['status'] = status
            card['is_active'] = status == 'active'
            if status == 'archived':
                card['archived_at'] = datetime.utcnow().isoformat()
                self.archived_at = card['archived_at']
            self.status = status
            self.is_active = status == 'active'
            return True

    def activate(self) -> bool:
        return self._set_status('active')

    def deactivate(self) -> bool:
        return self._set_status('inactive')

    def suspend(self) -> bool:
        return self._set_status('suspended')

    def lock(self) -> bool:
        return self._set_status('locked')

    def unlock(self) -> bool:
        return self._set_status('active')

    def archive(self) -> bool:
        return self._set_status('archived')

    def update_details(self, card_holder_name: str = None, pin: str = None) -> bool:
        with db.atomic() as data:
            card = next((c for c in data.get('prepaid_cards', []) if str(c.get('card_number')) == self.card_number), None)
            if card is None:
                return False
            if card_holder_name:
                card['card_holder_name'] = card_holder_name
                self.card_holder_name = card_holder_name
            if pin:
                pin = str(pin)
                if len(pin) != 4 or not pin.isdigit():
                    return False
                card['pin_hash'] = generate_password_hash(pin)
                card['pin_print_enc'] = db.fernet.encrypt(pin.encode()).decode()
                card['pin_set'] = True
                card['activation_status'] = 'active'
                card.pop('pin', None)
                self.pin_hash = card['pin_hash']
                self.pin_print_enc = card['pin_print_enc']
                self.pin_set = True
                self.activation_status = 'active'
                self.pin = None
            return True

    def verify_pin(self, pin: str) -> bool:
        if self.pin_hash:
            try:
                return check_password_hash(self.pin_hash, str(pin))
            except (ValueError, TypeError):
                return False
        if self.pin and secrets.compare_digest(self.pin, str(pin)):
            self.update_details(pin=str(pin))
            return True
        return False

    def get_transaction_history(self) -> List[dict]:
        transactions = db.find_all('transactions')
        return sorted(
            [t for t in transactions if str(t.get('card_number')) == self.card_number and t.get('card_type') == 'prepaid'],
            key=lambda x: x.get('timestamp', ''), reverse=True,
        )

    def get_user(self) -> Optional['User']:
        return User.get_by_id(self.user_id)


class CreditCard:
    VALID_STATUSES = {"active", "inactive", "suspended", "locked", "archived"}

    def __init__(self, id: int, card_number: str, user_id: int, credit_limit: float,
                 available_credit: float = None, card_holder_name: str = None,
                 created_at: str = None, is_active: bool = True, pin: str = None,
                 expiry_date: str = None, interest_rate: float = 18.0,
                 minimum_payment: float = 0.0, outstanding_balance: float = 0.0,
                 last_statement_date: str = None, due_date: str = None,
                 pin_hash: str = None, status: str = None, archived_at: str = None,
                 **kwargs):
        self.id = id
        self.card_number = str(card_number)
        self.user_id = user_id
        self.credit_limit = float(credit_limit or 0)
        self.available_credit = float(available_credit) if available_credit is not None else self.credit_limit
        self.card_holder_name = card_holder_name
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.status = self._normalise_status(status, is_active)
        self.is_active = self.status == "active"
        self.archived_at = archived_at
        self.pin_hash = pin_hash
        self.pin = str(pin) if pin else None
        self.pin_print_enc = kwargs.get('pin_print_enc')
        self.expiry_date = expiry_date or self._calculate_expiry()
        self.interest_rate = float(interest_rate or 0)
        self.minimum_payment = float(minimum_payment or 0)
        self.outstanding_balance = float(outstanding_balance or 0)
        self.last_statement_date = last_statement_date
        self.due_date = due_date or self._calculate_due_date()
        self.card_token = kwargs.get('card_token')
        self.card_reference = kwargs.get('card_reference') or f"CFB-C-{int(id):06d}"
        self.design = (kwargs.get('design') or "classic").strip().lower()
        self.is_premium = bool(kwargs.get('is_premium'))
        self.activation_status = (kwargs.get('activation_status') or "active").strip().lower()
        if self.activation_status not in {"active", "pending", "blocked"}:
            self.activation_status = "active"
        self.pin_set = bool(kwargs.get('pin_set', self.status == "active"))
        self.daily_limit = float(kwargs.get('daily_limit') or 0)
        self.per_transaction_limit = float(kwargs.get('per_transaction_limit') or 0)
        self.issued_batch_id = kwargs.get('issued_batch_id')

    @classmethod
    def _normalise_status(cls, status: str | None, is_active: bool) -> str:
        value = (status or ("active" if is_active else "inactive")).lower()
        return value if value in cls.VALID_STATUSES else "inactive"

    @staticmethod
    def generate_card_number() -> str:
        for _ in range(200):
            card_number = str(random.randint(4_000_000_000_000_000, 4_999_999_999_999_999))
            if (not PrepaidCard.get_by_card_number(card_number)
                    and not CreditCard.get_by_card_number(card_number)
                    and not db.find_one('debit_cards', {'card_number': card_number})):
                return card_number
        raise RuntimeError("Unable to allocate a unique card number")

    @property
    def pin_display(self) -> str | None:
        return decrypt_card_pin(self)

    def _generate_pin(self) -> str:
        return f"{random.randint(1000, 9999)}"

    def _calculate_expiry(self) -> str:
        return (datetime.utcnow() + timedelta(days=365 * 5)).strftime("%m/%y")

    def _calculate_due_date(self) -> str:
        return (datetime.utcnow() + timedelta(days=30)).strftime("%Y-%m-%d")

    @staticmethod
    def create(user_id: int, credit_limit: float, card_holder_name: str = None,
               interest_rate: float = 18.0, pin: str | None = None) -> 'CreditCard':
        limit = float(credit_limit or 0)
        interest_rate = float(interest_rate or 0)
        if not math.isfinite(limit) or limit <= 0:
            raise ValueError("Credit limit must be a positive number")
        if not math.isfinite(interest_rate) or interest_rate < 0:
            raise ValueError("Interest rate must be a non-negative number")
        plain_pin = validate_card_pin(pin) if pin is not None else f"{random.randint(1000, 9999)}"
        card_data = {
            'card_number': CreditCard.generate_card_number(),
            'user_id': user_id,
            'credit_limit': round(limit, 2),
            'available_credit': round(limit, 2),
            'card_holder_name': card_holder_name,
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True,
            'status': 'active',
            'pin_hash': generate_password_hash(plain_pin),
            'pin_print_enc': db.fernet.encrypt(plain_pin.encode()).decode(),
            'expiry_date': (datetime.utcnow() + timedelta(days=365 * 5)).strftime("%m/%y"),
            'interest_rate': float(interest_rate or 0),
            'minimum_payment': 0.0,
            'outstanding_balance': 0.0,
            'last_statement_date': None,
            'due_date': (datetime.utcnow() + timedelta(days=30)).strftime("%Y-%m-%d"),
            'card_token': secrets.token_urlsafe(24),
        }
        result = db.insert('credit_cards', card_data)
        card = CreditCard(**result)
        card.plain_pin = plain_pin
        return card

    @staticmethod
    def get_by_card_number(card_number: str) -> Optional['CreditCard']:
        data = db.find_one('credit_cards', {'card_number': str(card_number)})
        return CreditCard(**data) if data else None

    @staticmethod
    def get_by_token(token: str) -> Optional['CreditCard']:
        if not token:
            return None
        data = db.find_one('credit_cards', {'card_token': str(token)})
        return CreditCard(**data) if data else None

    @staticmethod
    def get_user_cards(user_id: int) -> List['CreditCard']:
        return [CreditCard(**card) for card in db.find_all('credit_cards', {'user_id': user_id})]

    @staticmethod
    def get_all() -> List['CreditCard']:
        return [CreditCard(**card) for card in db.find_all('credit_cards')]

    def make_purchase(self, amount: float, description: str = None) -> bool:
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(amount) or amount <= 0:
            return False
        with db.atomic() as data:
            card = next((c for c in data.get('credit_cards', []) if str(c.get('card_number')) == self.card_number), None)
            if card is None or not card.get('is_active', True):
                return False
            available_credit = float(card.get('available_credit', 0))
            outstanding = float(card.get('outstanding_balance', 0))
            if not math.isfinite(available_credit) or not math.isfinite(outstanding) or available_credit < amount:
                return False
            card['available_credit'] = round(available_credit - amount, 2)
            card['outstanding_balance'] = round(outstanding + amount, 2)
            self.available_credit = card['available_credit']
            self.outstanding_balance = card['outstanding_balance']
            self._append_card_transaction(data, amount, 'purchase', description or f'Purchase with credit card {self.card_number}')
            return True

    def make_payment(self, amount: float, description: str = None) -> bool:
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(amount) or amount <= 0:
            return False
        with db.atomic() as data:
            card = next((c for c in data.get('credit_cards', []) if str(c.get('card_number')) == self.card_number), None)
            if card is None or not card.get('is_active', True):
                return False
            outstanding = float(card.get('outstanding_balance', 0))
            available_credit = float(card.get('available_credit', 0))
            if not math.isfinite(outstanding) or not math.isfinite(available_credit):
                return False
            if amount > outstanding:
                amount = outstanding
            if amount <= 0:
                return False
            card['outstanding_balance'] = round(outstanding - amount, 2)
            card['available_credit'] = round(available_credit + amount, 2)
            self.outstanding_balance = card['outstanding_balance']
            self.available_credit = card['available_credit']
            self._append_card_transaction(data, amount, 'payment', description or f'Payment to credit card {self.card_number}')
            return True

    def _append_card_transaction(self, data, amount, transaction_type, description):
        transactions = data.setdefault('transactions', [])
        transactions.append({
            'id': _next_id(transactions),
            'user_id': self.user_id,
            'amount': round(abs(float(amount)), 2),
            'type': transaction_type,
            'description': description,
            'timestamp': datetime.utcnow().isoformat(),
            'card_number': self.card_number,
            'card_type': 'credit',
        })

    def update_limit(self, new_limit: float) -> bool:
        new_limit = float(new_limit or 0)
        if not math.isfinite(new_limit):
            return False
        with db.atomic() as data:
            card = next((c for c in data.get('credit_cards', []) if str(c.get('card_number')) == self.card_number), None)
            if card is None:
                return False
            outstanding = float(card.get('outstanding_balance', 0))
            if not math.isfinite(outstanding) or new_limit < outstanding or new_limit <= 0:
                return False
            card['credit_limit'] = round(new_limit, 2)
            card['available_credit'] = round(new_limit - outstanding, 2)
            self.credit_limit = card['credit_limit']
            self.available_credit = card['available_credit']
            return True

    def update_interest_rate(self, new_rate: float) -> bool:
        new_rate = float(new_rate or 0)
        if not math.isfinite(new_rate) or new_rate < 0:
            return False
        with db.atomic() as data:
            card = next((c for c in data.get('credit_cards', []) if str(c.get('card_number')) == self.card_number), None)
            if card is None:
                return False
            card['interest_rate'] = new_rate
            self.interest_rate = new_rate
            return True

    def _set_status(self, status: str) -> bool:
        if status not in self.VALID_STATUSES:
            return False
        with db.atomic() as data:
            card = next((c for c in data.get('credit_cards', []) if str(c.get('card_number')) == self.card_number), None)
            if card is None:
                return False
            card['status'] = status
            card['is_active'] = status == 'active'
            if status == 'archived':
                card['archived_at'] = datetime.utcnow().isoformat()
                self.archived_at = card['archived_at']
            self.status = status
            self.is_active = status == 'active'
            return True

    def activate(self) -> bool:
        return self._set_status('active')

    def deactivate(self) -> bool:
        return self._set_status('inactive')

    def suspend(self) -> bool:
        return self._set_status('suspended')

    def lock(self) -> bool:
        return self._set_status('locked')

    def unlock(self) -> bool:
        return self._set_status('active')

    def archive(self) -> bool:
        return self._set_status('archived')

    def update_details(self, card_holder_name: str = None, pin: str = None) -> bool:
        with db.atomic() as data:
            card = next((c for c in data.get('credit_cards', []) if str(c.get('card_number')) == self.card_number), None)
            if card is None:
                return False
            if card_holder_name:
                card['card_holder_name'] = card_holder_name
                self.card_holder_name = card_holder_name
            if pin:
                pin = str(pin)
                if len(pin) != 4 or not pin.isdigit():
                    return False
                card['pin_hash'] = generate_password_hash(pin)
                card['pin_print_enc'] = db.fernet.encrypt(pin.encode()).decode()
                card['pin_set'] = True
                card['activation_status'] = 'active'
                card.pop('pin', None)
                self.pin_hash = card['pin_hash']
                self.pin_print_enc = card['pin_print_enc']
                self.pin_set = True
                self.activation_status = 'active'
                self.pin = None
            return True

    def verify_pin(self, pin: str) -> bool:
        if self.pin_hash:
            try:
                return check_password_hash(self.pin_hash, str(pin))
            except (ValueError, TypeError):
                return False
        if self.pin and secrets.compare_digest(self.pin, str(pin)):
            self.update_details(pin=str(pin))
            return True
        return False

    def get_transaction_history(self) -> List[dict]:
        transactions = db.find_all('transactions')
        return sorted(
            [t for t in transactions if str(t.get('card_number')) == self.card_number and t.get('card_type') == 'credit'],
            key=lambda x: x.get('timestamp', ''), reverse=True,
        )

    def calculate_minimum_payment(self) -> float:
        return min(max(self.outstanding_balance * 0.05, 25.0), self.outstanding_balance)

    def get_user(self) -> Optional['User']:
        return User.get_by_id(self.user_id)


class CardRequest:
    """Model for card requests from users"""
    def __init__(self, id: int, user_id: int, card_type: str, 
                 created_at: str = None, status: str = 'pending',
                 admin_notes: str = None, approved_by: int = None,
                 approved_at: str = None, initial_balance: float = 0.0,
                 credit_limit: float = 0.0, daily_limit: float = 50000.0,
                 per_transaction_limit: float = 25000.0,
                 pin_enc: str = None, **kwargs):
        self.id = id
        self.user_id = user_id
        self.card_type = card_type  # 'prepaid' or 'credit'
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.status = status  # pending, approved, rejected
        self.admin_notes = admin_notes
        self.approved_by = approved_by
        self.approved_at = approved_at
        self.initial_balance = initial_balance
        self.credit_limit = credit_limit
        self.daily_limit = daily_limit
        self.per_transaction_limit = per_transaction_limit
        self.pin_enc = pin_enc

    @staticmethod
    def create(user_id: int, card_type: str, initial_balance: float = 0.0,
               credit_limit: float = 0.0, pin: str | None = None,
               daily_limit: float = 50000.0,
               per_transaction_limit: float = 25000.0) -> 'CardRequest':
        """Create a new card request after checking for duplicates."""
        if card_type not in {'debit', 'prepaid', 'credit'}:
            raise ValueError("Unsupported card type")
        initial_balance = float(initial_balance or 0)
        credit_limit = float(credit_limit or 0)
        daily_limit = float(daily_limit or 0)
        per_transaction_limit = float(per_transaction_limit or 0)
        if not all(math.isfinite(value) for value in
                   (initial_balance, credit_limit, daily_limit, per_transaction_limit)):
            raise ValueError("Card amounts and limits must be valid numbers")
        initial_balance = round(initial_balance, 2)
        credit_limit = round(credit_limit, 2)
        daily_limit = round(daily_limit, 2)
        per_transaction_limit = round(per_transaction_limit, 2)
        if min(initial_balance, credit_limit, daily_limit, per_transaction_limit) < 0:
            raise ValueError("Card amounts cannot be negative")
        with db.atomic() as data:
            if card_type != 'debit':
                pending = next((r for r in data.get('card_requests', [])
                                if r.get('user_id') == user_id
                                and r.get('card_type') == card_type
                                and r.get('status') == 'pending'), None)
                if pending:
                    raise ValueError("You already have a pending request for this card type")
            collection = {'debit': 'debit_cards', 'prepaid': 'prepaid_cards',
                          'credit': 'credit_cards'}[card_type]
            if card_type == 'prepaid':
                limit = max(1, int(os.environ.get('MAX_PREPAID_CARDS_PER_USER', '10')))
                owned = [c for c in data.get('prepaid_cards', [])
                         if c.get('user_id') == user_id
                         and (c.get('status') or ('active' if c.get('is_active', True) else 'inactive')) != 'archived']
                if len(owned) >= limit:
                    raise ValueError(f"You already have the maximum of {limit} prepaid cards.")
            elif card_type == 'credit':
                existing = next((c for c in data.get(collection, [])
                                 if c.get('user_id') == user_id
                                 and (c.get('status') or ('active' if c.get('is_active', True) else 'inactive')) != 'archived'), None)
                if existing:
                    raise ValueError("You already have a card of this type. Contact the bank to replace it.")
            request_data = {
                'user_id': user_id,
                'card_type': card_type,
                'created_at': datetime.utcnow().isoformat(),
                'status': 'pending',
                'initial_balance': initial_balance,
                'credit_limit': credit_limit,
                'daily_limit': daily_limit,
                'per_transaction_limit': per_transaction_limit,
                'pin_enc': db.fernet.encrypt(validate_card_pin(pin).encode()).decode()
                if pin is not None else None,
            }
            result = db.insert('card_requests', request_data)
        return CardRequest(**result)

    @staticmethod
    def get_all() -> List['CardRequest']:
        """Get all card requests"""
        data = db._read_encrypted()
        requests = data.get('card_requests', [])
        return [CardRequest(**req) for req in requests]

    @staticmethod
    def get_pending() -> List['CardRequest']:
        """Get pending card requests"""
        data = db._read_encrypted()
        requests = data.get('card_requests', [])
        return [CardRequest(**req) for req in requests if req.get('status') == 'pending']

    @staticmethod
    def get_by_id(request_id: int) -> Optional['CardRequest']:
        """Get card request by ID"""
        data = db._read_encrypted()
        requests = data.get('card_requests', [])
        for req in requests:
            if req['id'] == request_id:
                return CardRequest(**req)
        return None

    @staticmethod
    def get_user_requests(user_id: int) -> List['CardRequest']:
        """Get all requests for a user"""
        data = db._read_encrypted()
        requests = data.get('card_requests', [])
        return [CardRequest(**req) for req in requests if req['user_id'] == user_id]

    def approve(self, admin_id: int, admin_notes: str = None) -> bool:
        """Approve a pending card request exactly once and issue the card."""
        with db.atomic() as data:
            request = next((r for r in data.get('card_requests', []) if r.get('id') == self.id), None)
            user = next((u for u in data.get('users', []) if u.get('id') == self.user_id), None)
            if request is None or user is None or request.get('status') != 'pending':
                return False
            if user.get('is_frozen'):
                return False

            collection = {'debit': 'debit_cards', 'prepaid': 'prepaid_cards',
                          'credit': 'credit_cards'}.get(self.card_type)
            if collection is None:
                return False
            if self.card_type == 'prepaid':
                limit = max(1, int(os.environ.get('MAX_PREPAID_CARDS_PER_USER', '10')))
                owned = [c for c in data.get('prepaid_cards', [])
                         if c.get('user_id') == self.user_id
                         and (c.get('status') or ('active' if c.get('is_active', True) else 'inactive')) != 'archived']
                if len(owned) >= limit:
                    return False
            elif self.card_type == 'credit':
                existing = next((c for c in data.get(collection, [])
                                 if c.get('user_id') == self.user_id
                                 and (c.get('status') or ('active' if c.get('is_active', True) else 'inactive')) != 'archived'), None)
                if existing:
                    return False

            if self.card_type == 'prepaid':
                initial = round(float(self.initial_balance or 0), 2)
                user_balance = float(user.get('balance', 0))
                if not math.isfinite(initial) or initial < 0 or not math.isfinite(user_balance) or user_balance < initial:
                    return False
            elif self.card_type == 'credit':
                credit_limit = float(self.credit_limit or 0)
                if not math.isfinite(credit_limit) or credit_limit <= 0:
                    return False
            elif self.card_type == 'debit':
                daily = float(self.daily_limit or 0)
                per_txn = float(self.per_transaction_limit or 0)
                if (not math.isfinite(daily) or daily < 0
                        or not math.isfinite(per_txn) or per_txn < 0):
                    return False
            else:
                return False

            approved_at = datetime.utcnow().isoformat()
            request.update({
                'status': 'approved',
                'approved_by': admin_id,
                'approved_at': approved_at,
                'admin_notes': admin_notes,
            })
            self.status = 'approved'
            self.approved_by = admin_id
            self.approved_at = approved_at
            self.admin_notes = admin_notes

            requested_pin = None
            if self.pin_enc:
                try:
                    requested_pin = db.fernet.decrypt(self.pin_enc.encode()).decode()
                except Exception:
                    logging.getLogger(__name__).warning(
                        "Could not decrypt requested card PIN for request %s; "
                        "issuing a fresh PIN instead", self.id, exc_info=True)
            if self.card_type == 'prepaid':
                initial = round(float(self.initial_balance or 0), 2)
                if initial > 0:
                    user['balance'] = round(user_balance - initial, 2)
                    _append_transaction(data, self.user_id, 'debit', initial, user['balance'],
                                        'Initial prepaid card balance')
                card = PrepaidCard.create(self.user_id, initial, user.get('username'),
                                          pin=requested_pin)
            elif self.card_type == 'debit':
                card = DebitCard.create(self.user_id, user.get('username'),
                                        float(self.daily_limit or 0),
                                        float(self.per_transaction_limit or 0),
                                        pin=requested_pin)
            else:
                card = CreditCard.create(self.user_id, float(self.credit_limit),
                                         user.get('username'), pin=requested_pin)
            self.plain_pin = getattr(card, 'plain_pin', None) if requested_pin is None else None
            return True

    def reject(self, admin_id: int, admin_notes: str = None) -> bool:
        with db.atomic() as data:
            request = next((r for r in data.get('card_requests', []) if r.get('id') == self.id), None)
            if request is None or request.get('status') != 'pending':
                return False
            request.update({
                'status': 'rejected',
                'approved_by': admin_id,
                'approved_at': datetime.utcnow().isoformat(),
                'admin_notes': admin_notes,
            })
            self.status = 'rejected'
            self.approved_by = admin_id
            self.approved_at = request['approved_at']
            self.admin_notes = admin_notes
            return True

    def get_user(self) -> Optional[User]:
        """Get the user who made this request"""
        return User.get_by_id(self.user_id)

    def get_creation_time_ist(self) -> str:
        """Get creation time in IST"""
        return utc_to_ist(self.created_at)


class PasswordResetToken:
    """Model for password reset tokens"""
    def __init__(self, id: int, user_id: int, token: str, 
                 created_at: str, expires_at: str, used: bool = False, **kwargs):
        self.id = id
        self.user_id = user_id
        self.token = token
        self.created_at = created_at
        self.expires_at = expires_at
        self.used = used

    @staticmethod
    def generate_token() -> str:
        """Generate a secure random token"""
        import secrets
        return secrets.token_urlsafe(32)

    @staticmethod
    def create(user_id: int) -> 'PasswordResetToken':
        """Create a new password reset token"""
        from datetime import timedelta
        
        token = PasswordResetToken.generate_token()
        created_at = datetime.utcnow().isoformat()
        expires_at = (datetime.utcnow() + timedelta(hours=1)).isoformat()
        
        token_data = {
            'user_id': user_id,
            'token': token,
            'created_at': created_at,
            'expires_at': expires_at,
            'used': False
        }
        result = db.insert('password_reset_tokens', token_data)
        return PasswordResetToken(**result)

    @staticmethod
    def get_by_token(token: str) -> Optional['PasswordResetToken']:
        """Get a password reset token by its token value"""
        token_data = db.find_one('password_reset_tokens', {'token': token})
        return PasswordResetToken(**token_data) if token_data else None

    def is_valid(self) -> bool:
        """Check if the token is still valid (not used and not expired)"""
        if self.used:
            return False
        
        try:
            expires_at = datetime.fromisoformat(self.expires_at)
            return datetime.utcnow() < expires_at
        except (TypeError, ValueError):
            return False

    def mark_used(self) -> bool:
        """Mark the token as used atomically."""
        with db.atomic() as data:
            token = next((item for item in data.get('password_reset_tokens', [])
                          if item.get('id') == self.id), None)
            if token is None or token.get('used'):
                return False
            token['used'] = True
            self.used = True
        return True

    def get_user(self) -> Optional[User]:
        """Get the user associated with this token"""
        return User.get_by_id(self.user_id)

    @staticmethod
    def cleanup_expired():
        """Remove expired and used password reset tokens atomically."""
        with db.atomic() as data:
            valid_tokens = []
            for token in data.get('password_reset_tokens', []):
                try:
                    expires_at = datetime.fromisoformat(token.get('expires_at', ''))
                except (TypeError, ValueError):
                    continue
                if datetime.utcnow() < expires_at and not token.get('used', False):
                    valid_tokens.append(token)
            data['password_reset_tokens'] = valid_tokens


class Course:
    """Model for courses"""
    def __init__(self, id: int, name: str, description: str, creator_id: int,
                 price: float = 0.0, created_at: str = None, is_active: bool = True,
                 thumbnail: str = None, is_disabled: bool = False, **kwargs):
        self.id = id
        self.name = name
        self.description = description
        self.creator_id = creator_id
        self.price = price
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active
        self.is_disabled = is_disabled
        self.thumbnail = thumbnail

    @staticmethod
    def create(name: str, description: str, creator_id: int, price: float = 0.0,
               thumbnail: str = None) -> 'Course':
        """Create a new course"""
        course_data = {
            'name': name,
            'description': description,
            'creator_id': creator_id,
            'price': price,
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True,
            'is_disabled': False,
            'thumbnail': thumbnail or ''
        }
        result = db.insert('courses', course_data)
        return Course(**result)

    @staticmethod
    def get_all() -> List['Course']:
        """Get all active courses"""
        courses_data = db._read_encrypted().get('courses', [])
        return [Course(**c) for c in courses_data if c.get('is_active', True) and not c.get('is_disabled', False)]

    @staticmethod
    def get_by_id(course_id: int) -> Optional['Course']:
        """Get course by ID"""
        course_data = db.find_one('courses', {'id': course_id})
        return Course(**course_data) if course_data else None

    @staticmethod
    def get_user_courses(user_id: int) -> List['Course']:
        """Get all courses created by user"""
        courses_data = db._read_encrypted().get('courses', [])
        return [Course(**c) for c in courses_data if c.get('creator_id') == user_id and c.get('is_active', True) and not c.get('is_disabled', False)]

    def get_creator(self) -> Optional[User]:
        """Get the user who created this course"""
        return User.get_by_id(self.creator_id)

    def get_content(self) -> List['CourseContent']:
        """Get all content for this course"""
        return CourseContent.get_by_course(self.id)

    def get_enrollment_count(self) -> int:
        """Get number of enrollments"""
        data = db._read_encrypted()
        enrollments = data.get('course_enrollments', [])
        return len([e for e in enrollments if e.get('course_id') == self.id])
    
    def update(self, name: str = None, description: str = None, price: float = None, 
               thumbnail: str = None) -> bool:
        """Update course details atomically."""
        if price is not None:
            price = float(price)
            if not math.isfinite(price) or price < 0:
                return False
        with db.atomic() as data:
            for course in data.get('courses', []):
                if course['id'] != self.id:
                    continue
                if name:
                    course['name'] = self.name = name
                if description:
                    course['description'] = self.description = description
                if price is not None:
                    course['price'] = self.price = round(price, 2)
                if thumbnail:
                    course['thumbnail'] = self.thumbnail = thumbnail
                return True
        return False
    
    def disable(self) -> bool:
        """Disable course (admin or owner)"""
        data = db._read_encrypted()
        courses = data.get('courses', [])
        for course in courses:
            if course['id'] == self.id:
                course['is_disabled'] = True
                self.is_disabled = True
                data['courses'] = courses
                db._write_encrypted(data)
                return True
        return False
    
    def delete_permanently(self) -> bool:
        """Permanently delete course and all content"""
        data = db._read_encrypted()
        courses = data.get('courses', [])
        content_list = data.get('course_content', [])
        enrollments = data.get('course_enrollments', [])
        
        courses = [c for c in courses if c['id'] != self.id]
        content_list = [c for c in content_list if c['course_id'] != self.id]
        enrollments = [e for e in enrollments if e['course_id'] != self.id]
        
        data['courses'] = courses
        data['course_content'] = content_list
        data['course_enrollments'] = enrollments
        db._write_encrypted(data)
        return True


class CourseContent:
    """Model for course multimedia content"""
    def __init__(self, id: int, course_id: int, content_type: str, title: str,
                 content_url: str = None, created_at: str = None, **kwargs):
        self.id = id
        self.course_id = course_id
        self.content_type = content_type  # 'video', 'pdf', 'image'
        self.title = title
        self.content_url = content_url
        self.created_at = created_at or datetime.utcnow().isoformat()

    @staticmethod
    def create(course_id: int, content_type: str, title: str,
               content_url: str = None) -> 'CourseContent':
        """Create course content"""
        content_data = {
            'course_id': course_id,
            'content_type': content_type,
            'title': title,
            'content_url': content_url or '',
            'created_at': datetime.utcnow().isoformat()
        }
        result = db.insert('course_content', content_data)
        return CourseContent(**result)

    @staticmethod
    def get_by_course(course_id: int) -> List['CourseContent']:
        """Get all content for a course"""
        content_data = db._read_encrypted().get('course_content', [])
        return [CourseContent(**c) for c in content_data if c.get('course_id') == course_id]

    @staticmethod
    def get_by_id(content_id: int) -> Optional['CourseContent']:
        """Get content by ID"""
        content_data = db.find_one('course_content', {'id': content_id})
        return CourseContent(**content_data) if content_data else None
    
    def delete(self) -> bool:
        """Delete this content"""
        data = db._read_encrypted()
        content_list = data.get('course_content', [])
        content_list = [c for c in content_list if c['id'] != self.id]
        data['course_content'] = content_list
        db._write_encrypted(data)
        return True


class CourseEnrollment:
    """Model for course enrollments"""
    def __init__(self, id: int, user_id: int, course_id: int,
                 enrolled_at: str = None, paid: bool = False, **kwargs):
        self.id = id
        self.user_id = user_id
        self.course_id = course_id
        self.enrolled_at = enrolled_at or datetime.utcnow().isoformat()
        self.paid = paid

    @staticmethod
    def create(user_id: int, course_id: int, paid: bool = False) -> 'CourseEnrollment':
        """Create a course enrollment, rejecting duplicates atomically."""
        with db.atomic() as data:
            enrollments = data.setdefault('course_enrollments', [])
            if any(e.get('user_id') == user_id and e.get('course_id') == course_id for e in enrollments):
                raise ValueError("Already enrolled in this course")
            enrollment = {
                'id': _next_id(enrollments),
                'user_id': user_id,
                'course_id': course_id,
                'enrolled_at': datetime.utcnow().isoformat(),
                'paid': paid,
            }
            enrollments.append(enrollment)
        return CourseEnrollment(**enrollment)

    @staticmethod
    def get_user_enrollments(user_id: int) -> List['CourseEnrollment']:
        """Get all enrollments for a user"""
        enrollments_data = db._read_encrypted().get('course_enrollments', [])
        return [CourseEnrollment(**e) for e in enrollments_data if e.get('user_id') == user_id]

    @staticmethod
    def get_course_enrollments(course_id: int) -> List['CourseEnrollment']:
        """Get all enrollments for a course"""
        enrollments_data = db._read_encrypted().get('course_enrollments', [])
        return [CourseEnrollment(**e) for e in enrollments_data if e.get('course_id') == course_id]

    @staticmethod
    def check_enrollment(user_id: int, course_id: int) -> bool:
        """Check if user is enrolled in course"""
        enrollments_data = db._read_encrypted().get('course_enrollments', [])
        return any(e.get('user_id') == user_id and e.get('course_id') == course_id
                   for e in enrollments_data)

    def get_course(self) -> Optional[Course]:
        """Get the course"""
        return Course.get_by_id(self.course_id)

    def get_user(self) -> Optional[User]:
        """Get the user"""
        return User.get_by_id(self.user_id)


# ─── API Token ────────────────────────────────────────────────────────────────

class APIToken:
    """Developer API credential.

    Plaintext secrets are returned only once at creation or regeneration. The
    database stores a SHA-256 digest plus a short display prefix.
    """

    def __init__(self, id: int, user_id: int, token: str = None,
                 label: str = None, merchant_name: str = None,
                 created_at: str = None, is_active: bool = True,
                 token_hash: str = None, token_prefix: str = None,
                 last_used_at: str = None, expires_at: str = None,
                 environment: str = 'production', app_name: str = '',
                 webhook_url: str = '', callback_url: str = '',
                 webhook_secret: str = '',
                 request_count: int = 0, success_count: int = 0,
                 failure_count: int = 0, last_error: str = None,
                 revoked_at: str = None, **kwargs):
        self.id = id
        self.user_id = user_id
        # Transient plaintext, never read back from storage.
        self.token = token or ''
        self.token_hash = token_hash or ''
        self.token_prefix = token_prefix or ''
        self.label = label or 'Unnamed Key'
        self.merchant_name = merchant_name or ''
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active
        self.last_used_at = last_used_at
        self.expires_at = expires_at
        self.environment = environment if environment in {'test', 'production'} else 'production'
        self.app_name = app_name or ''
        self.webhook_url = webhook_url or ''
        self.callback_url = callback_url or ''
        self.webhook_secret = webhook_secret or ''
        self.request_count = int(request_count or 0)
        self.success_count = int(success_count or 0)
        self.failure_count = int(failure_count or 0)
        self.last_error = last_error
        self.revoked_at = revoked_at

    @property
    def is_expired(self) -> bool:
        if not self.expires_at:
            return False
        try:
            return datetime.fromisoformat(str(self.expires_at)) <= datetime.utcnow()
        except (TypeError, ValueError):
            return False

    @property
    def masked_token(self) -> str:
        if not self.is_active:
            return 'revoked'
        if self.token_prefix:
            return f"{self.token_prefix}…"
        return 'hidden'

    @staticmethod
    def generate_token(environment: str = 'production') -> str:
        prefix = 'cfb_test_' if environment == 'test' else 'cfb_live_'
        return prefix + secrets.token_urlsafe(32)

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(str(token or '').encode('utf-8')).hexdigest()

    @staticmethod
    def get_all_by_user(user_id: int, include_revoked: bool = False) -> List['APIToken']:
        all_data = db._read_encrypted().get('api_tokens', [])
        rows = [APIToken(**t) for t in all_data if t.get('user_id') == user_id]
        if not include_revoked:
            rows = [t for t in rows if t.is_active and not t.is_expired]
        return sorted(rows, key=lambda t: t.created_at, reverse=True)

    @staticmethod
    def get_by_id(token_id: int) -> Optional['APIToken']:
        data = db.find_one('api_tokens', {'id': token_id})
        return APIToken(**data) if data else None

    @staticmethod
    def get_by_token(token: str) -> Optional['APIToken']:
        raw = str(token or '').strip()
        if not raw:
            return None
        digest = APIToken.hash_token(raw)
        data = db.find_one('api_tokens', {'token_hash': digest, 'is_active': True})
        if data:
            item = APIToken(**data)
            if item.is_expired:
                return None
            item.token = raw
            item.touch(True, 'auth', 200)
            return item
        # Legacy plaintext row: migrate it in place on first successful use.
        legacy = db.find_one('api_tokens', {'token': raw, 'is_active': True})
        if not legacy:
            return None
        prefix = raw[:12]
        with db.atomic() as data_file:
            row = next((t for t in data_file.get('api_tokens', []) if t.get('id') == legacy.get('id')), None)
            if row is None:
                return None
            row.pop('token', None)
            row['token_hash'] = digest
            row['token_prefix'] = prefix
            row['environment'] = row.get('environment', 'production')
            legacy = dict(row)
        item = APIToken(**legacy)
        if item.is_expired:
            return None
        item.token = raw
        item.touch(True, 'auth', 200)
        return item

    @staticmethod
    def create(user_id: int, label: str = None, merchant_name: str = None,
               environment: str = 'production', app_name: str = '',
               expires_at: str = None, webhook_url: str = '',
               callback_url: str = '') -> 'APIToken':
        environment = environment if environment in {'test', 'production'} else 'production'
        plain = APIToken.generate_token(environment)
        token_data = {
            'user_id': user_id,
            'token_hash': APIToken.hash_token(plain),
            'token_prefix': plain[:12],
            'label': label or 'Unnamed Key',
            'merchant_name': merchant_name or '',
            'app_name': app_name or '',
            'environment': environment,
            'created_at': datetime.utcnow().isoformat(),
            'expires_at': expires_at,
            'webhook_url': webhook_url or '',
            'callback_url': callback_url or '',
            'webhook_secret': secrets.token_urlsafe(32),
            'is_active': True,
            'request_count': 0,
            'success_count': 0,
            'failure_count': 0,
        }
        result = db.insert('api_tokens', token_data)
        item = APIToken(**result)
        item.token = plain
        return item

    def touch(self, success: bool = True, endpoint: str = '', status_code: int = 200,
              error: str = None) -> None:
        now = datetime.utcnow().isoformat()
        with db.atomic() as data:
            row = next((t for t in data.get('api_tokens', []) if t.get('id') == self.id), None)
            if row is None:
                return
            row['last_used_at'] = now
            row['request_count'] = int(row.get('request_count', 0)) + 1
            if success:
                row['success_count'] = int(row.get('success_count', 0)) + 1
            else:
                row['failure_count'] = int(row.get('failure_count', 0)) + 1
                if error:
                    row['last_error'] = str(error)[:500]
            logs = data.setdefault('api_request_log', [])
            logs.append({
                'id': _next_id(logs),
                'token_id': self.id,
                'user_id': self.user_id,
                'endpoint': str(endpoint)[:200],
                'status_code': int(status_code),
                'success': bool(success),
                'error': (str(error)[:500] if error else None),
                'timestamp': now,
            })
            del logs[:-2000]
        self.last_used_at = now
        self.request_count += 1
        if success:
            self.success_count += 1
        else:
            self.failure_count += 1
            if error:
                self.last_error = str(error)[:500]

    def usage_stats(self) -> dict:
        requests = [r for r in db.find_all('api_request_log') if r.get('token_id') == self.id]
        payments = [p for p in db.find_all('payment_requests')
                    if p.get('merchant_user_id') == self.user_id]
        return {
            'requests': max(self.request_count, len(requests)),
            'successful_requests': self.success_count,
            'failed_requests': self.failure_count,
            'successful_payments': sum(1 for p in payments if p.get('status') == 'paid'),
            'pending_payments': sum(1 for p in payments if p.get('status') == 'pending'),
            'failed_payments': sum(1 for p in payments if p.get('status') in {'failed', 'cancelled', 'expired'}),
            'last_used_at': self.last_used_at,
            'last_error': self.last_error,
            'recent_requests': sorted(requests, key=lambda r: r.get('timestamp', ''), reverse=True)[:50],
        }

    def regenerate(self) -> str:
        plain = APIToken.generate_token(self.environment)
        with db.atomic() as data:
            row = next((t for t in data.get('api_tokens', []) if t.get('id') == self.id), None)
            if row is None:
                raise ValueError('API key not found')
            row['token_hash'] = APIToken.hash_token(plain)
            row['token_prefix'] = plain[:12]
            row['last_used_at'] = None
            row['revoked_at'] = None
            row['is_active'] = True
            row['webhook_secret'] = secrets.token_urlsafe(32)
        self.token = plain
        self.token_hash = APIToken.hash_token(plain)
        self.token_prefix = plain[:12]
        self.last_used_at = None
        self.is_active = True
        self.webhook_secret = row['webhook_secret']
        return plain

    def revoke(self):
        with db.atomic() as data:
            row = next((t for t in data.get('api_tokens', []) if t.get('id') == self.id), None)
            if row is not None:
                row['is_active'] = False
                row['revoked_at'] = datetime.utcnow().isoformat()
        self.is_active = False
        self.revoked_at = datetime.utcnow().isoformat()


# ─── Payment Request ──────────────────────────────────────────────────────────

class PaymentRequest:
    def __init__(self, id: int, merchant_user_id: int, amount: float,
                 final_url: str, txn_code: str, session_key: str = None,
                 merchant_name: str = None, idempotency_key: str = None,
                 status: str = 'pending', paid_by_user_id: int = None,
                 paid_at: str = None, created_at: str = None,
                 description: str = '', expires_at: str = None,
                 callback_url: str = '', webhook_url: str = '',
                 payment_method: str = None, source_card_type: str = None,
                 source_card_number: str = None, refunded_at: str = None,
                 refund_amount: float = 0.0, metadata: dict = None,
                 **kwargs):
        self.id = id
        self.merchant_user_id = merchant_user_id
        self.amount = float(amount)
        self.final_url = final_url
        self.txn_code = txn_code
        self.session_key = session_key or ''
        self.merchant_name = merchant_name or ''
        self.idempotency_key = idempotency_key or ''
        self.status = status
        self.paid_by_user_id = paid_by_user_id
        self.paid_at = paid_at
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.description = description or ''
        self.expires_at = expires_at
        self.callback_url = callback_url or ''
        self.webhook_url = webhook_url or ''
        self.payment_method = payment_method
        self.source_card_type = source_card_type
        self.source_card_number = source_card_number
        self.refunded_at = refunded_at
        self.refund_amount = float(refund_amount or 0)
        self.metadata = metadata or {}

    @staticmethod
    def generate_txn_code() -> str:
        return secrets.token_urlsafe(18)

    @property
    def is_expired(self) -> bool:
        if not self.expires_at or self.status != 'pending':
            return False
        try:
            return datetime.fromisoformat(str(self.expires_at)) <= datetime.utcnow()
        except (TypeError, ValueError):
            return False

    @staticmethod
    def create(merchant_user_id: int, amount: float, final_url: str,
               session_key: str = None, merchant_name: str = None,
               idempotency_key: str = None, *, description: str = '',
               expires_at: str = None, callback_url: str = '',
               webhook_url: str = '', metadata: dict = None) -> 'PaymentRequest':
        session_key = (session_key or '').strip()
        idempotency_key = (idempotency_key or '').strip()
        try:
            amount = float(amount)
        except (TypeError, ValueError) as exc:
            raise ValueError("Payment amount must be a positive number") from exc
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("Payment amount must be a positive number")
        with db.atomic() as data:
            existing = next((r for r in data.get('payment_requests', [])
                             if r.get('merchant_user_id') == merchant_user_id
                             and ((session_key and r.get('session_key') == session_key)
                                  or (idempotency_key and r.get('idempotency_key') == idempotency_key))), None)
            if existing:
                payment = PaymentRequest(**existing)
                payment.reused = True
                return payment
            document = {
                'merchant_user_id': merchant_user_id,
                'amount': float(amount),
                'final_url': final_url,
                'session_key': session_key,
                'merchant_name': merchant_name or '',
                'idempotency_key': idempotency_key,
                'txn_code': PaymentRequest.generate_txn_code(),
                'status': 'pending',
                'paid_by_user_id': None,
                'paid_at': None,
                'created_at': datetime.utcnow().isoformat(),
                'description': (description or '')[:300],
                'expires_at': expires_at,
                'callback_url': callback_url or '',
                'webhook_url': webhook_url or '',
                'metadata': metadata or {},
                'refunded_at': None,
                'refund_amount': 0.0,
            }
            result = db.insert('payment_requests', document)
        payment = PaymentRequest(**result)
        payment.reused = False
        return payment

    @staticmethod
    def get_by_txn(txn_code: str) -> Optional['PaymentRequest']:
        data = db.find_one('payment_requests', {'txn_code': txn_code})
        return PaymentRequest(**data) if data else None

    @staticmethod
    def get_by_id(req_id: int) -> Optional['PaymentRequest']:
        data = db.find_one('payment_requests', {'id': req_id})
        return PaymentRequest(**data) if data else None

    @staticmethod
    def get_by_merchant(merchant_user_id: int) -> List['PaymentRequest']:
        all_data = db._read_encrypted().get('payment_requests', [])
        return [PaymentRequest(**d) for d in all_data
                if d.get('merchant_user_id') == merchant_user_id]

    def mark_paid(self, paid_by_user_id: int, payment_method: str = None,
                  source_card_type: str = None, source_card_number: str = None) -> bool:
        """Mark a pending payment request paid exactly once."""
        with db.atomic() as data:
            request = next((r for r in data.get('payment_requests', []) if r.get('id') == self.id), None)
            if request is None or request.get('status') != 'pending':
                return False
            if request.get('expires_at'):
                try:
                    if datetime.fromisoformat(str(request['expires_at'])) <= datetime.utcnow():
                        request['status'] = 'expired'
                        return False
                except (TypeError, ValueError):
                    pass
            request['status'] = 'paid'
            request['paid_by_user_id'] = paid_by_user_id
            request['paid_at'] = datetime.utcnow().isoformat()
            request['payment_method'] = payment_method
            request['source_card_type'] = source_card_type
            request['source_card_number'] = source_card_number
            self.status = 'paid'
            self.paid_by_user_id = paid_by_user_id
            self.paid_at = request['paid_at']
            self.payment_method = payment_method
            self.source_card_type = source_card_type
            self.source_card_number = source_card_number
            return True

    def mark_status(self, status: str) -> bool:
        with db.atomic() as data:
            request = next((r for r in data.get('payment_requests', []) if r.get('id') == self.id), None)
            if request is None or request.get('status') != 'pending':
                return False
            request['status'] = status
            self.status = status
            return True


    def get_merchant(self) -> Optional[User]:
        return User.get_by_id(self.merchant_user_id)


# ─── Game results / cross-platform gaming profile ────────────────────────────

class GameResult:
    """Server-authoritative record of a completed game round."""

    def __init__(self, id: int, user_id: int, game_id: str, game_name: str,
                 score: float = 0, won: bool = False, reward: float = 0,
                 duration: float = 0, details: dict = None, platform: str = 'web',
                 submission_key: str = None, created_at: str = None, **kwargs):
        self.id = id
        self.user_id = user_id
        self.game_id = game_id
        self.game_name = game_name or game_id
        self.score = float(score or 0)
        self.won = bool(won)
        self.reward = float(reward or 0)
        self.duration = float(duration or 0)
        self.details = details or {}
        self.platform = platform or 'web'
        self.submission_key = submission_key or ''
        self.created_at = created_at or datetime.utcnow().isoformat()

    @staticmethod
    def create(user_id: int, game_id: str, game_name: str, score: float,
               won: bool = False, reward: float = 0, duration: float = 0,
               details: dict = None, platform: str = 'web',
               submission_key: str = None) -> 'GameResult':
        key = (submission_key or '').strip()[:120]
        with db.atomic() as data:
            results = data.setdefault('game_results', [])
            if key:
                existing = next((r for r in results if r.get('user_id') == user_id
                                 and r.get('submission_key') == key), None)
                if existing:
                    return GameResult(**existing)
            document = {
                'user_id': user_id,
                'game_id': str(game_id)[:60],
                'game_name': str(game_name or game_id)[:120],
                'score': round(float(score or 0), 2),
                'won': bool(won),
                'reward': round(float(reward or 0), 2),
                'duration': round(float(duration or 0), 2),
                'details': details or {},
                'platform': str(platform or 'web')[:20],
                'submission_key': key,
                'created_at': datetime.utcnow().isoformat(),
            }
            result = db.insert('game_results', document)
            del results[:-5000]
        return GameResult(**result)

    @staticmethod
    def get_user_results(user_id: int, limit: int = 50, game_id: str = None) -> List['GameResult']:
        rows = [r for r in db.find_all('game_results') if r.get('user_id') == user_id]
        if game_id:
            rows = [r for r in rows if r.get('game_id') == game_id]
        rows.sort(key=lambda r: r.get('created_at', ''), reverse=True)
        return [GameResult(**r) for r in rows[:max(1, min(int(limit), 200))]]

    @staticmethod
    def stats(user_id: int) -> dict:
        rows = [r for r in db.find_all('game_results') if r.get('user_id') == user_id]
        games = {}
        for row in rows:
            game = games.setdefault(row.get('game_id'), {
                'game_id': row.get('game_id'), 'game_name': row.get('game_name'),
                'plays': 0, 'wins': 0, 'best_score': 0.0, 'total_score': 0.0,
                'reward': 0.0,
            })
            game['plays'] += 1
            game['wins'] += 1 if row.get('won') else 0
            game['total_score'] = round(game['total_score'] + float(row.get('score', 0)), 2)
            game['best_score'] = max(game['best_score'], float(row.get('score', 0)))
            game['reward'] = round(game['reward'] + float(row.get('reward', 0)), 2)
        recent = sorted(rows, key=lambda r: r.get('created_at', ''), reverse=True)
        total_reward = round(sum(float(r.get('reward', 0)) for r in rows), 2)
        return {
            'plays': len(rows),
            'wins': sum(1 for r in rows if r.get('won')),
            'losses': sum(1 for r in rows if not r.get('won')),
            'total_score': round(sum(float(r.get('score', 0)) for r in rows), 2),
            'best_score': max([float(r.get('score', 0)) for r in rows] + [0.0]),
            'total_reward': total_reward,
            'games': sorted(games.values(), key=lambda g: g['plays'], reverse=True),
            'recent': [GameResult(**r).__dict__ for r in recent[:20]],
            'achievements': GameResult.achievements(rows),
        }

    @staticmethod
    def leaderboard(game_id: str = None, limit: int = 25) -> List[dict]:
        rows = db.find_all('game_results')
        if game_id:
            rows = [r for r in rows if r.get('game_id') == game_id]
        players = {}
        for row in rows:
            entry = players.setdefault(row.get('user_id'), {
                'user_id': row.get('user_id'), 'plays': 0, 'wins': 0,
                'total_score': 0.0, 'best_score': 0.0,
            })
            entry['plays'] += 1
            entry['wins'] += 1 if row.get('won') else 0
            entry['total_score'] = round(entry['total_score'] + float(row.get('score', 0)), 2)
            entry['best_score'] = max(entry['best_score'], float(row.get('score', 0)))
        ranked = sorted(players.values(), key=lambda p: (p['total_score'], p['best_score']),
                        reverse=True)[:max(1, min(int(limit), 100))]
        for index, entry in enumerate(ranked, 1):
            user = User.get_by_id(entry['user_id'])
            entry['rank'] = index
            entry['username'] = user.username if user else 'Player'
            entry['score'] = entry['total_score']
        return ranked

    @staticmethod
    def achievements(rows: list) -> List[dict]:
        plays = len(rows)
        wins = sum(1 for r in rows if r.get('won'))
        games = len({r.get('game_id') for r in rows})
        checks = [
            ('first_play', 'First Round', 'Play your first game', plays >= 1),
            ('ten_plays', 'Regular Player', 'Play 10 rounds', plays >= 10),
            ('first_win', 'First Win', 'Win a game', wins >= 1),
            ('ten_wins', 'Winner', 'Win 10 games', wins >= 10),
            ('explorer', 'Explorer', 'Play 5 different games', games >= 5),
        ]
        return [{'id': key, 'name': name, 'description': desc, 'earned': earned}
                for key, name, desc, earned in checks]

# ===== NEW STOCK MARKET: Company-backed shares =====

class Company:
    def __init__(self, id: int, name: str, symbol: str, description: str,
                 owner_id: int, total_shares: int, created_at: str = None,
                 is_active: bool = True, **kwargs):
        self.id = id
        self.name = name
        self.symbol = symbol.upper()
        self.description = description or ''
        self.owner_id = owner_id
        self.total_shares = total_shares
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active

    @property
    def current_price(self) -> float:
        owner = User.get_by_id(self.owner_id)
        if owner and self.total_shares > 0:
            return round(owner.balance / self.total_shares, 4)
        return 0.0

    @property
    def market_cap(self) -> float:
        owner = User.get_by_id(self.owner_id)
        return owner.balance if owner else 0.0

    def get_owner(self) -> Optional['User']:
        return User.get_by_id(self.owner_id)

    def get_owner_shares(self) -> int:
        holding = ShareHolding.get_holding(self.owner_id, self.id)
        return holding.shares if holding else 0

    def get_public_float(self) -> int:
        return self.total_shares - self.get_owner_shares()

    def get_all_holders(self) -> list:
        return ShareHolding.get_company_holdings(self.id)

    def record_price_history(self):
        price = self.current_price
        if price >= 0:
            StockPriceHistory.create(self.id, price)

    @staticmethod
    def create(name: str, symbol: str, description: str, owner_id: int, total_shares: int) -> 'Company':
        data = {
            'name': name,
            'symbol': symbol.upper(),
            'description': description,
            'owner_id': owner_id,
            'total_shares': total_shares,
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True
        }
        result = db.insert('companies', data)
        company = Company(**result)
        ShareHolding.create(owner_id, company.id, total_shares, 0.0)
        company.record_price_history()
        return company

    @staticmethod
    def get_all() -> list:
        data = db._read_encrypted().get('companies', [])
        return [Company(**c) for c in data if c.get('is_active', True)]

    @staticmethod
    def get_by_id(company_id: int) -> Optional['Company']:
        data = db.find_one('companies', {'id': company_id})
        return Company(**data) if data else None

    @staticmethod
    def get_by_owner(owner_id: int) -> Optional['Company']:
        data = db._read_encrypted().get('companies', [])
        matches = [Company(**c) for c in data
                   if c.get('owner_id') == owner_id and c.get('is_active', True)]
        return matches[0] if matches else None

    @staticmethod
    def get_by_symbol(symbol: str) -> Optional['Company']:
        data = db._read_encrypted().get('companies', [])
        matches = [Company(**c) for c in data
                   if c.get('symbol', '').upper() == symbol.upper() and c.get('is_active', True)]
        return matches[0] if matches else None


class ShareHolding:
    def __init__(self, id: int, user_id: int, company_id: int, shares: int,
                 avg_buy_price: float = 0.0, **kwargs):
        self.id = id
        self.user_id = user_id
        self.company_id = company_id
        self.shares = shares
        self.avg_buy_price = avg_buy_price

    @staticmethod
    def create(user_id: int, company_id: int, shares: int, avg_buy_price: float = 0.0) -> 'ShareHolding':
        data = {
            'user_id': user_id,
            'company_id': company_id,
            'shares': shares,
            'avg_buy_price': avg_buy_price
        }
        result = db.insert('share_holdings', data)
        return ShareHolding(**result)

    @staticmethod
    def get_holding(user_id: int, company_id: int) -> Optional['ShareHolding']:
        data = db._read_encrypted().get('share_holdings', [])
        matches = [ShareHolding(**h) for h in data
                   if h.get('user_id') == user_id and h.get('company_id') == company_id]
        return matches[0] if matches else None

    @staticmethod
    def get_user_holdings(user_id: int) -> list:
        data = db._read_encrypted().get('share_holdings', [])
        return [ShareHolding(**h) for h in data
                if h.get('user_id') == user_id and h.get('shares', 0) > 0]

    @staticmethod
    def get_company_holdings(company_id: int) -> list:
        data = db._read_encrypted().get('share_holdings', [])
        return [ShareHolding(**h) for h in data
                if h.get('company_id') == company_id and h.get('shares', 0) > 0]

    def update_shares(self, delta: int, price: float = None) -> bool:
        with db.atomic() as data:
            holding = next((h for h in data.get('share_holdings', []) if h.get('id') == self.id), None)
            if holding is None:
                return False
            new_shares = int(holding.get('shares', 0)) + int(delta)
            if new_shares < 0:
                return False
            if price is not None and delta > 0 and new_shares > 0:
                old_cost = (new_shares - delta) * float(holding.get('avg_buy_price', 0.0))
                holding['avg_buy_price'] = round((old_cost + delta * float(price)) / new_shares, 6)
                self.avg_buy_price = holding['avg_buy_price']
            holding['shares'] = new_shares
            self.shares = new_shares
            return True


class SellOrder:
    def __init__(self, id: int, seller_id: int, company_id: int, shares: int,
                 price_per_share: float, created_at: str = None, is_active: bool = True, **kwargs):
        self.id = id
        self.seller_id = seller_id
        self.company_id = company_id
        self.shares = shares
        self.price_per_share = price_per_share
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active

    @staticmethod
    def create(seller_id: int, company_id: int, shares: int, price_per_share: float) -> 'SellOrder':
        data = {
            'seller_id': seller_id,
            'company_id': company_id,
            'shares': shares,
            'price_per_share': price_per_share,
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True
        }
        result = db.insert('sell_orders', data)
        return SellOrder(**result)

    @staticmethod
    def get_company_orders(company_id: int) -> list:
        data = db._read_encrypted().get('sell_orders', [])
        return [SellOrder(**o) for o in data
                if o.get('company_id') == company_id and o.get('is_active', True) and o.get('shares', 0) > 0]

    @staticmethod
    def get_user_orders(user_id: int) -> list:
        data = db._read_encrypted().get('sell_orders', [])
        return [SellOrder(**o) for o in data
                if o.get('seller_id') == user_id and o.get('is_active', True) and o.get('shares', 0) > 0]

    @staticmethod
    def get_by_id(order_id: int) -> Optional['SellOrder']:
        data = db.find_one('sell_orders', {'id': order_id})
        return SellOrder(**data) if data else None

    def cancel(self) -> bool:
        with db.atomic() as data:
            order = next((o for o in data.get('sell_orders', []) if o.get('id') == self.id), None)
            if order is None:
                return False
            order['is_active'] = False
            self.is_active = False
            return True

    def execute_partial(self, shares_bought: int) -> bool:
        with db.atomic() as data:
            order = next((o for o in data.get('sell_orders', []) if o.get('id') == self.id), None)
            if order is None:
                return False
            remaining = int(order.get('shares', 0)) - int(shares_bought)
            order['shares'] = max(0, remaining)
            if remaining <= 0:
                order['is_active'] = False
            self.shares = order['shares']
            return True


class StockPriceHistory:
    def __init__(self, id: int, company_id: int, price: float, timestamp: str = None, **kwargs):
        self.id = id
        self.company_id = company_id
        self.price = price
        self.timestamp = timestamp or datetime.utcnow().isoformat()

    @staticmethod
    def create(company_id: int, price: float) -> 'StockPriceHistory':
        record = {
            'company_id': company_id,
            'price': round(float(price), 4),
            'timestamp': datetime.utcnow().isoformat(),
        }
        result = db.insert('stock_price_history', record)
        # Keep the history bounded so the JSON database does not grow forever.
        with db.atomic() as data:
            history_items = [h for h in data.get('stock_price_history', []) if h.get('company_id') == company_id]
            if len(history_items) > 500:
                history_items.sort(key=lambda h: h.get('timestamp', ''))
                drop_ids = {h.get('id') for h in history_items[:-500]}
                data['stock_price_history'] = [
                    h for h in data.get('stock_price_history', []) if h.get('id') not in drop_ids
                ]
        return StockPriceHistory(**result)

    @staticmethod
    def get_recent(company_id: int, limit: int = 60) -> list:
        data = db._read_encrypted().get('stock_price_history', [])
        company_data = [StockPriceHistory(**h) for h in data if h.get('company_id') == company_id]
        company_data.sort(key=lambda x: x.timestamp)
        return company_data[-limit:]

# Extended models live in a separate module to keep this file maintainable.
from models_extra import (AutopaySchedule, CompanyJob, DebitCard, EmploymentContract,
                          JobApplication, Movie, MovieAccessory, MovieBooking,
                          Showtime, ensure_card_tokens, find_card_by_number,
                          find_card_by_token)
