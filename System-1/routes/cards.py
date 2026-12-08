from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from models import User, PrepaidCard, CreditCard, Product, CartItem, CardRequest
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
    """Transfer money using card numbers"""
    if request.method == 'POST':
        sender_card = request.form.get('sender_card')
        receiver_card = request.form.get('receiver_card')
        amount = float(request.form.get('amount', 0))
        description = request.form.get('description', '')
        
        if not sender_card or not receiver_card:
            flash('Please provide card numbers', 'error')
            return redirect(url_for('cards.transfer_money'))
        
        if amount <= 0:
            flash('Invalid amount', 'error')
            return redirect(url_for('cards.transfer_money'))
        
        # Find sender card (prepaid only for transfers)
        sender = PrepaidCard.get_by_card_number(sender_card)
        if not sender or sender.user_id != current_user.id:
            flash('Invalid sender card', 'error')
            return redirect(url_for('cards.transfer_money'))
        
        # Find receiver card (can be prepaid or credit)
        receiver = PrepaidCard.get_by_card_number(receiver_card)
        if not receiver:
            # Try credit card
            receiver = CreditCard.get_by_card_number(receiver_card)
            if not receiver:
                flash('Invalid receiver card', 'error')
                return redirect(url_for('cards.transfer_money'))
        
        # Transfer money
        if sender.deduct_balance(amount, f'Transfer to {receiver_card}: {description}'):
            if isinstance(receiver, PrepaidCard):
                receiver.add_balance(amount, f'Transfer from {sender_card}: {description}')
            else:
                # Credit card payment
                receiver.make_payment(amount, f'Payment from {sender_card}: {description}')
            
            flash(f'Successfully transferred {amount:.2f} BRAD to card {receiver_card}', 'success')
        else:
            flash('Insufficient balance', 'error')
        
        return redirect(url_for('cards.transfer_money'))
    
    user_prepaid_cards = PrepaidCard.get_user_cards(current_user.id)
    return render_template('cards/transfer.html', prepaid_cards=user_prepaid_cards)

@cards_bp.route('/cards/load_balance', methods=['GET', 'POST'])
@login_required
def load_balance():
    """Load balance to prepaid card from bank account"""
    if request.method == 'POST':
        card_number = request.form.get('card_number')
        amount = float(request.form.get('amount', 0))
        
        if not card_number:
            flash('Please select a card', 'error')
            return redirect(url_for('cards.load_balance'))
        
        if amount <= 0:
            flash('Invalid amount', 'error')
            return redirect(url_for('cards.load_balance'))
        
        # Check if user has enough balance
        user = User.get_by_id(current_user.id)
        if not user or user.balance < amount:
            flash('Insufficient bank balance', 'error')
            return redirect(url_for('cards.load_balance'))
        
        # Find prepaid card
        card = PrepaidCard.get_by_card_number(card_number)
        if not card or card.user_id != current_user.id:
            flash('Invalid card', 'error')
            return redirect(url_for('cards.load_balance'))
        
        # Transfer from bank to card
        if user.update_balance(-amount, f'Load balance to prepaid card {card_number}'):
            card.add_balance(amount, f'Balance loaded from bank account')
            flash(f'Successfully loaded {amount:.2f} BRAD to card {card_number}', 'success')
        else:
            flash('Transaction failed', 'error')
        
        return redirect(url_for('cards.load_balance'))
    
    user_prepaid_cards = PrepaidCard.get_user_cards(current_user.id)
    return render_template('cards/load_balance.html', prepaid_cards=user_prepaid_cards)

@cards_bp.route('/cards/checkout', methods=['POST'])
@login_required
def card_checkout():
    """Process shopping cart checkout with card payment"""
    card_number = request.form.get('card_number')
    card_type = request.form.get('card_type')
    
    # Get cart items
    cart_items = CartItem.get_user_cart(current_user.id)
    if not cart_items:
        flash('Your cart is empty', 'error')
        return redirect(url_for('products.cart'))
    
    # Calculate total
    total_amount = sum(item.get_total_price() for item in cart_items)
    
    # Find and validate card
    if not card_number:
        flash('Card number is required', 'error')
        return redirect(url_for('products.cart'))
        
    if card_type == 'prepaid':
        card = PrepaidCard.get_by_card_number(str(card_number))
        if not card or card.user_id != current_user.id or not card.is_active:
            flash('Invalid prepaid card', 'error')
            return redirect(url_for('products.cart'))
        
        if card.balance < total_amount:
            flash('Insufficient card balance', 'error')
            return redirect(url_for('products.cart'))
        
        # Process payment
        if card.deduct_balance(total_amount, 'Shopping cart payment'):
            process_cart_purchase(cart_items, card_number, 'prepaid')
            flash(f'Payment successful! Paid {total_amount:.2f} BRAD with prepaid card', 'success')
        else:
            flash('Payment failed', 'error')
    
    elif card_type == 'credit':
        card = CreditCard.get_by_card_number(str(card_number))
        if not card or card.user_id != current_user.id or not card.is_active:
            flash('Invalid credit card', 'error')
            return redirect(url_for('products.cart'))
        
        if card.available_credit < total_amount:
            flash('Insufficient credit limit', 'error')
            return redirect(url_for('products.cart'))
        
        # Process payment
        if card.make_purchase(total_amount, 'Shopping cart payment'):
            process_cart_purchase(cart_items, card_number, 'credit')
            flash(f'Payment successful! Charged {total_amount:.2f} BRAD to credit card', 'success')
        else:
            flash('Payment failed', 'error')
    
    return redirect(url_for('products.my_orders'))

def process_cart_purchase(cart_items, card_number, card_type):
    """Process the actual purchase and clear cart"""
    from models import Order
    
    for item in cart_items:
        item_details = item.get_item_details()
        
        if item.item_type == 'product':
            product = Product.get_by_id(item.item_id)
            if product and product.quantity >= item.quantity:
                # Create order
                Order.create(
                    product_id=product.id,
                    buyer_id=item.user_id,
                    seller_id=product.seller_id,
                    amount=item.get_total_price(),
                    quantity=item.quantity
                )
                
                # Update product quantity
                product.update_quantity(-item.quantity)
        
        elif item.item_type == 'ticket':
            from models import Ticket, UserTicket
            ticket = Ticket.get_by_id(item.item_id)
            if ticket:
                for _ in range(item.quantity):
                    UserTicket.create(item.user_id, ticket.id)
        
        elif item.item_type == 'voucher':
            from models import Voucher
            Voucher.create(item.voucher_amount, item.user_id)
    
    # Clear cart
    CartItem.clear_user_cart(cart_items[0].user_id)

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
        flash(f'{card_request.card_type.title()} card created and issued to user', 'success')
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
        flash(f'Prepaid card {card.card_number} created successfully', 'success')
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
        flash(f'Credit card {card.card_number} created successfully', 'success')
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
        
        if not card_holder_name or not pin:
            flash('Card holder name and PIN are required', 'error')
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
        
        if not card_holder_name or not pin or not credit_limit_str or not interest_rate_str:
            flash('All fields are required', 'error')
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