import logging
import math

from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify
from flask_login import login_required, current_user
from models import Company, EmploymentContract, User
from utils.db import db
from utils.security import admin_required

salary_bp = Blueprint('salary', __name__)

@salary_bp.route('/admin/salary')
@login_required
@admin_required
def admin_salary_dashboard():
    """Admin salary management dashboard"""
    try:
        all_users = User.get_all()
        salary_users = [user for user in all_users if not user.is_admin]
        
        # Calculate salary statistics
        total_enabled = sum(1 for user in salary_users if user.auto_salary_enabled)
        total_salary_amount = sum(user.salary_amount for user in salary_users if user.auto_salary_enabled)
        users_due = sum(1 for user in salary_users if user.is_salary_due())
        
        stats = {
            'total_users': len(salary_users),
            'enabled_users': total_enabled,
            'total_salary_amount': total_salary_amount,
            'users_due': users_due
        }
        
        return render_template('admin/salary_dashboard.html', users=salary_users, stats=stats)
    except Exception as e:
        logging.error(f"Error loading salary dashboard: {e}")
        flash('Error loading salary dashboard', 'error')
        return redirect(url_for('admin.admin_dashboard'))

@salary_bp.route('/admin/salary/enable/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def enable_salary(user_id):
    """Enable auto-salary for a user"""
    try:
        user = User.get_by_id(user_id)
        if not user:
            flash('User not found', 'error')
            return redirect(url_for('salary.admin_salary_dashboard'))
        
        if user.is_admin:
            flash('Cannot set salary for admin users', 'error')
            return redirect(url_for('salary.admin_salary_dashboard'))
        
        salary_amount = float(request.form.get('salary_amount', 0))
        
        if salary_amount <= 0:
            flash('Salary amount must be greater than 0', 'error')
            return redirect(url_for('salary.admin_salary_dashboard'))
        
        if salary_amount > 1000000:  # 10 lakh limit
            flash('Salary amount cannot exceed 1,000,000 BRAD', 'error')
            return redirect(url_for('salary.admin_salary_dashboard'))
        
        if user.enable_auto_salary(salary_amount, current_user.id):
            flash(f'Auto-salary enabled for {user.username}: {salary_amount:,.0f} BRAD every 12 hours', 'success')
        else:
            flash('Failed to enable auto-salary', 'error')
            
    except ValueError:
        flash('Invalid salary amount', 'error')
    except Exception as e:
        logging.error(f"Error enabling salary: {e}")
        flash('Error enabling auto-salary', 'error')
    
    return redirect(url_for('salary.admin_salary_dashboard'))

@salary_bp.route('/admin/salary/disable/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def disable_salary(user_id):
    """Disable auto-salary for a user"""
    try:
        user = User.get_by_id(user_id)
        if not user:
            flash('User not found', 'error')
            return redirect(url_for('salary.admin_salary_dashboard'))
        
        if user.disable_auto_salary(current_user.id):
            flash(f'Auto-salary disabled for {user.username}', 'success')
        else:
            flash('Failed to disable auto-salary', 'error')
            
    except Exception as e:
        logging.error(f"Error disabling salary: {e}")
        flash('Error disabling auto-salary', 'error')
    
    return redirect(url_for('salary.admin_salary_dashboard'))

@salary_bp.route('/admin/salary/process', methods=['POST'])
@login_required
@admin_required
def process_salaries():
    """Manually trigger salary processing"""
    try:
        results = User.process_all_salary_payments()
        
        if results['processed'] > 0:
            flash(f"Processed {results['processed']} salary payments successfully", 'success')
        
        if results['insufficient_funds'] > 0:
            flash(f"Insufficient funds for {results['insufficient_funds']} payments", 'warning')
        
        if results['failed'] > 0:
            flash(f"Failed to process {results['failed']} payments", 'error')
        
        if results['processed'] == 0 and results['insufficient_funds'] == 0 and results['failed'] == 0:
            flash("No salary payments were due", 'info')
            
    except Exception as e:
        logging.error(f"Error processing salaries: {e}")
        flash('Error processing salary payments', 'error')
    
    return redirect(url_for('salary.admin_salary_dashboard'))

@salary_bp.route('/admin/salary/stats')
@login_required
@admin_required
def salary_stats():
    """Get salary statistics for AJAX"""
    try:
        all_users = User.get_all()
        salary_users = [user for user in all_users if not user.is_admin]
        
        stats = {
            'total_users': len(salary_users),
            'enabled_users': sum(1 for user in salary_users if user.auto_salary_enabled),
            'users_due': sum(1 for user in salary_users if user.is_salary_due()),
            'total_monthly_cost': sum(user.salary_amount * 60 for user in salary_users if user.auto_salary_enabled),  # 12h = 60 payments/month
            'admin_balance': current_user.balance
        }
        
        return jsonify(stats)
        
    except Exception as e:
        logging.error(f"Error getting salary stats: {e}")
        return jsonify({'error': 'Failed to load statistics'}), 500

@salary_bp.route('/admin/payroll')
@login_required
@admin_required
def admin_payroll():
    contracts = [EmploymentContract(**c) for c in db.find_all("employment_contracts")]
    companies = {c.id: c for c in Company.get_all()}
    users = {u.id: u for u in User.get_all()}
    payments = db.find_all("salary_payments")
    payments.sort(key=lambda p: p.get("timestamp", ""), reverse=True)
    return render_template("admin/payroll.html", contracts=contracts, companies=companies,
                           users=users, payments=payments[:100])


@salary_bp.route('/admin/payroll/process', methods=['POST'])
@login_required
@admin_required
def admin_process_payroll():
    results = EmploymentContract.process_due()
    flash(f"Payroll processed: {results['paid']} paid, {results['failed']} failed, "
          f"{results['insufficient']} insufficient.", "success" if not results['failed'] else "warning")
    return redirect(url_for('salary.admin_payroll'))
