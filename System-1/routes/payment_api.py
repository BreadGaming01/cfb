import math
from datetime import datetime

from flask import Blueprint, request, jsonify, render_template, redirect, url_for, flash
from flask_login import login_required, current_user
from urllib.parse import urlencode
from models import (APIToken, CreditCard, DebitCard, PaymentRequest, PrepaidCard,
                    find_card_by_number)
from utils.db import db
from utils.ledger import LedgerError, charge_card, credit, debit
from utils.payment_service import cards_for, charge_source, issue_nonce, require_nonce
from utils.payment_targets import card_from_source_qr, parse_target, pay_target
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

@payment_api_bp.route('/api/pay/initiate', methods=['GET', 'POST'])
def initiate_payment():
    """
    Initiate a payment request.

    GET/POST /api/pay/initiate
        token=API_KEY
        requiredamount=50
        session_key=MERCHANT_GENERATED_KEY
        final_url=https://yoursite.com/done
        idempotency_key=optional-unique-key

    Reusing session_key or idempotency_key returns the original request instead
    of creating a duplicate payment.
    """
    payload = request.form if request.form else (request.get_json(silent=True) or {})
    token_str = str(payload.get('token') or request.args.get('token') or '').strip()
    required_amount = str(payload.get('requiredamount') or request.args.get('requiredamount') or '').strip()
    session_key = str(payload.get('session_key') or request.args.get('session_key') or '').strip()
    final_url = str(payload.get('final_url') or request.args.get('final_url') or '').strip()
    idempotency_key = str(payload.get('idempotency_key') or request.args.get('idempotency_key') or '').strip()

    missing = []
    if not token_str: missing.append('token')
    if not required_amount: missing.append('requiredamount')
    if not session_key: missing.append('session_key')
    if not final_url: missing.append('final_url')
    if missing:
        return jsonify({'error': 'Missing required parameters', 'missing': missing}), 400
    if len(session_key) > 128 or len(idempotency_key) > 128:
        return jsonify({'error': 'session_key and idempotency_key must be 128 characters or fewer'}), 400

    try:
        amount = float(required_amount)
        if not math.isfinite(amount) or amount <= 0 or amount > 1_000_000_000:
            raise ValueError
        amount = round(amount, 2)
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
        merchant_name=api_token.merchant_name,
        idempotency_key=idempotency_key,
    )
    if round(float(payment_req.amount), 2) != amount:
        return jsonify({'error': 'This session_key or idempotency_key was already used with a different amount'}), 409

    from app import get_base_url
    base_url = get_base_url()
    payment_url = f"{base_url}/pay?q={payment_req.txn_code}"

    return jsonify({
        'payment_url': payment_url,
        'txn': payment_req.txn_code,
        'amount': payment_req.amount,
        'ref': payment_req.id,
        'session_key': payment_req.session_key,
        'status': payment_req.status,
        'idempotent_reuse': getattr(payment_req, 'reused', False),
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
        # /pay without a merchant transaction code is the universal scan-and-pay page.
        from routes.payments import universal_pay as universal_view
        return universal_view()

    payment_req = PaymentRequest.get_by_txn(txn_code)
    if not payment_req:
        return render_template('payment_api/pay.html',
                               error='Payment request not found. The link may be invalid.',
                               payment_req=None, merchant=None,
                               prepaid_cards=[], credit_cards=[], debit_cards=[])

    if payment_req.status == 'paid':
        return render_template('payment_api/pay.html',
                               error='This payment has already been completed.',
                               payment_req=None, merchant=None,
                               prepaid_cards=[], credit_cards=[], debit_cards=[])

    merchant = payment_req.get_merchant()
    prepaid_cards = [c for c in PrepaidCard.get_user_cards(current_user.id) if c.is_active]
    credit_cards = [c for c in CreditCard.get_user_cards(current_user.id) if c.is_active]
    debit_cards = [c for c in DebitCard.get_user_cards(current_user.id) if c.is_active]

    if request.method == 'POST':
        if current_user.id == payment_req.merchant_user_id:
            flash('You cannot pay yourself.', 'error')
            return redirect(url_for('payment_api.pay_merchant', q=txn_code))

        try:
            require_nonce(request.form.get('payment_nonce'))
        except LedgerError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('payment_api.pay_merchant', q=txn_code))

        payment_method = request.form.get('payment_method', 'balance')
        card_suffix = {'prepaid_card': 'prepaid', 'credit_card': 'credit',
                       'debit_card': 'debit'}.get(payment_method)
        card_number = (request.form.get('card_number') or '').strip()
        if not card_number and card_suffix:
            card_number = (request.form.get(f'card_number_{card_suffix}') or '').strip()
        card_pin = (request.form.get('card_pin') or '').strip()
        if not card_pin and card_suffix:
            card_pin = (request.form.get(f'card_pin_{card_suffix}') or '').strip()
        source_qr = (request.form.get('source_qr') or '').strip()
        if source_qr:
            try:
                source_type, source_card = card_from_source_qr(source_qr)
            except LedgerError as exc:
                flash(str(exc), 'error')
                return redirect(url_for('payment_api.pay_merchant', q=txn_code))
            card_type = source_type
            card_number = source_card.card_number
            if payment_method != 'qr':
                payment_method = f'{source_type}_card'
        try:
            amount = float(payment_req.amount)
        except (TypeError, ValueError):
            amount = 0.0
        if not math.isfinite(amount) or amount <= 0:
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
        elif payment_method == 'debit_card':
            card_type = 'debit'
            card = DebitCard.get_by_card_number(card_number)

        if payment_method in ('prepaid_card', 'credit_card', 'debit_card'):
            if not card:
                flash('Card not found.', 'error')
                return redirect(url_for('payment_api.pay_merchant', q=txn_code))
            if not source_qr and card.user_id != current_user.id:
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
        elif payment_method == 'qr':
            try:
                target = parse_target(request.form.get('recipient_qr') or '')
            except LedgerError as exc:
                flash(str(exc), 'error')
                return redirect(url_for('payment_api.pay_merchant', q=txn_code))
            if target.user_id != payment_req.merchant_user_id:
                flash('That QR does not belong to this merchant.', 'error')
                return redirect(url_for('payment_api.pay_merchant', q=txn_code))

        ok, message = _settle_payment(
            payment_req=payment_req,
            payer_id=current_user.id,
            amount=amount,
            payment_method=payment_method,
            card_number=card_number,
            card_type=card_type,
            card_pin=card_pin,
            form=request.form,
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
                           credit_cards=credit_cards,
                           debit_cards=debit_cards,
                           payment_cards=cards_for(current_user.id),
                           payment_nonce=issue_nonce())


def _settle_payment(payment_req, payer_id: int, amount: float, payment_method: str,
                    card_number: str, card_type: str, card_pin: str = '',
                    form=None) -> tuple[bool, str]:
    """Debit the payer and credit the merchant in one atomic transaction."""
    if not math.isfinite(amount) or amount <= 0:
        return False, 'Invalid payment amount.'
    method = (payment_method or 'balance').lower()
    if method not in {'balance', 'prepaid_card', 'credit_card', 'debit_card', 'qr'}:
        return False, 'Invalid payment method selected.'
    try:
        with db.atomic() as data:
            payer = next((u for u in data.get('users', []) if u.get('id') == payer_id), None)
            merchant = next((u for u in data.get('users', [])
                             if u.get('id') == payment_req.merchant_user_id), None)
            request = next((r for r in data.get('payment_requests', [])
                            if r.get('id') == payment_req.id), None)
            if request is None or request.get('status') != 'pending':
                raise LedgerError('This payment request is no longer pending.')
            if payer is None or merchant is None:
                raise LedgerError('Account not found.')
            if payer.get('is_frozen') or merchant.get('is_frozen'):
                raise LedgerError('One of the accounts is frozen.')
            description = f'Merchant payment to {merchant.get("username")} (Ref #{request["id"]})'
            if method == 'qr':
                target = parse_target((form.get('recipient_qr') if form else '') or '')
                if target.user_id != merchant['id']:
                    raise LedgerError('That QR does not belong to this merchant.')
                source_qr = (form.get('source_qr') if form else '') or ''
                if source_qr:
                    source_type, source_card = card_from_source_qr(source_qr)
                    source_card_number = source_card.card_number
                    if source_card.user_id == merchant['id']:
                        raise LedgerError('The funding card belongs to the recipient')
                    if (target.kind == 'card' and target.card_type == source_type
                            and str(target.card.card_number) == str(source_card_number)):
                        raise LedgerError('You cannot pay a card from itself')
                else:
                    source_type = (form.get('qr_source_type') if form else '') or 'balance'
                    source_card_number = (form.get('qr_card_number') if form else '') or ''
                charge_source(
                    data, payer_id, amount, description, source_type,
                    source_card_number,
                    (form.get('qr_pin') if form else '') or '',
                    idempotency_key=f'payreq:{request["id"]}:payer',
                    allow_any_owner=True,
                )
                pay_target(data, target, amount, description,
                           idempotency_key=f'payreq:{request["id"]}:target')
            else:
                if method == 'balance':
                    debit(data, payer_id, amount, description, payment_method='bank_account')
                else:
                    expected_type = {'prepaid_card': 'prepaid', 'credit_card': 'credit',
                                     'debit_card': 'debit'}[method]
                    if card_type != expected_type:
                        raise LedgerError('Invalid payment method selected.')
                    source_qr = (form.get('source_qr') if form else '') or ''
                    if source_qr:
                        source_type, source_card = card_from_source_qr(source_qr)
                        card_type = source_type
                        card_number = source_card.card_number
                    else:
                        _, source_card = find_card_by_number(card_number)
                    if source_card is not None and source_card.user_id == merchant['id']:
                        raise LedgerError('The funding card belongs to the recipient')
                    charge_card(data, payer_id, card_type, card_number, amount, description,
                                pin=card_pin,
                                idempotency_key=f'payreq:{request["id"]}:payer',
                                allow_any_owner=True)
                credit(data, merchant['id'], amount,
                       f'Payment received from {payer.get("username")} (Ref #{request["id"]})',
                       payment_method=method)
            request['status'] = 'paid'
            request['paid_by_user_id'] = payer_id
            request['paid_at'] = datetime.utcnow().isoformat()
    except LedgerError as exc:
        return False, str(exc)

    payment_req.status = 'paid'
    payment_req.paid_by_user_id = payer_id
    return True, 'Payment completed.'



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
