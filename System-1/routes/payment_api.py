from flask import Blueprint, request, jsonify, render_template, redirect, url_for, flash
from flask_login import login_required, current_user
from urllib.parse import urlencode
from models import APIToken, PaymentRequest, User, PrepaidCard, CreditCard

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
    prepaid_cards = [c for c in PrepaidCard.get_all() if c.is_active]
    credit_cards  = [c for c in CreditCard.get_all()  if c.is_active]

    if request.method == 'POST':
        if current_user.id == payment_req.merchant_user_id:
            flash('You cannot pay yourself.', 'error')
            return redirect(url_for('payment_api.pay_merchant', q=txn_code))

        payment_method = request.form.get('payment_method', 'balance')
        card_number    = request.form.get('card_number', '').strip()
        card_pin       = request.form.get('card_pin', '').strip()
        amount         = payment_req.amount

        payment_successful = False
        payment_source     = ''

        if payment_method == 'balance':
            if current_user.balance >= amount:
                current_user.update_balance(
                    -amount,
                    f'Merchant payment to {merchant.username} (Ref #{payment_req.id})'
                )
                payment_successful = True
                payment_source = 'Account Balance'
            else:
                flash(f'Insufficient balance. You have {current_user.balance:.2f} BRAD but need {amount:.2f} BRAD.', 'error')

        elif payment_method == 'prepaid_card':
            if not card_number or not card_pin:
                flash('Enter card number and PIN.', 'error')
            else:
                card = PrepaidCard.get_by_card_number(card_number)
                if not card or not card.is_active:
                    flash('Invalid or inactive prepaid card.', 'error')
                elif card.pin != card_pin:
                    flash('Incorrect PIN.', 'error')
                elif card.balance < amount:
                    flash(f'Insufficient card balance. Available: {card.balance:.2f} BRAD, Required: {amount:.2f} BRAD.', 'error')
                else:
                    card.deduct_balance(amount, f'Merchant payment to {merchant.username} (Ref #{payment_req.id})')
                    payment_successful = True
                    payment_source = f'Prepaid Card {card.card_number}'

        elif payment_method == 'credit_card':
            if not card_number or not card_pin:
                flash('Enter card number and PIN.', 'error')
            else:
                card = CreditCard.get_by_card_number(card_number)
                if not card or not card.is_active:
                    flash('Invalid or inactive credit card.', 'error')
                elif card.pin != card_pin:
                    flash('Incorrect PIN.', 'error')
                elif card.available_credit < amount:
                    flash(f'Insufficient credit limit. Available: {card.available_credit:.2f} BRAD, Required: {amount:.2f} BRAD.', 'error')
                else:
                    card.make_purchase(amount, f'Merchant payment to {merchant.username} (Ref #{payment_req.id})')
                    payment_successful = True
                    payment_source = f'Credit Card {card.card_number}'

        else:
            flash('Invalid payment method selected.', 'error')

        if payment_successful:
            # Credit the merchant for balance-based payments only
            # (card payments debit the card; merchant still gets credited)
            if payment_method != 'balance':
                merchant.update_balance(
                    amount,
                    f'Payment received from {current_user.username} via {payment_source} (Ref #{payment_req.id})'
                )
            else:
                merchant.update_balance(
                    amount,
                    f'Payment received from {current_user.username} (Ref #{payment_req.id})'
                )
            payment_req.mark_paid(current_user.id)

            params = {
                'status': 'success',
                'session_key': payment_req.session_key,
                'txn': payment_req.txn_code,
                'amount': payment_req.amount,
                'ref': payment_req.id
            }
            sep = '&' if '?' in payment_req.final_url else '?'
            callback_url = payment_req.final_url + sep + urlencode(params)
            return redirect(callback_url)

        return redirect(url_for('payment_api.pay_merchant', q=txn_code))

    return render_template('payment_api/pay.html',
                           payment_req=payment_req,
                           merchant=merchant,
                           error=None,
                           prepaid_cards=prepaid_cards,
                           credit_cards=credit_cards)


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
