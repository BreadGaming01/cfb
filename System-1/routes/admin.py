import os
from functools import wraps
from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify
from flask_login import current_user, login_required
from models import User, Notice, Product, LoanApplication, Report, Order, UserTicket, CardRequest
from utils.db import db
from utils.ai_support import openai_available
import json
from werkzeug.security import generate_password_hash
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.lib.units import cm
from io import BytesIO
import qrcode
from PIL import Image
from flask import make_response
from datetime import datetime

admin_bp = Blueprint('admin', __name__)

def get_recent_notifications():
    """Get recent notifications for admin dashboard"""
    notifications = []
    
    # Get pending card requests
    try:
        pending_cards = CardRequest.get_pending()
        for card_req in pending_cards[:5]:  # Latest 5 pending card requests
            user = User.get_by_id(card_req.user_id)
            notifications.append({
                'type': 'card_request',
                'title': f'New Card Request - {user.username if user else "Unknown"}',
                'message': f'{card_req.card_type.title()} Card Request with {card_req.initial_balance:.2f} BRAD initial balance',
                'time': card_req.created_at,
                'priority': 'high',
                'icon': 'bi-credit-card',
                'link': f'/cards/admin'
            })
    except Exception as e:
        print(f"Error getting card requests: {e}")
    
    # Get pending loan applications
    try:
        pending_loans = LoanApplication.get_pending()
        for loan in pending_loans[:5]:  # Latest 5 pending loans
            user = loan.get_user()
            notifications.append({
                'type': 'loan_application',
                'title': f'New Loan Application - {user.username if user else "Unknown"}',
                'message': f'Amount: {loan.amount:.2f} BRAD for {loan.purpose}',
                'time': loan.get_creation_time_ist(),
                'priority': 'high',
                'icon': 'bi-bank',
                'link': f'/loans/admin/applications/{loan.id}'
            })
    except Exception as e:
        print(f"Error getting loan applications: {e}")
    
    # Get pending user reports
    try:
        pending_reports = Report.get_all()
        for report in [r for r in pending_reports if r.status == 'pending'][:5]:  # Latest 5 pending reports
            user = User.get_by_id(report.user_id) if report.user_id else None
            notifications.append({
                'type': 'user_report',
                'title': f'User Report - {report.subject}',
                'message': f'From: {user.username if user else "Unknown"} - {report.message[:50]}...',
                'time': report.created_at,
                'priority': 'medium',
                'icon': 'bi-envelope-exclamation',
                'link': f'/reports/admin/report/{report.id}'
            })
    except Exception as e:
        print(f"Error getting user reports: {e}")
    
    # Get recent orders
    try:
        orders_data = db.find_all('orders')
        for order_data in orders_data[-5:]:  # Latest 5 orders
            buyer = User.get_by_id(order_data.get('buyer_id')) if order_data.get('buyer_id') else None
            product = Product.get_by_id(order_data.get('product_id')) if order_data.get('product_id') else None
            notifications.append({
                'type': 'new_order',
                'title': f'New Order - {product.name if product else "Product"}',
                'message': f'Buyer: {buyer.username if buyer else "Unknown"} - Amount: {order_data.get("amount", 0):.2f} BRAD',
                'time': order_data.get('order_date', ''),
                'priority': 'low',
                'icon': 'bi-cart-check',
                'link': '/marketplace/orders'
            })
    except Exception as e:
        print(f"Error getting recent orders: {e}")
    
    # Get recent ticket purchases
    try:
        recent_tickets = db.find_all('user_tickets')
        if recent_tickets:
            for ticket_data in recent_tickets[-5:]:  # Latest 5 ticket purchases
                user_id = ticket_data.get('user_id')
                if user_id and isinstance(user_id, (int, str)):
                    try:
                        user = User.get_by_id(int(user_id))
                        notifications.append({
                            'type': 'ticket_purchase',
                            'title': 'New Ticket Purchase',
                            'message': f'User: {user.username if user else "Unknown"} - Code: {ticket_data.get("ticket_code", "N/A")}',
                            'time': ticket_data.get('purchase_date', ''),
                            'priority': 'low',
                            'icon': 'bi-ticket-perforated',
                            'link': '/tickets/admin'
                        })
                    except (ValueError, TypeError):
                        continue
    except Exception as e:
        print(f"Error getting ticket purchases: {e}")
    
    # Sort notifications by time (most recent first) - handle empty strings
    def sort_key(x):
        time_str = x.get('time', '')
        return time_str if time_str else '1970-01-01'
    
    notifications.sort(key=sort_key, reverse=True)
    
    return notifications[:10]  # Return top 10 most recent

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('Access denied. Admin privileges required.', 'error')
            return redirect(url_for('auth.login'))
        return f(*args, **kwargs)
    return decorated_function

@admin_bp.route('/admin')
@login_required
@admin_required
def admin_dashboard():
    # Convert dictionary data to User objects
    users_data = db.find_all('users')
    users = [User(**user_data) for user_data in users_data]
    
    # Check if OpenAI API key is available
    ai_status = {
        'available': openai_available,
        'key_value': os.environ.get('OPENAI_API_KEY', '')[:5] + '...' if os.environ.get('OPENAI_API_KEY') else None
    }
    
    # Get recent notifications data
    recent_notifications = get_recent_notifications()
    
    return render_template('admin/dashboard.html', users=users, ai_status=ai_status, recent_notifications=recent_notifications)

@admin_bp.route('/admin/ai_status')
@login_required
@admin_required
def get_ai_status():
    """Provide info about AI support system status for admins"""
    openai_api_key = os.environ.get('OPENAI_API_KEY')
    
    status = {
        'available': openai_available,
        'key_set': bool(openai_api_key),
        'instructions': """
            To enable AI support with OpenAI:
            
            1. Obtain an API key from OpenAI (https://platform.openai.com)
            2. Add it as an environment variable:
               - Name: OPENAI_API_KEY
               - Value: your_api_key_here
            3. Restart the application
            
            The AI support feature will use keyword matching until an API key is provided.
        """
    }
    
    return jsonify(status)

@admin_bp.route('/admin/delete_user/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def delete_user(user_id):
    if user_id == current_user.id:
        flash('Cannot delete your own account!', 'error')
        return redirect(url_for('admin.admin_dashboard'))

    # Get user details before deletion
    user_to_delete = User.get_by_id(user_id)
    if not user_to_delete:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_dashboard'))

    data = db._read_encrypted()
    users = data.get('users', [])
    data['users'] = [u for u in users if u['id'] != user_id]
    db._write_encrypted(data)
    
    account_type = "admin" if user_to_delete.is_admin else "user"
    flash(f'{account_type.title()} account "{user_to_delete.username}" deleted successfully', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/admin/toggle_freeze/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def toggle_freeze(user_id):
    if user_id == current_user.id:
        flash('Cannot freeze your own admin account!', 'error')
        return redirect(url_for('admin.admin_dashboard'))

    data = db._read_encrypted()
    users = data.get('users', [])

    for user in users:
        if user['id'] == user_id:
            # Toggle the frozen status
            user['is_frozen'] = not user.get('is_frozen', False)
            status = 'frozen' if user['is_frozen'] else 'unfrozen'
            db._write_encrypted(data)
            flash(f'Account has been {status}', 'success')
            break

    return redirect(url_for('admin.admin_dashboard'))

# Create initial admin user if it doesn't exist
def create_admin_user():
    admin = User.get_by_email('admin@bank.com')
    if not admin:
        User.create(
            username='admin',
            email='admin@bank.com',
            password='asmin',
            is_admin=True
        )

@admin_bp.route('/admin/make_rbl_admin', methods=['GET'])
@login_required
@admin_required
def make_rbl_admin():
    """Make Reserve Bank of Lania user an admin"""
    data = db._read_encrypted()
    users = data.get('users', [])
    
    for user in users:
        # Find Reserve Bank of Lania by both ID and username
        if user['id'] == 5 or user['username'] == 'Reserve Bank of Lania':
            # Make admin if not already
            if not user.get('is_admin', False):
                user['is_admin'] = True
                db._write_encrypted(data)
                flash('Reserve Bank of Lania has been made an admin', 'success')
            else:
                flash('Reserve Bank of Lania is already an admin', 'info')
            break
    
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/admin/remove_rbl_admin')
@login_required
@admin_required
def remove_rbl_admin():
    """Remove admin status from Reserve Bank of Lania"""
    data = db._read_encrypted()
    users = data.get('users', [])
    
    for user in users:
        # Find Reserve Bank of Lania by both ID and username
        if user['id'] == 5 or user['username'] == 'Reserve Bank of Lania':
            # Remove admin status if currently an admin
            if user.get('is_admin', False):
                user['is_admin'] = False
                db._write_encrypted(data)
                flash('Admin status removed from Reserve Bank of Lania', 'success')
            else:
                flash('Reserve Bank of Lania is not an admin', 'info')
            break
    
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/admin/view_password/<int:user_id>')
@login_required
@admin_required
def view_password(user_id):
    """View and change user password"""
    user = User.get_by_id(user_id)
    if not user:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_dashboard'))
    
    return render_template('admin/password_management.html', user=user)

@admin_bp.route('/admin/change_password/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def change_password(user_id):
    """Change user password"""
    user = User.get_by_id(user_id)
    if not user:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_dashboard'))
    
    new_password = request.form.get('new_password')
    if not new_password:
        flash('Password cannot be empty', 'error')
        return redirect(url_for('admin.view_password', user_id=user_id))
    
    # Update password in database
    data = db._read_encrypted()
    users = data.get('users', [])
    
    for user_data in users:
        if user_data['id'] == user_id:
            user_data['password_hash'] = generate_password_hash(new_password)
            break
    
    data['users'] = users
    db._write_encrypted(data)
    
    flash(f'Password changed successfully for {user.username}', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/admin/edit_user/<int:user_id>')
@login_required
@admin_required
def edit_user(user_id):
    """Edit user details"""
    user = User.get_by_id(user_id)
    if not user:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_dashboard'))
    
    return render_template('admin/edit_user.html', user=user)

@admin_bp.route('/admin/update_user/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def update_user(user_id):
    """Update user details"""
    user = User.get_by_id(user_id)
    if not user:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_dashboard'))
    
    # Get form data
    username = request.form.get('username')
    email = request.form.get('email')
    balance = request.form.get('balance')
    dob = request.form.get('dob')
    is_admin = 'is_admin' in request.form
    is_frozen = 'is_frozen' in request.form
    
    # Update user in database
    data = db._read_encrypted()
    users = data.get('users', [])
    
    for user_data in users:
        if user_data['id'] == user_id:
            if username:
                user_data['username'] = username
            if email:
                user_data['email'] = email
            if balance:
                try:
                    user_data['balance'] = float(balance)
                except ValueError:
                    flash('Invalid balance amount', 'error')
                    return redirect(url_for('admin.edit_user', user_id=user_id))
            if dob:
                user_data['dob'] = dob
            user_data['is_admin'] = is_admin
            user_data['is_frozen'] = is_frozen
            break
    
    data['users'] = users
    db._write_encrypted(data)
    
    flash(f'User {username or user.username} updated successfully', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/admin/send_notice/<int:user_id>')
@login_required
@admin_required
def send_notice_form(user_id):
    """Show form to send notice to user"""
    user = User.get_by_id(user_id)
    if not user:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_dashboard'))
    
    return render_template('admin/send_notice.html', user=user)

@admin_bp.route('/admin/send_notice/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def send_notice(user_id):
    """Send notice to user and email"""
    user = User.get_by_id(user_id)
    if not user:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_dashboard'))
    
    title = request.form.get('title')
    content = request.form.get('content')
    send_email = 'send_email' in request.form
    
    if not title or not content:
        flash('Title and content are required', 'error')
        return redirect(url_for('admin.send_notice_form', user_id=user_id))
    
    # Create notice
    notice = Notice.create(title, content, user_id, current_user.id)
    
    # Send email if requested
    if send_email:
        try:
            from utils.email_sender import send_notice_email
            send_notice_email(user.email, user.username, title, content)
            flash(f'Notice sent to {user.username} and email delivered', 'success')
        except Exception as e:
            flash(f'Notice sent to {user.username} but email failed: {str(e)}', 'warning')
    else:
        flash(f'Notice sent to {user.username}', 'success')
    
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/admin/generate_id_card/<int:user_id>')
@login_required
@admin_required
def generate_id_card(user_id):
    """Generate comprehensive Republic of Lania ID card for user"""
    user = User.get_by_id(user_id)
    if not user:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_dashboard'))
    
    # Import and use enhanced ID card generator
    from utils.id_card_generator import generate_republic_lania_id_card
    
    buffer = generate_republic_lania_id_card(user)
    
    # Create response with timestamp to avoid caching
    from datetime import datetime
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    response = make_response(buffer.getvalue())
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f'inline; filename=republic_lania_id_{user.username}_{timestamp}.pdf'
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    
    return response

@admin_bp.route('/admin/reset_system', methods=['POST'])
@login_required
@admin_required
def reset_system():
    """Reset the entire system while preserving admin account"""
    if not current_user.is_admin:
        flash('Access denied. Admin privileges required.', 'error')
        return redirect(url_for('admin.admin_dashboard'))

    data = db._read_encrypted()

    # Keep only admin users
    users = data.get('users', [])
    data['users'] = [user for user in users if user.get('is_admin', False)]

    # Clear all other collections
    data['transactions'] = []
    data['products'] = []
    data['tickets'] = []
    data['user_tickets'] = []
    data['vouchers'] = []
    data['reports'] = []
    data['stocks'] = []
    data['user_stocks'] = []
    data['piggy_banks'] = []
    data['budgets'] = []
    data['orders'] = []
    data['notices'] = []

    # Save the cleaned data
    db._write_encrypted(data)
    flash('System has been reset successfully. All non-admin users and their data have been cleared.', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/admin/marketplace')
@login_required
@admin_required
def admin_marketplace():
    """Admin marketplace management page"""
    products = Product.get_all()
    # Include inactive products for admin view
    data = db._read_encrypted()
    all_products_data = data.get('products', [])
    all_products = [Product(**product) for product in all_products_data]
    
    return render_template('admin/marketplace.html', products=all_products)

@admin_bp.route('/admin/remove_product/<int:product_id>', methods=['POST'])
@login_required
@admin_required
def admin_remove_product(product_id):
    """Admin remove any product from marketplace"""
    product = Product.get_by_id(product_id)
    
    if not product:
        flash('Product not found', 'error')
        return redirect(url_for('admin.admin_marketplace'))
    
    if product.remove():
        flash(f'Product "{product.name}" has been removed from the marketplace', 'success')
    else:
        flash('Error removing product', 'error')
    
    return redirect(url_for('admin.admin_marketplace'))

@admin_bp.route('/admin/restore_product/<int:product_id>', methods=['POST'])
@login_required
@admin_required
def admin_restore_product(product_id):
    """Admin restore a removed product"""
    data = db._read_encrypted()
    products = data.get('products', [])
    
    for product in products:
        if product['id'] == product_id:
            product['is_active'] = True
            data['products'] = products
            db._write_encrypted(data)
            flash(f'Product has been restored to the marketplace', 'success')
            return redirect(url_for('admin.admin_marketplace'))
    
    flash('Product not found', 'error')
    return redirect(url_for('admin.admin_marketplace'))

@admin_bp.route('/admin/games')
@login_required
@admin_required
def admin_games_dashboard():
    """Admin dashboard for managing all users' game data"""
    users_data = db.find_all('users')
    users = [User(**user_data) for user_data in users_data]
    
    # Get game saves from localStorage (we'll display instructions for users)
    return render_template('admin/games_dashboard.html', users=users)

@admin_bp.route('/admin/games/user/<int:user_id>')
@login_required
@admin_required
def admin_user_games(user_id):
    """View specific user's game data"""
    user = User.get_by_id(user_id)
    if not user:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_games_dashboard'))
    
    return render_template('admin/user_games.html', user=user)

@admin_bp.route('/admin/games/reset/<int:user_id>/<game_type>', methods=['POST'])
@login_required
@admin_required
def admin_reset_game(user_id, game_type):
    """Reset a user's game data (this will be done via localStorage on client side)"""
    user = User.get_by_id(user_id)
    if not user:
        return jsonify({'success': False, 'message': 'User not found'})
    
    # Return success - actual reset happens on client side via localStorage
    return jsonify({'success': True, 'message': f'{game_type} reset for {user.username}'})

@admin_bp.route('/admin/games/modify/<int:user_id>/<game_type>', methods=['POST'])
@login_required
@admin_required
def admin_modify_game(user_id, game_type):
    """Modify a user's game data"""
    user = User.get_by_id(user_id)
    if not user:
        return jsonify({'success': False, 'message': 'User not found'})
    
    # Get the modification data from request
    game_data = request.get_json()
    
    # Return the data to be saved on client side
    return jsonify({'success': True, 'data': game_data, 'message': 'Game data updated'})