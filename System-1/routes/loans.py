import math
from flask import Blueprint, render_template, request, flash, redirect, url_for
from flask_login import login_required, current_user
from datetime import datetime, timedelta
from typing import Optional, List

from utils.security import admin_required

loans_bp = Blueprint('loans', __name__)

# Initialize default loan types
def initialize_loan_types():
    """Initialize default loan types if none exist"""
    from models import LoanType
    
    loan_types = LoanType.get_all()
    if not loan_types:
        # Create daily-based loan types
        LoanType.create(
            name="Quick Cash Loan",
            description="Fast cash loans for immediate needs (daily terms)",
            min_amount=500.0,
            max_amount=10000.0,
            min_term_months=1,  # For compatibility
            max_term_months=3,  # For compatibility
            interest_rate=2.0,  # 2% per day
            term_type='days',
            min_term_days=7,
            max_term_days=90
        )
        
        LoanType.create(
            name="Weekly Loan", 
            description="Short-term loans with weekly payment cycles",
            min_amount=1000.0,
            max_amount=25000.0,
            min_term_months=1,
            max_term_months=6,
            interest_rate=1.5,  # 1.5% per day
            term_type='days',
            min_term_days=7,
            max_term_days=180
        )
        
        LoanType.create(
            name="Emergency Daily Loan",
            description="Ultra-fast emergency loans with daily repayment",
            min_amount=200.0,
            max_amount=5000.0,
            min_term_months=1,
            max_term_months=2,
            interest_rate=3.0,  # 3% per day (higher rate for emergency)
            term_type='days',
            min_term_days=1,
            max_term_days=30
        )

@loans_bp.route('/loans')
@login_required
def loans_list():
    """Display available loan types and user's loan applications"""
    from models import LoanType, LoanApplication, Loan
    
    initialize_loan_types()
    
    loan_types = LoanType.get_active()
    user_applications = LoanApplication.get_by_user(current_user.id)
    user_loans = Loan.get_by_user(current_user.id)
    
    return render_template('loans/list.html', 
                         loan_types=loan_types, 
                         applications=user_applications,
                         loans=user_loans)

@loans_bp.route('/loans/apply/<int:loan_type_id>', methods=['GET', 'POST'])
@login_required
def apply_loan(loan_type_id):
    """Apply for a loan"""
    from models import LoanType, LoanApplication
    
    loan_type = LoanType.get_by_id(loan_type_id)
    if not loan_type or not loan_type.is_active:
        flash('Loan type not found', 'error')
        return redirect(url_for('loans.loans_list'))
    
    if request.method == 'POST':
        try:
            amount = float(request.form.get('amount', 0))
            purpose = request.form.get('purpose', '').strip()
            monthly_income = float(request.form.get('monthly_income', 0))
            employment_status = request.form.get('employment_status', '').strip()
            
            # Handle both daily and monthly terms
            if loan_type.term_type == 'days':
                term_days = int(request.form.get('term_days', 0))
                term_months = term_days // 30 or 1  # Convert to months for compatibility
                term_validation_min = loan_type.min_term_days
                term_validation_max = loan_type.max_term_days
                term_unit = 'days'
                term_value = term_days
            else:
                term_months = int(request.form.get('term_months', 0))
                term_days = None
                term_validation_min = loan_type.min_term_months
                term_validation_max = loan_type.max_term_months
                term_unit = 'months'
                term_value = term_months
            
            # Validation
            if not math.isfinite(amount) or not math.isfinite(monthly_income):
                flash('Please enter valid numeric amounts', 'error')
            elif amount < loan_type.min_amount or amount > loan_type.max_amount:
                flash(f'Loan amount must be between {loan_type.min_amount:,.0f} BRAD and {loan_type.max_amount:,.0f} BRAD', 'error')
            elif term_value < term_validation_min or term_value > term_validation_max:
                flash(f'Loan term must be between {term_validation_min} and {term_validation_max} {term_unit}', 'error')
            elif not purpose or len(purpose) < 10:
                flash('Please provide a detailed purpose (minimum 10 characters)', 'error')
            elif monthly_income <= 0:
                flash('Please enter a valid monthly income', 'error')
            elif not employment_status:
                flash('Please select your employment status', 'error')
            else:
                # Create application
                application = LoanApplication.create(
                    user_id=current_user.id,
                    loan_type_id=loan_type_id,
                    amount=amount,
                    term_months=term_months,
                    purpose=purpose,
                    monthly_income=monthly_income,
                    employment_status=employment_status,
                    term_days=term_days
                )
                
                # Send email notification
                from utils.email_sender import send_loan_application_email
                send_loan_application_email(
                    user_email=current_user.email,
                    username=current_user.username,
                    loan_amount=amount,
                    loan_term=f"{term_days} days" if term_days else f"{term_months} months",
                    interest_rate=loan_type.interest_rate,
                    monthly_payment=round(amount / max(term_months, 1), 2),
                    application_date=application.created_at,
                )
                
                flash(f'Loan application submitted successfully! Application ID: {application.id}. Credit Score: {application.credit_score}', 'success')
                return redirect(url_for('loans.loans_list'))
                
        except ValueError:
            flash('Please enter valid numbers for amount, term, and income', 'error')
    
    return render_template('loans/apply.html', loan_type=loan_type)

@loans_bp.route('/loans/details/<int:loan_id>', methods=['GET'])
@login_required
def loan_details(loan_id):
    """View loan details and payment history"""
    from models import Loan
    
    loan = Loan.get_by_id(loan_id)
    if not loan:
        flash('Loan not found', 'error')
        return redirect(url_for('loans.loans_list'))
    
    if loan.user_id != current_user.id:
        flash('You do not have permission to view this loan', 'error')
        return redirect(url_for('loans.loans_list'))
    
    # Calculate max payment amount (minimum of user balance and outstanding loan balance)
    max_payment_amount = min(current_user.balance, loan.outstanding_balance)
    
    return render_template('loans/details.html', loan=loan, max_payment_amount=max_payment_amount)

@loans_bp.route('/loans/pay/<int:loan_id>', methods=['POST'])
@login_required
def make_payment(loan_id):
    """Make a loan payment"""
    from models import Loan
    
    loan = Loan.get_by_id(loan_id)
    if not loan or loan.user_id != current_user.id:
        flash('Loan not found', 'error')
        return redirect(url_for('loans.loans_list'))
    
    if loan.status != 'active':
        flash('Cannot make payment on inactive loan', 'error')
        return redirect(url_for('loans.loan_details', loan_id=loan_id))
    
    try:
        amount = float(request.form.get('amount', 0))
        
        if not math.isfinite(amount) or amount <= 0:
            flash('Please enter a valid payment amount', 'error')
        elif amount > current_user.balance:
            flash('Insufficient balance for payment', 'error')
        elif loan.make_payment(amount):
            # Send payment confirmation email
            from utils.email_sender import send_loan_payment_email
            send_loan_payment_email(
                user_email=current_user.email,
                username=current_user.username,
                payment_amount=amount,
                remaining_balance=loan.outstanding_balance,
                payment_date=datetime.utcnow().isoformat(),
            )
            
            if loan.status == 'completed':
                # Send loan completion email
                from utils.email_sender import send_loan_completion_email
                send_loan_completion_email(
                    user_email=current_user.email,
                    username=current_user.username,
                    loan_amount=loan.amount,
                    completion_date=datetime.utcnow().isoformat(),
                )
                flash(f'Payment successful! Loan fully repaid. Total paid: {loan.total_paid:,.2f} BRAD', 'success')
            else:
                flash(f'Payment of {amount:,.2f} BRAD successful! Remaining balance: {loan.outstanding_balance:,.2f} BRAD', 'success')
        else:
            flash('Payment failed. Please try again.', 'error')
            
    except ValueError:
        flash('Please enter a valid payment amount', 'error')
    
    return redirect(url_for('loans.loan_details', loan_id=loan_id))

# Admin routes
@loans_bp.route('/admin/loans')
@login_required
@admin_required
def admin_loans():
    """Admin loan management dashboard"""
    if not current_user.is_admin:
        flash('Access denied', 'error')
        return redirect(url_for('loans.loans_list'))
    
    from models import LoanApplication, Loan, LoanType
    
    pending_applications = LoanApplication.get_pending()
    all_loans = Loan.get_all()
    loan_types = LoanType.get_all()
    
    return render_template('admin/loans.html', 
                         applications=pending_applications,
                         loans=all_loans,
                         loan_types=loan_types)

@loans_bp.route('/loans/admin/applications/<int:application_id>')
@login_required
@admin_required
def admin_application_details(application_id):
    """View detailed loan application for admin review"""
    if not current_user.is_admin:
        flash('Access denied', 'error')
        return redirect(url_for('loans.loans_list'))
    
    from models import LoanApplication
    
    application = LoanApplication.get_by_id(application_id)
    if not application:
        flash('Application not found', 'error')
        return redirect(url_for('loans.admin_loans'))
    
    return render_template('admin/loan_application.html', application=application)

@loans_bp.route('/admin/loans/approve/<int:application_id>', methods=['POST'])
@login_required
@admin_required
def admin_approve_loan(application_id):
    """Approve a loan application"""
    if not current_user.is_admin:
        flash('Access denied', 'error')
        return redirect(url_for('loans.loans_list'))
    
    from models import LoanApplication
    
    application = LoanApplication.get_by_id(application_id)
    if not application or application.status != 'pending':
        flash('Application not found or already processed', 'error')
        return redirect(url_for('loans.admin_loans'))
    
    try:
        approved_amount = float(request.form.get('approved_amount', application.amount))
        approved_rate = float(request.form.get('approved_rate', 0))
        admin_notes = request.form.get('admin_notes', '').strip()
        
        if not math.isfinite(approved_amount) or not math.isfinite(approved_rate) or approved_amount <= 0:
            flash('Please enter a valid approved amount', 'error')
            return redirect(url_for('loans.admin_application_details', application_id=application_id))
        
        if application.approve(current_user.id, approved_amount, approved_rate, admin_notes):
            # Send approval email
            from utils.email_sender import send_loan_approval_email
            loan_type = application.get_loan_type()
            send_loan_approval_email(
                user_email=application.get_user().email,
                username=application.get_user().username,
                loan_amount=approved_amount,
                loan_term=f"{application.term_days} days" if application.term_days else f"{application.term_months} months",
                interest_rate=approved_rate or (loan_type.interest_rate if loan_type else 0),
                monthly_payment=round(approved_amount / max(application.term_months, 1), 2),
                approval_date=datetime.utcnow().isoformat(),
            )
            
            flash(f'Loan application approved for {approved_amount:,.2f} BRAD', 'success')
        else:
            flash('Error approving loan application', 'error')
            
    except ValueError:
        flash('Please enter valid numbers for amount and rate', 'error')
    
    return redirect(url_for('loans.admin_loans'))

@loans_bp.route('/admin/loans/reject/<int:application_id>', methods=['POST'])
@login_required
@admin_required
def admin_reject_loan(application_id):
    """Reject a loan application"""
    if not current_user.is_admin:
        flash('Access denied', 'error')
        return redirect(url_for('loans.loans_list'))
    
    from models import LoanApplication
    
    application = LoanApplication.get_by_id(application_id)
    if not application or application.status != 'pending':
        flash('Application not found or already processed', 'error')
        return redirect(url_for('loans.admin_loans'))
    
    admin_notes = request.form.get('admin_notes', '').strip()
    
    if application.reject(current_user.id, admin_notes):
        # Send rejection email
        from utils.email_sender import send_loan_rejection_email
        send_loan_rejection_email(
            user_email=application.get_user().email,
            username=application.get_user().username,
            loan_amount=application.amount,
            rejection_reason=admin_notes or "Application rejected",
            rejection_date=datetime.utcnow().isoformat(),
        )
        
        flash('Loan application rejected', 'success')
    else:
        flash('Error rejecting loan application', 'error')
    
    return redirect(url_for('loans.admin_loans'))

@loans_bp.route('/admin/loans/types', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_loan_types():
    """Manage loan types"""
    if not current_user.is_admin:
        flash('Access denied', 'error')
        return redirect(url_for('loans.loans_list'))
    
    from models import LoanType
    
    if request.method == 'POST':
        try:
            name = request.form.get('name', '').strip()
            description = request.form.get('description', '').strip()
            min_amount = float(request.form.get('min_amount', 0))
            max_amount = float(request.form.get('max_amount', 0))
            min_term_months = int(request.form.get('min_term_months', 0))
            max_term_months = int(request.form.get('max_term_months', 0))
            interest_rate = float(request.form.get('interest_rate', 0))
            
            if not name or not description:
                flash('Name and description are required', 'error')
            elif not all(math.isfinite(value) for value in (min_amount, max_amount, interest_rate)):
                flash('Please enter valid numeric values', 'error')
            elif min_amount <= 0 or max_amount <= min_amount:
                flash('Invalid amount range', 'error')
            elif min_term_months <= 0 or max_term_months <= min_term_months:
                flash('Invalid term range', 'error')
            elif interest_rate <= 0 or interest_rate > 50:
                flash('Interest rate must be between 0 and 50%', 'error')
            else:
                LoanType.create(name, description, min_amount, max_amount, 
                              min_term_months, max_term_months, interest_rate)
                flash('Loan type created successfully', 'success')
                
        except ValueError:
            flash('Please enter valid numbers', 'error')
    
    loan_types = LoanType.get_all()
    return render_template('admin/loan_types.html', loan_types=loan_types)