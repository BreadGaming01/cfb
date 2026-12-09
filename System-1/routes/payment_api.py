from datetime import datetime
from flask import Blueprint, render_template, redirect, url_for, request, flash, session, current_app, jsonify
from flask_login import login_required, current_user
from urllib.parse import urlencode
from models import APIToken, PaymentRequest, User, PrepaidCard, CreditCard, db
from models import _append_transaction, _append_card_ledger
from utils.db import SecureJSONDB

payment_api_bp = Blueprint('payment_api', __name__, url_prefix='/payment_api')


@payment_api_bp.route('/developer')
@login_required
def developer_dashboard():
    tokens = APIToken.get_all_by_user(current_user.id)
    return render_template('developer_dashboard.html', tokens=tokens)


@payment_api_bp.route('/developer/generate-token', methods=['POST'])
@login_required
def generate_token():
    label = request.form.get('label', '').strip()
    merchant_name = request.form.get('merchant_name', '').strip()
    if not label:
        flash('Token label is required.', 'error')
        return redirect(url_for('payment_api.developer_dashboard'))
    APIToken.create(current_user.id, label=label, merchant_name=merchant_name)
    flash('API token generated.', 'success')
    return redirect(url_for('payment_api.developer_dashboard'))


@payment_api_bp.route('/developer/revoke-token/<int:token_id>', methods=['POST'])
@login_required
def revoke_token(token_id):
    token = APIToken.get_by_id(token_id)
    if not token or token.user_id != current_user.id:
        flash('Token not found.', 'error')
        return redirect(url_for('payment_api.developer_dashboard'))
    token.revoke()
    flash('Token revoked.', 'success')
    return redirect(url_for('payment_api.developer_dashboard'))


@payment_api_bp.route('/api/pay/initiate')
def initiate_payment():
    token_value = request.args.get('token')
    session_key = request.args.get('session_key')
    amount = request.args.get('amount')
    merchant_name = request.args.get('merchant_name')

    if not token_value:
        return jsonify({'error': 'Missing token parameter'}), 400

    token = APIToken.get_by_token(token_value)
    if not token or not token.is_active():
        return jsonify({'error': 'Invalid or inactive token'}), 401

    merchant = User.get_by_id(token.user_id)
    if not merchant:
        return jsonify({'error': 'Merchant not found'}), 404

    return jsonify({
        'token': token.token,
        'merchant_id': merchant.id,
        'merchant_name': merchant.username,
        'session_key': session_key,
        'amount': amount
    })


@payment_api_bp.route('/pay', methods=['GET', 'POST'])
@login_required
def pay_merchant():
    txn_code = request.args.get('q')
    if not txn_code:
        flash('Missing transaction code.', 'error')
        return redirect(url_for('auth.login'))

    payment_req = PaymentRequest.get_by_id(txn_code) if txn_code.isdigit() else None
    if payment_req is None:
        # Try looking up by txn_code string
        with db.atomic() as data:
            for r in data.get('payment_requests', []):
                if r.get('txn_code') == txn_code:
                    payment_req = PaymentRequest(**r)
                    break

    if payment_req is None:
        flash('Payment request not found.', 'error')
        return redirect(url_for('auth.login'))

    merchant = payment_req.get_merchant()
    if merchant is None:
        flash('Merchant not found.', 'error')
        return redirect(url_for('auth.login'))

    if request.method == 'GET':
        return render_template('payment_api/pay.html', payment_req=payment_req, merchant=merchant)

    if request.method == 'POST':
        if current_user.is_authenticated and current_user.id == payment_req.merchant_user_id:
            flash('You cannot pay yourself.', 'error')
            return redirect(url_for('payment_api.pay_merchant', q=txn_code))

        payment_method = request.form.get('payment_method', 'balance')
        card_number = (request.form.get('card_number') or '').strip()
        card_pin = (request.form.get('card_pin') or '').strip()
        try:
            amount = float(payment_req.amount)
        except (TypeError, ValueError):
            flash('This payment request has an invalid amount.', 'error')
            return redirect(url_for('payment_api.pay_merchant', q=txn_code))

        card = None
        card_type = None
        if payment_method == 'prepaid_card':
            card_type = 'prepaid'
            card = PrepaidCard.get_by_card_number(card_number)
        elif payment_method == 'credit_card':
            card_type = 'credit'
            card = CreditCard.get_by_card_number(card_number)

        if payment_method in ('prepaid_card', 'credit_card'):
            if not card or card.user_id != current_user.id:
                flash('Invalid card. Use a card that belongs to your account.', 'error')
                return redirect(url_for('payment_api.pay_merchant', q=txn_code))
            if not card.is_active:
                flash('This card is inactive.', 'error')
                return redirect(url_for('payment_api.pay_merchant', q=txn_code))
            if not card_pin:
                flash('Enter your card PIN.', 'error')
                return redirect(url_for('payment_api.pay_merchant', q=txn_code))
            if not card.verify_pin(card_pin):
                flash('Incorrect PIN.', 'error')
                return redirect(url_for('payment_api.pay_merchant', q=txn_code))

        # @login_required already validates the session
        ok, message = _settle_payment(
            payment_req=payment_req,
            payer_id=current_user.id,
            amount=amount,
            payment_method=payment_method,
            card_number=card_number,
            card_type=card_type,
        )
        if not ok:
            flash(message, 'error')
            return redirect(url_for('payment_api.pay_merchant', q=txn_code))

        params = {
            'status': 'success',
            'session_key': payment_req.session_key,
            'txn': payment_req.txn_code,
            'amount': payment_req.amount,
            'ref': payment_req.id
        }
        sep = '&' if '?' in payment_req.final_url else '?'
        return redirect(payment_req.final_url + sep + urlencode(params))


def _settle_payment(payment_req, payer_id: int, amount: float, payment_method: str,
                    card_number: str, card_type: str) -> tuple[bool, str]:
    with db.atomic() as data:
        users = data.get('users', [])
        payer = next((u for u in users if u.get('id') == payer_id), None)
        merchant = next((u for u in users if u.get('id') == payment_req.merchant_user_id), None)
        request = next((r for r in data.get('payment_requests', []) if r.get('id') == payment_req.id), None)
        if request is None or request.get('status') != 'pending':
            return False, 'This payment request is no longer pending.'
        if payer is None or merchant is None:
            return False, 'Account not found.'
        if payer.get('is_frozen') or merchant.get('is_frozen'):
            return False, 'One of the accounts is frozen.'
        if float(payer.get('balance', 0)) < amount and payment_method == 'balance':
            return False, 'Insufficient account balance.'
        if payment_method == 'balance':
            payer['balance'] = round(float(payer.get('balance', 0)) - amount, 2)
            _append_transaction(data, payer_id, 'debit', amount, payer['balance'],
                                f'Merchant payment to {merchant.get("username")} (Ref #{request["id"]})')
        elif payment_method == 'prepaid_card':
            card = next((c for c in data.get('prepaid_cards', [])
                         if str(c.get('card_number')) == str(card_number)), None)
            if card is None or card.get('user_id') != payer_id or not card.get('is_active', True):
                return False, 'Invalid prepaid card.'
            if float(card.get('balance', 0)) < amount:
                return False, 'Insufficient card balance.'
            card['balance'] = round(float(card.get('balance', 0)) - amount, 2)
            _append_card_ledger(data, payer_id, card_number, 'prepaid', amount, 'debit',
                                f'Merchant payment to {merchant.get("username")} (Ref #{request["id"]})')
        elif payment_method == 'credit_card':
            card = next((c for c in data.get('credit_cards', [])
                         if str(c.get('card_number')) == str(card_number)), None)
            if card is None or card.get('user_id') != payer_id or not card.get('is_active', True):
                return False, 'Invalid credit card.'
            if float(card.get('available_credit', 0)) < amount:
                return False, 'Insufficient available credit.'
            card['available_credit'] = round(float(card.get('available_credit', 0)) - amount, 2)
            card['outstanding_balance'] = round(float(card.get('outstanding_balance', 0)) + amount, 2)
            _append_card_ledger(data, payer_id, card_number, 'credit', amount, 'debit',
                                f'Merchant payment to {merchant.get("username")} (Ref #{request["id"]})')
        else:
            return False, 'Invalid payment method selected.'

        merchant['balance'] = round(float(merchant.get('balance', 0)) + amount, 2)
        _append_transaction(data, merchant['id'], 'credit', amount, merchant['balance'],
                            f'Payment received from {payer.get("username")} (Ref #{request["id"]})')
        request['status'] = 'paid'
        request['paid_by_user_id'] = payer_id
        request['paid_at'] = datetime.utcnow().isoformat()
        return True, 'Payment completed successfully.'