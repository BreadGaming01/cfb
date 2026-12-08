from datetime import datetime, timedelta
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

class User(UserMixin):
    def __init__(self, id: int, username: str, email: str, 
                 password_hash: str, balance: float = 0.0,
                 created_at: str = None, is_admin: bool = False,
                 account_number: str = None, dob: str = None,
                 cif_number: str = None, profile_photo: str = None,
                 is_frozen: bool = False, auto_salary_enabled: bool = False,
                 salary_amount: float = 0.0, last_salary_time: str = None,
                 **kwargs):
        self.id = id
        self.username = username
        self.email = email
        self.password_hash = password_hash
        self.balance = balance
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

    @staticmethod
    def generate_account_number() -> str:
        """Generate a random 8-digit account number"""
        return str(random.randint(10000000, 99999999))

    @staticmethod
    def generate_cif_number() -> str:
        """Generate a random 11-digit CIF number"""
        return str(random.randint(10000000000, 99999999999))

    @staticmethod
    def create(username: str, email: str, password: str, dob: str = None, 
               profile_photo: str = None, is_admin: bool = False) -> 'User':
        user_data = {
            'username': username,
            'email': email,
            'password_hash': generate_password_hash(password),
            'balance': 0.0,
            'created_at': datetime.utcnow().isoformat(),
            'is_admin': is_admin,
            'account_number': User.generate_account_number(),
            'cif_number': User.generate_cif_number(),
            'dob': dob,
            'profile_photo': profile_photo
        }
        result = db.insert('users', user_data)
        return User(**result)

    @staticmethod
    def get_by_email(email: str) -> Optional['User']:
        user_data = db.find_one('users', {'email': email})
        return User(**user_data) if user_data else None

    @staticmethod
    def get_by_id(user_id: int) -> Optional['User']:
        user_data = db.find_one('users', {'id': user_id})
        return User(**user_data) if user_data else None

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def update_balance(self, amount: float, description: str = None) -> bool:
        """Update user balance and record transaction"""
        # Don't allow transactions if account is frozen
        if self.is_frozen:
            return False

        data = db._read_encrypted()
        users = data.get('users', [])

        # Find and update the user's balance
        for user in users:
            if user['id'] == self.id:
                new_balance = user['balance'] + amount
                if new_balance < 0:  # Prevent negative balance
                    return False

                user['balance'] = new_balance
                self.balance = new_balance

                # Update the users collection in the database
                data['users'] = users
                db._write_encrypted(data)

                # Record transaction
                transaction_type = 'credit' if amount > 0 else 'debit'
                if description is None:
                    description = 'Account credit' if amount > 0 else 'Account debit'

                transaction_data = {
                    'user_id': self.id,
                    'type': transaction_type,
                    'amount': abs(amount),
                    'balance': self.balance,
                    'description': description,
                    'timestamp': datetime.utcnow().isoformat()
                }
                db.insert('transactions', transaction_data)

                return True
        return False

    def get_passbook(self) -> List[dict]:
        """Get all transactions for the user with IST timestamps and categories"""
        from utils.transaction_categories import categorize_transaction
        
        data = db._read_encrypted()
        transactions = data.get('transactions', [])
        user_transactions = []
        
        for trans in transactions:
            if trans['user_id'] == self.id:
                # Get transaction category and icon info
                category_name, category_info = categorize_transaction(trans.get('description', ''))
                
                # Add to user transactions with category information
                user_transactions.append({
                    **trans, 
                    'timestamp_ist': utc_to_ist(trans['timestamp']),
                    'category': category_name,
                    'icon': category_info['icon'],
                    'color': category_info['color'],
                    'animation': category_info['animation']
                })
                
        return sorted(user_transactions, key=lambda x: x['timestamp'], reverse=True)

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
                      current_password: str = None, new_password: str = None) -> tuple[bool, str]:
        """Update user profile information"""
        try:
            data = db._read_encrypted()
            users = data.get('users', [])
            
            for user in users:
                if user['id'] == self.id:
                    # Update basic info if provided
                    if username and username != self.username:
                        user['username'] = username
                        self.username = username
                        
                    if email and email != self.email:
                        # Check if email is already in use by another user
                        existing_user = User.get_by_email(email)
                        if existing_user and existing_user.id != self.id:
                            return False, "Email already in use"
                        user['email'] = email
                        self.email = email
                    
                    if dob and dob != self.dob:
                        user['dob'] = dob
                        self.dob = dob
                        
                    if profile_photo and profile_photo != self.profile_photo:
                        user['profile_photo'] = profile_photo
                        self.profile_photo = profile_photo
                    
                    # Update password if both current and new passwords are provided
                    if current_password and new_password:
                        if self.check_password(current_password):
                            user['password_hash'] = generate_password_hash(new_password)
                            self.password_hash = user['password_hash']
                        else:
                            return False, "Current password is incorrect"
                    
                    db._write_encrypted(data)
                    return True, "Profile updated successfully"
            
            return False, "User not found"
        except Exception as e:
            return False, str(e)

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
        """Enable auto salary for this user"""
        try:
            data = db._read_encrypted()
            users = data.get('users', [])
            
            for user in users:
                if user['id'] == self.id:
                    user['auto_salary_enabled'] = True
                    user['salary_amount'] = amount
                    user['last_salary_time'] = datetime.utcnow().isoformat()
                    
                    self.auto_salary_enabled = True
                    self.salary_amount = amount
                    self.last_salary_time = user['last_salary_time']
                    
                    db._write_encrypted(data)
                    
                    # Record the salary setup transaction
                    self.update_balance(0, f"Auto-salary enabled: ₹{amount:,.0f} every 12 hours by Admin#{admin_id}")
                    return True
            return False
        except Exception as e:
            logging.error(f"Error enabling auto salary: {e}")
            return False
    
    def disable_auto_salary(self, admin_id: int) -> bool:
        """Disable auto salary for this user"""
        try:
            data = db._read_encrypted()
            users = data.get('users', [])
            
            for user in users:
                if user['id'] == self.id:
                    user['auto_salary_enabled'] = False
                    user['salary_amount'] = 0.0
                    
                    self.auto_salary_enabled = False
                    self.salary_amount = 0.0
                    
                    db._write_encrypted(data)
                    
                    # Record the salary disable transaction
                    self.update_balance(0, f"Auto-salary disabled by Admin#{admin_id}")
                    return True
            return False
        except Exception as e:
            logging.error(f"Error disabling auto salary: {e}")
            return False
    
    def is_salary_due(self) -> bool:
        """Check if salary payment is due (12 hours since last payment)"""
        if not self.auto_salary_enabled or not self.last_salary_time:
            return False
        
        try:
            last_payment = datetime.fromisoformat(self.last_salary_time)
            now = datetime.utcnow()
            time_diff = now - last_payment
            return time_diff.total_seconds() >= (12 * 60 * 60)  # 12 hours in seconds
        except:
            return False
    
    def process_salary_payment(self, admin_user: 'User') -> bool:
        """Process automatic salary payment from admin account"""
        if not self.is_salary_due():
            return False
        
        try:
            # Check if admin has sufficient balance
            if admin_user.balance < self.salary_amount:
                logging.warning(f"Admin {admin_user.username} has insufficient balance for salary payment")
                return False
            
            # Transfer money from admin to user
            admin_user.update_balance(-self.salary_amount, f"Auto-salary payment to {self.username}")
            self.update_balance(self.salary_amount, f"Auto-salary received from {admin_user.username}")
            
            # Update last salary time
            data = db._read_encrypted()
            users = data.get('users', [])
            
            for user in users:
                if user['id'] == self.id:
                    user['last_salary_time'] = datetime.utcnow().isoformat()
                    self.last_salary_time = user['last_salary_time']
                    break
            
            db._write_encrypted(data)
            
            return True
            
        except Exception as e:
            logging.error(f"Error processing salary payment: {e}")
            return False
    
    @staticmethod
    def process_all_salary_payments() -> dict:
        """Process salary payments for all eligible users"""
        results = {
            'processed': 0,
            'failed': 0,
            'insufficient_funds': 0,
            'details': []
        }
        
        try:
            # Get all users
            all_users = User.get_all()
            
            # Find salary admin (first admin user with auto_salary_enabled or highest balance admin)
            salary_admin = None
            for user in all_users:
                if user.is_admin:
                    if salary_admin is None or user.balance > salary_admin.balance:
                        salary_admin = user
            
            if not salary_admin:
                results['details'].append("No admin user found for salary payments")
                return results
            
            # Process each user eligible for salary
            for user in all_users:
                if user.auto_salary_enabled and user.is_salary_due() and not user.is_admin:
                    if user.process_salary_payment(salary_admin):
                        results['processed'] += 1
                        results['details'].append(f"Paid ₹{user.salary_amount:,.0f} to {user.username}")
                    else:
                        if salary_admin.balance < user.salary_amount:
                            results['insufficient_funds'] += 1
                            results['details'].append(f"Insufficient funds for {user.username} (₹{user.salary_amount:,.0f})")
                        else:
                            results['failed'] += 1
                            results['details'].append(f"Failed to pay {user.username}")
            
            return results
            
        except Exception as e:
            logging.error(f"Error in process_all_salary_payments: {e}")
            results['details'].append(f"System error: {e}")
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
        ticket_data = {
            'name': name,
            'description': description,
            'price': price,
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
        """Update ticket details"""
        data = db._read_encrypted()
        tickets = data.get('tickets', [])
        
        for ticket in tickets:
            if ticket['id'] == self.id:
                # Only update fields that are provided
                if name is not None:
                    ticket['name'] = name
                    self.name = name
                
                if description is not None:
                    ticket['description'] = description
                    self.description = description
                
                if price is not None:
                    ticket['price'] = price
                    self.price = price
                
                if is_active is not None:
                    ticket['is_active'] = is_active
                    self.is_active = is_active
                
                data['tickets'] = tickets
                db._write_encrypted(data)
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
        voucher_data = {
            'code': Voucher.generate_voucher_code(),
            'amount': amount,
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
        """Redeem the voucher and update user balance"""
        if self.is_redeemed:
            return False

        if self.expires_at and datetime.fromisoformat(self.expires_at) < datetime.utcnow():
            return False

        data = db._read_encrypted()
        vouchers = data.get('vouchers', [])

        for voucher in vouchers:
            if voucher['id'] == self.id:
                voucher['is_redeemed'] = True
                voucher['redeemed_by'] = user_id
                voucher['redeemed_at'] = datetime.utcnow().isoformat()

                self.is_redeemed = True
                self.redeemed_by = user_id
                self.redeemed_at = voucher['redeemed_at']

                data['vouchers'] = vouchers
                db._write_encrypted(data)

                # Update user balance
                user = User.get_by_id(user_id)
                if user:
                    user.update_balance(self.amount, f'Voucher redemption: {self.code}')
                    return True
        return False
    
    def get_redeemer(self) -> Optional['User']:
        """Get the user who redeemed this voucher"""
        if self.redeemed_by:
            return User.get_by_id(self.redeemed_by)
        return None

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
        product_data = {
            'name': name,
            'description': description,
            'price': price,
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
        
    def update_quantity(self, quantity_change: int) -> bool:
        """Update product quantity when bought or restocked"""
        data = db._read_encrypted()
        products = data.get('products', [])
        
        for product in products:
            if product['id'] == self.id:
                new_quantity = product.get('quantity', 1) + quantity_change
                if new_quantity >= 0:
                    product['quantity'] = new_quantity
                    self.quantity = new_quantity
                    
                    data['products'] = products
                    db._write_encrypted(data)
                    return True
        return False
        
    def update(self, name: str = None, description: str = None, 
               price: float = None, quantity: int = None, image_url: str = None, 
               category: str = None) -> bool:
        """Update product details"""
        data = db._read_encrypted()
        products = data.get('products', [])
        
        for product in products:
            if product['id'] == self.id:
                # Only update fields that are provided
                if name is not None:
                    product['name'] = name
                    self.name = name
                
                if description is not None:
                    product['description'] = description
                    self.description = description
                
                if price is not None:
                    product['price'] = price
                    self.price = price
                
                if quantity is not None:
                    product['quantity'] = quantity
                    self.quantity = quantity
                
                if image_url is not None:
                    product['image_url'] = image_url
                    self.image_url = image_url
                
                if category is not None:
                    product['category'] = category
                    self.category = category
                
                data['products'] = products
                db._write_encrypted(data)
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
        """Add money to piggy bank and update user balance"""
        if amount <= 0:
            return False

        data = db._read_encrypted()
        piggy_banks = data.get('piggy_banks', [])

        for bank in piggy_banks:
            if bank['id'] == self.id:
                # Check if user has sufficient balance
                user = User.get_by_id(self.user_id)
                if not user or user.balance < amount:
                    return False

                # Update user balance first
                if not user.update_balance(-amount, description or f'Added to piggy bank: {self.name}'):
                    return False

                # Update piggy bank
                bank['current_amount'] += amount
                self.current_amount += amount

                # Check if target is reached
                if bank['current_amount'] >= bank['target_amount']:
                    bank['is_completed'] = True
                    self.is_completed = True

                data['piggy_banks'] = piggy_banks
                db._write_encrypted(data)
                return True
        return False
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

    def approve(self, admin_id: int, approved_amount: float = None, 
                approved_rate: float = None, admin_notes: str = None) -> bool:
        """Approve the loan application and create a loan"""
        data = db._read_encrypted()
        applications = data.get('loan_applications', [])
        
        for app in applications:
            if app['id'] == self.id:
                app['status'] = 'approved'
                app['approved_by'] = admin_id
                app['approved_at'] = datetime.utcnow().isoformat()
                app['approved_amount'] = approved_amount or self.amount
                app['approved_rate'] = approved_rate
                app['admin_notes'] = admin_notes
                
                # Update instance variables
                self.status = 'approved'
                self.approved_by = admin_id
                self.approved_at = app['approved_at']
                self.approved_amount = app['approved_amount']
                self.approved_rate = approved_rate
                self.admin_notes = admin_notes
                
                data['loan_applications'] = applications
                db._write_encrypted(data)
                
                # Create the actual loan
                loan_type = LoanType.get_by_id(self.loan_type_id)
                interest_rate = approved_rate if approved_rate else loan_type.interest_rate
                Loan.create(self.user_id, self.loan_type_id, app['approved_amount'], 
                           self.term_months, interest_rate, self.id)
                
                # Add loan amount to user balance
                user = User.get_by_id(self.user_id)
                if user:
                    user.update_balance(app['approved_amount'], f'Loan disbursement - {loan_type.name}')
                
                return True
        return False

    def reject(self, admin_id: int, admin_notes: str = None) -> bool:
        """Reject the loan application"""
        data = db._read_encrypted()
        applications = data.get('loan_applications', [])
        
        for app in applications:
            if app['id'] == self.id:
                app['status'] = 'rejected'
                app['approved_by'] = admin_id
                app['approved_at'] = datetime.utcnow().isoformat()
                app['admin_notes'] = admin_notes
                
                self.status = 'rejected'
                self.approved_by = admin_id
                self.approved_at = app['approved_at']
                self.admin_notes = admin_notes
                
                data['loan_applications'] = applications
                db._write_encrypted(data)
                return True
        return False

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
                 next_due_date: str = None, monthly_emi: float = None):
        self.id = id
        self.user_id = user_id
        self.loan_type_id = loan_type_id
        self.amount = amount
        self.term_months = term_months
        self.interest_rate = interest_rate
        self.application_id = application_id
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.status = status  # active, completed, defaulted
        self.outstanding_balance = outstanding_balance if outstanding_balance is not None else self._calculate_total_amount()
        self.total_paid = total_paid
        self.next_due_date = next_due_date or self._calculate_next_due_date()
        self.monthly_emi = monthly_emi or self._calculate_emi()

    def _calculate_total_amount(self) -> float:
        """Calculate total amount to be repaid including interest"""
        # Time-based compound interest calculation
        # Interest is calculated daily and compounded monthly
        days_in_loan = self.term_months * 30  # Approximate 30 days per month
        daily_rate = self.interest_rate / (365 * 100)  # Daily interest rate
        
        # Compound interest formula for daily compounding
        total_amount = self.amount * ((1 + daily_rate) ** days_in_loan)
        return total_amount

    def _calculate_emi(self) -> float:
        """Calculate monthly EMI"""
        return self.outstanding_balance / self.term_months

    def _calculate_next_due_date(self) -> str:
        """Calculate next due date (30 days from creation)"""
        created_date = datetime.fromisoformat(self.created_at)
        next_due = created_date + timedelta(days=30)
        return next_due.isoformat()

    @staticmethod
    def create(user_id: int, loan_type_id: int, amount: float, term_months: int,
               interest_rate: float, application_id: int) -> 'Loan':
        loan_data = {
            'user_id': user_id,
            'loan_type_id': loan_type_id,
            'amount': amount,
            'term_months': term_months,
            'interest_rate': interest_rate,
            'application_id': application_id,
            'created_at': datetime.utcnow().isoformat(),
            'status': 'active',
            'total_paid': 0.0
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
        """Make a payment towards the loan"""
        if amount <= 0 or amount > self.outstanding_balance:
            return False
        
        # Update user balance
        user = User.get_by_id(self.user_id)
        if not user or user.balance < amount:
            return False
        
        # Deduct from user balance
        if not user.update_balance(-amount, f'Loan payment - Loan ID {self.id}'):
            return False
        
        # Update loan data
        data = db._read_encrypted()
        loans = data.get('loans', [])
        
        for loan in loans:
            if loan['id'] == self.id:
                loan['outstanding_balance'] = loan.get('outstanding_balance', self._calculate_total_amount()) - amount
                loan['total_paid'] = loan.get('total_paid', 0) + amount
                
                # Update next due date
                next_due = datetime.fromisoformat(loan.get('next_due_date', self.next_due_date))
                loan['next_due_date'] = (next_due + timedelta(days=30)).isoformat()
                
                # Check if loan is fully paid
                if loan['outstanding_balance'] <= 0:
                    loan['status'] = 'completed'
                    loan['outstanding_balance'] = 0
                
                # Update instance variables
                self.outstanding_balance = loan['outstanding_balance']
                self.total_paid = loan['total_paid']
                self.next_due_date = loan['next_due_date']
                self.status = loan['status']
                
                data['loans'] = loans
                db._write_encrypted(data)
                
                # Record payment transaction
                self._record_payment(amount)
                return True
        return False

    def _record_payment(self, amount: float):
        """Record loan payment in transaction history"""
        transaction_data = {
            'user_id': self.user_id,
            'type': 'debit',
            'amount': amount,
            'description': f'Loan Payment - Loan ID {self.id}',
            'timestamp': datetime.utcnow().isoformat(),
            'category': 'Loan Payment'
        }
        
        data = db._read_encrypted()
        transactions = data.get('transactions', [])
        transaction_data['id'] = len(transactions) + 1
        transactions.append(transaction_data)
        data['transactions'] = transactions
        db._write_encrypted(data)

    def get_user(self) -> Optional[User]:
        """Get the user for this loan"""
        try:
            return User.get_by_id(self.user_id)
        except:
            return None

    def get_loan_type(self) -> Optional[LoanType]:
        """Get the loan type for this loan"""
        try:
            return LoanType.get_by_id(self.loan_type_id)
        except:
            return None

    def get_payment_history(self) -> List[dict]:
        """Get payment history for this loan"""
        try:
            data = db._read_encrypted()
            transactions = data.get('transactions', [])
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
        except:
            return []

    def get_creation_time_ist(self) -> str:
        """Get creation time in IST"""
        return utc_to_ist(self.created_at)


class PrepaidCard:
    def __init__(self, id: int, card_number: str, user_id: int, balance: float = 0.0,
                 card_holder_name: str = None, created_at: str = None, 
                 is_active: bool = True, pin: str = None, expiry_date: str = None):
        self.id = id
        self.card_number = card_number
        self.user_id = user_id
        self.balance = balance
        self.card_holder_name = card_holder_name
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active
        self.pin = pin or self._generate_pin()
        self.expiry_date = expiry_date or self._calculate_expiry()

    @staticmethod
    def generate_card_number() -> str:
        """Generate a unique 6-digit prepaid card number"""
        while True:
            card_number = str(random.randint(100000, 999999))
            if not PrepaidCard.get_by_card_number(card_number):
                return card_number

    def _generate_pin(self) -> str:
        """Generate a 4-digit PIN"""
        return str(random.randint(1000, 9999))

    def _calculate_expiry(self) -> str:
        """Calculate expiry date (3 years from creation)"""
        expiry = datetime.utcnow() + timedelta(days=365*3)
        return expiry.strftime("%m/%y")

    @staticmethod
    def create(user_id: int, initial_balance: float = 0.0, card_holder_name: str = None) -> 'PrepaidCard':
        """Create a new prepaid card"""
        card_number = PrepaidCard.generate_card_number()
        
        card_data = {
            'card_number': card_number,
            'user_id': user_id,
            'balance': initial_balance,
            'card_holder_name': card_holder_name,
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True,
            'pin': str(random.randint(1000, 9999)),
            'expiry_date': (datetime.utcnow() + timedelta(days=365*3)).strftime("%m/%y")
        }

        data = db._read_encrypted()
        prepaid_cards = data.get('prepaid_cards', [])
        card_data['id'] = len(prepaid_cards) + 1
        prepaid_cards.append(card_data)
        data['prepaid_cards'] = prepaid_cards
        db._write_encrypted(data)

        return PrepaidCard(**card_data)

    @staticmethod
    def get_by_card_number(card_number: str) -> Optional['PrepaidCard']:
        """Get prepaid card by card number"""
        data = db._read_encrypted()
        prepaid_cards = data.get('prepaid_cards', [])
        
        for card in prepaid_cards:
            if card['card_number'] == card_number:
                return PrepaidCard(**card)
        return None

    @staticmethod
    def get_user_cards(user_id: int) -> List['PrepaidCard']:
        """Get all prepaid cards for a user"""
        data = db._read_encrypted()
        prepaid_cards = data.get('prepaid_cards', [])
        
        user_cards = []
        for card in prepaid_cards:
            if card['user_id'] == user_id:
                user_cards.append(PrepaidCard(**card))
        return user_cards

    @staticmethod
    def get_all() -> List['PrepaidCard']:
        """Get all prepaid cards"""
        data = db._read_encrypted()
        prepaid_cards = data.get('prepaid_cards', [])
        return [PrepaidCard(**card) for card in prepaid_cards]

    def add_balance(self, amount: float, description: str = None) -> bool:
        """Add balance to prepaid card"""
        if amount <= 0:
            return False

        data = db._read_encrypted()
        prepaid_cards = data.get('prepaid_cards', [])
        
        for i, card in enumerate(prepaid_cards):
            if card['card_number'] == self.card_number:
                prepaid_cards[i]['balance'] = card['balance'] + amount
                self.balance = prepaid_cards[i]['balance']
                break
        
        data['prepaid_cards'] = prepaid_cards
        db._write_encrypted(data)

        # Record transaction
        self._record_transaction(amount, 'credit', description or f'Balance added to prepaid card {self.card_number}')
        return True

    def deduct_balance(self, amount: float, description: str = None) -> bool:
        """Deduct balance from prepaid card"""
        if amount <= 0 or self.balance < amount:
            return False

        data = db._read_encrypted()
        prepaid_cards = data.get('prepaid_cards', [])
        
        for i, card in enumerate(prepaid_cards):
            if card['card_number'] == self.card_number:
                prepaid_cards[i]['balance'] = card['balance'] - amount
                self.balance = prepaid_cards[i]['balance']
                break
        
        data['prepaid_cards'] = prepaid_cards
        db._write_encrypted(data)

        # Record transaction
        self._record_transaction(amount, 'debit', description or f'Payment from prepaid card {self.card_number}')
        return True

    def _record_transaction(self, amount: float, transaction_type: str, description: str):
        """Record prepaid card transaction"""
        transaction_data = {
            'user_id': self.user_id,
            'amount': amount,
            'type': transaction_type,
            'description': description,
            'timestamp': datetime.utcnow().isoformat(),
            'card_number': self.card_number,
            'card_type': 'prepaid'
        }
        
        data = db._read_encrypted()
        transactions = data.get('transactions', [])
        transaction_data['id'] = len(transactions) + 1
        transactions.append(transaction_data)
        data['transactions'] = transactions
        db._write_encrypted(data)

    def deactivate(self) -> bool:
        """Deactivate prepaid card"""
        data = db._read_encrypted()
        prepaid_cards = data.get('prepaid_cards', [])
        
        for i, card in enumerate(prepaid_cards):
            if card['card_number'] == self.card_number:
                prepaid_cards[i]['is_active'] = False
                self.is_active = False
                break
        
        data['prepaid_cards'] = prepaid_cards
        db._write_encrypted(data)
        return True

    def update_details(self, card_holder_name: str = None, pin: str = None) -> bool:
        """Update prepaid card details"""
        data = db._read_encrypted()
        prepaid_cards = data.get('prepaid_cards', [])
        
        for i, card in enumerate(prepaid_cards):
            if card['card_number'] == self.card_number:
                if card_holder_name:
                    prepaid_cards[i]['card_holder_name'] = card_holder_name
                    self.card_holder_name = card_holder_name
                if pin:
                    prepaid_cards[i]['pin'] = pin
                    self.pin = pin
                break
        
        data['prepaid_cards'] = prepaid_cards
        db._write_encrypted(data)
        return True

    def get_transaction_history(self) -> List[dict]:
        """Get transaction history for this prepaid card"""
        data = db._read_encrypted()
        transactions = data.get('transactions', [])
        
        card_transactions = []
        for trans in transactions:
            if trans.get('card_number') == self.card_number and trans.get('card_type') == 'prepaid':
                card_transactions.append(trans)
        
        return sorted(card_transactions, key=lambda x: x['timestamp'], reverse=True)

    def get_user(self) -> Optional['User']:
        """Get the user who owns this prepaid card"""
        return User.get_by_id(self.user_id)


class CreditCard:
    def __init__(self, id: int, card_number: str, user_id: int, credit_limit: float,
                 available_credit: float = None, card_holder_name: str = None,
                 created_at: str = None, is_active: bool = True, pin: str = None,
                 expiry_date: str = None, interest_rate: float = 18.0,
                 minimum_payment: float = 0.0, outstanding_balance: float = 0.0,
                 last_statement_date: str = None, due_date: str = None):
        self.id = id
        self.card_number = card_number
        self.user_id = user_id
        self.credit_limit = credit_limit
        self.available_credit = available_credit if available_credit is not None else credit_limit
        self.card_holder_name = card_holder_name
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active
        self.pin = pin or self._generate_pin()
        self.expiry_date = expiry_date or self._calculate_expiry()
        self.interest_rate = interest_rate
        self.minimum_payment = minimum_payment
        self.outstanding_balance = outstanding_balance
        self.last_statement_date = last_statement_date
        self.due_date = due_date or self._calculate_due_date()

    @staticmethod
    def generate_card_number() -> str:
        """Generate a unique 6-digit credit card number"""
        while True:
            card_number = str(random.randint(100000, 999999))
            if not CreditCard.get_by_card_number(card_number):
                return card_number

    def _generate_pin(self) -> str:
        """Generate a 4-digit PIN"""
        return str(random.randint(1000, 9999))

    def _calculate_expiry(self) -> str:
        """Calculate expiry date (5 years from creation)"""
        expiry = datetime.utcnow() + timedelta(days=365*5)
        return expiry.strftime("%m/%y")

    def _calculate_due_date(self) -> str:
        """Calculate next due date (30 days from creation)"""
        due = datetime.utcnow() + timedelta(days=30)
        return due.strftime("%Y-%m-%d")

    @staticmethod
    def create(user_id: int, credit_limit: float, card_holder_name: str = None,
               interest_rate: float = 18.0) -> 'CreditCard':
        """Create a new credit card"""
        card_number = CreditCard.generate_card_number()
        
        card_data = {
            'card_number': card_number,
            'user_id': user_id,
            'credit_limit': credit_limit,
            'available_credit': credit_limit,
            'card_holder_name': card_holder_name,
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True,
            'pin': str(random.randint(1000, 9999)),
            'expiry_date': (datetime.utcnow() + timedelta(days=365*5)).strftime("%m/%y"),
            'interest_rate': interest_rate,
            'minimum_payment': 0.0,
            'outstanding_balance': 0.0,
            'last_statement_date': None,
            'due_date': (datetime.utcnow() + timedelta(days=30)).strftime("%Y-%m-%d")
        }

        data = db._read_encrypted()
        credit_cards = data.get('credit_cards', [])
        card_data['id'] = len(credit_cards) + 1
        credit_cards.append(card_data)
        data['credit_cards'] = credit_cards
        db._write_encrypted(data)

        return CreditCard(**card_data)

    @staticmethod
    def get_by_card_number(card_number: str) -> Optional['CreditCard']:
        """Get credit card by card number"""
        data = db._read_encrypted()
        credit_cards = data.get('credit_cards', [])
        
        for card in credit_cards:
            if card['card_number'] == card_number:
                return CreditCard(**card)
        return None

    @staticmethod
    def get_user_cards(user_id: int) -> List['CreditCard']:
        """Get all credit cards for a user"""
        data = db._read_encrypted()
        credit_cards = data.get('credit_cards', [])
        
        user_cards = []
        for card in credit_cards:
            if card['user_id'] == user_id:
                user_cards.append(CreditCard(**card))
        return user_cards

    @staticmethod
    def get_all() -> List['CreditCard']:
        """Get all credit cards"""
        data = db._read_encrypted()
        credit_cards = data.get('credit_cards', [])
        return [CreditCard(**card) for card in credit_cards]

    def make_purchase(self, amount: float, description: str = None) -> bool:
        """Make a purchase using credit card"""
        if amount <= 0 or self.available_credit < amount or not self.is_active:
            return False

        data = db._read_encrypted()
        credit_cards = data.get('credit_cards', [])
        
        for i, card in enumerate(credit_cards):
            if card['card_number'] == self.card_number:
                credit_cards[i]['available_credit'] = card['available_credit'] - amount
                credit_cards[i]['outstanding_balance'] = card['outstanding_balance'] + amount
                self.available_credit = credit_cards[i]['available_credit']
                self.outstanding_balance = credit_cards[i]['outstanding_balance']
                break
        
        data['credit_cards'] = credit_cards
        db._write_encrypted(data)

        # Record transaction
        self._record_transaction(amount, 'purchase', description or f'Purchase with credit card {self.card_number}')
        return True

    def make_payment(self, amount: float, description: str = None) -> bool:
        """Make a payment to credit card"""
        if amount <= 0 or amount > self.outstanding_balance:
            return False

        data = db._read_encrypted()
        credit_cards = data.get('credit_cards', [])
        
        for i, card in enumerate(credit_cards):
            if card['card_number'] == self.card_number:
                credit_cards[i]['outstanding_balance'] = card['outstanding_balance'] - amount
                credit_cards[i]['available_credit'] = card['available_credit'] + amount
                self.outstanding_balance = credit_cards[i]['outstanding_balance']
                self.available_credit = credit_cards[i]['available_credit']
                break
        
        data['credit_cards'] = credit_cards
        db._write_encrypted(data)

        # Record transaction
        self._record_transaction(amount, 'payment', description or f'Payment to credit card {self.card_number}')
        return True

    def _record_transaction(self, amount: float, transaction_type: str, description: str):
        """Record credit card transaction"""
        transaction_data = {
            'user_id': self.user_id,
            'amount': amount,
            'type': transaction_type,
            'description': description,
            'timestamp': datetime.utcnow().isoformat(),
            'card_number': self.card_number,
            'card_type': 'credit'
        }
        
        data = db._read_encrypted()
        transactions = data.get('transactions', [])
        transaction_data['id'] = len(transactions) + 1
        transactions.append(transaction_data)
        data['transactions'] = transactions
        db._write_encrypted(data)

    def update_limit(self, new_limit: float) -> bool:
        """Update credit limit"""
        if new_limit < self.outstanding_balance:
            return False

        data = db._read_encrypted()
        credit_cards = data.get('credit_cards', [])
        
        for i, card in enumerate(credit_cards):
            if card['card_number'] == self.card_number:
                old_limit = card['credit_limit']
                credit_cards[i]['credit_limit'] = new_limit
                credit_cards[i]['available_credit'] = card['available_credit'] + (new_limit - old_limit)
                self.credit_limit = new_limit
                self.available_credit = credit_cards[i]['available_credit']
                break
        
        data['credit_cards'] = credit_cards
        db._write_encrypted(data)
        return True

    def update_interest_rate(self, new_rate: float) -> bool:
        """Update interest rate"""
        data = db._read_encrypted()
        credit_cards = data.get('credit_cards', [])
        
        for i, card in enumerate(credit_cards):
            if card['card_number'] == self.card_number:
                credit_cards[i]['interest_rate'] = new_rate
                self.interest_rate = new_rate
                break
        
        data['credit_cards'] = credit_cards
        db._write_encrypted(data)
        return True

    def deactivate(self) -> bool:
        """Deactivate credit card"""
        data = db._read_encrypted()
        credit_cards = data.get('credit_cards', [])
        
        for i, card in enumerate(credit_cards):
            if card['card_number'] == self.card_number:
                credit_cards[i]['is_active'] = False
                self.is_active = False
                break
        
        data['credit_cards'] = credit_cards
        db._write_encrypted(data)
        return True

    def update_details(self, card_holder_name: str = None, pin: str = None) -> bool:
        """Update credit card details"""
        data = db._read_encrypted()
        credit_cards = data.get('credit_cards', [])
        
        for i, card in enumerate(credit_cards):
            if card['card_number'] == self.card_number:
                if card_holder_name:
                    credit_cards[i]['card_holder_name'] = card_holder_name
                    self.card_holder_name = card_holder_name
                if pin:
                    credit_cards[i]['pin'] = pin
                    self.pin = pin
                break
        
        data['credit_cards'] = credit_cards
        db._write_encrypted(data)
        return True

    def get_transaction_history(self) -> List[dict]:
        """Get transaction history for this credit card"""
        data = db._read_encrypted()
        transactions = data.get('transactions', [])
        
        card_transactions = []
        for trans in transactions:
            if trans.get('card_number') == self.card_number and trans.get('card_type') == 'credit':
                card_transactions.append(trans)
        
        return sorted(card_transactions, key=lambda x: x['timestamp'], reverse=True)

    def calculate_minimum_payment(self) -> float:
        """Calculate minimum payment (5% of outstanding balance or $25, whichever is higher)"""
        min_amount = max(self.outstanding_balance * 0.05, 25.0)
        return min(min_amount, self.outstanding_balance)

    def get_user(self) -> Optional[User]:
        """Get the user who owns this credit card"""
        return User.get_by_id(self.user_id)


class CardRequest:
    """Model for card requests from users"""
    def __init__(self, id: int, user_id: int, card_type: str, 
                 created_at: str = None, status: str = 'pending',
                 admin_notes: str = None, approved_by: int = None,
                 approved_at: str = None, initial_balance: float = 0.0,
                 credit_limit: float = 0.0, **kwargs):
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

    @staticmethod
    def create(user_id: int, card_type: str, initial_balance: float = 0.0, credit_limit: float = 0.0) -> 'CardRequest':
        """Create a new card request"""
        request_data = {
            'user_id': user_id,
            'card_type': card_type,
            'created_at': datetime.utcnow().isoformat(),
            'status': 'pending',
            'initial_balance': initial_balance,
            'credit_limit': credit_limit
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
        """Approve card request and create the card"""
        data = db._read_encrypted()
        requests = data.get('card_requests', [])
        
        for req in requests:
            if req['id'] == self.id:
                req['status'] = 'approved'
                req['approved_by'] = admin_id
                req['approved_at'] = datetime.utcnow().isoformat()
                req['admin_notes'] = admin_notes
                
                self.status = 'approved'
                self.approved_by = admin_id
                self.approved_at = req['approved_at']
                self.admin_notes = admin_notes
                
                data['card_requests'] = requests
                db._write_encrypted(data)
                
                # Create the actual card
                user = User.get_by_id(self.user_id)
                if user:
                    if self.card_type == 'prepaid':
                        PrepaidCard.create(self.user_id, self.initial_balance, user.username)
                    elif self.card_type == 'credit':
                        CreditCard.create(self.user_id, self.credit_limit or 5000.0, user.username)
                
                return True
        return False

    def reject(self, admin_id: int, admin_notes: str = None) -> bool:
        """Reject card request"""
        data = db._read_encrypted()
        requests = data.get('card_requests', [])
        
        for req in requests:
            if req['id'] == self.id:
                req['status'] = 'rejected'
                req['approved_by'] = admin_id
                req['approved_at'] = datetime.utcnow().isoformat()
                req['admin_notes'] = admin_notes
                
                self.status = 'rejected'
                self.approved_by = admin_id
                self.approved_at = req['approved_at']
                self.admin_notes = admin_notes
                
                data['card_requests'] = requests
                db._write_encrypted(data)
                return True
        return False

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
        except:
            return False

    def mark_used(self) -> bool:
        """Mark the token as used"""
        data = db._read_encrypted()
        tokens = data.get('password_reset_tokens', [])
        
        for token in tokens:
            if token['id'] == self.id:
                token['used'] = True
                self.used = True
                break
        
        data['password_reset_tokens'] = tokens
        db._write_encrypted(data)
        return True

    def get_user(self) -> Optional[User]:
        """Get the user associated with this token"""
        return User.get_by_id(self.user_id)

    @staticmethod
    def cleanup_expired():
        """Clean up expired tokens"""
        data = db._read_encrypted()
        tokens = data.get('password_reset_tokens', [])
        
        valid_tokens = []
        for token in tokens:
            try:
                expires_at = datetime.fromisoformat(token['expires_at'])
                if datetime.utcnow() < expires_at and not token.get('used', False):
                    valid_tokens.append(token)
            except:
                pass
        
        data['password_reset_tokens'] = valid_tokens
        db._write_encrypted(data)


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
        """Update course details"""
        data = db._read_encrypted()
        courses = data.get('courses', [])
        for course in courses:
            if course['id'] == self.id:
                if name:
                    course['name'] = name
                    self.name = name
                if description:
                    course['description'] = description
                    self.description = description
                if price is not None:
                    course['price'] = price
                    self.price = price
                if thumbnail:
                    course['thumbnail'] = thumbnail
                    self.thumbnail = thumbnail
                data['courses'] = courses
                db._write_encrypted(data)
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
        """Create course enrollment"""
        enrollment_data = {
            'user_id': user_id,
            'course_id': course_id,
            'enrolled_at': datetime.utcnow().isoformat(),
            'paid': paid
        }
        result = db.insert('course_enrollments', enrollment_data)
        return CourseEnrollment(**result)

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
    def __init__(self, id: int, user_id: int, token: str,
                 label: str = None, merchant_name: str = None,
                 created_at: str = None,
                 is_active: bool = True, **kwargs):
        self.id = id
        self.user_id = user_id
        self.token = token
        self.label = label or 'Unnamed Key'
        self.merchant_name = merchant_name or ''
        self.created_at = created_at or datetime.utcnow().isoformat()
        self.is_active = is_active

    @staticmethod
    def generate_token() -> str:
        return secrets.token_urlsafe(24)

    @staticmethod
    def get_all_by_user(user_id: int) -> List['APIToken']:
        """Return all active tokens for a user (unlimited allowed)."""
        all_data = db._read_encrypted().get('api_tokens', [])
        return [APIToken(**t) for t in all_data
                if t.get('user_id') == user_id and t.get('is_active', True)]

    @staticmethod
    def get_by_id(token_id: int) -> Optional['APIToken']:
        data = db.find_one('api_tokens', {'id': token_id})
        return APIToken(**data) if data else None

    @staticmethod
    def get_by_token(token: str) -> Optional['APIToken']:
        data = db.find_one('api_tokens', {'token': token, 'is_active': True})
        return APIToken(**data) if data else None

    @staticmethod
    def create(user_id: int, label: str = None, merchant_name: str = None) -> 'APIToken':
        """Create a new token — does NOT revoke existing ones (unlimited)."""
        token_data = {
            'user_id': user_id,
            'token': APIToken.generate_token(),
            'label': label or 'Unnamed Key',
            'merchant_name': merchant_name or '',
            'created_at': datetime.utcnow().isoformat(),
            'is_active': True
        }
        result = db.insert('api_tokens', token_data)
        return APIToken(**result)

    def revoke(self):
        db_data = db._read_encrypted()
        tokens = db_data.get('api_tokens', [])
        for t in tokens:
            if t.get('id') == self.id:
                t['is_active'] = False
        db_data['api_tokens'] = tokens
        db._write_encrypted(db_data)
        self.is_active = False


# ─── Payment Request ──────────────────────────────────────────────────────────

class PaymentRequest:
    def __init__(self, id: int, merchant_user_id: int, amount: float,
                 final_url: str, txn_code: str, session_key: str = None,
                 merchant_name: str = None,
                 status: str = 'pending', paid_by_user_id: int = None,
                 paid_at: str = None, created_at: str = None, **kwargs):
        self.id = id
        self.merchant_user_id = merchant_user_id
        self.amount = float(amount)
        self.final_url = final_url
        self.txn_code = txn_code
        self.session_key = session_key or ''
        self.merchant_name = merchant_name or ''
        self.status = status
        self.paid_by_user_id = paid_by_user_id
        self.paid_at = paid_at
        self.created_at = created_at or datetime.utcnow().isoformat()

    @staticmethod
    def generate_txn_code() -> str:
        return secrets.token_urlsafe(18)

    @staticmethod
    def create(merchant_user_id: int, amount: float, final_url: str,
               session_key: str = None, merchant_name: str = None) -> 'PaymentRequest':
        data = {
            'merchant_user_id': merchant_user_id,
            'amount': float(amount),
            'final_url': final_url,
            'session_key': session_key or '',
            'merchant_name': merchant_name or '',
            'txn_code': PaymentRequest.generate_txn_code(),
            'status': 'pending',
            'paid_by_user_id': None,
            'paid_at': None,
            'created_at': datetime.utcnow().isoformat()
        }
        result = db.insert('payment_requests', data)
        return PaymentRequest(**result)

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

    def mark_paid(self, paid_by_user_id: int):
        db_data = db._read_encrypted()
        reqs = db_data.get('payment_requests', [])
        for r in reqs:
            if r.get('id') == self.id:
                r['status'] = 'paid'
                r['paid_by_user_id'] = paid_by_user_id
                r['paid_at'] = datetime.utcnow().isoformat()
                self.status = 'paid'
                self.paid_by_user_id = paid_by_user_id
                self.paid_at = r['paid_at']
        db_data['payment_requests'] = reqs
        db._write_encrypted(db_data)

    def get_merchant(self) -> Optional[User]:
        return User.get_by_id(self.merchant_user_id)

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
        db_data = db._read_encrypted()
        holdings = db_data.get('share_holdings', [])
        for h in holdings:
            if h.get('id') == self.id:
                new_shares = h['shares'] + delta
                if new_shares < 0:
                    return False
                if price is not None and delta > 0 and new_shares > 0:
                    old_cost = (new_shares - delta) * h.get('avg_buy_price', 0.0)
                    new_cost = delta * price
                    h['avg_buy_price'] = (old_cost + new_cost) / new_shares
                    self.avg_buy_price = h['avg_buy_price']
                h['shares'] = new_shares
                self.shares = new_shares
                db_data['share_holdings'] = holdings
                db._write_encrypted(db_data)
                return True
        return False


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
        db_data = db._read_encrypted()
        orders = db_data.get('sell_orders', [])
        for o in orders:
            if o.get('id') == self.id:
                o['is_active'] = False
                self.is_active = False
                db_data['sell_orders'] = orders
                db._write_encrypted(db_data)
                return True
        return False

    def execute_partial(self, shares_bought: int) -> bool:
        db_data = db._read_encrypted()
        orders = db_data.get('sell_orders', [])
        for o in orders:
            if o.get('id') == self.id:
                remaining = o['shares'] - shares_bought
                o['shares'] = max(0, remaining)
                if remaining <= 0:
                    o['is_active'] = False
                self.shares = o['shares']
                db_data['sell_orders'] = orders
                db._write_encrypted(db_data)
                return True
        return False


class StockPriceHistory:
    def __init__(self, id: int, company_id: int, price: float, timestamp: str = None, **kwargs):
        self.id = id
        self.company_id = company_id
        self.price = price
        self.timestamp = timestamp or datetime.utcnow().isoformat()

    @staticmethod
    def create(company_id: int, price: float) -> 'StockPriceHistory':
        data = {
            'company_id': company_id,
            'price': round(price, 4),
            'timestamp': datetime.utcnow().isoformat()
        }
        result = db.insert('stock_price_history', data)
        return StockPriceHistory(**result)

    @staticmethod
    def get_recent(company_id: int, limit: int = 60) -> list:
        data = db._read_encrypted().get('stock_price_history', [])
        company_data = [StockPriceHistory(**h) for h in data if h.get('company_id') == company_id]
        company_data.sort(key=lambda x: x.timestamp)
        return company_data[-limit:]
