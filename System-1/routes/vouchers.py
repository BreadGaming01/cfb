import math
from datetime import datetime, timedelta

from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from models import Voucher
from routes.admin import admin_required

vouchers_bp = Blueprint('vouchers', __name__)

@vouchers_bp.route('/vouchers/redeem', methods=['GET', 'POST'])
@login_required
def redeem_voucher():
    """Redeem a voucher code"""
    if request.method == 'POST':
        code = request.form.get('code')
        if not code:
            flash('Please enter a voucher code', 'error')
            return redirect(url_for('vouchers.redeem_voucher'))

        voucher = Voucher.get_by_code(code.upper())
        expired = False
        if voucher and voucher.expires_at:
            try:
                expired = datetime.fromisoformat(voucher.expires_at) < datetime.utcnow()
            except (TypeError, ValueError):
                expired = True
        if not voucher:
            flash('Invalid voucher code', 'error')
        elif voucher.is_redeemed:
            flash('This voucher has already been redeemed', 'error')
        elif expired:
            flash('This voucher has expired', 'error')
        else:
            if voucher.redeem(current_user.id):
                flash(f'Successfully redeemed voucher for {voucher.amount} BRAD!', 'success')
                return redirect(url_for('dashboard'))
            else:
                flash('Error redeeming voucher', 'error')

    return render_template('vouchers/redeem.html')

@vouchers_bp.route('/admin/vouchers')
@login_required
@admin_required
def admin_vouchers():
    """Admin voucher management page"""
    vouchers = Voucher.get_all()
    return render_template('admin/vouchers.html', vouchers=vouchers)

@vouchers_bp.route('/admin/vouchers/create', methods=['GET', 'POST'])
@login_required
@admin_required
def create_voucher():
    """Create a new voucher"""
    if request.method == 'POST':
        try:
            amount = float(request.form.get('amount', 0))
            expires_in_days = int(request.form.get('expires_in_days', 0))
            
            if not math.isfinite(amount) or amount <= 0:
                flash('Amount must be a valid number greater than 0', 'error')
            else:
                expires_at = None
                if expires_in_days > 0:
                    expires_at = (datetime.utcnow() + timedelta(days=expires_in_days)).isoformat()
                
                voucher = Voucher.create(amount=amount, created_by=current_user.id, expires_at=expires_at)
                
                # Send email with voucher code
                from utils.email_sender import send_voucher_email
                send_voucher_email(
                    user_email=current_user.email,
                    username=current_user.username,
                    voucher_code=voucher.code,
                    voucher_amount=voucher.amount,
                    created_date=voucher.created_at[:10] if voucher.created_at else 'Unknown'
                )
                
                flash(f'Voucher created successfully! Code: {voucher.code} - Email sent to {current_user.email}', 'success')
                return redirect(url_for('vouchers.admin_vouchers'))
        
        except ValueError:
            flash('Please enter valid numbers', 'error')
    
    return render_template('admin/create_voucher.html')

@vouchers_bp.route('/vouchers/create', methods=['GET', 'POST'])
@login_required
def user_create_voucher():
    """Allow users to create vouchers from their own money"""
    if request.method == 'POST':
        try:
            amount = float(request.form.get('amount', 0))
            expires_days = int(request.form.get('expires_days', 30))
            
            if not math.isfinite(amount) or amount <= 0:
                flash('Amount must be a valid number greater than 0', 'error')
            else:
                expires_at = (datetime.utcnow() + timedelta(days=expires_days)).isoformat()
                voucher = Voucher.create_from_balance(current_user.id, amount, expires_at)
                if not voucher:
                    flash('Insufficient balance to create voucher', 'error')
                else:
                    from utils.email_sender import send_voucher_email
                    emailed = send_voucher_email(
                        user_email=current_user.email,
                        username=current_user.username,
                        voucher_code=voucher.code,
                        voucher_amount=voucher.amount,
                        created_date=voucher.created_at[:10] if voucher.created_at else 'Unknown'
                    )
                    flash(f'Voucher created successfully! Code: {voucher.code}' +
                          (f' - Email sent to {current_user.email}' if emailed
                           else ' - Email delivery is not configured.'), 'success')
                    return redirect(url_for('vouchers.my_vouchers'))
        except ValueError:
            flash('Please enter valid numbers', 'error')
    
    return render_template('vouchers/create.html')

@vouchers_bp.route('/vouchers/add_to_cart', methods=['POST'])
@login_required
def add_voucher_to_cart():
    """Add voucher creation to cart"""
    from models import CartItem
    
    try:
        amount = float(request.form.get('amount', 0))
        
        if not math.isfinite(amount) or amount <= 0:
            flash('Amount must be a valid number greater than 0', 'error')
            return redirect(url_for('vouchers.user_create_voucher'))
        
        # No balance restriction for cart - users can pay with cards
        # Check if voucher with same amount already in cart
        existing_item = CartItem.get_by_user_and_item(current_user.id, 'voucher', 0, voucher_amount=amount)
        if existing_item:
            # Update quantity
            existing_item.update_quantity(existing_item.quantity + 1)
            flash('Voucher quantity updated in cart', 'success')
        else:
            # Add new voucher to cart (item_id=0 for vouchers, amount stored separately)
            CartItem.create(current_user.id, 'voucher', 0, quantity=1, voucher_amount=amount)
            flash('Voucher added to cart', 'success')
        
        return redirect(url_for('products.cart'))
        
    except ValueError:
        flash('Please enter a valid amount', 'error')
        return redirect(url_for('vouchers.user_create_voucher'))

@vouchers_bp.route('/vouchers/my')
@login_required
def my_vouchers():
    """Display user's created vouchers"""
    vouchers = Voucher.get_user_vouchers(current_user.id)
    return render_template('vouchers/my_vouchers.html', vouchers=vouchers)
