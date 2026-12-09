import math
from datetime import datetime

from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from models import PiggyBank, Budget
from utils.email_sender import send_piggy_bank_email

savings_bp = Blueprint('savings', __name__)

@savings_bp.route('/piggy-banks')
@login_required
def piggy_banks():
    piggy_banks = PiggyBank.get_user_piggy_banks(current_user.id)
    return render_template('savings/piggy_banks.html', piggy_banks=piggy_banks)

@savings_bp.route('/piggy-banks/create', methods=['GET', 'POST'])
@login_required
def create_piggy_bank():
    if request.method == 'POST':
        name = request.form.get('name')
        try:
            target_amount = float(request.form.get('target_amount', 0))
            target_date = request.form.get('target_date')
            
            if not math.isfinite(target_amount) or target_amount <= 0:
                flash('Please enter a valid target amount', 'error')
            else:
                piggy_bank = PiggyBank.create(current_user.id, name, target_amount, target_date)
                
                # Send email notification
                send_piggy_bank_email(
                    user_email=current_user.email,
                    username=current_user.username,
                    action_type='created',
                    piggy_bank_name=name,
                    current_amount=0.0,
                    target_amount=target_amount
                )
                
                flash('Piggy bank created successfully!', 'success')
                return redirect(url_for('savings.piggy_banks'))
        except ValueError:
            flash('Please enter valid numbers', 'error')
    
    return render_template('savings/create_piggy_bank.html')

@savings_bp.route('/piggy-banks/<int:bank_id>/add', methods=['POST'])
@login_required
def add_to_piggy_bank(bank_id):
    try:
        amount = float(request.form.get('amount', 0))
        if not math.isfinite(amount) or amount <= 0:
            flash('Please enter a valid amount', 'error')
        else:
            piggy_banks = PiggyBank.get_user_piggy_banks(current_user.id)
            bank = next((bank for bank in piggy_banks if bank.id == bank_id), None)
            
            if bank and bank.add_money(amount):
                # Send email notification
                send_piggy_bank_email(
                    user_email=current_user.email,
                    username=current_user.username,
                    action_type='contribution',
                    piggy_bank_name=bank.name,
                    amount=amount,
                    current_amount=bank.current_amount,
                    target_amount=bank.target_amount,
                    is_completed=bank.is_completed
                )
                
                if bank.is_completed:
                    flash('Congratulations! You\'ve reached your savings goal! 🎉', 'success')
                else:
                    flash(f'Successfully added {amount} BRAD to your piggy bank!', 'success')
            else:
                flash('Error adding money to piggy bank', 'error')
    except ValueError:
        flash('Please enter a valid number', 'error')
    
    return redirect(url_for('savings.piggy_banks'))

@savings_bp.route('/budget')
@login_required
def budget():
    current_month = datetime.now().strftime('%Y-%m')
    budget = Budget.get_user_budget(current_user.id, current_month)
    spending = budget.get_spending_by_category() if budget else None
    return render_template('savings/budget.html', budget=budget, spending=spending)

@savings_bp.route('/budget/create', methods=['GET', 'POST'])
@login_required
def create_budget():
    if request.method == 'POST':
        try:
            total_budget = float(request.form.get('total_budget', 0))
            if not math.isfinite(total_budget) or total_budget <= 0:
                flash('Please enter a valid budget amount', 'error')
            else:
                categories = {
                    'Investments': float(request.form.get('investments', 0)),
                    'Transfers': float(request.form.get('transfers', 0)),
                    'Entertainment': float(request.form.get('entertainment', 0)),
                    'Others': float(request.form.get('others', 0))
                }
                
                current_month = datetime.now().strftime('%Y-%m')
                Budget.create(current_user.id, current_month, total_budget, categories)
                flash('Budget created successfully!', 'success')
                return redirect(url_for('savings.budget'))
        except ValueError:
            flash('Please enter valid numbers', 'error')
    
    return render_template('savings/create_budget.html')
