import math
from datetime import datetime

from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from werkzeug.security import check_password_hash
from models import Product, Order, User, CartItem, PrepaidCard, CreditCard
from utils.email_sender import send_transaction_email, send_product_order_email
from utils.db import db
from utils.security import UploadError, save_upload

products_bp = Blueprint('products', __name__)

class _CheckoutError(Exception):
    """Raised to roll back a cart checkout after a partial failure."""

def save_product_image(file):
    """Validate and save a product image, returning its relative static path."""
    if not file or not file.filename:
        return None
    try:
        return save_upload(file, "product_images")
    except UploadError:
        return None

@products_bp.route('/products')
def products_list():
    """List all available products"""
    products = Product.get_all()
    return render_template('products/list.html', products=products)

@products_bp.route('/products/my')
@login_required
def my_products():
    """List user's products"""
    products = Product.get_user_products(current_user.id)
    return render_template('products/my_products.html', products=products)

@products_bp.route('/products/add', methods=['GET', 'POST'])
@login_required
def add_product():
    """Add a new product"""
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        category = request.form.get('category', 'General')
        
        try:
            price = float(request.form.get('price', 0))
            quantity = int(request.form.get('quantity', 1))
            
            if not name or not description:
                flash('Name and description are required', 'error')
            elif not math.isfinite(price) or price <= 0:
                flash('Price must be a valid number greater than 0', 'error')
            elif quantity <= 0:
                flash('Quantity must be greater than 0', 'error')
            else:
                # Handle image upload
                image_url = None
                if 'product_image' in request.files:
                    file = request.files['product_image']
                    if file.filename != '':
                        image_url = save_product_image(file)
                        if not image_url:
                            flash('Invalid image file. Please upload PNG, JPG, JPEG, GIF, or WEBP files.', 'error')
                            return render_template('products/add_product.html')
                
                Product.create(name, description, price, current_user.id, quantity, image_url or "", category)
                flash('Product added successfully', 'success')
                return redirect(url_for('products.my_products'))
        except ValueError:
            flash('Please enter valid price and quantity values', 'error')
            
    return render_template('products/add_product.html')

@products_bp.route('/products/buy/<int:product_id>', methods=['POST'])
@login_required
def buy_product(product_id):
    """Purchase a product"""
    product = Product.get_by_id(product_id)
    
    if not product:
        flash('Product not found', 'error')
        return redirect(url_for('products.products_list'))
        
    if product.seller_id == current_user.id:
        flash('You cannot buy your own product', 'error')
        return redirect(url_for('products.products_list'))
    
    # Check if product is in stock
    if product.quantity <= 0:
        flash('This product is out of stock', 'error')
        return redirect(url_for('products.products_list'))

    # Get the quantity from form
    try:
        quantity = int(request.form.get('quantity', 1))
        if quantity <= 0:
            flash('Quantity must be greater than 0', 'error')
            return redirect(url_for('products.products_list'))
            
        if quantity > product.quantity:
            flash(f'Only {product.quantity} units available', 'error')
            return redirect(url_for('products.products_list'))
    except ValueError:
        flash('Please enter a valid quantity', 'error')
        return redirect(url_for('products.products_list'))

    seller = User.get_by_id(product.seller_id)
    if not seller:
        flash('Error processing purchase', 'error')
        return redirect(url_for('products.products_list'))

    # Calculate total price
    total_price = product.price * quantity

    # Redirect to payment confirmation page
    return redirect(url_for('products.buy_confirmation', 
                          product_id=product_id, 
                          quantity=quantity))

@products_bp.route('/products/buy/<int:product_id>/confirm', methods=['GET', 'POST'])
@login_required
def buy_confirmation(product_id):
    """Product purchase confirmation with payment method selection"""
    product = Product.get_by_id(product_id)
    
    if not product:
        flash('Product not found', 'error')
        return redirect(url_for('products.products_list'))
        
    if product.seller_id == current_user.id:
        flash('You cannot buy your own product', 'error')
        return redirect(url_for('products.products_list'))
    
    # Get quantity from URL parameter
    try:
        quantity = int(request.args.get('quantity', 1))
        if quantity <= 0 or quantity > product.quantity:
            flash('Invalid quantity', 'error')
            return redirect(url_for('products.products_list'))
    except ValueError:
        flash('Invalid quantity', 'error')
        return redirect(url_for('products.products_list'))
    
    total_cost = product.price * quantity
    
    if request.method == 'GET':
        # Show confirmation page with payment options (allow anyone to use any card with PIN)
        from models import PrepaidCard, CreditCard
        user_prepaid_cards = [card for card in PrepaidCard.get_user_cards(current_user.id) if card.is_active]
        user_credit_cards = [card for card in CreditCard.get_user_cards(current_user.id) if card.is_active]
        
        return render_template('products/buy_confirmation.html',
                             product=product,
                             quantity=quantity,
                             total_cost=total_cost,
                             prepaid_cards=user_prepaid_cards,
                             credit_cards=user_credit_cards,
                             user_balance=current_user.balance)
    
    # POST method - process payment
    payment_method = request.form.get('payment_method')
    card_number = (request.form.get('card_number') or '').strip()
    card_pin = (request.form.get('card_pin') or '').strip()

    if payment_method in ('prepaid_card', 'credit_card'):
        card = (PrepaidCard if payment_method == 'prepaid_card' else CreditCard).get_by_card_number(card_number)
        if not card or not card.is_active or card.user_id != current_user.id:
            flash('Invalid card. Use a card that belongs to your account.', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
        if not card_pin or not card.verify_pin(card_pin):
            flash('Invalid PIN', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
    elif payment_method != 'balance':
        flash('Invalid payment method', 'error')
        return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))

    ok, total_cost, message = Product.purchase(
        product_id=product_id, buyer_id=current_user.id, quantity=quantity,
        payment_method=payment_method, card_number=card_number,
    )
    if not ok:
        flash(message, 'error')
        return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))

    seller = User.get_by_id(product.seller_id)
    if seller:
        send_product_order_email(
            user_email=current_user.email,
            username=current_user.username,
            product_name=product.name,
            quantity=quantity,
            total_price=total_cost,
            order_date=datetime.utcnow().isoformat(),
            seller_username=seller.username,
        )
        send_product_order_email(
            user_email=seller.email,
            username=seller.username,
            product_name=product.name,
            quantity=quantity,
            total_price=total_cost,
            order_date=datetime.utcnow().isoformat(),
            seller_username=seller.username,
        )

    flash(f'Purchase successful! Paid {total_cost:.2f} BRAD with {payment_method.replace("_", " ").title()}', 'success')
    return redirect(url_for('products.my_orders'))


@products_bp.route('/products/edit/<int:product_id>', methods=['GET', 'POST'])
@login_required
def edit_product(product_id):
    """Edit a product"""
    product = Product.get_by_id(product_id)
    
    if not product:
        flash('Product not found', 'error')
        return redirect(url_for('products.my_products'))
    
    if product.seller_id != current_user.id:
        flash('You can only edit your own products', 'error')
        return redirect(url_for('products.my_products'))
    
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        category = request.form.get('category', 'General')
        
        try:
            price = float(request.form.get('price', 0))
            quantity = int(request.form.get('quantity', 1))
            
            if not name or not description:
                flash('Name and description are required', 'error')
            elif not math.isfinite(price) or price <= 0:
                flash('Price must be a valid number greater than 0', 'error')
            elif quantity < 0:
                flash('Quantity cannot be negative', 'error')
            else:
                # Handle image upload
                image_url = product.image_url  # Keep existing image by default
                if 'product_image' in request.files:
                    file = request.files['product_image']
                    if file.filename != '':
                        new_image_url = save_product_image(file)
                        if new_image_url:
                            image_url = new_image_url
                        else:
                            flash('Invalid image file. Please upload PNG, JPG, JPEG, GIF, or WEBP files.', 'error')
                            return render_template('products/edit_product.html', product=product)
                
                if product.update(name=name, description=description, price=price, 
                                quantity=quantity, image_url=image_url, category=category):
                    flash('Product updated successfully', 'success')
                    return redirect(url_for('products.my_products'))
                else:
                    flash('Error updating product', 'error')
        except ValueError:
            flash('Please enter valid price and quantity values', 'error')
    
    return render_template('products/edit_product.html', product=product)

@products_bp.route('/products/remove/<int:product_id>', methods=['POST'])
@login_required
def remove_product(product_id):
    """Remove a product (set it to inactive)"""
    product = Product.get_by_id(product_id)
    
    if not product:
        flash('Product not found', 'error')
        return redirect(url_for('products.my_products'))
    
    if product.seller_id != current_user.id:
        flash('You can only remove your own products', 'error')
        return redirect(url_for('products.my_products'))
    
    if product.remove():
        flash('Product removed successfully', 'success')
    else:
        flash('Error removing product', 'error')
    
    return redirect(url_for('products.my_products'))

@products_bp.route('/orders')
@login_required
def my_orders():
    """View user's orders (both buying and selling)"""
    bought_orders = Order.get_buyer_orders(current_user.id)
    sold_orders = Order.get_seller_orders(current_user.id)
    return render_template('products/orders.html', 
                         bought_orders=bought_orders, 
                         sold_orders=sold_orders)

# Shopping Cart Routes
@products_bp.route('/cart')
@login_required
def cart():
    """View universal shopping cart"""
    cart_items = CartItem.get_user_cart(current_user.id)
    cart_data = []
    total_price = 0
    
    for item in cart_items:
        item_details = item.get_item_details()
        item_total = item.get_total_price()
        
        if item_details['name'] != 'Unknown Item':  # Valid item
            cart_data.append({
                'cart_item': item,
                'details': item_details,
                'item_total': item_total
            })
            total_price += item_total
    
    return render_template('products/cart.html', 
                         cart_data=cart_data, 
                         total_price=total_price)

@products_bp.route('/cart/add/<int:product_id>', methods=['POST'])
@login_required
def add_to_cart(product_id):
    """Add product to cart"""
    product = Product.get_by_id(product_id)
    
    if not product or not product.is_active:
        return jsonify({'success': False, 'message': 'Product not found'})
    
    if product.seller_id == current_user.id:
        return jsonify({'success': False, 'message': 'Cannot add your own product to cart'})
    
    quantity = int(request.form.get('quantity', 1))
    
    if quantity <= 0:
        return jsonify({'success': False, 'message': 'Invalid quantity'})
    
    if quantity > product.quantity:
        return jsonify({'success': False, 'message': f'Only {product.quantity} units available'})
    
    # Check if item already in cart
    existing_item = CartItem.get_by_user_and_item(current_user.id, 'product', product_id)
    
    if existing_item:
        new_quantity = existing_item.quantity + quantity
        if new_quantity > product.quantity:
            return jsonify({'success': False, 'message': f'Cannot add {quantity} more. Only {product.quantity - existing_item.quantity} more units available'})
        
        existing_item.update_quantity(new_quantity)
        return jsonify({'success': True, 'message': f'Updated quantity to {new_quantity}'})
    else:
        CartItem.create(current_user.id, 'product', product_id, quantity)
        return jsonify({'success': True, 'message': 'Product added to cart'})

@products_bp.route('/cart/update/<int:cart_item_id>', methods=['POST'])
@login_required
def update_cart_item(cart_item_id):
    """Update cart item quantity"""
    # Get cart item from database directly using cart_item_id
    
    # Get cart item from database directly
    from utils.db import SecureJSONDB
    db = SecureJSONDB()
    data = db._read_encrypted()
    cart_items = data.get('cart_items', [])
    
    cart_item_data = None
    for item in cart_items:
        if item['id'] == cart_item_id and item['user_id'] == current_user.id:
            cart_item_data = item
            break
    
    if not cart_item_data:
        flash('Cart item not found', 'error')
        return redirect(url_for('products.cart'))
    
    cart_item = CartItem(**cart_item_data)
    quantity = int(request.form.get('quantity', 1))
    
    if quantity <= 0:
        cart_item.remove()
        flash('Item removed from cart', 'success')
    else:
        # Validate quantity for products
        if cart_item.item_type == 'product':
            product = Product.get_by_id(cart_item.item_id)
            if not product:
                flash('Product not found', 'error')
                return redirect(url_for('products.cart'))
            
            if quantity > product.quantity:
                flash(f'Only {product.quantity} units available', 'error')
                return redirect(url_for('products.cart'))
        
        cart_item.update_quantity(quantity)
        flash('Cart updated', 'success')
    
    return redirect(url_for('products.cart'))

@products_bp.route('/cart/remove/<int:cart_item_id>', methods=['POST'])
@login_required
def remove_from_cart(cart_item_id):
    """Remove item from cart"""
    from utils.db import SecureJSONDB
    db = SecureJSONDB()
    data = db._read_encrypted()
    cart_items = data.get('cart_items', [])
    
    cart_item_data = None
    for item in cart_items:
        if item['id'] == cart_item_id and item['user_id'] == current_user.id:
            cart_item_data = item
            break
    
    if cart_item_data:
        cart_item = CartItem(**cart_item_data)
        cart_item.remove()
        flash('Item removed from cart', 'success')
    else:
        flash('Cart item not found', 'error')
    
    return redirect(url_for('products.cart'))

@products_bp.route('/cart/checkout', methods=['GET', 'POST'])
@login_required
def checkout():
    """Checkout cart items (products, tickets, and vouchers)"""
    from models import Ticket, UserTicket, Voucher, PrepaidCard, CreditCard
    from utils.email_sender import send_ticket_email
    from datetime import datetime, timedelta
    
    cart_items = CartItem.get_user_cart(current_user.id)
    
    if request.method == 'GET':
        # Show checkout page with payment options
        if not cart_items:
            flash('Your cart is empty', 'error')
            return redirect(url_for('products.cart'))
        
        # Calculate totals
        total_cost = 0
        cart_data = []
        
        for item in cart_items:
            item_details = item.get_item_details()
            item_total = item.get_total_price()
            total_cost += item_total
            
            if item_details['name'] != 'Unknown Item':
                cart_data.append({
                    'cart_item': item,
                    'details': item_details,
                    'item_total': item_total
                })
        
        shopping_charge = total_cost * 0.18
        total_with_charges = total_cost + shopping_charge
        
        # Get all active cards for payment options (allow anyone to use any card with PIN)
        from models import PrepaidCard, CreditCard
        user_prepaid_cards = [card for card in PrepaidCard.get_user_cards(current_user.id) if card.is_active]
        user_credit_cards = [card for card in CreditCard.get_user_cards(current_user.id) if card.is_active]
        
        return render_template('products/checkout.html',
                             cart_data=cart_data,
                             total_cost=total_cost,
                             shopping_charge=shopping_charge,
                             total_with_charges=total_with_charges,
                             prepaid_cards=user_prepaid_cards,
                             credit_cards=user_credit_cards,
                             user_balance=current_user.balance)
    
    # POST method - process payment
    payment_method = request.form.get('payment_method')
    card_number = request.form.get('card_number')
    card_pin = (request.form.get('card_pin') or '').strip()
    
    if not cart_items:
        flash('Your cart is empty', 'error')
        return redirect(url_for('products.cart'))
    
    # Calculate totals
    total_cost = 0
    items_to_process = []
    
    # Validate all items and calculate total
    for item in cart_items:
        item_details = item.get_item_details()
        item_total = item.get_total_price()
        total_cost += item_total
        
        if item.item_type == 'product':
            product = Product.get_by_id(item.item_id)
            if not product or not product.is_active:
                flash(f'Product {product.name if product else "unknown"} is no longer available', 'error')
                return redirect(url_for('products.cart'))
            
            if item.quantity > product.quantity:
                flash(f'Only {product.quantity} units of {product.name} available', 'error')
                return redirect(url_for('products.cart'))
                
            items_to_process.append({
                'type': 'product',
                'item': item,
                'product': product,
                'total': item_total
            })
            
        elif item.item_type == 'ticket':
            ticket = Ticket.get_by_id(item.item_id)
            if not ticket or not ticket.is_active:
                flash(f'Ticket {ticket.name if ticket else "unknown"} is no longer available', 'error')
                return redirect(url_for('products.cart'))
                
            items_to_process.append({
                'type': 'ticket',
                'item': item,
                'ticket': ticket,
                'total': item_total
            })
            
        elif item.item_type == 'voucher':
            items_to_process.append({
                'type': 'voucher',
                'item': item,
                'amount': item.voucher_amount,
                'total': item_total
            })
    
    # Add 18% shopping charges
    shopping_charge = total_cost * 0.18
    total_with_charges = total_cost + shopping_charge
    
    # Process payment and all items in one atomic transaction
    from models import _append_transaction, _append_card_ledger, _next_id

    try:
        with db.atomic() as data:
            users = data.get('users', [])
            buyer = next((u for u in users if u.get('id') == current_user.id), None)
            if buyer is None or buyer.get('is_frozen'):
                raise _CheckoutError('Your account cannot complete this purchase.')

            total_due = round(total_with_charges, 2)
            if not math.isfinite(total_due) or total_due <= 0:
                raise _CheckoutError('The cart total is invalid.')
            buyer_balance = float(buyer.get('balance', 0))
            if payment_method == 'balance':
                if not math.isfinite(buyer_balance) or buyer_balance < total_due:
                    raise _CheckoutError(f'Insufficient balance. Need {total_due:.2f} BRAD (including 18% shopping charges)')
                buyer['balance'] = round(buyer_balance - total_due, 2)
                _append_transaction(data, buyer['id'], 'debit', total_due, buyer['balance'],
                                    f'Cart checkout: {len(items_to_process)} items (inc. 18% charges)')
            elif payment_method == 'prepaid_card':
                card = next((c for c in data.get('prepaid_cards', [])
                             if str(c.get('card_number')) == str(card_number)), None)
                if card is None or card.get('user_id') != buyer['id'] or not card.get('is_active', True):
                    raise _CheckoutError('Invalid or inactive prepaid card')
                if not card_pin or not check_password_hash(card.get('pin_hash', ''), card_pin):
                    raise _CheckoutError('Invalid card PIN')
                card_balance = float(card.get('balance', 0))
                if not math.isfinite(card_balance) or card_balance < total_due:
                    raise _CheckoutError('Insufficient card balance.')
                card['balance'] = round(card_balance - total_due, 2)
                _append_card_ledger(data, buyer['id'], card_number, 'prepaid', total_due, 'debit',
                                    f'Cart checkout: {len(items_to_process)} items')
            elif payment_method == 'credit_card':
                card = next((c for c in data.get('credit_cards', [])
                             if str(c.get('card_number')) == str(card_number)), None)
                if card is None or card.get('user_id') != buyer['id'] or not card.get('is_active', True):
                    raise _CheckoutError('Invalid or inactive credit card')
                if not card_pin or not check_password_hash(card.get('pin_hash', ''), card_pin):
                    raise _CheckoutError('Invalid card PIN')
                available_credit = float(card.get('available_credit', 0))
                outstanding = float(card.get('outstanding_balance', 0))
                if not math.isfinite(available_credit) or not math.isfinite(outstanding) or available_credit < total_due:
                    raise _CheckoutError('Insufficient credit limit.')
                card['available_credit'] = round(available_credit - total_due, 2)
                card['outstanding_balance'] = round(outstanding + total_due, 2)
                _append_card_ledger(data, buyer['id'], card_number, 'credit', total_due, 'debit',
                                    f'Cart checkout: {len(items_to_process)} items')
            else:
                raise _CheckoutError('Invalid payment method')

            admins = [u for u in users if u.get('is_admin')]
            purchases = []
            for item_data in items_to_process:
                if item_data['type'] == 'product':
                    product = next((p for p in data.get('products', []) if p.get('id') == item_data['product'].id), None)
                    item = item_data['item']
                    if product is None or not product.get('is_active', True) or int(product.get('quantity', 0)) < item.quantity:
                        raise _CheckoutError(f'Product {item_data["product"].name} is no longer available in the requested quantity.')
                    seller = next((u for u in users if u.get('id') == product.get('seller_id')), None)
                    if seller is None:
                        raise _CheckoutError('Seller not found.')
                    seller_balance = float(seller.get('balance', 0))
                    if not math.isfinite(seller_balance):
                        raise _CheckoutError('Seller balance is invalid.')
                    seller['balance'] = round(seller_balance + item_data['total'], 2)
                    _append_transaction(data, seller['id'], 'credit', item_data['total'], seller['balance'],
                                        f'Sale: {product.get("name")} (x{item.quantity})')
                    product['quantity'] = int(product.get('quantity', 0)) - item.quantity
                    orders = data.setdefault('orders', [])
                    orders.append({'id': _next_id(orders), 'product_id': product['id'],
                                   'buyer_id': buyer['id'], 'seller_id': seller['id'],
                                   'amount': item_data['total'],
                                   'order_date': datetime.utcnow().isoformat(),
                                   'status': 'completed', 'quantity': item.quantity})
                    purchases.append((product.get('name'), seller.get('username'), item.quantity, item_data['total']))
                elif item_data['type'] == 'ticket':
                    ticket = item_data['ticket']
                    item = item_data['item']
                    if admins and item_data['total'] > 0:
                        share = round(item_data['total'] / len(admins), 2)
                        for admin in admins:
                            admin_balance = float(admin.get('balance', 0))
                            if not math.isfinite(admin_balance):
                                continue
                            admin['balance'] = round(admin_balance + share, 2)
                            _append_transaction(data, admin['id'], 'credit', share, admin['balance'],
                                                f'Ticket revenue share: {ticket.name}')
                    user_tickets = data.setdefault('user_tickets', [])
                    for _ in range(item.quantity):
                        user_tickets.append({'id': _next_id(user_tickets), 'user_id': buyer['id'],
                                             'ticket_id': ticket.id,
                                             'ticket_code': UserTicket.generate_ticket_code(),
                                             'purchase_date': datetime.utcnow().isoformat(),
                                             'is_used': False, 'attendee_name': '', 'attendee_details': ''})
                elif item_data['type'] == 'voucher':
                    item = item_data['item']
                    amount = round(float(item_data['amount'] or 0), 2)
                    vouchers = data.setdefault('vouchers', [])
                    for _ in range(item.quantity):
                        vouchers.append({'id': _next_id(vouchers),
                                         'code': Voucher.generate_voucher_code(),
                                         'amount': amount, 'created_by': buyer['id'],
                                         'created_at': datetime.utcnow().isoformat(),
                                         'expires_at': (datetime.utcnow() + timedelta(days=30)).isoformat(),
                                         'is_redeemed': False, 'redeemed_by': None,
                                         'redeemed_at': None})

            if admins and shopping_charge > 0:
                share = round(shopping_charge / len(admins), 2)
                for admin in admins:
                    admin_balance = float(admin.get('balance', 0))
                    if not math.isfinite(admin_balance):
                        continue
                    admin['balance'] = round(admin_balance + share, 2)
                    _append_transaction(data, admin['id'], 'credit', share, admin['balance'],
                                        f'Shopping charges revenue share (18% of {total_cost:.2f} BRAD)')

            data['cart_items'] = [c for c in data.get('cart_items', []) if c.get('user_id') != buyer['id']]
            current_user.balance = buyer['balance']
    except _CheckoutError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('products.checkout'))

    for product_name, seller_name, quantity, amount in purchases:
        send_product_order_email(
            user_email=current_user.email, username=current_user.username,
            product_name=product_name, quantity=quantity, total_price=amount,
            order_date=datetime.utcnow().isoformat(), seller_username=seller_name,
        )

    flash(f'Payment successful! Processed {len(items_to_process)} items for {total_cost:.2f} BRAD.', 'success')
    return redirect(url_for('dashboard'))
