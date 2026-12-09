import math
from datetime import datetime

from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from models import Ticket, UserTicket, User
from routes.admin import admin_required
from utils.email_sender import send_ticket_email

tickets_bp = Blueprint('tickets', __name__)

@tickets_bp.route('/tickets')
@login_required
def tickets_list():
    """Display available tickets for users to purchase"""
    tickets = Ticket.get_all()
    user_tickets = UserTicket.get_user_tickets(current_user.id)
    return render_template('tickets/list.html', tickets=tickets, user_tickets=user_tickets)

@tickets_bp.route('/tickets/buy/<int:ticket_id>', methods=['POST'])
@login_required
def buy_ticket(ticket_id):
    """Purchase a ticket"""
    ticket = Ticket.get_by_id(ticket_id)
    if not ticket:
        flash('Ticket not found', 'error')
        return redirect(url_for('tickets.tickets_list'))

    price = float(ticket.price)
    if not math.isfinite(price) or price <= 0:
        flash('This ticket has an invalid price', 'error')
        return redirect(url_for('tickets.tickets_list'))

    if not math.isfinite(current_user.balance) or current_user.balance < price:
        flash('Insufficient balance', 'error')
        return redirect(url_for('tickets.tickets_list'))

    attendee_name    = request.form.get('attendee_name', '').strip()
    attendee_details = request.form.get('attendee_details', '').strip()

    from models import _append_transaction, _next_id
    from utils.db import db

    with db.atomic() as data:
        buyer = next((u for u in data.get('users', []) if u.get('id') == current_user.id), None)
        buyer_balance = float(buyer.get('balance', 0)) if buyer else 0.0
        if buyer is None or buyer.get('is_frozen') or not math.isfinite(buyer_balance) or buyer_balance < price:
            flash('Insufficient balance', 'error')
            return redirect(url_for('tickets.tickets_list'))

        buyer['balance'] = round(buyer_balance - price, 2)
        _append_transaction(data, buyer['id'], 'debit', price, buyer['balance'],
                            f'Ticket purchase: {ticket.name} - {ticket.description} (BRAD {price:.2f})')

        admins = [u for u in data.get('users', []) if u.get('is_admin')]
        if admins and price > 0:
            share = round(price / len(admins), 2)
            for admin in admins:
                admin_balance = float(admin.get('balance', 0))
                if not math.isfinite(admin_balance):
                    continue
                admin['balance'] = round(admin_balance + share, 2)
                _append_transaction(data, admin['id'], 'credit', share, admin['balance'],
                                    f'Ticket revenue share: {ticket.name}')

        user_tickets = data.setdefault('user_tickets', [])
        user_ticket = {
            'id': _next_id(user_tickets), 'user_id': buyer['id'], 'ticket_id': ticket.id,
            'ticket_code': UserTicket.generate_ticket_code(),
            'purchase_date': datetime.utcnow().isoformat(), 'is_used': False,
            'attendee_name': attendee_name, 'attendee_details': attendee_details,
        }
        user_tickets.append(user_ticket)
        current_user.balance = buyer['balance']

    send_ticket_email(
        user_email=current_user.email,
        username=current_user.username,
        ticket_name=ticket.name,
        ticket_code=user_ticket['ticket_code'],
        purchase_date=user_ticket['purchase_date'],
    )
    flash('Ticket purchased successfully! Check your email for details.', 'success')

    return redirect(url_for('tickets.tickets_list'))

@tickets_bp.route('/tickets/add_to_cart/<int:ticket_id>', methods=['POST'])
@login_required
def add_ticket_to_cart(ticket_id):
    """Add ticket to cart with specified quantity"""
    from models import CartItem
    
    ticket = Ticket.get_by_id(ticket_id)
    if not ticket or not ticket.is_active:
        flash('Ticket not found or no longer available', 'error')
        return redirect(url_for('tickets.tickets_list'))
    
    # Get quantity from form (default to 1 if not provided)
    try:
        quantity = int(request.form.get('quantity', 1))
        if quantity <= 0:
            quantity = 1
        elif quantity > 10:  # Limit maximum quantity
            quantity = 10
    except (ValueError, TypeError):
        quantity = 1
    
    # Check if ticket already in cart
    existing_item = CartItem.get_by_user_and_item(current_user.id, 'ticket', ticket_id)
    if existing_item:
        # Update quantity by adding the new amount
        new_quantity = existing_item.quantity + quantity
        if new_quantity > 10:  # Limit total quantity
            new_quantity = 10
        existing_item.update_quantity(new_quantity)
        flash(f'Ticket quantity updated to {new_quantity} in cart', 'success')
    else:
        # Add new item to cart
        CartItem.create(current_user.id, 'ticket', ticket_id, quantity=quantity)
        flash(f'{quantity} ticket(s) added to cart', 'success')
    
    return redirect(url_for('tickets.tickets_list'))

@tickets_bp.route('/admin/tickets')
@login_required
@admin_required
def admin_tickets():
    """Admin ticket management page"""
    tickets = Ticket.get_all()
    return render_template('admin/tickets.html', tickets=tickets)

@tickets_bp.route('/admin/tickets/add', methods=['GET', 'POST'])
@login_required
@admin_required
def add_ticket():
    """Add new ticket type"""
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        try:
            price = float(request.form.get('price', 0))
            if not math.isfinite(price) or price <= 0:
                flash('Price must be a valid number greater than 0', 'error')
            else:
                Ticket.create(name=name, description=description, price=price)
                flash('Ticket added successfully', 'success')
                return redirect(url_for('tickets.admin_tickets'))
        except ValueError:
            flash('Invalid price', 'error')
    
    return render_template('admin/add_ticket.html')

@tickets_bp.route('/admin/tickets/edit/<int:ticket_id>', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_ticket(ticket_id):
    """Edit an existing ticket"""
    ticket = Ticket.get_by_id(ticket_id)
    
    if not ticket:
        flash('Ticket not found', 'error')
        return redirect(url_for('tickets.admin_tickets'))
    
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        is_active = 'is_active' in request.form
        
        try:
            price = float(request.form.get('price', 0))
            if not math.isfinite(price) or price <= 0:
                flash('Price must be a valid number greater than 0', 'error')
            else:
                if ticket.update(name=name, description=description, price=price, is_active=is_active):
                    flash('Ticket updated successfully', 'success')
                    return redirect(url_for('tickets.admin_tickets'))
                else:
                    flash('Error updating ticket', 'error')
        except ValueError:
            flash('Invalid price', 'error')
    
    return render_template('admin/edit_ticket.html', ticket=ticket)

@tickets_bp.route('/admin/tickets/validate', methods=['GET', 'POST'])
@login_required
@admin_required
def validate_ticket():
    """Validate and mark tickets as used"""
    message = None
    ticket_info = None
    
    if request.method == 'POST':
        ticket_code = request.form.get('ticket_code')
        if ticket_code:
            user_ticket = UserTicket.get_by_code(ticket_code)
            if not user_ticket:
                message = ('Invalid ticket code', 'error')
            elif user_ticket.is_used:
                message = ('Ticket has already been used', 'error')
            else:
                ticket = Ticket.get_by_id(user_ticket.ticket_id)
                user = User.get_by_id(user_ticket.user_id)
                ticket_info = {
                    'user_ticket': user_ticket,
                    'ticket': ticket,
                    'user': user
                }
    
    return render_template('admin/validate_ticket.html', message=message, ticket_info=ticket_info)

@tickets_bp.route('/admin/tickets/mark-used/<string:ticket_code>', methods=['POST'])
@login_required
@admin_required
def mark_ticket_used(ticket_code):
    """Mark a ticket as used"""
    user_ticket = UserTicket.get_by_code(ticket_code)
    if user_ticket and user_ticket.mark_as_used():
        flash('Ticket marked as used successfully', 'success')
    else:
        flash('Error marking ticket as used', 'error')
    return redirect(url_for('tickets.validate_ticket'))