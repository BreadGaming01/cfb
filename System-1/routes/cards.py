from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from models import (User, PrepaidCard, CreditCard, Product, CartItem, CardRequest,
                    _append_transaction, _append_card_ledger)
from utils.db import db
from functools import wraps

cards_bp = Blueprint('cards', __name__)

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('Access denied. Admin privileges required.', 'error')
            return redirect(url_for('auth.login'))
        return f(*args, **kwargs)
    return decorated_function

# User Card Management Routes

@cards_bp.route('/cards')
@login_required
def my_cards():
    """User's card dashboard"""
    prepaid_cards = PrepaidCard.get_user_cards(current_user.id)
    credit_cards = CreditCard.get_user_cards(current_user.id)
    card_requests = CardRequest.get_user_requests(current_user.id)
    
    return render_template('cards/my_cards.html', 
                         prepaid_cards=prepaid_cards, 
                         credit_cards=credit_cards,
                         card_requests=card_requests)

@cards_bp.route('/cards/request', methods=['GET', 'POST'])
@login_required
def request_card():
    """Request a new card (prepaid only for users)"""
    if request.method == 'POST':
        from models import Notice
        
        card_type = request.form.get('card_type')
        initial_balance = float(request.form.get('initial_balance', 0))
        
        # Users can only request prepaid cards
        if card_type != 'prepaid':
            flash('Users can only request prepaid cards. Contact admin for credit cards.', 'error')
            return redirect(url_for('cards.request_card'))
        
        # Create card request
        card_req = CardRequest.create(current_user.id, card_type, initial_balance, 0)
        
        # Send notification to all admins
        try:
            all_users = User.get_all()
            admins = [u for u in all_users if u.is_admin]
            
            title = f"New Card Request - {current_user.username}"
            content = f"{current_user.username} has requested a {card_type.title()} card with initial balance of {initial_balance} BRAD. Request ID: {card_req.id}"
            
            for admin in admins:
                Notice.create(title, content, admin.id, current_user.id)
        except Exception as e:
            # Log error but don't fail the card request
            import logging
            logging.getLogger('cards').error(f"Error creating admin notification: {str(e)}")
        
        flash('Prepaid card request submitted successfully! Admin will review it.', 'success')
        return redirect(url_for('cards.my_cards'))
    
    return render_template('cards/request_card.html')

@cards_bp.route('/cards/transfer', methods=['GET', 'POST'])
@login_required
def transfer_money():
    """Transfer money between cards atomically."""
    if request.method == 'POST':
        sender_card = (request.form.get('sender_card') or '').strip()
        receiver_card = (request.form.get('receiver_card') or '').strip()
        description = (request.form.get('description') or '').strip()
        try:
            amount = round(float(request.form.get('amount', 0)), 2)
        except (TypeError, ValueError):
            amount = 0

        if not sender_card or not receiver_card:
            flash('Please provide card numbers', 'error')
            return redirect(url_for('cards.transfer_money'))
        if amount <= 0:
            flash('Invalid amount', 'error')
            return redirect(url_for('cards.transfer_money'))
        if sender_card == receiver_card:
            flash('Sender and receiver cards must be different', 'error')
            return redirect(url_for('cards.transfer_money'))

        with db.atomic() as data:
            sender = next((c for c in data.get('prepaid_cards', [])
                           if str(c.get('card_number')) == sender_card), None)
            if sender is None or sender.get('user_id') != current_user.id or not sender.get('is_active', True):
                flash('Invalid sender card', 'error')
                return redirect(url_for('cards.transfer_money'))
            if float(sender.get('balance', 0)) < amount:
                flash('Insufficient balance', 'error')
                return redirect(url_for('cards.transfer_money'))

            receiver = next((c for c in data.get('prepaid_cards', [])
                             if str(c.get('card_number')) == receiver_card), None)
            receiver_type = 'prepaid'
            if receiver is None:
                receiver = next((c for c in data.get('credit_cards', [])
                                 if str(c.get('card_number')) == receiver_card), None)
                receiver_type = 'credit'
            if receiver is None or not receiver.get('is_active', True):
                flash('Invalid receiver card', 'error')
                return redirect(url_for('cards.transfer_money'))
            if receiver_type == 'credit' and float(receiver.get('outstanding_balance', 0)) < amount:
                flash('Transfer exceeds the credit card outstanding balance', 'error')
                return redirect(url_for('cards.transfer_money'))

            sender['balance'] = round(float(sender.get('balance', 0)) - amount, 2)
            _append_card_ledger(data, current_user.id, sender_card, 'prepaid', amount, 'debit',
                                f'Transfer to {receiver_card}: {description}')
            if receiver_type == 'prepaid':
                receiver['balance'] = round(float(receiver.get('balance', 0)) + amount, 2)
                _append_card_ledger(data, receiver.get('user_id'), receiver_card, 'prepaid', amount,
                                    'credit', f'Transfer from {sender_card}: {description}')
            else:
                receiver['outstanding_balance'] = round(float(receiver.get('outstanding_balance', 0)) - amount, 2)
                receiver['available_credit'] = round(float(receiver.get('available_credit', 0)) + amount, 2)
                _append_card_ledger(data, receiver.get('user_id'), receiver_card, 'credit', amount,
                                    'credit', f'Payment from {sender_card}: {description}')

        flash(f'Successfully transferred {amount:.2f} BRAD to card {receiver_card}', 'success')
        return redirect(url_for('cards.transfer_money'))

    user_prepaid_cards = PrepaidCard.get_user_cards(current_user.id)
    return render_template('cards/transfer.html', prepaid_cards=user_prepaid_cards)


@cards_bp.route('/cards/load_balance', methods=['GET', 'POST'])
@login_required
def load_balance():
    """Load balance to a prepaid card from the bank account atomically."""
    if request.method == 'POST':
        card_number = (request.form.get('card_number') or '').strip()
        try:
            amount = round(float(request.form.get('amount', 0)), 2)
        except (TypeError, ValueError):
            amount = 0
        if not card_number:
            flash('Please select a card', 'error')
            return redirect(url_for('cards.load_balance'))
        if amount <= 0:
            flash('Invalid amount', 'error')
            return redirect(url_for('cards.load_balance'))

        with db.atomic() as data:
            user = next((u for u in data.get('users', []) if u.get('id') == current_user.id), None)
            card = next((c for c in data.get('prepaid_cards', [])
                         if str(c.get('card_number')) == card_number), None)
            if user is None or user.get('is_frozen'):
                flash('Account unavailable', 'error')
                return redirect(url_for('cards.load_balance'))
            if card is None or card.get('user_id') != current_user.id or not card.get('is_active', True):
                flash('Invalid card', 'error')
                return redirect(url_for('cards.load_balance'))
            if float(user.get('balance', 0)) < amount:
                flash('Insufficient bank balance', 'error')
                return redirect(url_for('cards.load_balance'))

            user['balance'] = round(float(user.get('balance', 0)) - amount, 2)
            card['balance'] = round(float(card.get('balance', 0)) + amount, 2)
            _append_transaction(data, user['id'], 'debit', amount, user['balance'],
                                f'Load balance to prepaid card {card_number}')
            _append_card_ledger(data, user['id'], card_number, 'prepaid', amount, 'credit',
                                'Balance loaded from bank account')
            current_user.balance = user['balance']

        flash(f'Successfully loaded {amount:.2f} BRAD to card {card_number}', 'success')
        return redirect(url_for('cards.load_balance'))

    user_prepaid_cards = PrepaidCard.get_user_cards(current_user.id)
    return render_template('cards/load_balance.html', prepaid_cards=user_prepaid_cards)


@cards_bp.route('/cards/checkout', methods=['POST'])
@login_required
def card_checkout():
    """Process shopping cart checkout with a card, paying sellers atomically."""
    card_number = (request.form.get('card_number') or '').strip()
    card_type = request.form.get('card_type')
    card_pin = (request.form.get('card_pin') or '').strip()

    cart_items = CartItem.get_user_cart(current_user.id)
    if not cart_items:
        flash('Your cart is empty', 'error')
        return redirect(url_for('products.cart'))
    total_amount = round(sum(item.get_total_price() for item in cart_items), 2)

    card = PrepaidCard.get_by_card_number(card_number) if card_type == 'prepaid' else \
        CreditCard.get_by_card_number(card_number) if card_type == 'credit' else None
    if not card or card.user_id != current_user.id or not card.is_active:
        flash('Invalid card', 'error')
        return redirect(url_for('products.cart'))
    if not card_pin or not card.verify_pin(card_pin):
        flash('Invalid PIN', 'error')
        return redirect(url_for('products.cart'))
    available = card.balance if card_type == 'prepaid' else card.available_credit
    if available < total_amount:
        flash('Insufficient card funds', 'error')
        return redirect(url_for('products.cart'))

    payment_method = 'prepaid_card' if card_type == 'prepaid' else 'credit_card'
    for item in cart_items:
        if item.item_type == 'product':
            ok, _, message = Product.purchase(item.item_id, current_user.id, item.quantity,
                                              payment_method, card_number)
            if not ok:
                flash(message, 'error')
                return redirect(url_for('products.cart'))
        elif item.item_type == 'ticket':
            from models import Ticket, UserTicket
            ticket = Ticket.get_by_id(item.item_id)
            if not ticket:
                flash('A ticket in your cart is no longer available.', 'error')
                return redirect(url_for('products.cart'))
            cost = round(ticket.price * item.quantity, 2)
            if not _charge_card(card, card_type, cost, f'Ticket purchase: {ticket.name}'):
                flash('Card payment failed.', 'error')
                return redirect(url_for('products.cart'))
            for _ in range(item.quantity):
                UserTicket.create(current_user.id, ticket.id)
        elif item.item_type == 'voucher':
            from models import Voucher
            cost = round(float(item.voucher_amount or 0), 2)
            if not _charge_card(card, card_type, cost, 'Voucher purchase'):
                flash('Card payment failed.', 'error')
                return redirect(url_for('products.cart'))
            Voucher.create(cost, current_user.id)

    CartItem.clear_user_cart(current_user.id)
    flash(f'Payment successful! Paid {total_amount:.2f} BRAD with {card_type} card', 'success')
    return redirect(url_for('products.my_orders'))


def _charge_card(card, card_type: str, amount: float, description: str) -> bool:
    if amount <= 0:
        return True
    if card_type == 'prepaid':
        return card.deduct_balance(amount, description)
    return card.make_purchase(amount, description)


# Admin Card Management Routes

@cards_bp.route('/admin/cards')
@login_required
@admin_required
def admin_cards():
    """Admin card management dashboard"""
    prepaid_cards = PrepaidCard.get_all()
    credit_cards = CreditCard.get_all()
    card_requests = CardRequest.get_all()
    
    return render_template('admin/cards_dashboard.html', 
                         prepaid_cards=prepaid_cards, 
                         credit_cards=credit_cards,
                         card_requests=card_requests)

@cards_bp.route('/admin/cards/requests/<int:request_id>/approve', methods=['POST'])
@login_required
@admin_required
def admin_approve_card_request(request_id):
    """Approve a card request"""
    card_request = CardRequest.get_by_id(request_id)
    if not card_request:
        flash('Request not found', 'error')
        return redirect(url_for('cards.admin_cards'))
    
    admin_notes = request.form.get('admin_notes', '')
    if card_request.approve(current_user.id, admin_notes):
        message = f'{card_request.card_type.title()} card created and issued to user.'
        if getattr(card_request, 'plain_pin', None):
            message += f' One-time PIN: {card_request.plain_pin} (share securely; it is not stored in plain text).'
        flash(message, 'success')
    else:
        flash('Failed to approve request', 'error')
    
    return redirect(url_for('cards.admin_cards'))

@cards_bp.route('/admin/cards/requests/<int:request_id>/reject', methods=['POST'])
@login_required
@admin_required
def admin_reject_card_request(request_id):
    """Reject a card request"""
    card_request = CardRequest.get_by_id(request_id)
    if not card_request:
        flash('Request not found', 'error')
        return redirect(url_for('cards.admin_cards'))
    
    admin_notes = request.form.get('admin_notes', '')
    if card_request.reject(current_user.id, admin_notes):
        flash('Card request rejected', 'success')
    else:
        flash('Failed to reject request', 'error')
    
    return redirect(url_for('cards.admin_cards'))

@cards_bp.route('/admin/cards/prepaid/create', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_create_prepaid():
    """Create new prepaid card"""
    if request.method == 'POST':
        user_id_str = request.form.get('user_id')
        initial_balance_str = request.form.get('initial_balance', '0')
        card_holder_name = request.form.get('card_holder_name')
        
        if not user_id_str or not card_holder_name:
            flash('User ID and card holder name are required', 'error')
            return redirect(url_for('cards.admin_create_prepaid'))
        
        try:
            user_id = int(user_id_str)
            initial_balance = float(initial_balance_str)
        except (ValueError, TypeError):
            flash('Invalid user ID or balance amount', 'error')
            return redirect(url_for('cards.admin_create_prepaid'))
        
        user = User.get_by_id(user_id)
        if not user:
            flash('User not found', 'error')
            return redirect(url_for('cards.admin_create_prepaid'))
        
        card = PrepaidCard.create(user_id, initial_balance, card_holder_name)
        flash(f'Prepaid card {card.card_number} created. One-time PIN: {card.plain_pin}', 'success')
        return redirect(url_for('cards.admin_cards'))
    
    users = User.get_all()
    return render_template('admin/create_prepaid_card.html', users=users)

@cards_bp.route('/admin/cards/credit/create', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_create_credit():
    """Create new credit card"""
    if request.method == 'POST':
        user_id_str = request.form.get('user_id')
        credit_limit_str = request.form.get('credit_limit')
        interest_rate_str = request.form.get('interest_rate', '18.0')
        card_holder_name = request.form.get('card_holder_name')
        
        if not user_id_str or not credit_limit_str or not card_holder_name:
            flash('All fields are required', 'error')
            return redirect(url_for('cards.admin_create_credit'))
        
        try:
            user_id = int(user_id_str)
            credit_limit = float(credit_limit_str)
            interest_rate = float(interest_rate_str)
        except (ValueError, TypeError):
            flash('Invalid numeric values provided', 'error')
            return redirect(url_for('cards.admin_create_credit'))
        
        user = User.get_by_id(user_id)
        if not user:
            flash('User not found', 'error')
            return redirect(url_for('cards.admin_create_credit'))
        
        card = CreditCard.create(user_id, credit_limit, card_holder_name, interest_rate)
        flash(f'Credit card {card.card_number} created. One-time PIN: {card.plain_pin}', 'success')
        return redirect(url_for('cards.admin_cards'))
    
    users = User.get_all()
    return render_template('admin/create_credit_card.html', users=users)

@cards_bp.route('/admin/cards/prepaid/<card_number>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_edit_prepaid(card_number):
    """Edit prepaid card"""
    card = PrepaidCard.get_by_card_number(card_number)
    if not card:
        flash('Card not found', 'error')
        return redirect(url_for('cards.admin_cards'))
    
    if request.method == 'POST':
        card_holder_name = request.form.get('card_holder_name')
        pin = request.form.get('pin')
        balance_change_str = request.form.get('balance_change', '0')
        
        if not card_holder_name:
            flash('Card holder name is required', 'error')
            return redirect(url_for('cards.admin_edit_prepaid', card_number=card_number))
        if pin and (len(pin) != 4 or not pin.isdigit()):
            flash('PIN must be exactly 4 digits.', 'error')
            return redirect(url_for('cards.admin_edit_prepaid', card_number=card_number))
        
        try:
            balance_change = float(balance_change_str)
        except (ValueError, TypeError):
            flash('Invalid balance change amount', 'error')
            return redirect(url_for('cards.admin_edit_prepaid', card_number=card_number))
        
        card.update_details(str(card_holder_name), str(pin))
        
        if balance_change != 0:
            if balance_change > 0:
                card.add_balance(balance_change, 'Admin balance adjustment')
            else:
                card.deduct_balance(abs(balance_change), 'Admin balance adjustment')
        
        flash('Prepaid card updated successfully', 'success')
        return redirect(url_for('cards.admin_cards'))
    
    return render_template('admin/edit_prepaid_card.html', card=card)

@cards_bp.route('/admin/cards/credit/<card_number>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_edit_credit(card_number):
    """Edit credit card"""
    card = CreditCard.get_by_card_number(card_number)
    if not card:
        flash('Card not found', 'error')
        return redirect(url_for('cards.admin_cards'))
    
    if request.method == 'POST':
        card_holder_name = request.form.get('card_holder_name')
        pin = request.form.get('pin')
        credit_limit_str = request.form.get('credit_limit')
        interest_rate_str = request.form.get('interest_rate')
        
        if not card_holder_name or not credit_limit_str or not interest_rate_str:
            flash('Card holder name, credit limit and interest rate are required', 'error')
            return redirect(url_for('cards.admin_edit_credit', card_number=card_number))
        if pin and (len(pin) != 4 or not pin.isdigit()):
            flash('PIN must be exactly 4 digits.', 'error')
            return redirect(url_for('cards.admin_edit_credit', card_number=card_number))
        
        try:
            credit_limit = float(credit_limit_str)
            interest_rate = float(interest_rate_str)
        except (ValueError, TypeError):
            flash('Invalid numeric values provided', 'error')
            return redirect(url_for('cards.admin_edit_credit', card_number=card_number))
        
        card.update_details(str(card_holder_name), str(pin))
        card.update_limit(credit_limit)
        card.update_interest_rate(interest_rate)
        
        flash('Credit card updated successfully', 'success')
        return redirect(url_for('cards.admin_cards'))
    
    return render_template('admin/edit_credit_card.html', card=card)

@cards_bp.route('/admin/cards/<card_type>/<card_number>/deactivate', methods=['POST'])
@login_required
@admin_required
def admin_deactivate_card(card_type, card_number):
    """Deactivate a card"""
    if card_type == 'prepaid':
        card = PrepaidCard.get_by_card_number(card_number)
    else:
        card = CreditCard.get_by_card_number(card_number)
    
    if card:
        card.deactivate()
        flash(f'{card_type.title()} card {card_number} deactivated successfully', 'success')
    else:
        flash('Card not found', 'error')
    
    return redirect(url_for('cards.admin_cards'))

@cards_bp.route('/api/cards/validate/<card_number>')
@login_required
def validate_card(card_number):
    """API endpoint to validate card number and return card info"""
    prepaid = PrepaidCard.get_by_card_number(card_number)
    credit = CreditCard.get_by_card_number(card_number)
    
    if prepaid and prepaid.user_id != current_user.id and not current_user.is_admin:
        return jsonify({'valid': False}), 403
    if credit and credit.user_id != current_user.id and not current_user.is_admin:
        return jsonify({'valid': False}), 403

    if prepaid:
        return jsonify({
            'valid': True,
            'type': 'prepaid',
            'holder_name': prepaid.card_holder_name or 'N/A',
            'balance': prepaid.balance,
            'is_active': prepaid.is_active
        })
    elif credit:
        return jsonify({
            'valid': True,
            'type': 'credit',
            'holder_name': credit.card_holder_name or 'N/A',
            'available_credit': credit.available_credit,
            'is_active': credit.is_active
        })
    else:
        return jsonify({'valid': False})