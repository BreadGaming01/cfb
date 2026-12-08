import os
from werkzeug.utils import secure_filename
from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from models import Product, Order, User, CartItem
from utils.email_sender import send_transaction_email, send_product_order_email

products_bp = Blueprint('products', __name__)

# File upload configuration
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
UPLOAD_FOLDER = 'static/product_images'

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def save_product_image(file):
    """Save uploaded product image and return the filename"""
    if file and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        # Add timestamp to prevent naming conflicts
        import time
        timestamp = str(int(time.time()))
        name, ext = os.path.splitext(filename)
        filename = f"{name}_{timestamp}{ext}"
        filepath = os.path.join(UPLOAD_FOLDER, filename)
        file.save(filepath)
        return f"product_images/{filename}"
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
            elif price <= 0:
                flash('Price must be greater than 0', 'error')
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
        user_prepaid_cards = [card for card in PrepaidCard.get_all() if card.is_active]
        user_credit_cards = [card for card in CreditCard.get_all() if card.is_active]
        
        return render_template('products/buy_confirmation.html',
                             product=product,
                             quantity=quantity,
                             total_cost=total_cost,
                             prepaid_cards=user_prepaid_cards,
                             credit_cards=user_credit_cards,
                             user_balance=current_user.balance)
    
    # POST method - process payment
    payment_method = request.form.get('payment_method')
    card_number = request.form.get('card_number')
    card_pin = request.form.get('card_pin')
    
    payment_successful = False
    payment_source = ""
    
    if payment_method == 'balance':
        # Reload user balance from database to ensure we have current balance
        fresh_user = User.get_by_id(current_user.id)
        if fresh_user and fresh_user.balance >= total_cost:
            fresh_user.update_balance(-total_cost, f'Purchase: {product.name} (x{quantity})')
            payment_successful = True
            payment_source = "Account Balance"
        else:
            actual_balance = fresh_user.balance if fresh_user else 0
            flash(f'Insufficient balance. Your balance: {actual_balance:.2f} BRAD, Required: {total_cost:.2f} BRAD', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
            
    elif payment_method == 'prepaid_card':
        from models import PrepaidCard
        if not card_number or not card_pin:
            flash('Card number and PIN are required', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
            
        card = PrepaidCard.get_by_card_number(card_number)
        if not card or not card.is_active:
            flash('Invalid or inactive prepaid card', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
            
        if card.pin != card_pin:
            flash('Invalid PIN', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
            
        if card.balance >= total_cost:
            card.deduct_balance(total_cost, f'Purchase: {product.name} (x{quantity})')
            payment_successful = True
            payment_source = f"Prepaid Card {card.card_number}"
        else:
            flash(f'Insufficient card balance. Available: {card.balance:.2f} BRAD, Required: {total_cost:.2f} BRAD', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
            
    elif payment_method == 'credit_card':
        from models import CreditCard
        if not card_number or not card_pin:
            flash('Card number and PIN are required', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
            
        card = CreditCard.get_by_card_number(card_number)
        if not card or not card.is_active:
            flash('Invalid or inactive credit card', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
            
        if card.pin != card_pin:
            flash('Invalid PIN', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
            
        if card.available_credit >= total_cost:
            card.make_purchase(total_cost, f'Purchase: {product.name} (x{quantity})')
            payment_successful = True
            payment_source = f"Credit Card {card.card_number}"
        else:
            flash(f'Insufficient credit limit. Available: {card.available_credit:.2f} BRAD, Required: {total_cost:.2f} BRAD', 'error')
            return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
    else:
        flash('Invalid payment method', 'error')
        return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
    
    if not payment_successful:
        flash('Payment failed', 'error')
        return redirect(url_for('products.buy_confirmation', product_id=product_id, quantity=quantity))
    
    # Process successful purchase
    seller = User.get_by_id(product.seller_id)
    if not seller:
        flash('Error: seller not found', 'error')
        return redirect(url_for('products.products_list'))
        
    if seller.update_balance(total_cost, f'Sale: {product.name} (x{quantity})'):
        if product.update_quantity(-quantity):
            # Create order record
            Order.create(
                product_id=product_id,
                buyer_id=current_user.id,
                seller_id=seller.id,
                amount=total_cost,
                quantity=quantity
            )
            
            # Send email notifications
            send_product_order_email(
                user_email=current_user.email,
                username=current_user.username,
                is_buyer=True,
                product_name=product.name,
                product_price=total_cost,
                other_party_name=seller.username,
                current_balance=current_user.balance
            )
            
            send_product_order_email(
                user_email=seller.email,
                username=seller.username,
                is_buyer=False,
                product_name=product.name,
                product_price=total_cost,
                other_party_name=current_user.username,
                current_balance=seller.balance
            )
            
            flash(f'Purchase successful! Paid {total_cost:.2f} BRAD with {payment_source}', 'success')
            return redirect(url_for('products.my_orders'))
        else:
            # Rollback on inventory failure
            seller.update_balance(-total_cost, 'Inventory update failed - rollback')
            flash('Error updating inventory', 'error')
    else:
        flash('Error processing purchase', 'error')
    
    return redirect(url_for('products.products_list'))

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
            elif price <= 0:
                flash('Price must be greater than 0', 'error')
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
        user_prepaid_cards = [card for card in PrepaidCard.get_all() if card.is_active]
        user_credit_cards = [card for card in CreditCard.get_all() if card.is_active]
        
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
    card_pin = request.form.get('card_pin')
    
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
    
    # Process payment based on method
    payment_successful = False
    payment_source = ""
    
    if payment_method == 'balance':
        # Check if user has sufficient balance
        if current_user.balance >= total_with_charges:
            current_user.update_balance(-total_with_charges, f'Cart checkout: {len(items_to_process)} items (inc. 18% charges)')
            payment_successful = True
            payment_source = "Account Balance"
        else:
            flash(f'Insufficient balance. Need {total_with_charges:.2f} BRAD (including 18% shopping charges)', 'error')
            return redirect(url_for('products.checkout'))
            
    elif payment_method == 'prepaid_card':
        if not card_number or not card_pin:
            flash('Card number and PIN are required', 'error')
            return redirect(url_for('products.checkout'))
            
        card = PrepaidCard.get_by_card_number(card_number)
        if not card or not card.is_active:
            flash('Invalid or inactive prepaid card', 'error')
            return redirect(url_for('products.checkout'))
            
        # Allow anyone to use any card with correct PIN - no ownership restriction
            
        if card.pin != card_pin:
            flash('Invalid PIN', 'error')
            return redirect(url_for('products.checkout'))
            
        if card.balance >= total_with_charges:
            card.deduct_balance(total_with_charges, f'Cart checkout: {len(items_to_process)} items')
            payment_successful = True
            payment_source = f"Prepaid Card {card.card_number}"
        else:
            flash(f'Insufficient card balance. Available: {card.balance:.2f} BRAD, Required: {total_with_charges:.2f} BRAD', 'error')
            return redirect(url_for('products.checkout'))
            
    elif payment_method == 'credit_card':
        if not card_number or not card_pin:
            flash('Card number and PIN are required', 'error')
            return redirect(url_for('products.checkout'))
            
        card = CreditCard.get_by_card_number(card_number)
        if not card or not card.is_active:
            flash('Invalid or inactive credit card', 'error')
            return redirect(url_for('products.checkout'))
            
        # Allow anyone to use any card with correct PIN - no ownership restriction
            
        if card.pin != card_pin:
            flash('Invalid PIN', 'error')
            return redirect(url_for('products.checkout'))
            
        if card.available_credit >= total_with_charges:
            card.make_purchase(total_with_charges, f'Cart checkout: {len(items_to_process)} items')
            payment_successful = True
            payment_source = f"Credit Card {card.card_number}"
        else:
            flash(f'Insufficient credit limit. Available: {card.available_credit:.2f} BRAD, Required: {total_with_charges:.2f} BRAD', 'error')
            return redirect(url_for('products.checkout'))
    else:
        flash('Invalid payment method', 'error')
        return redirect(url_for('products.checkout'))
    
    if not payment_successful:
        flash('Payment failed', 'error')
        return redirect(url_for('products.checkout'))
    
    # Get all admin users for revenue sharing
    def get_admin_users():
        all_users = User.get_all()
        return [user for user in all_users if user.is_admin]
    
    # Distribute shopping charges among admins
    admin_users = get_admin_users()
    if admin_users and shopping_charge > 0:
        charge_per_admin = shopping_charge / len(admin_users)
        for admin in admin_users:
            admin.update_balance(charge_per_admin, f'Shopping charges revenue share (18% of {total_cost:.2f} BRAD)')
    
    # Process all items
    processed_count = 0
    
    for item_data in items_to_process:
        if item_data['type'] == 'product':
            # Process product purchase
            product = item_data['product']
            item = item_data['item']
            item_total = item_data['total']
            
            seller = User.get_by_id(product.seller_id)
            if not seller:
                flash('Error processing order: seller not found', 'error')
                continue
            
            # Add to seller (buyer was already charged above)
            seller.update_balance(item_total, f'Sale: {product.name} (x{item.quantity})')
            
            # Update product quantity
            product.update_quantity(-item.quantity)
            
            # Create order record
            Order.create(
                product_id=product.id,
                buyer_id=current_user.id,
                seller_id=seller.id,
                amount=item_total,
                quantity=item.quantity
            )
            
            # Send email notifications
            send_product_order_email(
                user_email=current_user.email,
                username=current_user.username,
                is_buyer=True,
                product_name=product.name,
                product_price=item_total,
                other_party_name=seller.username,
                current_balance=current_user.balance
            )
            
            send_product_order_email(
                user_email=seller.email,
                username=seller.username,
                is_buyer=False,
                product_name=product.name,
                product_price=item_total,
                other_party_name=current_user.username,
                current_balance=seller.balance
            )
            processed_count += 1
            
        elif item_data['type'] == 'ticket':
            # Process ticket purchase
            ticket = item_data['ticket']
            item = item_data['item']
            item_total = item_data['total']
            
            # Distribute ticket revenue among admins
            if admin_users and item_total > 0:
                revenue_per_admin = item_total / len(admin_users)
                for admin in admin_users:
                    admin.update_balance(revenue_per_admin, f'Ticket revenue share: {ticket.name} (₹{revenue_per_admin:.2f})')
            
            # Process each ticket in quantity
            for _ in range(item.quantity):
                # Create ticket (buyer was already charged above)
                user_ticket = UserTicket.create(current_user.id, ticket.id)
                
                # Send email
                send_ticket_email(
                    user_email=current_user.email,
                    username=current_user.username,
                    ticket_name=ticket.name,
                    ticket_code=user_ticket.ticket_code,
                    purchase_date=user_ticket.purchase_date
                )
            processed_count += 1
            
        elif item_data['type'] == 'voucher':
            # Process voucher creation
            item = item_data['item']
            amount = item_data['amount']
            item_total = item_data['total']
            
            # Process each voucher in quantity
            for _ in range(item.quantity):
                # Calculate expiry date (30 days default)
                expires_at = (datetime.utcnow() + timedelta(days=30)).isoformat()
                
                # Deduct amount from user's balance
                current_user.update_balance(-amount, f'Created voucher for {amount} BRAD')
                
                # Create voucher
                voucher = Voucher.create(amount, current_user.id, expires_at)
            processed_count += 1
    
    # Clear cart
    CartItem.clear_user_cart(current_user.id)
    
    flash(f'Payment successful! Processed {processed_count} items for {total_cost:.2f} BRAD using {payment_source}', 'success')
    return redirect(url_for('dashboard'))
