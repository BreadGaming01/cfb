from flask import Blueprint, render_template, redirect, url_for, flash, request, send_file, jsonify
from flask_login import login_required, current_user
from routes.admin import admin_required
from models import User
from utils.db import db
from datetime import datetime
from utils.pdf_generator import generate_passbook_pdf
from utils.qr_generator import generate_payment_qr
import os
import logging

logger = logging.getLogger(__name__)

banking_bp = Blueprint('banking', __name__)

@banking_bp.route('/deposit', methods=['GET', 'POST'])
@login_required
def deposit():
    if request.method == 'POST':
        try:
            amount = float(request.form.get('amount', 0))
            if amount <= 0:
                flash('Please enter a valid amount', 'error')
            else:
                if current_user.update_balance(amount, f'Deposited {amount} BRAD to account'):
                    flash(f'Successfully deposited {amount} BRAD', 'success')
                    # Add URL parameters for the payment animation
                    return redirect(url_for('dashboard') + f'?deposit_success=true&amount={amount}')
                else:
                    flash('Error processing deposit', 'error')
        except ValueError:
            flash('Please enter a valid number', 'error')
        return redirect(url_for('dashboard'))
    return render_template('banking/deposit.html')

@banking_bp.route('/withdraw', methods=['GET', 'POST'])
@login_required
def withdraw():
    if request.method == 'POST':
        try:
            amount = float(request.form.get('amount', 0))
            if amount <= 0:
                flash('Please enter a valid amount', 'error')
            else:
                if current_user.update_balance(-amount, f'Withdrew {amount} BRAD from account'):
                    flash(f'Successfully withdrew {amount} BRAD', 'success')
                    # Add URL parameters for the payment animation
                    return redirect(url_for('dashboard') + f'?payment_success=true&details=You have successfully withdrawn {amount} BRAD')
                else:
                    flash('Insufficient balance or error processing withdrawal', 'error')
        except ValueError:
            flash('Please enter a valid number', 'error')
        return redirect(url_for('dashboard'))
    return render_template('banking/withdraw.html')

@banking_bp.route('/transfer_by_account', methods=['POST'])
@login_required
def transfer_by_account():
    try:
        amount = float(request.form.get('amount', 0))
        recipient_account = request.form.get('recipient_account')

        logger.debug(f"Transfer request: amount={amount}, recipient={recipient_account}")
        logger.debug(f"Current user balance: {current_user.balance}")

        if amount <= 0:
            flash('Please enter an amount greater than 0', 'error')
            return redirect(url_for('banking.transfer'))

        if amount > current_user.balance:
            flash('Insufficient balance for transfer', 'error')
            return redirect(url_for('banking.transfer'))

        # Find recipient by account number using the database
        data = db._read_encrypted()
        users = data.get('users', [])
        recipient = None
        for user in users:
            if user.get('account_number') == recipient_account:
                recipient = User(**user)
                break

        if not recipient:
            flash('Recipient account not found', 'error')
            return redirect(url_for('banking.transfer'))

        if recipient.id == current_user.id:
            flash('Cannot transfer to your own account', 'error')
            return redirect(url_for('banking.transfer'))

        # Process the transfer with descriptive transaction messages
        desc_sender = f'Transfer of {amount} BRAD to account {recipient_account} ({recipient.username})'
        desc_recipient = f'Received {amount} BRAD from account {current_user.account_number} ({current_user.username})'

        # Process the transfer
        if current_user.update_balance(-amount, desc_sender):
            if recipient.update_balance(amount, desc_recipient):
                flash(f'Successfully transferred {amount} BRAD to account {recipient_account}', 'success')
                return redirect(url_for('dashboard') + f'?transfer_success=true&amount={amount}&recipient={recipient.username}')
            else:
                # Rollback sender's transaction if recipient update fails
                current_user.update_balance(amount, 'Transfer failed - rollback')
                flash('Error processing transfer', 'error')
        else:
            flash('Error processing transfer - insufficient balance', 'error')
    except ValueError:
        flash('Please enter a valid number', 'error')
    except Exception as e:
        logger.error(f"Transfer error: {str(e)}")
        flash('Error processing transfer', 'error')
    return redirect(url_for('banking.transfer'))

@banking_bp.route('/transfer_by_username', methods=['POST'])
@login_required
def transfer_by_username():
    try:
        amount = float(request.form.get('amount', 0))
        recipient_username = request.form.get('recipient_username', '').strip()

        logger.debug(f"Transfer request: amount={amount}, recipient={recipient_username}")
        logger.debug(f"Current user balance: {current_user.balance}")

        if amount <= 0:
            flash('Please enter an amount greater than 0', 'error')
            return redirect(url_for('banking.transfer'))

        if amount > current_user.balance:
            flash('Insufficient balance for transfer', 'error')
            return redirect(url_for('banking.transfer'))

        if not recipient_username:
            flash('Recipient username cannot be empty', 'error')
            return redirect(url_for('banking.transfer'))

        # Find recipient by username - using case-insensitive comparison
        data = db._read_encrypted()
        users = data.get('users', [])
        recipient = None
        
        for user in users:
            user_username = user.get('username', '')
            if user_username.lower() == recipient_username.lower():
                recipient = User(**user)
                # Use the actual username from DB to ensure correct case
                recipient_username = user_username
                break

        if not recipient:
            flash('Recipient username not found', 'error')
            return redirect(url_for('banking.transfer'))

        if recipient.id == current_user.id:
            flash('Cannot transfer to your own account', 'error')
            return redirect(url_for('banking.transfer'))

        # Process the transfer with descriptive transaction messages
        desc_sender = f'Transfer to {recipient_username}'
        desc_recipient = f'Transfer from {current_user.username}'

        # Log the transaction values
        logger.debug(f"Processing transfer: {amount} BRAD from {current_user.username} to {recipient_username}")
        
        # Process the transfer
        if current_user.update_balance(-amount, desc_sender):
            if recipient.update_balance(amount, desc_recipient):
                flash(f'Successfully transferred {amount} BRAD to {recipient_username}', 'success')
                return redirect(url_for('dashboard') + f'?transfer_success=true&amount={amount}&recipient={recipient_username}')
            else:
                # Rollback sender's transaction if recipient update fails
                current_user.update_balance(amount, 'Transfer failed - rollback')
                flash('Error processing transfer', 'error')
        else:
            flash('Error processing transfer - insufficient balance', 'error')
    except ValueError:
        flash('Please enter a valid number', 'error')
    except Exception as e:
        logger.error(f"Transfer error: {str(e)}")
        flash('Error processing transfer', 'error')
    return redirect(url_for('banking.transfer'))

@banking_bp.route('/transfer_by_qr', methods=['POST'])
@login_required
def transfer_by_qr():
    try:
        qr_data = request.form.get('qr_data', '')
        # Get amount from the form instead of the QR code
        form_amount = float(request.form.get('amount', 0))
        
        if not qr_data.startswith('CFB-PAY:'):
            flash('Invalid QR code format', 'error')
            return redirect(url_for('banking.transfer'))

        # Parse QR data (format: CFB-PAY:recipient_id:amount:description)
        parts = qr_data.split(':')
        if len(parts) < 4:
            flash('Invalid QR code data format', 'error')
            return redirect(url_for('banking.transfer'))
        
        _, recipient_id, qr_amount, description = parts[0], parts[1], parts[2], parts[3] if len(parts) > 3 else ""
        
        try:
            recipient_id = int(recipient_id)
        except ValueError:
            flash('Invalid recipient ID in QR code', 'error')
            return redirect(url_for('banking.transfer'))
        
        # Use the amount from the form, not from the QR code
        amount = form_amount

        logger.debug(f"QR Transfer request: amount={amount}, recipient_id={recipient_id}")
        logger.debug(f"Current user balance: {current_user.balance}")

        if amount <= 0:
            flash('Please enter an amount greater than 0', 'error')
            return redirect(url_for('banking.transfer'))

        if amount > current_user.balance:
            flash('Insufficient balance for transfer', 'error')
            return redirect(url_for('banking.transfer'))

        # Find recipient
        recipient = User.get_by_id(recipient_id)
        if not recipient:
            flash('Recipient not found', 'error')
            return redirect(url_for('banking.transfer'))

        if recipient.id == current_user.id:
            flash('Cannot transfer to your own account', 'error')
            return redirect(url_for('banking.transfer'))

        # Process the transfer
        desc_sender = f'Transfer to {recipient.username}'
        desc_recipient = f'Transfer from {current_user.username}'

        # Process the transfer
        if current_user.update_balance(-amount, desc_sender):
            if recipient.update_balance(amount, desc_recipient):
                flash(f'Successfully transferred {amount} BRAD to {recipient.username}', 'success')
                return redirect(url_for('dashboard') + f'?transfer_success=true&amount={amount}&recipient={recipient.username}')
            else:
                # Rollback sender's transaction if recipient update fails
                current_user.update_balance(amount, 'Transfer failed - rollback')
                flash('Error processing transfer', 'error')
        else:
            flash('Error processing transfer - insufficient balance', 'error')
    except ValueError:
        flash('Invalid amount or QR code data', 'error')
    except Exception as e:
        logger.error(f"Transfer error: {str(e)}")
        flash('Error processing transfer', 'error')
    return redirect(url_for('banking.transfer'))

@banking_bp.route('/passbook')
@login_required
def passbook():
    transactions = current_user.get_passbook()
    return render_template('banking/passbook.html', transactions=transactions)

@banking_bp.route('/download_passbook')
@login_required
def download_passbook():
    try:
        # Create receipts directory if it doesn't exist
        os.makedirs('receipts', exist_ok=True)

        # Generate PDF filename
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"passbook_{current_user.account_number}_{timestamp}.pdf"
        filepath = os.path.join('receipts', filename)
        
        # Get absolute filepath
        abs_filepath = os.path.abspath(filepath)
        logger.info(f"Generating passbook PDF at {abs_filepath}")

        # Get transactions and generate PDF
        transactions = current_user.get_passbook()
        generate_passbook_pdf(current_user, transactions, filepath)
        
        # Verify file exists
        if not os.path.exists(filepath):
            logger.error(f"Generated PDF file not found at {filepath}")
            flash('Error: Generated PDF file not found', 'error')
            return redirect(url_for('banking.passbook'))
            
        logger.info(f"File successfully generated, size: {os.path.getsize(filepath)} bytes")

        # Ensure file is readable
        try:
            with open(filepath, 'rb') as f:
                file_content = f.read(100)  # Read more bytes for better verification
                if not file_content or len(file_content) < 10:
                    raise ValueError("File appears to be empty or corrupted")
            logger.info("File is readable and contains content")
        except Exception as e:
            logger.error(f"Error reading generated file: {str(e)}")
            flash('Error: Unable to read generated file', 'error')
            return redirect(url_for('banking.passbook'))

        # Send file to browser for download
        try:
            # Use direct file path instead of stream or BytesIO to avoid memory issues
            response = send_file(
                filepath,
                mimetype='application/pdf',
                as_attachment=True,
                download_name=filename,
                max_age=0,  # Prevent caching
                conditional=False,
                etag=False
            )
            response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
            
            # Log download attempt
            logger.info(f"Sending passbook PDF file {filename} to user (account: {current_user.account_number})")
            
            return response
        except Exception as e:
            logger.error(f"Error sending file: {str(e)}")
            flash(f'Error sending file: {str(e)}', 'error')
            return redirect(url_for('banking.passbook'))
    except Exception as e:
        logger.error(f"Error generating passbook: {str(e)}")
        flash(f'Error generating passbook: {str(e)}', 'error')
        return redirect(url_for('banking.passbook'))

@banking_bp.route('/admin/deposit/<int:user_id>', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_deposit_page(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_dashboard'))

    if request.method == 'POST':
        try:
            amount = float(request.form.get('amount', 0))
            if amount <= 0:
                flash('Please enter a valid amount', 'error')
            else:
                if user.update_balance(amount, 'Admin deposit'):
                    flash(f'Successfully deposited {amount} BRAD to {user.username}\'s account', 'success')
                    return redirect(url_for('admin.admin_dashboard'))
                else:
                    flash('Error processing deposit', 'error')
        except ValueError:
            flash('Please enter a valid number', 'error')

    return render_template('admin/deposit.html', user=user)

@banking_bp.route('/admin/withdraw/<int:user_id>', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_withdraw_page(user_id):
    user = User.get_by_id(user_id)
    if not user:
        flash('User not found', 'error')
        return redirect(url_for('admin.admin_dashboard'))

    if request.method == 'POST':
        try:
            amount = float(request.form.get('amount', 0))
            if amount <= 0:
                flash('Please enter a valid amount', 'error')
            else:
                if user.update_balance(-amount, 'Admin withdrawal'):
                    flash(f'Successfully withdrew {amount} BRAD from {user.username}\'s account', 'success')
                    return redirect(url_for('admin.admin_dashboard'))
                else:
                    flash('Insufficient balance or error processing withdrawal', 'error')
        except ValueError:
            flash('Please enter a valid number', 'error')

    return render_template('admin/withdraw.html', user=user)

@banking_bp.route('/transfer', methods=['GET'])
@login_required
def transfer():
    # Generate QR code for receiving payments
    qr_code = generate_payment_qr(
        amount=0.0,  # Amount will be filled by sender
        recipient_id=current_user.id,
        description=f"Payment to {current_user.username}"
    )
    return render_template('banking/transfer.html', qr_code=qr_code)


@banking_bp.route('/notifications/poll')
@login_required
def notifications_poll():
    """Return new credit transactions for the current user after a given transaction id."""
    try:
        after_id = int(request.args.get('after_id', 0))
    except (ValueError, TypeError):
        after_id = 0

    all_txns = db._read_encrypted().get('transactions', [])
    new_credits = [
        {'id': t['id'], 'amount': t['amount'], 'description': t.get('description', '')}
        for t in all_txns
        if t.get('user_id') == current_user.id
        and t.get('type') == 'credit'
        and t.get('id', 0) > after_id
    ]
    return jsonify({'credits': new_credits})