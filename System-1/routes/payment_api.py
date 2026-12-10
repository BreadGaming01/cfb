"""Developer API, hosted checkout, guest card checkout, UPI and refunds."""

from __future__ import annotations

import json
import math
import secrets
import uuid
from datetime import datetime, timedelta
from urllib.parse import urlencode

from flask import (Blueprint, current_app, flash, jsonify, redirect, render_template,
                   request, session, url_for)
from flask_login import current_user, login_required

from models import (APIToken, CreditCard, DebitCard, PaymentRequest, PrepaidCard,
                    User, find_card_by_number)
from utils.db import db
from utils.ledger import LedgerError, charge_card, credit, debit, refund_payment
from utils.payment_links import build_upi_uri, classify_payment_payload, resolve_cfb_upi_id
from utils.payment_service import cards_for, charge_source, issue_nonce, require_nonce
from utils.payment_targets import card_from_source_qr, parse_target, pay_target
from utils.security import rate_limit, safe_external_url
from utils.webhooks import deliver_async, recent_deliveries, validate_webhook_url

payment_api_bp = Blueprint('payment_api', __name__)


def _base_url() -> str:
    from app import get_base_url
    return get_base_url()


def _body() -> dict:
    return request.get_json(silent=True) or request.form.to_dict() or {}


def _api_token() -> APIToken | None:
    raw = (request.args.get('token') or request.headers.get('X-API-Key')
           or _body().get('token') or '').strip()
    return APIToken.get_by_token(raw) if raw else None


def _api_error(message: str, status: int = 400, code: str = 'api_error'):
    return jsonify({'error': message, 'code': code, 'success': False}), status


def _payment_payload(payment: PaymentRequest, include_url: bool = True) -> dict:
    data = {
        'ref': payment.id, 'txn': payment.txn_code, 'amount': round(payment.amount, 2),
        'status': payment.status, 'session_key': payment.session_key,
        'merchant_name': payment.merchant_name, 'description': payment.description,
        'created_at': payment.created_at, 'paid_at': payment.paid_at,
        'expires_at': payment.expires_at, 'payment_method': payment.payment_method,
        'refunded_at': payment.refunded_at, 'refund_amount': payment.refund_amount,
        'callback_url': payment.callback_url,
    }
    if include_url and payment.status == 'pending':
        data['payment_url'] = f"{_base_url()}/pay?q={payment.txn_code}"
        data['guest_payment_url'] = f"{_base_url()}/pay/guest?q={payment.txn_code}"
    return data


def _payment_webhook_url(payment: PaymentRequest, token: APIToken | None = None) -> str:
    if payment.webhook_url:
        return payment.webhook_url
    if token and token.webhook_url:
        return token.webhook_url
    tokens = APIToken.get_all_by_user(payment.merchant_user_id)
    return next((t.webhook_url for t in tokens if t.webhook_url), '')


def _notify_payment(payment: PaymentRequest, event: str, token: APIToken | None = None,
                    extra: dict | None = None) -> None:
    url = _payment_webhook_url(payment, token)
    if not url:
        return
    payload = {
        'event': event, 'ref': payment.id, 'txn': payment.txn_code,
        'amount': round(payment.amount, 2), 'status': payment.status,
        'session_key': payment.session_key, 'paid_at': payment.paid_at,
        'payment_method': payment.payment_method,
        'merchant_name': payment.merchant_name,
    }
    payload.update(extra or {})
    secret = ''
    if token and token.webhook_url == url:
        secret = token.webhook_secret
    else:
        secret = next((t.webhook_secret for t in
                       APIToken.get_all_by_user(payment.merchant_user_id)
                       if t.webhook_url == url and t.webhook_secret), '')
    deliver_async(url, payload, secret=secret, event=event,
                  owner_id=payment.merchant_user_id)


def _redirect_success(payment: PaymentRequest) -> str:
    params = {
        'status': 'success', 'session_key': payment.session_key,
        'txn': payment.txn_code, 'amount': payment.amount, 'ref': payment.id,
    }
    final_url = safe_external_url(payment.callback_url or payment.final_url) or _base_url()
    sep = '&' if '?' in final_url else '?'
    return final_url + sep + urlencode(params)


# ─── Developer dashboard and key lifecycle ──────────────────────────────────

@payment_api_bp.route('/developer')
@login_required
def developer_dashboard():
    tokens = APIToken.get_all_by_user(current_user.id, include_revoked=True)
    active_tokens = [t for t in tokens if t.is_active and not t.is_expired]
    payment_history = PaymentRequest.get_by_merchant(current_user.id)
    payment_history.sort(key=lambda item: item.created_at, reverse=True)
    stats = {
        'requests': sum(t.request_count for t in tokens),
        'successful_requests': sum(t.success_count for t in tokens),
        'failed_requests': sum(t.failure_count for t in tokens),
        'successful_payments': sum(1 for p in payment_history if p.status == 'paid'),
        'pending_payments': sum(1 for p in payment_history if p.status == 'pending'),
        'failed_payments': sum(1 for p in payment_history if p.status in {'failed', 'cancelled', 'expired'}),
        'revenue': round(sum(p.amount for p in payment_history if p.status == 'paid'), 2),
    }
    return render_template('payment_api/dashboard.html', tokens=tokens,
                           active_tokens=active_tokens, payment_history=payment_history,
                           stats=stats,
                           deliveries=recent_deliveries(20, owner_id=current_user.id),
                           new_token=session.pop('new_api_token', None),
                           base_url=_base_url())


@payment_api_bp.route('/developer/generate-token', methods=['POST'])
@login_required
@rate_limit('developer_token_create', limit=20, window_seconds=60)
def generate_token():
    label = (request.form.get('label') or '').strip()[:80] or 'Unnamed Key'
    merchant_name = (request.form.get('merchant_name') or '').strip()[:120]
    app_name = (request.form.get('app_name') or '').strip()[:120]
    environment = (request.form.get('environment') or 'production').strip().lower()
    expires_days = request.form.get('expires_days') or ''
    expires_at = None
    if expires_days:
        try:
            days = max(1, min(int(expires_days), 3650))
            expires_at = (datetime.utcnow() + timedelta(days=days)).isoformat()
        except (TypeError, ValueError):
            expires_at = None
    token = APIToken.create(current_user.id, label=label, merchant_name=merchant_name,
                            environment=environment, app_name=app_name,
                            expires_at=expires_at)
    session['new_api_token'] = {'label': label, 'token': token.token,
                                'environment': token.environment,
                                'webhook_secret': token.webhook_secret}
    flash(f'API key "{label}" created. Copy it now — it will not be shown again.', 'success')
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


@payment_api_bp.route('/developer/regenerate-token/<int:token_id>', methods=['POST'])
@login_required
@rate_limit('developer_token_regenerate', limit=20, window_seconds=60)
def regenerate_token(token_id):
    token = APIToken.get_by_id(token_id)
    if not token or token.user_id != current_user.id:
        flash('Token not found or not yours.', 'error')
        return redirect(url_for('payment_api.developer_dashboard'))
    plain = token.regenerate()
    session['new_api_token'] = {'label': token.label, 'token': plain,
                                'environment': token.environment,
                                'webhook_secret': token.webhook_secret}
    flash('API key regenerated. The previous secret no longer works.', 'success')
    return redirect(url_for('payment_api.developer_dashboard'))


@payment_api_bp.route('/developer/webhook/<int:token_id>', methods=['POST'])
@login_required
def configure_webhook(token_id):
    token = APIToken.get_by_id(token_id)
    if not token or token.user_id != current_user.id:
        flash('Token not found or not yours.', 'error')
        return redirect(url_for('payment_api.developer_dashboard'))
    webhook_url = (request.form.get('webhook_url') or '').strip()
    callback_url = (request.form.get('callback_url') or '').strip()
    if webhook_url and not validate_webhook_url(webhook_url):
        flash('Webhook URL must be a public http(s) URL.', 'error')
        return redirect(url_for('payment_api.developer_dashboard'))
    if callback_url and not safe_external_url(callback_url):
        flash('Callback URL must be an absolute http(s) URL.', 'error')
        return redirect(url_for('payment_api.developer_dashboard'))
    generated_secret = None
    with db.atomic() as data:
        row = next((t for t in data.get('api_tokens', []) if t.get('id') == token.id), None)
        if row is not None:
            row['webhook_url'] = webhook_url
            row['callback_url'] = callback_url
            if not row.get('webhook_secret'):
                row['webhook_secret'] = secrets.token_urlsafe(32)
                generated_secret = row['webhook_secret']
    flash('Webhook and callback settings saved.', 'success')
    if generated_secret:
        session['new_api_token'] = {'label': token.label, 'token': '',
                                    'environment': token.environment,
                                    'webhook_secret': generated_secret}
    return redirect(url_for('payment_api.developer_dashboard'))


@payment_api_bp.route('/developer/webhook/<int:token_id>/test', methods=['POST'])
@login_required
def test_webhook(token_id):
    token = APIToken.get_by_id(token_id)
    if not token or token.user_id != current_user.id or not token.webhook_url:
        flash('Configure a webhook URL first.', 'error')
        return redirect(url_for('payment_api.developer_dashboard'))
    sent = deliver_async(token.webhook_url, {
        'event': 'webhook.test', 'token_id': token.id,
        'merchant_name': token.merchant_name,
        'message': 'This is a CFB webhook test.',
    }, secret=token.webhook_secret, event='webhook.test',
        owner_id=current_user.id)
    flash('Webhook test queued.' if sent else 'Webhook URL was rejected.',
          'success' if sent else 'error')
    return redirect(url_for('payment_api.developer_dashboard'))


# ─── Payment initiation API ─────────────────────────────────────────────────

@payment_api_bp.route('/api/pay/initiate', methods=['GET', 'POST'])
@rate_limit('api_initiate', limit=120, window_seconds=60, by_user=False)
def initiate_payment():
    payload = _body()
    token_str = str(payload.get('token') or request.args.get('token') or '').strip()
    required_amount = str(payload.get('requiredamount') or payload.get('amount')
                           or request.args.get('requiredamount') or '').strip()
    session_key = str(payload.get('session_key') or request.args.get('session_key') or '').strip()
    final_url = str(payload.get('final_url') or request.args.get('final_url') or '').strip()
    idempotency_key = str(payload.get('idempotency_key')
                          or request.headers.get('Idempotency-Key') or '').strip()

    missing = [name for name, value in (('token', token_str),
               ('requiredamount', required_amount), ('session_key', session_key),
               ('final_url', final_url)) if not value]
    if missing:
        return _api_error(f"Missing required parameters: {', '.join(missing)}", 400,
                          'missing_parameters')
    if len(session_key) > 128 or len(idempotency_key) > 128:
        return _api_error('session_key and idempotency_key must be 128 characters or fewer',
                          400, 'invalid_key')
    try:
        amount = round(float(required_amount), 2)
        if not math.isfinite(amount) or amount <= 0 or amount > 1_000_000_000:
            raise ValueError
    except ValueError:
        return _api_error('requiredamount must be a positive number', 400, 'invalid_amount')
    final_url = safe_external_url(final_url)
    if not final_url:
        return _api_error('final_url must be an absolute http(s) URL', 400, 'invalid_redirect')

    api_token = APIToken.get_by_token(token_str)
    if not api_token:
        return _api_error('Invalid, revoked, or expired API token', 401, 'invalid_token')

    callback_url = (payload.get('callback_url') or api_token.callback_url or '').strip()
    if callback_url and not safe_external_url(callback_url):
        return _api_error('callback_url must be an absolute http(s) URL', 400, 'invalid_callback')
    webhook_url = (payload.get('webhook_url') or api_token.webhook_url or '').strip()
    if webhook_url and not validate_webhook_url(webhook_url):
        return _api_error('webhook_url must be a public http(s) URL', 400, 'invalid_webhook')
    expires_at = None
    expires_in = payload.get('expires_in') or request.args.get('expires_in')
    if expires_in:
        try:
            seconds = max(60, min(int(expires_in), 86400 * 30))
            expires_at = (datetime.utcnow() + timedelta(seconds=seconds)).isoformat()
        except (TypeError, ValueError):
            return _api_error('expires_in must be a number of seconds', 400, 'invalid_expiry')
    metadata = payload.get('metadata') or {}
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except (TypeError, ValueError):
            return _api_error('metadata must be valid JSON', 400, 'invalid_metadata')
    if not isinstance(metadata, dict):
        return _api_error('metadata must be an object', 400, 'invalid_metadata')

    payment_req = PaymentRequest.create(
        merchant_user_id=api_token.user_id, amount=amount, final_url=final_url,
        session_key=session_key, merchant_name=api_token.merchant_name,
        idempotency_key=idempotency_key,
        description=str(payload.get('description') or '')[:300],
        expires_at=expires_at, callback_url=callback_url,
        webhook_url=webhook_url, metadata=metadata,
    )
    if round(float(payment_req.amount), 2) != amount:
        return _api_error('This session_key or idempotency_key was already used with a different amount',
                          409, 'idempotency_conflict')

    upi_id = f"{api_token.user_id}@cfb"
    result = _payment_payload(payment_req)
    result.update({
        'idempotent_reuse': bool(getattr(payment_req, 'reused', False)),
        'token_prefix': api_token.token_prefix,
        'upi_id': upi_id,
        'upi_uri': build_upi_uri(upi_id, api_token.merchant_name or api_token.label,
                                 payment_req.amount, payment_req.description,
                                 payment_req.txn_code),
        'qr_payload': f"CFB-PAY:{api_token.user_id}:{payment_req.amount:.2f}:{payment_req.description}",
    })
    return jsonify(result)


# ─── Hosted payment page ────────────────────────────────────────────────────

def _payment_or_status(txn_code: str):
    payment_req = PaymentRequest.get_by_txn(txn_code) if txn_code else None
    if not payment_req:
        return None, render_template('payment_api/pay.html', error=(
            'Payment request not found. The link may be invalid.'), payment_req=None,
            merchant=None, prepaid_cards=[], credit_cards=[], debit_cards=[],
            status='invalid')
    if payment_req.status == 'pending' and payment_req.is_expired:
        payment_req.mark_status('expired')
    if payment_req.status != 'pending':
        return payment_req, render_template(
            'payment_api/pay.html', payment_req=payment_req,
            merchant=payment_req.get_merchant(), error=None, status=payment_req.status,
            prepaid_cards=[], credit_cards=[], debit_cards=[])
    return payment_req, None


@payment_api_bp.route('/pay', methods=['GET', 'POST'])
def pay_merchant():
    txn_code = (request.args.get('q') or request.form.get('q') or '').strip()
    if not txn_code:
        if not current_user.is_authenticated:
            return redirect(url_for('auth.login', next=request.full_path))
        from routes.payments import universal_pay as universal_view
        return universal_view()

    payment_req, status_response = _payment_or_status(txn_code)
    if status_response is not None:
        return status_response
    if not current_user.is_authenticated:
        return redirect(url_for('payment_api.guest_pay', q=txn_code))

    merchant = payment_req.get_merchant()
    if request.method == 'POST':
        try:
            require_nonce(request.form.get('payment_nonce'))
        except LedgerError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('payment_api.pay_merchant', q=txn_code))
        payment_method = (request.form.get('payment_method') or 'balance').strip().lower()
        use_other_card = payment_method == 'other_card'
        if use_other_card:
            other_type = (request.form.get('other_card_type') or '').strip().lower()
            if other_type in {'prepaid', 'credit', 'debit'}:
                payment_method = f'{other_type}_card'
        card_suffix = {'prepaid_card': 'prepaid', 'credit_card': 'credit',
                       'debit_card': 'debit'}.get(payment_method)
        card_number = (request.form.get('card_number') or '').strip()
        if use_other_card:
            card_number = (request.form.get('other_card_number') or '').strip()
        elif not card_number and card_suffix:
            card_number = (request.form.get(f'card_number_{card_suffix}') or '').strip()
        card_pin = (request.form.get('card_pin') or '').strip()
        if use_other_card:
            card_pin = (request.form.get('other_card_pin') or '').strip()
        elif not card_pin and card_suffix:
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

        ok, message = _settle_payment(
            payment_req=payment_req, payer_id=current_user.id,
            amount=payment_req.amount, payment_method=payment_method,
            card_number=card_number, card_type=card_suffix or None,
            card_pin=card_pin, form=request.form)
        if not ok:
            flash(message, 'error')
            return redirect(url_for('payment_api.pay_merchant', q=txn_code))
        _notify_payment(payment_req, 'payment.paid')
        return redirect(_redirect_success(payment_req))

    return render_template('payment_api/pay.html', payment_req=payment_req,
                           merchant=merchant, error=None,
                           prepaid_cards=[c for c in PrepaidCard.get_user_cards(current_user.id) if c.is_active],
                           credit_cards=[c for c in CreditCard.get_user_cards(current_user.id) if c.is_active],
                           debit_cards=[c for c in DebitCard.get_user_cards(current_user.id) if c.is_active],
                           payment_cards=cards_for(current_user.id),
                           payment_nonce=issue_nonce(), status='pending')


@payment_api_bp.route('/pay/guest', methods=['GET', 'POST'])
@rate_limit('guest_payment', limit=30, window_seconds=60, by_user=False)
def guest_pay():
    txn_code = (request.args.get('q') or request.form.get('q') or '').strip()
    payment_req, status_response = _payment_or_status(txn_code)
    if status_response is not None:
        return status_response
    merchant = payment_req.get_merchant()
    if request.method == 'POST':
        try:
            require_nonce(request.form.get('payment_nonce'))
        except LedgerError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('payment_api.guest_pay', q=txn_code))
        card_type = (request.form.get('card_type') or 'debit').strip().lower()
        card_number = (request.form.get('card_number') or '').strip()
        card_pin = (request.form.get('card_pin') or '').strip()
        found_type, card = find_card_by_number(card_number)
        if card is None or found_type != card_type:
            flash('Card not found. Check the card type and number.', 'error')
            return redirect(url_for('payment_api.guest_pay', q=txn_code))
        ok, message = _settle_payment(
            payment_req=payment_req, payer_id=card.user_id,
            amount=payment_req.amount, payment_method=f'{found_type}_card',
            card_number=card_number, card_type=found_type, card_pin=card_pin,
            form=request.form, guest=True)
        if not ok:
            flash(message, 'error')
            return redirect(url_for('payment_api.guest_pay', q=txn_code))
        _notify_payment(payment_req, 'payment.paid')
        return redirect(_redirect_success(payment_req))
    return render_template('payment_api/guest_pay.html', payment_req=payment_req,
                           merchant=merchant, payment_nonce=issue_nonce())


def _settle_payment(payment_req, payer_id: int, amount: float, payment_method: str,
                    card_number: str, card_type: str = None, card_pin: str = '',
                    form=None, guest: bool = False) -> tuple[bool, str]:
    """Debit the payer and credit the merchant in one atomic transaction."""
    if not math.isfinite(amount) or amount <= 0:
        return False, 'Invalid payment amount.'
    method = (payment_method or 'balance').lower()
    if method not in {'balance', 'prepaid_card', 'credit_card', 'debit_card', 'qr'}:
        return False, 'Invalid payment method selected.'
    source_type = None
    source_number = None
    try:
        with db.atomic() as data:
            payer = next((u for u in data.get('users', []) if u.get('id') == payer_id), None)
            merchant = next((u for u in data.get('users', [])
                             if u.get('id') == payment_req.merchant_user_id), None)
            req = next((r for r in data.get('payment_requests', [])
                        if r.get('id') == payment_req.id), None)
            if req is None or req.get('status') != 'pending':
                raise LedgerError('This payment request is no longer pending.')
            if req.get('expires_at'):
                try:
                    if datetime.fromisoformat(str(req['expires_at'])) <= datetime.utcnow():
                        req['status'] = 'expired'
                        raise LedgerError('This payment request has expired.')
                except (TypeError, ValueError):
                    pass
            if payer is None or merchant is None:
                raise LedgerError('Account not found.')
            if payer.get('is_frozen') or merchant.get('is_frozen'):
                raise LedgerError('One of the accounts is frozen.')
            description = (f'Merchant payment to {merchant.get("username")} '
                           f'(Ref #{req["id"]})')
            if method == 'qr':
                target = parse_target((form.get('recipient_qr') if form else '') or '')
                if target.user_id != merchant['id']:
                    raise LedgerError('That QR does not belong to this merchant.')
                source_qr = (form.get('source_qr') if form else '') or ''
                if source_qr:
                    source_type, source_card = card_from_source_qr(source_qr)
                    source_number = source_card.card_number
                    if source_card.user_id == merchant['id'] and payer_id != merchant['id']:
                        raise LedgerError('The funding card belongs to the recipient')
                    if (target.kind == 'card' and target.card_type == source_type
                            and str(target.card.card_number) == str(source_number)):
                        raise LedgerError('You cannot pay a card from itself')
                else:
                    source_type = (form.get('qr_source_type') if form else '') or 'balance'
                    source_number = (form.get('qr_card_number') if form else '') or ''
                charge_source(data, payer_id, amount, description, source_type,
                              source_number, (form.get('qr_pin') if form else '') or '',
                              idempotency_key=f'payreq:{req["id"]}:payer',
                              allow_any_owner=True)
                pay_target(data, target, amount, description,
                           idempotency_key=f'payreq:{req["id"]}:target')
            else:
                if method == 'balance':
                    debit(data, payer_id, amount, description, payment_method='bank_account')
                    credit(data, merchant['id'], amount,
                           f'Payment received from {payer.get("username")} (Ref #{req["id"]})',
                           payment_method='balance')
                else:
                    source_qr = (form.get('source_qr') if form else '') or ''
                    if source_qr:
                        source_type, source_card = card_from_source_qr(source_qr)
                        card_type = source_type
                        card_number = source_card.card_number
                    else:
                        _, source_card = find_card_by_number(card_number)
                    if (source_card is not None and source_card.user_id == merchant['id']
                            and payer_id != merchant['id']):
                        raise LedgerError('The funding card belongs to the recipient')
                    source_type = card_type or (method[:-5] if method.endswith('_card') else method)
                    source_number = card_number
                    charge_card(data, payer_id, source_type, card_number, amount,
                                description, pin=card_pin,
                                idempotency_key=f'payreq:{req["id"]}:payer',
                                allow_any_owner=True)
                    credit(data, merchant['id'], amount,
                           f'Payment received from {payer.get("username")} (Ref #{req["id"]})',
                           payment_method=method)
            paid_at = datetime.utcnow().isoformat()
            req['status'] = 'paid'
            req['paid_by_user_id'] = payer_id
            req['paid_at'] = paid_at
            req['payment_method'] = method
            req['source_card_type'] = source_type
            req['source_card_number'] = source_number
            req['guest_checkout'] = bool(guest)
    except LedgerError as exc:
        if str(exc) == 'This payment request has expired.':
            payment_req.mark_status('expired')
        return False, str(exc)
    except Exception:
        current_app.logger.exception('Payment settlement failed for request %s', payment_req.id)
        return False, 'Payment failed. Please try again.'
    payment_req.status = 'paid'
    payment_req.paid_by_user_id = payer_id
    payment_req.paid_at = paid_at
    payment_req.payment_method = method
    payment_req.source_card_type = source_type
    payment_req.source_card_number = source_number
    return True, 'Payment completed.'


# ─── UPI links and QR routing ───────────────────────────────────────────────

@payment_api_bp.route('/upi', methods=['GET', 'POST'])
def upi_payment():
    if request.args.get('status') == 'success':
        payment = PaymentRequest.get_by_txn((request.args.get('txn') or '').strip())
        return render_template('payment_api/upi.html', error=None, upi_id='',
                               payee_name=payment.merchant_name if payment else '',
                               amount='', note='', txn_ref='', success=payment)
    raw = (request.args.get('q') or request.form.get('q') or '').strip()
    parsed = classify_payment_payload(raw) if raw else None
    if parsed and parsed.get('kind') == 'upi':
        upi_id = parsed['upi_id']
        payee_name = parsed.get('payee_name') or ''
        amount = parsed.get('amount')
        note = parsed.get('note') or ''
        txn_ref = parsed.get('txn_ref') or ''
    else:
        upi_id = (request.args.get('pa') or request.form.get('pa') or '').strip()
        payee_name = (request.args.get('pn') or request.form.get('pn') or '').strip()
        amount = request.args.get('am') or request.form.get('am') or None
        note = (request.args.get('tn') or request.form.get('tn') or '').strip()
        txn_ref = (request.args.get('tr') or request.form.get('tr') or '').strip()
    if not upi_id:
        return render_template('payment_api/upi.html', error='A UPI ID is required.',
                               upi_id='', payee_name='', amount='', note='', txn_ref='')
    merchant = resolve_cfb_upi_id(upi_id)
    if not merchant:
        return render_template('payment_api/upi.html',
                               error='This UPI ID is not a supported CFB merchant.',
                               upi_id=upi_id, payee_name=payee_name, amount=amount or '',
                               note=note, txn_ref=txn_ref)
    try:
        amount_value = round(float(amount), 2) if amount not in (None, '') else None
        if amount_value is not None and (not math.isfinite(amount_value) or amount_value <= 0):
            amount_value = None
    except (TypeError, ValueError):
        amount_value = None
    if request.method == 'POST' or amount_value:
        if amount_value is None:
            return render_template('payment_api/upi.html', error='Enter a valid amount.',
                                   upi_id=upi_id, payee_name=payee_name or merchant.username,
                                   amount='', note=note, txn_ref=txn_ref)
        callback = safe_external_url((request.args.get('callback')
                                      or request.form.get('callback') or '').strip())
        final_url = callback or f"{_base_url()}/upi"
        payment = PaymentRequest.create(
            merchant_user_id=merchant.id, amount=amount_value, final_url=final_url,
            session_key=f'upi:{txn_ref or secrets.token_urlsafe(12)}',
            merchant_name=payee_name or merchant.username,
            description=note or 'UPI payment', callback_url=callback or '',
            webhook_url='', metadata={'upi_id': upi_id, 'upi_txn_ref': txn_ref},
        )
        return redirect(url_for('payment_api.pay_merchant', q=payment.txn_code))
    return render_template('payment_api/upi.html', error=None, upi_id=upi_id,
                           payee_name=payee_name or merchant.username,
                           amount='', note=note, txn_ref=txn_ref)


@payment_api_bp.route('/api/pay/resolve', methods=['POST'])
@login_required
def resolve_payment_qr():
    payload = request.get_json(silent=True) or request.form
    raw = str(payload.get('qr_data') or payload.get('recipient') or '').strip()
    parsed = classify_payment_payload(raw)
    if parsed['kind'] == 'unsupported':
        return jsonify({'success': False, 'error': parsed.get('reason', 'Unsupported QR')}), 400
    if parsed['kind'] == 'upi':
        if not parsed.get('supported'):
            return jsonify({'success': False, 'error': parsed.get('reason')}), 400
        user = User.get_by_id(parsed['cfb_user_id'])
        if not user:
            return jsonify({'success': False, 'error': 'Merchant not found'}), 404
        return jsonify({'success': True, 'kind': 'upi', 'amount': parsed.get('amount'),
                        'note': parsed.get('note'), 'upi_id': parsed['upi_id'],
                        'recipient': {'type': 'user', 'id': user.id,
                                      'username': user.username,
                                      'display_name': parsed.get('payee_name') or user.username,
                                      'account_number': '****' + str(user.account_number)[-4:]}})
    if parsed['kind'] == 'cfb_payment' and parsed.get('txn'):
        payment = PaymentRequest.get_by_txn(parsed['txn'])
        if not payment:
            return jsonify({'success': False, 'error': 'Payment request not found'}), 404
        return jsonify({'success': True, 'kind': 'payment_request',
                        'payment': _payment_payload(payment, include_url=False)})
    try:
        target = parse_target(raw)
    except LedgerError as exc:
        return jsonify({'success': False, 'error': str(exc)}), 404
    if target.user_id == current_user.id:
        return jsonify({'success': False, 'error': 'You cannot pay yourself'}), 400
    if target.kind == 'user':
        return jsonify({'success': True, 'kind': 'account', 'recipient': {
            'type': 'user', 'id': target.user.id, 'username': target.user.username,
            'display_name': target.user.username,
            'account_number': '****' + str(target.user.account_number)[-4:],
        }})
    owner = User.get_by_id(target.card.user_id)
    holder = getattr(target.card, 'card_holder_name', None) or (
        owner.username if owner else 'Cardholder')
    return jsonify({'success': True, 'kind': 'card', 'recipient': {
        'type': 'card', 'card_type': target.card_type,
        'card_number': '****' + str(target.card.card_number)[-4:],
        'holder_name': holder, 'display_name': holder,
        'username': owner.username if owner else 'Cardholder',
    }})


# ─── Verify, cancel and refund API ──────────────────────────────────────────

@payment_api_bp.route('/api/pay/verify', methods=['GET', 'POST'])
@payment_api_bp.route('/api/pay/status', methods=['GET', 'POST'])
@rate_limit('api_verify', limit=240, window_seconds=60, by_user=False)
def verify_payment():
    api_token = _api_token()
    if not api_token:
        return _api_error('Invalid, revoked, or expired API token', 401, 'invalid_token')
    payload = _body()
    session_key = str(payload.get('session_key') or request.args.get('session_key') or '').strip()
    txn_code = str(payload.get('txn') or request.args.get('txn') or '').strip()
    ref = str(payload.get('ref') or request.args.get('ref') or '').strip()
    if not (session_key or txn_code or ref):
        return _api_error('Provide session_key, txn, or ref', 400, 'missing_reference')
    payment_req = None
    if ref.isdigit():
        payment_req = PaymentRequest.get_by_id(int(ref))
    if not payment_req and txn_code:
        payment_req = PaymentRequest.get_by_txn(txn_code)
    if not payment_req and session_key:
        payment_req = next((p for p in PaymentRequest.get_by_merchant(api_token.user_id)
                            if p.session_key == session_key), None)
    if not payment_req:
        return _api_error('Transaction not found', 404, 'not_found')
    if payment_req.merchant_user_id != api_token.user_id:
        return _api_error('This transaction does not belong to your account', 403, 'forbidden')
    if payment_req.status == 'pending' and payment_req.is_expired:
        payment_req.mark_status('expired')
    return jsonify(_payment_payload(payment_req, include_url=False))


@payment_api_bp.route('/api/pay/cancel', methods=['POST'])
@rate_limit('api_cancel', limit=60, window_seconds=60, by_user=False)
def cancel_payment():
    api_token = _api_token()
    if not api_token:
        return _api_error('Invalid, revoked, or expired API token', 401, 'invalid_token')
    payload = _body()
    payment_req = None
    if str(payload.get('ref') or '').isdigit():
        payment_req = PaymentRequest.get_by_id(int(payload['ref']))
    if not payment_req and payload.get('txn'):
        payment_req = PaymentRequest.get_by_txn(str(payload['txn']))
    if not payment_req and payload.get('session_key'):
        payment_req = next((p for p in PaymentRequest.get_by_merchant(api_token.user_id)
                            if p.session_key == str(payload['session_key'])), None)
    if not payment_req:
        return _api_error('Transaction not found', 404, 'not_found')
    if payment_req.merchant_user_id != api_token.user_id:
        return _api_error('This transaction does not belong to your account', 403, 'forbidden')
    if not payment_req.mark_status('cancelled'):
        return _api_error('Only pending payments can be cancelled', 409, 'not_pending')
    _notify_payment(payment_req, 'payment.cancelled', api_token)
    return jsonify(_payment_payload(payment_req, include_url=False))


@payment_api_bp.route('/api/pay/refund', methods=['POST'])
@rate_limit('api_refund', limit=30, window_seconds=60, by_user=False)
def refund_merchant_payment():
    api_token = _api_token()
    if not api_token:
        return _api_error('Invalid, revoked, or expired API token', 401, 'invalid_token')
    payload = _body()
    payment_req = None
    if str(payload.get('ref') or '').isdigit():
        payment_req = PaymentRequest.get_by_id(int(payload['ref']))
    if not payment_req and payload.get('txn'):
        payment_req = PaymentRequest.get_by_txn(str(payload['txn']))
    if not payment_req and payload.get('session_key'):
        payment_req = next((p for p in PaymentRequest.get_by_merchant(api_token.user_id)
                            if p.session_key == str(payload['session_key'])), None)
    if not payment_req:
        return _api_error('Transaction not found', 404, 'not_found')
    if payment_req.merchant_user_id != api_token.user_id:
        return _api_error('This transaction does not belong to your account', 403, 'forbidden')
    if payment_req.status not in {'paid', 'refunded'}:
        return _api_error('Only paid transactions can be refunded', 409, 'not_refundable')
    remaining = round(payment_req.amount - payment_req.refund_amount, 2)
    if remaining <= 0:
        return _api_error('This transaction is already fully refunded', 409, 'already_refunded')
    try:
        amount = round(float(payload.get('amount') or remaining), 2)
    except (TypeError, ValueError):
        return _api_error('amount must be a positive number', 400, 'invalid_amount')
    if not math.isfinite(amount) or amount <= 0 or amount > remaining:
        return _api_error(f'amount must be between 0.01 and {remaining:.2f}', 400,
                          'invalid_amount')
    payer_id = payment_req.paid_by_user_id
    if not payer_id:
        return _api_error('Original payer is unavailable', 409, 'payer_missing')
    method = payment_req.payment_method or 'balance'
    source_id = payment_req.source_card_number
    if method == 'qr':
        method = payment_req.source_card_type or 'balance'

    idem = str(payload.get('idempotency_key')
               or request.headers.get('Idempotency-Key') or '')
    credit_key = (f'refund:{payment_req.id}:credit:{idem}' if idem
                  else f'refund:{payment_req.id}:credit:{uuid.uuid4().hex}')
    try:
        with db.atomic() as data:
            req = next((r for r in data.get('payment_requests', [])
                        if r.get('id') == payment_req.id), None)
            if req is None or req.get('status') not in {'paid', 'refunded'}:
                raise LedgerError('Only paid transactions can be refunded')
            if data.get('ledger_idempotency', {}).get(credit_key):
                payment_req.refund_amount = round(float(req.get('refund_amount', 0) or 0), 2)
                payment_req.refunded_at = req.get('refunded_at')
                payment_req.status = req.get('status', payment_req.status)
                return jsonify(_payment_payload(payment_req, include_url=False))
            refunded = round(float(req.get('refund_amount', 0) or 0), 2)
            remaining = round(float(req.get('amount', 0) or 0) - refunded, 2)
            if amount > remaining:
                raise LedgerError('Refund exceeds the remaining paid amount')
            debit(data, api_token.user_id, amount,
                  f'Refund for payment #{payment_req.id}',
                  payment_method='refund')
            refund_payment(data, payer_id, method, amount,
                           f'Refund from {api_token.merchant_name or "merchant"} '
                           f'(Ref #{payment_req.id})', source_id=source_id,
                           idempotency_key=credit_key)
            req['refund_amount'] = round(refunded + amount, 2)
            req['refunded_at'] = datetime.utcnow().isoformat()
            if req['refund_amount'] >= float(req.get('amount', 0) or 0):
                req['status'] = 'refunded'
                payment_req.status = 'refunded'
            payment_req.refund_amount = req['refund_amount']
            payment_req.refunded_at = req['refunded_at']
    except LedgerError as exc:
        return _api_error(str(exc), 409, 'refund_failed')
    _notify_payment(payment_req, 'payment.refunded', api_token,
                    {'refund_amount': amount})
    return jsonify(_payment_payload(payment_req, include_url=False))


@payment_api_bp.route('/api/pay/docs')
def api_docs():
    return jsonify({
        'name': 'CFB Developer Payment API', 'version': '1.1',
        'authentication': 'Send token as query parameter, form field, or X-API-Key header.',
        'endpoints': [
            {'method': 'POST', 'path': '/api/pay/initiate',
             'description': 'Create a payment request.'},
            {'method': 'GET', 'path': '/api/pay/verify',
             'description': 'Verify a payment by session_key, txn, or ref.'},
            {'method': 'GET', 'path': '/api/pay/status',
             'description': 'Alias of verify.'},
            {'method': 'POST', 'path': '/api/pay/cancel',
             'description': 'Cancel a pending payment request.'},
            {'method': 'POST', 'path': '/api/pay/refund',
             'description': 'Refund a paid payment request, fully or partially.'},
            {'method': 'GET', 'path': '/api/pay/docs',
             'description': 'Machine-readable endpoint list.'},
        ],
        'payment_methods': ['balance', 'debit_card', 'credit_card',
                            'prepaid_card', 'qr', 'upi'],
        'webhook_events': ['payment.paid', 'payment.cancelled', 'payment.refunded'],
    })
