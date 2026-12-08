from flask import Blueprint, request, jsonify, render_template, redirect, url_for, flash
from flask_login import login_required, current_user
from urllib.parse import urlencode
from models import (APIToken, CreditCard, PaymentRequest, PrepaidCard, User,
                    _append_transaction, _append_card_ledger, _next_id)
from utils.db import db
from utils.security import safe_external_url

payment_api_bp = Blueprint('payment_api', __name__)


# ─── Developer Dashboard ────────────────────────────────────────────────────

@payment_api_bp.route('/developer')
@login_required
def developer_dashboard():
    tokens = APIToken.get_all_by_user(current_user.id)
    payment_history = PaymentRequest.get_by_merchant(current_user.id)
    return render_template('payment_api/dashboard.html',
                           tokens=tokens,
                           payment_history=payment_history)


@payment_api_bp.route('/developer/generate-token', methods=['POST'])
@login_required
def generate_token():
    label = request.form.get('label', '').strip() or 'Unnamed Key'
    merchant_name = request.form.get('merchant_name', '').strip()
    APIToken.create(current_user.id, label=label, merchant_name=merchant_name)
    flash(f'API key "{label}" created successfully!', 'success')
    return redirect(url_for('payment_api.developer_dashboard'))


@payment_api_bp.route('/developer/revoke-token/<int:token_id>', methods=['POST'])
@login_required
def revoke_token(token_id):
    token = APIToken.get_by_id(token_id)
    if not token or token.user_id != current_user.id:
        flash('Token not found or not yours.', 'error')
        return redirect(url_for('payment_api.developer_dashboard'))
    token.revoke()
    flash(f'API key "{token.label}" revoked.', 'success')
    return redirect(url_for('payment_api.developer_dashboard'))


# ─── Payment Initiation API ──────────────────────────────────────────────────

@payment_api_bp.route('/api/pay/initiate')
def initiate_payment():
    """
    GET /api/pay/initiate
        ?token=API_KEY
        &requiredamount=50
        &session_key=MERCHANT_GENERATED_KEY
        &final_url=https://yoursite.com/done

    Returns a JSON with a payment_url to redirect the customer to.
    After payment, CFB redirects the customer to final_url with session_key appended.
    """
    token_str      = request.args.get('token', '').strip()
    required_amount = request.args.get('requiredamount', '').strip()
    session_key    = request.args.get('session_key', '').strip()
    final_url      = request.args.get('final_url', '').strip()

    missing = []
    if not token_str:      missing.append('token')
    if not required_amount: missing.append('requiredamount')
    if not session_key:    missing.append('session_key')
    if not final_url:      missing.append('final_url')

    if missing:
        return jsonify({
            'error': 'Missing required parameters',
            'missing': missing
        }), 400

    try:
        amount = float(required_amount)
        if amount <= 0:
            raise ValueError
    except ValueError:
        return jsonify({'error': 'requiredamount must be a positive number'}), 400
    final_url = safe_external_url(final_url)
    if not final_url:
        return jsonify({'error': 'final_url must be an absolute http(s) URL'}), 400

    api_token = APIToken.get_by_token(token_str)
    if not api_token:
        return jsonify({'error': 'Invalid or inactive API token'}), 401

    payment_req = PaymentRequest.create(
        merchant_user_id=api_token.user_id,
        amount=amount,
        final_url=final_url,
        session_key=session_key,
        merchant_name=api_token.merchant_name
    )

    from app import get_base_url
    base_url = get_base_url()
    payment_url = f"{base_url}/pay?q={payment_req.txn_code}"

    return jsonify({
        'payment_url': payment_url,
        'txn': payment_req.txn_code,
        'amount': amount,
        'ref': payment_req.id,
        'session_key': session_key,
        'status': 'pending'
    })


# ─── Customer Payment Page ───────────────────────────────────────────────────

@payment_api_bp.route('/pay', methods=['GET', 'POST'])
def pay_merchant():
    # If not logged in, redirect to login and come back here afterwards
    if not current_user.is_authenticated:
        from flask import request as req
        next_url = req.full_path if req.query_string else req.path
        return redirect(url_for('auth.login', next=next_url))

    txn_code = request.args.get('q', '').strip()

    if not txn_code:
        return render_template('payment_api/pay.html',
                               error='Invalid payment link — no transaction code found.',
                               payment_req=None, merchant=None,
                               prepaid_cards=[], credit_cards=[])

    payment_req = PaymentRequest.get_by_txn(txn_code)
    if not payment_req:
        return render_template('payment_api/pay.html',
                               error='Payment request not found. The link may be invalid.',
                               payment_req=None, merchant=None,
                               prepaid_cards=[], credit_cards=[])

    if payment_req.status == 'paid':
        return render_template('payment_api/pay.html',
                               error='This payment has already been completed.',
                               payment_req=None, merchant=None,
                               prepaid_cards=[], credit_cards=[])

    merchant = payment_req.get_merchant()
    prepaid_cards = [c for c in PrepaidCard.get_user_cards(current_user.id) if c.is_active]
    credit_cards = [c for c in CreditCard.get_user_cards(current_user.id) if c.is_active]

    if request.method == 'POST':
        if current_user.id == payment_req.merchant_user_id:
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

    return render_template('payment_api/pay.html',
                           payment_req=payment_req,
                           merchant=merchant,
                           error=None,
                           prepaid_cards=prepaid_cards,
                           credit_cards=credit_cards)


def _settle_payment(payment_req, payer_id: int, amount: float, payment_method: str,
                    card_number: str, card_type: str) -> tuple[bool, str]:
    """Debit the payer and credit the merchant in one atomic transaction."""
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
        request['paid_at'] = __import__('datetime').datetime.utcnow().isoformat()

    payment_req.status = 'paid'
    payment_req.paid_by_user_id = payer_id
    return True, 'Payment completed.'


def _append_card_ledger(data, user_id: int, card_number: str, card_type: str,
                        amount: float, direction: str, description: str) -> None:
    transactions = data.setdefault('transactions', [])
    transactions.append({
        'id': _next_id(transactions),
        'user_id': user_id,
        'amount': round(abs(float(amount)), 2),
        'type': direction,
        'description': description,
        'timestamp': __import__('datetime').datetime.utcnow().isoformat(),
        'card_number': str(card_number),
        'card_type': card_type,
    })


# ─── Verify Payment API ───────────────────────────────────────────────────────

@payment_api_bp.route('/api/pay/verify')
def verify_payment():
    """
    GET /api/pay/verify?token=API_KEY&session_key=MERCHANT_GENERATED_KEY
    OR: GET /api/pay/verify?token=API_KEY&txn=TXN_CODE

    Returns the current status of a payment transaction.
    """
    token_str   = request.args.get('token', '').strip()
    session_key = request.args.get('session_key', '').strip()
    txn_code    = request.args.get('txn', '').strip()

    if not token_str or (not session_key and not txn_code):
        return jsonify({
            'error': 'Provide token + session_key, or token + txn'
        }), 400

    api_token = APIToken.get_by_token(token_str)
    if not api_token:
        return jsonify({'error': 'Invalid or inactive API token'}), 401

    # Find payment request by session_key or txn_code
    if session_key:
        all_reqs = PaymentRequest.get_by_merchant(api_token.user_id)
        payment_req = next((r for r in all_reqs if r.session_key == session_key), None)
    else:
        payment_req = PaymentRequest.get_by_txn(txn_code)

    if not payment_req:
        return jsonify({'error': 'Transaction not found'}), 404

    if payment_req.merchant_user_id != api_token.user_id:
        return jsonify({'error': 'This transaction does not belong to your account'}), 403

    return jsonify({
        'status': payment_req.status,
        'amount': payment_req.amount,
        'session_key': payment_req.session_key,
        'paid_at': payment_req.paid_at,
        'ref': payment_req.id,
        'txn': payment_req.txn_code
    })
