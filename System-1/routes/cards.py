"""Card management: user cards, card requests, and administrator controls."""

import logging
import math
import os
import secrets
import tempfile
from datetime import datetime
from functools import wraps

from flask import (Blueprint, abort, after_this_request, flash, g, jsonify, redirect,
                   render_template, request, send_file, session, url_for)
from flask_login import current_user, login_required

from models import (APIToken, CardRequest, CartItem, CreditCard, DebitCard, PrepaidCard,
                    Product, User, _append_card_ledger, _append_transaction,
                    ensure_card_tokens, find_card_by_number, find_card_by_token)
from utils.db import db
from utils.security import admin_required, audit, rate_limit
from utils.qr_generator import card_qr_payload, generate_qr_data

logger = logging.getLogger(__name__)
cards_bp = Blueprint('cards', __name__)


class _CheckoutError(Exception):
    """Raised to roll back a multi-item card checkout."""


def _issue_card_nonce(scope: str) -> str:
    nonce = secrets.token_urlsafe(24)
    session[f"{scope}_nonce"] = nonce
    return nonce


def _require_card_nonce(scope: str) -> None:
    expected = session.get(f"{scope}_nonce")
    provided = (request.form.get(f"{scope}_nonce") or "").strip()
    if expected:
        if not provided or not secrets.compare_digest(expected, provided):
            raise ValueError("This form expired. Refresh the page and try again.")
        return
    if provided:
        raise ValueError("This operation was already processed.")


def _finite_amount(raw, label="amount", minimum=0.0, maximum=1_000_000_000):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"Please enter a valid {label}")
    if not math.isfinite(value) or value < minimum or value > maximum:
        raise ValueError(f"Please enter a valid {label}")
    return round(value, 2)


def _claim_card_nonce(data, scope: str, nonce: str) -> bool:
    if not nonce:
        return True
    used = data.setdefault("card_operation_nonces", [])
    key = f"{scope}:{nonce}"
    if key in used:
        return False
    used.append(key)
    del used[:-1000]
    return True


def _card_pin_from_form(form) -> str:
    """Validate a new card PIN and its confirmation."""
    pin = (form.get('card_pin') or '').strip()
    confirmation = (form.get('card_pin_confirm') or '').strip()
    if len(pin) != 4 or not pin.isdigit():
        raise ValueError("Choose a 4-digit card PIN.")
    if pin != confirmation:
        raise ValueError("The PIN confirmation does not match.")
    return pin


def _card_status(card) -> str:
    return getattr(card, 'status', None) or ('active' if card.is_active else 'inactive')


def _existing_card(user_id: int, card_type: str):
    models = {'debit': DebitCard, 'prepaid': PrepaidCard, 'credit': CreditCard}
    model = models.get(card_type)
    cards = model.get_user_cards(user_id) if model else []
    return next((card for card in cards if _card_status(card) != 'archived'), None)


def _find_card(card_type: str, card_number: str):
    models = {'debit': DebitCard, 'prepaid': PrepaidCard, 'credit': CreditCard}
    model = models.get(card_type)
    return model.get_by_card_number(card_number) if model else None


def api_or_login_required(view):
    """Allow a browser session or a developer API key, and always answer JSON on failure."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user.is_authenticated:
            return view(*args, **kwargs)
        token = (request.args.get('token') or request.headers.get('X-API-Key') or '').strip()
        api_token = APIToken.get_by_token(token) if token else None
        if api_token is None:
            return jsonify({'valid': False, 'error': 'Authentication required'}), 401
        g.card_api_token = api_token
        return view(*args, **kwargs)
    return wrapped


# ─── User card routes ───────────────────────────────────────────────────────

@cards_bp.route('/cards')
@login_required
def my_cards():
    ensure_card_tokens()
    debit_cards = DebitCard.get_user_cards(current_user.id)
    prepaid_cards = PrepaidCard.get_user_cards(current_user.id)
    credit_cards = CreditCard.get_user_cards(current_user.id)
    card_requests = CardRequest.get_user_requests(current_user.id)
    card_transactions = [t for t in db.find_all('transactions', {'user_id': current_user.id})
                         if t.get('card_number')]
    card_transactions.sort(key=lambda item: item.get('id', 0), reverse=True)
    card_qr = {}
    for card_type, cards in (('debit', debit_cards), ('prepaid', prepaid_cards), ('credit', credit_cards)):
        for card in cards:
            if card.card_token:
                card_qr[card.card_number] = generate_qr_data(card_qr_payload(card.card_token))
    return render_template('cards/my_cards.html', debit_cards=debit_cards,
                           prepaid_cards=prepaid_cards, credit_cards=credit_cards,
                           card_requests=card_requests, card_qr=card_qr,
                           card_transactions=card_transactions[:20])


@cards_bp.route('/cards/request', methods=['GET', 'POST'])
@login_required
def request_card():
    """Request a prepaid or credit card; an admin must approve it."""
    if request.method == 'POST':
        from models import Notice

        card_type = (request.form.get('card_type') or '').strip().lower()
        try:
            pin = _card_pin_from_form(request.form)
            initial_balance = _finite_amount(request.form.get('initial_balance', 0),
                                             'initial balance', 0)
            credit_limit = _finite_amount(request.form.get('credit_limit', 0),
                                          'credit limit', 0)
            daily_limit = _finite_amount(request.form.get('daily_limit', 50000),
                                         'daily limit', 0)
            per_transaction_limit = _finite_amount(
                request.form.get('per_transaction_limit', 25000),
                'per-transaction limit', 0)
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.request_card'))

        if card_type == 'prepaid':
            credit_limit = 0.0
            if initial_balance > current_user.balance:
                flash('Initial balance cannot exceed your bank account balance.', 'error')
                return redirect(url_for('cards.request_card'))
        elif card_type == 'credit':
            initial_balance = 0.0
            if credit_limit <= 0:
                flash('Enter the credit limit you are requesting.', 'error')
                return redirect(url_for('cards.request_card'))
        elif card_type == 'debit':
            initial_balance = 0.0
            credit_limit = 0.0
            if daily_limit <= 0 or per_transaction_limit <= 0:
                flash('Enter positive daily and per-transaction limits.', 'error')
                return redirect(url_for('cards.request_card'))
        else:
            flash('Choose a debit, prepaid, or credit card.', 'error')
            return redirect(url_for('cards.request_card'))

        try:
            card_req = CardRequest.create(current_user.id, card_type, initial_balance,
                                          credit_limit, pin=pin,
                                          daily_limit=daily_limit,
                                          per_transaction_limit=per_transaction_limit)
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.my_cards'))

        try:
            for admin in [u for u in User.get_all() if u.is_admin]:
                details = (f"initial balance {initial_balance:.2f} BRAD" if card_type == 'prepaid'
                           else f"requested limit {credit_limit:.2f} BRAD" if card_type == 'credit'
                           else f"daily limit {daily_limit:.2f} BRAD and "
                                f"per-transaction limit {per_transaction_limit:.2f} BRAD")
                Notice.create(
                    f"New Card Request - {current_user.username}",
                    f"{current_user.username} requested a {card_type.title()} card with "
                    f"{details}. Request ID: {card_req.id}",
                    admin.id, current_user.id,
                )
        except Exception:
            logger.exception("Could not notify administrators about card request")

        flash(f'{card_type.title()} card request submitted successfully! Admin will review it.', 'success')
        return redirect(url_for('cards.my_cards'))

    return render_template('cards/request_card.html')


@cards_bp.route('/cards/transfer', methods=['GET', 'POST'])
@login_required
@rate_limit('card_transfer', limit=20, window_seconds=60)
def transfer_money():
    """Transfer between any CFB cards using the card number and PIN.

    The bearer of a card can move money from it even when it belongs to another
    account; the card PIN is the authorisation. Debit cards draw from the
    owner's bank account, prepaid cards from their stored balance, and credit
    cards increase the owner's outstanding balance.
    """
    if request.method == 'POST':
        sender_card = (request.form.get('sender_card') or '').strip()
        receiver_card = (request.form.get('receiver_card') or '').strip()
        pin = (request.form.get('card_pin') or '').strip()
        description = (request.form.get('description') or '').strip()[:200]
        transfer_nonce = ((request.form.get('card_transfer_nonce') or '').strip()
                          or secrets.token_urlsafe(16))
        try:
            _require_card_nonce('card_transfer')
            amount = _finite_amount(request.form.get('amount', 0), 'amount', 0.01)
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.transfer_money'))

        if not sender_card or not receiver_card:
            flash('Please provide sender and receiver card numbers.', 'error')
            return redirect(url_for('cards.transfer_money'))
        if sender_card == receiver_card:
            flash('Sender and receiver cards must be different.', 'error')
            return redirect(url_for('cards.transfer_money'))
        if len(pin) != 4 or not pin.isdigit():
            flash('Enter the 4-digit PIN for the sender card.', 'error')
            return redirect(url_for('cards.transfer_money'))

        sender_type, sender = find_card_by_number(sender_card)
        receiver_type, receiver = find_card_by_number(receiver_card)
        if not sender or not receiver:
            flash('Sender or receiver card was not found.', 'error')
            return redirect(url_for('cards.transfer_money'))

        from utils.ledger import LedgerError, charge_card, pay_to_card
        try:
            with db.atomic() as data:
                payer = next((u for u in data.get('users', [])
                              if u.get('id') == current_user.id), None)
                if payer is None or payer.get('is_frozen'):
                    raise LedgerError('Your account is unavailable for card transfers')
                charge_card(
                    data, current_user.id, sender_type, sender.card_number, amount,
                    f'Card transfer to {receiver_card}: {description}',
                    pin=pin, allow_any_owner=True,
                    idempotency_key=f'cardtransfer:{current_user.id}:{transfer_nonce}:out',
                )
                pay_to_card(
                    data, receiver_type, receiver.card_number, amount,
                    f'Card transfer from {sender_card}: {description}',
                    idempotency_key=f'cardtransfer:{current_user.id}:{transfer_nonce}:in',
                )
        except LedgerError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.transfer_money'))

        session.pop('card_transfer_nonce', None)
        audit('card_transfer', card=sender_card, recipient_card=receiver_card,
              amount=amount, sender_type=sender_type, receiver_type=receiver_type)
        flash(f'Successfully transferred {amount:.2f} BRAD from card ending '
              f'{sender_card[-4:]} to card ending {receiver_card[-4:]}.', 'success')
        return redirect(url_for('cards.transfer_money'))

    owned_cards = []
    for card_type, model in (('debit', DebitCard), ('prepaid', PrepaidCard),
                             ('credit', CreditCard)):
        for card in model.get_user_cards(current_user.id):
            if _card_status(card) == 'active':
                owned_cards.append({'type': card_type, 'card': card})
    return render_template('cards/transfer.html', owned_cards=owned_cards,
                           card_transfer_nonce=_issue_card_nonce('card_transfer'))


@cards_bp.route('/cards/load_balance', methods=['GET', 'POST'])
@login_required
@rate_limit('card_load', limit=20, window_seconds=60)
def load_balance():
    """Load a prepaid card from the bank account atomically."""
    if request.method == 'POST':
        card_number = (request.form.get('card_number') or '').strip()
        try:
            _require_card_nonce('card_load')
            amount = _finite_amount(request.form.get('amount', 0), 'amount', 0.01)
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.load_balance'))
        if not card_number:
            flash('Please select a card', 'error')
            return redirect(url_for('cards.load_balance'))

        with db.atomic() as data:
            user = next((u for u in data.get('users', []) if u.get('id') == current_user.id), None)
            card = next((c for c in data.get('prepaid_cards', [])
                         if str(c.get('card_number')) == card_number), None)
            if user is None or user.get('is_frozen'):
                flash('Account unavailable', 'error')
                return redirect(url_for('cards.load_balance'))
            if card is None or card.get('user_id') != current_user.id or not card.get('is_active', True):
                flash('Invalid card', 'error')
                return redirect(url_for('cards.load_balance'))
            user_balance = float(user.get('balance', 0))
            card_balance = float(card.get('balance', 0))
            if not math.isfinite(user_balance) or not math.isfinite(card_balance):
                flash('Account balance is invalid', 'error')
                return redirect(url_for('cards.load_balance'))
            if user_balance < amount:
                flash('Insufficient bank balance', 'error')
                return redirect(url_for('cards.load_balance'))
            nonce = (request.form.get('card_load_nonce') or '').strip()
            if not _claim_card_nonce(data, 'card_load', nonce):
                flash('This card load was already processed.', 'error')
                return redirect(url_for('cards.load_balance'))

            user['balance'] = round(user_balance - amount, 2)
            card['balance'] = round(card_balance + amount, 2)
            _append_transaction(data, user['id'], 'debit', amount, user['balance'],
                                f'Load balance to prepaid card {card_number}')
            _append_card_ledger(data, user['id'], card_number, 'prepaid', amount, 'credit',
                                'Balance loaded from bank account')
            current_user.balance = user['balance']

        session.pop('card_load_nonce', None)
        flash(f'Successfully loaded {amount:.2f} BRAD to card {card_number}', 'success')
        return redirect(url_for('cards.load_balance'))

    return render_template('cards/load_balance.html',
                           prepaid_cards=PrepaidCard.get_user_cards(current_user.id),
                           card_load_nonce=_issue_card_nonce('card_load'))


@cards_bp.route('/cards/withdraw', methods=['GET', 'POST'])
@login_required
@rate_limit('card_withdraw', limit=20, window_seconds=60)
def withdraw_balance():
    """Move money from a prepaid card back to the owner's bank account atomically."""
    if request.method == 'POST':
        card_number = (request.form.get('card_number') or '').strip()
        try:
            _require_card_nonce('card_withdraw')
            amount = _finite_amount(request.form.get('amount', 0), 'amount', 0.01)
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.withdraw_balance'))
        if not card_number:
            flash('Please select a card', 'error')
            return redirect(url_for('cards.withdraw_balance'))

        with db.atomic() as data:
            user = next((u for u in data.get('users', []) if u.get('id') == current_user.id), None)
            card = next((c for c in data.get('prepaid_cards', [])
                         if str(c.get('card_number')) == card_number), None)
            if user is None or user.get('is_frozen'):
                flash('Account unavailable', 'error')
                return redirect(url_for('cards.withdraw_balance'))
            if card is None or card.get('user_id') != current_user.id or not card.get('is_active', True):
                flash('Invalid card', 'error')
                return redirect(url_for('cards.withdraw_balance'))
            card_balance = float(card.get('balance', 0))
            user_balance = float(user.get('balance', 0))
            if not math.isfinite(card_balance) or not math.isfinite(user_balance):
                flash('Account balance is invalid', 'error')
                return redirect(url_for('cards.withdraw_balance'))
            if card_balance < amount:
                flash('Insufficient card balance', 'error')
                return redirect(url_for('cards.withdraw_balance'))
            nonce = (request.form.get('card_withdraw_nonce') or '').strip()
            if not _claim_card_nonce(data, 'card_withdraw', nonce):
                flash('This withdrawal was already processed.', 'error')
                return redirect(url_for('cards.withdraw_balance'))

            card['balance'] = round(card_balance - amount, 2)
            user['balance'] = round(user_balance + amount, 2)
            _append_transaction(data, user['id'], 'credit', amount, user['balance'],
                                f'Withdraw from prepaid card {card_number}')
            _append_card_ledger(data, user['id'], card_number, 'prepaid', amount, 'debit',
                                'Withdrawal to bank account')
            current_user.balance = user['balance']

        session.pop('card_withdraw_nonce', None)
        audit('card_withdraw', card=card_number, amount=amount)
        flash(f'Successfully withdrew {amount:.2f} BRAD from card {card_number}', 'success')
        return redirect(url_for('cards.withdraw_balance'))

    return render_template('cards/withdraw.html',
                           prepaid_cards=PrepaidCard.get_user_cards(current_user.id),
                           card_withdraw_nonce=_issue_card_nonce('card_withdraw'))


@cards_bp.route('/cards/pay-credit', methods=['GET', 'POST'])
@login_required
@rate_limit('card_credit_payment', limit=20, window_seconds=60)
def pay_credit_card():
    """Pay a credit card bill directly from the owner's bank account."""
    if request.method == 'POST':
        card_number = (request.form.get('card_number') or '').strip()
        try:
            _require_card_nonce('credit_payment')
            amount = _finite_amount(request.form.get('amount', 0), 'amount', 0.01)
            if not card_number:
                raise ValueError('Please select a credit card')
            with db.atomic() as data:
                user = next((u for u in data.get('users', []) if u.get('id') == current_user.id), None)
                card = next((c for c in data.get('credit_cards', [])
                             if str(c.get('card_number')) == card_number), None)
                if user is None or user.get('is_frozen'):
                    raise ValueError('Account unavailable')
                if card is None or card.get('user_id') != current_user.id or not card.get('is_active', True):
                    raise ValueError('Invalid card')
                outstanding = float(card.get('outstanding_balance', 0))
                available_credit = float(card.get('available_credit', 0))
                if not math.isfinite(outstanding) or outstanding <= 0 or not math.isfinite(available_credit):
                    raise ValueError('This card has no outstanding balance')
                paid = round(min(amount, outstanding), 2)
                bank_balance = float(user.get('balance', 0))
                if not math.isfinite(bank_balance) or bank_balance < paid:
                    raise ValueError('Insufficient bank balance')
                nonce = (request.form.get('credit_payment_nonce') or '').strip()
                if not _claim_card_nonce(data, 'credit_payment', nonce):
                    raise ValueError('This payment was already processed')
                user['balance'] = round(bank_balance - paid, 2)
                card['outstanding_balance'] = round(outstanding - paid, 2)
                card['available_credit'] = round(available_credit + paid, 2)
                _append_transaction(data, user['id'], 'debit', paid, user['balance'],
                                    f'Credit card bill payment ({card_number[-4:]})')
                _append_card_ledger(data, user['id'], card_number, 'credit', paid, 'credit',
                                    'Credit card bill payment')
                current_user.balance = user['balance']
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.pay_credit_card'))

        session.pop('credit_payment_nonce', None)
        audit('card_credit_payment', card=card_number, amount=paid)
        flash(f'Paid {paid:.2f} BRAD toward credit card {card_number}.', 'success')
        return redirect(url_for('cards.pay_credit_card'))

    return render_template('cards/pay_credit.html',
                           credit_cards=CreditCard.get_user_cards(current_user.id),
                           credit_payment_nonce=_issue_card_nonce('credit_payment'))


@cards_bp.route('/cards/checkout', methods=['POST'])
@login_required
def card_checkout():
    """Process shopping cart checkout with a card, paying sellers atomically."""
    card_number = (request.form.get('card_number') or '').strip()
    card_type = request.form.get('card_type')
    card_pin = (request.form.get('card_pin') or '').strip()

    cart_items = CartItem.get_user_cart(current_user.id)
    if not cart_items:
        flash('Your cart is empty', 'error')
        return redirect(url_for('products.cart'))
    total_amount = round(sum(item.get_total_price() for item in cart_items), 2)
    if not math.isfinite(total_amount) or total_amount < 0:
        flash('Your cart total is invalid.', 'error')
        return redirect(url_for('products.cart'))

    found_type, card = find_card_by_number(card_number)
    if not card or found_type not in {'prepaid', 'credit', 'debit'}:
        flash('Invalid card', 'error')
        return redirect(url_for('products.cart'))
    card_type = found_type
    if _card_status(card) != 'active':
        flash('This card is not active.', 'error')
        return redirect(url_for('products.cart'))
    if not card_pin or not card.verify_pin(card_pin):
        flash('Invalid PIN', 'error')
        return redirect(url_for('products.cart'))
    if card_type == 'prepaid':
        available = card.balance
    elif card_type == 'credit':
        available = card.available_credit
    else:
        available = card.balance
    if not math.isfinite(available) or available < total_amount:
        flash('Insufficient card funds', 'error')
        return redirect(url_for('products.cart'))

    payment_method = {'prepaid': 'prepaid_card', 'credit': 'credit_card',
                      'debit': 'debit_card'}[card_type]
    from utils.ledger import LedgerError, charge_card
    try:
        with db.atomic() as data:
            for item in cart_items:
                if item.item_type == 'product':
                    ok, _, message = Product.purchase(item.item_id, current_user.id,
                                                      item.quantity, payment_method,
                                                      card_number, card_pin=card_pin)
                    if not ok:
                        raise _CheckoutError(message)
                elif item.item_type == 'ticket':
                    from models import Ticket, UserTicket
                    ticket = Ticket.get_by_id(item.item_id)
                    if not ticket:
                        raise _CheckoutError('A ticket in your cart is no longer available.')
                    cost = round(ticket.price * item.quantity, 2)
                    charge_card(data, current_user.id, card_type, card_number, cost,
                                f'Ticket purchase: {ticket.name}', pin=card_pin,
                                allow_any_owner=True)
                    for _ in range(item.quantity):
                        UserTicket.create(current_user.id, ticket.id)
                elif item.item_type == 'voucher':
                    from models import Voucher
                    cost = round(float(item.voucher_amount or 0), 2)
                    charge_card(data, current_user.id, card_type, card_number, cost,
                                'Voucher purchase', pin=card_pin,
                                allow_any_owner=True)
                    Voucher.create(cost, current_user.id)
            CartItem.clear_user_cart(current_user.id)
    except (LedgerError, _CheckoutError) as exc:
        flash(str(exc), 'error')
        return redirect(url_for('products.cart'))

    flash(f'Payment successful! Paid {total_amount:.2f} BRAD with {card_type} card', 'success')
    return redirect(url_for('products.my_orders'))


# ─── Card QR, PDF, and PIN utilities ────────────────────────────────────────

def _owned_card(card_type: str, card_number: str):
    card = _find_card(card_type, card_number)
    if not card:
        return None
    if card.user_id != current_user.id and not current_user.is_admin:
        return None
    return card


@cards_bp.route('/cards/<card_type>/<card_number>/pdf/unlock', methods=['POST'])
@login_required
def unlock_card_pdf_pin(card_type, card_number):
    """Grant a one-time PIN-print confirmation for this card."""
    card = _owned_card(card_type, card_number)
    if not card:
        flash('Card not found.', 'error')
        return redirect(url_for('cards.my_cards'))
    session['card_pin_print_ok'] = f'{card_type}:{card_number}'
    audit('card_pdf_pin_unlocked', card_type=card_type, card_number=card_number)
    return ('', 204)


@cards_bp.route('/cards/<card_type>/<card_number>/pdf')
@login_required
def card_pdf(card_type, card_number):
    from utils.card_pdf import generate_card_pdf
    card = _owned_card(card_type, card_number)
    if not card:
        flash('Card not found.', 'error')
        return redirect(url_for('cards.my_cards'))
    include_pin = request.args.get('include_pin') == '1'
    if include_pin:
        expected = f'{card_type}:{card_number}'
        if session.pop('card_pin_print_ok', None) != expected:
            flash('Confirm the PIN-print warning before downloading that copy.', 'error')
            return redirect(url_for('cards.my_cards'))
    handle = tempfile.NamedTemporaryFile(prefix='cfb-card-', suffix='.pdf', delete=False)
    path = handle.name
    handle.close()
    try:
        generate_card_pdf(card, card_type, path, include_pin=include_pin)
        if not os.path.exists(path) or os.path.getsize(path) < 100:
            raise ValueError('Generated card PDF is empty')

        @after_this_request
        def _cleanup(response):
            try:
                os.unlink(path)
            except OSError:
                pass
            return response

        audit('card_pdf_generated', card_type=card_type,
              card_number_last4=card_number[-4:], include_pin=include_pin)
        response = send_file(path, mimetype='application/pdf', as_attachment=True,
                             download_name=f'cfb-{card_type}-card-{card_number[-4:]}.pdf',
                             max_age=0, conditional=False, etag=False)
        response.headers['Cache-Control'] = 'no-store'
        return response
    except Exception:
        logger.exception('Card PDF generation failed')
        try:
            os.unlink(path)
        except OSError:
            pass
        flash('Could not generate the card PDF.', 'error')
        return redirect(url_for('cards.my_cards'))


@cards_bp.route('/cards/<card_type>/<card_number>/qr.png')
@login_required
def card_qr_image(card_type, card_number):
    from io import BytesIO
    import base64
    card = _owned_card(card_type, card_number)
    if not card or not card.card_token:
        abort(404)
    uri = generate_qr_data(card_qr_payload(card.card_token))
    raw = base64.b64decode(uri.split(',', 1)[1])
    return send_file(BytesIO(raw), mimetype='image/png', max_age=0, download_name='card-qr.png')


@cards_bp.route('/cards/<card_type>/<card_number>/pin', methods=['GET', 'POST'])
@login_required
@rate_limit('card_pin', limit=10, window_seconds=60)
def change_card_pin(card_type, card_number):
    card = _owned_card(card_type, card_number)
    if not card:
        flash('Card not found.', 'error')
        return redirect(url_for('cards.my_cards'))
    if request.method == 'POST':
        current_pin = (request.form.get('current_pin') or '').strip()
        new_pin = (request.form.get('new_pin') or '').strip()
        confirm_pin = (request.form.get('confirm_pin') or '').strip()
        if len(new_pin) != 4 or not new_pin.isdigit():
            flash('The new PIN must be exactly 4 digits.', 'error')
        elif new_pin != confirm_pin:
            flash('The PIN confirmation does not match.', 'error')
        elif not current_user.is_admin and not card.verify_pin(current_pin):
            flash('Current PIN is incorrect.', 'error')
        elif card.update_details(pin=new_pin):
            audit('card_pin_changed', card_type=card_type, card_number=card_number)
            flash('Card PIN updated successfully.', 'success')
            return redirect(url_for('cards.my_cards'))
        else:
            flash('Could not update the card PIN.', 'error')
    return render_template('cards/change_pin.html', card=card, card_type=card_type)


@cards_bp.route('/cards/<card_type>/<card_number>/lock', methods=['POST'])
@login_required
def lock_card(card_type, card_number):
    """Let a cardholder freeze their own card without involving an admin."""
    card = _owned_card(card_type, card_number)
    if not card:
        flash('Card not found.', 'error')
        return redirect(url_for('cards.my_cards'))
    if _card_status(card) != 'active':
        flash('Only an active card can be locked.', 'error')
    elif card.lock():
        audit('card_locked', card_type=card_type, card_number=card_number)
        flash(f'Card ending {str(card_number)[-4:]} is now locked. '
              'Payments and transfers with it are blocked.', 'success')
    else:
        flash('Could not lock the card.', 'error')
    return redirect(url_for('cards.my_cards'))


@cards_bp.route('/cards/<card_type>/<card_number>/unlock', methods=['POST'])
@login_required
def unlock_card(card_type, card_number):
    """Let a cardholder unlock a card they locked themselves."""
    card = _owned_card(card_type, card_number)
    if not card:
        flash('Card not found.', 'error')
        return redirect(url_for('cards.my_cards'))
    if _card_status(card) != 'locked':
        flash('Only a locked card can be unlocked here.', 'error')
    elif card.unlock():
        audit('card_unlocked', card_type=card_type, card_number=card_number)
        flash(f'Card ending {str(card_number)[-4:]} is active again.', 'success')
    else:
        flash('Could not unlock the card.', 'error')
    return redirect(url_for('cards.my_cards'))


@cards_bp.route('/api/cards/resolve', methods=['POST'])
@login_required
def resolve_card_qr():
    """Resolve a card QR token without exposing balances or credentials."""
    payload = request.get_json(silent=True) or request.form
    qr_data = str(payload.get('qr_data') or payload.get('token') or '').strip()
    token = qr_data.split(':', 1)[1] if qr_data.startswith('CFB-CARD:') else qr_data
    card_type, card = find_card_by_token(token)
    if card is None:
        card_number = str(payload.get('card_number') or '').strip()
        card_type, card = find_card_by_number(card_number)
    if card is None:
        return jsonify({'success': False, 'error': 'Card not found'}), 404
    if _card_status(card) != 'active' or not card.is_active:
        return jsonify({'success': False, 'error': 'Recipient card is not active'}), 400
    if card.user_id == current_user.id:
        return jsonify({'success': False, 'error': 'You cannot pay your own card'}), 400
    owner = User.get_by_id(card.user_id)
    return jsonify({
        'success': True,
        'recipient': {
            'type': 'card', 'card_type': card_type,
            'card_number': '****' + str(card.card_number)[-4:],
            'holder_name': getattr(card, 'card_holder_name', None) or 'Cardholder',
            'username': owner.username if owner else 'Cardholder',
            'token': token,
        },
    })


@cards_bp.route('/api/cards/source', methods=['POST'])
@login_required
@rate_limit('card_source_resolve', limit=60, window_seconds=60)
def resolve_card_source():
    """Resolve a scanned card QR as a funding source, including another user's card.

    Only the masked card number and holder are returned. The card PIN is still
    verified by the ledger when the payment is submitted.
    """
    payload = request.get_json(silent=True) or request.form
    raw = str(payload.get('qr_data') or payload.get('token') or '').strip()
    if not raw.startswith('CFB-CARD:'):
        return jsonify({'success': False, 'error': 'Scan a CFB card QR'}), 400
    card_type, card = find_card_by_token(raw.split(':', 1)[1])
    if card is None:
        return jsonify({'success': False, 'error': 'Card not found'}), 404
    if _card_status(card) != 'active' or not card.is_active:
        return jsonify({'success': False, 'error': 'This card is not active'}), 400
    owner = User.get_by_id(card.user_id)
    holder = getattr(card, 'card_holder_name', None) or (owner.username if owner else 'Cardholder')
    payload = {
        'type': 'card',
        'card_type': card_type,
        'card_number': '****' + str(card.card_number)[-4:],
        'holder_name': holder,
        'username': owner.username if owner else 'Cardholder',
        'token': raw.split(':', 1)[1],
        'is_own': bool(owner and owner.id == current_user.id),
    }
    return jsonify({'success': True, 'recipient': payload, 'card': payload})


@cards_bp.route('/api/cards/lookup-token/<token>')
@login_required
def lookup_card_token(token):
    card_type, card = find_card_by_token(token)
    if card is None or not card.is_active:
        return jsonify({'valid': False, 'error': 'Card not found'}), 404
    return jsonify({'valid': True, 'type': card_type,
                    'holder_name': getattr(card, 'card_holder_name', None) or 'Cardholder',
                    'status': _card_status(card)})




# ─── Admin card routes ──────────────────────────────────────────────────────

@cards_bp.route('/admin/cards')
@login_required
@admin_required
def admin_cards():
    """Admin card management dashboard."""
    debit_cards = DebitCard.get_all()
    prepaid_cards = PrepaidCard.get_all()
    credit_cards = CreditCard.get_all()
    card_requests = CardRequest.get_all()
    all_cards = debit_cards + prepaid_cards + credit_cards
    stats = {
        'debit': len(debit_cards),
        'prepaid': len(prepaid_cards),
        'credit': len(credit_cards),
        'pending': sum(1 for r in card_requests if r.status == 'pending'),
        'approved': sum(1 for r in card_requests if r.status == 'approved'),
        'rejected': sum(1 for r in card_requests if r.status == 'rejected'),
        'active': sum(1 for c in all_cards if _card_status(c) == 'active'),
        'suspended': sum(1 for c in all_cards if _card_status(c) == 'suspended'),
    }
    return render_template('admin/cards_dashboard.html', debit_cards=debit_cards,
                           prepaid_cards=prepaid_cards, credit_cards=credit_cards,
                           card_requests=card_requests, stats=stats)


@cards_bp.route('/admin/cards/requests/<int:request_id>/approve', methods=['POST'])
@login_required
@admin_required
def admin_approve_card_request(request_id):
    card_request = CardRequest.get_by_id(request_id)
    if not card_request:
        flash('Request not found', 'error')
        return redirect(url_for('cards.admin_cards'))

    admin_notes = (request.form.get('admin_notes') or '').strip()[:500]
    if card_request.approve(current_user.id, admin_notes):
        message = f'{card_request.card_type.title()} card created and issued to user.'
        if getattr(card_request, 'plain_pin', None):
            message += (f' One-time PIN: {card_request.plain_pin} '
                        '(share securely; it is not stored in plain text).')
        else:
            message += ' The PIN chosen by the cardholder is active.'
        audit('card_request_approved', target=request_id, card_type=card_request.card_type)
        flash(message, 'success')
    else:
        flash('Could not approve: check the user\'s funds, frozen status, '
              'and any existing card limit.', 'error')
    return redirect(url_for('cards.admin_cards'))


@cards_bp.route('/admin/cards/requests/<int:request_id>/reject', methods=['POST'])
@login_required
@admin_required
def admin_reject_card_request(request_id):
    card_request = CardRequest.get_by_id(request_id)
    if not card_request:
        flash('Request not found', 'error')
        return redirect(url_for('cards.admin_cards'))

    admin_notes = (request.form.get('admin_notes') or '').strip()[:500]
    if card_request.reject(current_user.id, admin_notes):
        audit('card_request_rejected', target=request_id, card_type=card_request.card_type)
        flash('Card request rejected', 'success')
    else:
        flash('Failed to reject request', 'error')
    return redirect(url_for('cards.admin_cards'))


@cards_bp.route('/admin/cards/prepaid/create', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_create_prepaid():
    """Create a prepaid card for any registered user, funded from their account."""
    if request.method == 'POST':
        card_holder_name = (request.form.get('card_holder_name') or '').strip()[:100]
        try:
            user_id = int(request.form.get('user_id') or '')
            initial_balance = _finite_amount(request.form.get('initial_balance', 0),
                                             'initial balance', 0)
            pin = _card_pin_from_form(request.form)
        except (TypeError, ValueError) as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.admin_create_prepaid'))
        if not card_holder_name:
            flash('Card holder name is required.', 'error')
            return redirect(url_for('cards.admin_create_prepaid'))

        user = User.get_by_id(user_id)
        if not user:
            flash('User not found', 'error')
            return redirect(url_for('cards.admin_create_prepaid'))
        if user.is_frozen:
            flash('Cannot issue a card to a frozen account.', 'error')
            return redirect(url_for('cards.admin_create_prepaid'))
        limit = max(1, int(os.environ.get('MAX_PREPAID_CARDS_PER_USER', '10')))
        owned = [c for c in PrepaidCard.get_user_cards(user_id)
                 if (c.status or ('active' if c.is_active else 'inactive')) != 'archived']
        if len(owned) >= limit:
            flash(f'This user already has the maximum of {limit} prepaid cards.', 'error')
            return redirect(url_for('cards.admin_cards'))
        if initial_balance > user.balance:
            flash('Initial balance cannot exceed the user bank account balance.', 'error')
            return redirect(url_for('cards.admin_create_prepaid'))

        try:
            with db.atomic() as data:
                target = next((u for u in data.get('users', []) if u.get('id') == user_id), None)
                if target is None:
                    raise ValueError('User not found')
                if initial_balance > 0:
                    target['balance'] = round(float(target.get('balance', 0)) - initial_balance, 2)
                    _append_transaction(data, user_id, 'debit', initial_balance, target['balance'],
                                        'Initial prepaid card balance')
                card = PrepaidCard.create(user_id, initial_balance, card_holder_name,
                                          pin=pin)
        except (ValueError, RuntimeError) as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.admin_create_prepaid'))

        audit('admin_card_created', target=user_id, card_type='prepaid',
              card_number=card.card_number, amount=initial_balance)
        flash(f'Prepaid card {card.card_number} created with the PIN you set.', 'success')
        return redirect(url_for('cards.admin_cards'))

    return render_template('admin/create_prepaid_card.html', users=User.get_all())


@cards_bp.route('/admin/cards/debit/create', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_create_debit():
    """Create a debit card linked to a user's bank account."""
    if request.method == 'POST':
        card_holder_name = (request.form.get('card_holder_name') or '').strip()[:100]
        try:
            user_id = int(request.form.get('user_id') or '')
            daily_limit = _finite_amount(request.form.get('daily_limit', 50000),
                                         'daily limit', 0)
            per_txn = _finite_amount(request.form.get('per_transaction_limit', 25000),
                                     'per-transaction limit', 0)
            pin = _card_pin_from_form(request.form)
        except (TypeError, ValueError) as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.admin_create_debit'))
        user = User.get_by_id(user_id)
        if not user:
            flash('User not found', 'error')
            return redirect(url_for('cards.admin_create_debit'))
        if user.is_frozen:
            flash('Cannot issue a card to a frozen account.', 'error')
            return redirect(url_for('cards.admin_create_debit'))
        card = DebitCard.create(user_id, card_holder_name or user.username,
                                daily_limit, per_txn, pin=pin)
        audit('admin_card_created', target=user_id, card_type='debit',
              card_number=card.card_number)
        flash(f'Debit card {card.card_number} created with the PIN you set.', 'success')
        return redirect(url_for('cards.admin_cards'))
    return render_template('admin/create_debit_card.html', users=User.get_all())


@cards_bp.route('/admin/cards/credit/create', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_create_credit():
    """Create a credit card for any registered user."""
    if request.method == 'POST':
        card_holder_name = (request.form.get('card_holder_name') or '').strip()[:100]
        try:
            user_id = int(request.form.get('user_id') or '')
            credit_limit = _finite_amount(request.form.get('credit_limit'), 'credit limit', 1)
            interest_rate = _finite_amount(request.form.get('interest_rate', 18),
                                           'interest rate', 0, 100)
            pin = _card_pin_from_form(request.form)
        except (TypeError, ValueError) as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.admin_create_credit'))
        if not card_holder_name:
            flash('Card holder name is required.', 'error')
            return redirect(url_for('cards.admin_create_credit'))

        user = User.get_by_id(user_id)
        if not user:
            flash('User not found', 'error')
            return redirect(url_for('cards.admin_create_credit'))
        if user.is_frozen:
            flash('Cannot issue a card to a frozen account.', 'error')
            return redirect(url_for('cards.admin_create_credit'))
        if _existing_card(user_id, 'credit'):
            flash('This user already has a credit card. Archive or replace it first.', 'error')
            return redirect(url_for('cards.admin_cards'))

        card = CreditCard.create(user_id, credit_limit, card_holder_name, interest_rate,
                                 pin=pin)
        audit('admin_card_created', target=user_id, card_type='credit',
              card_number=card.card_number, credit_limit=credit_limit)
        flash(f'Credit card {card.card_number} created with the PIN you set.', 'success')
        return redirect(url_for('cards.admin_cards'))

    return render_template('admin/create_credit_card.html', users=User.get_all())


@cards_bp.route('/admin/cards/<card_type>/<card_number>/replace', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_replace_card(card_type, card_number):
    """Issue an active replacement for an archived card, with a new PIN."""
    if card_type not in {'debit', 'prepaid', 'credit'}:
        abort(404)
    old_card = _find_card(card_type, card_number)
    if not old_card:
        flash('Card not found.', 'error')
        return redirect(url_for('cards.admin_cards'))
    if _card_status(old_card) != 'archived':
        flash('Only archived cards can be replaced. Archive the old card first.', 'error')
        return redirect(url_for('cards.admin_cards'))
    owner = User.get_by_id(old_card.user_id)
    if not owner:
        flash('Card owner not found.', 'error')
        return redirect(url_for('cards.admin_cards'))
    if owner.is_frozen:
        flash('Cannot replace a card for a frozen account.', 'error')
        return redirect(url_for('cards.admin_cards'))
    if card_type in {'debit', 'credit'} and _existing_card(owner.id, card_type):
        flash('The user already has an active card of this type.', 'error')
        return redirect(url_for('cards.admin_cards'))
    if card_type == 'prepaid':
        limit = max(1, int(os.environ.get('MAX_PREPAID_CARDS_PER_USER', '10')))
        owned = [c for c in PrepaidCard.get_user_cards(owner.id)
                 if _card_status(c) != 'archived']
        if len(owned) >= limit:
            flash(f'The user already has the maximum of {limit} prepaid cards.', 'error')
            return redirect(url_for('cards.admin_cards'))
        if float(old_card.balance or 0) > 0.005:
            flash('This archived prepaid card still has a balance. Refund it before replacing.', 'error')
            return redirect(url_for('cards.admin_cards'))
    if card_type == 'credit' and float(old_card.outstanding_balance or 0) > 0.005:
        flash('This archived credit card still has an outstanding balance.', 'error')
        return redirect(url_for('cards.admin_cards'))

    if request.method == 'POST':
        try:
            pin = _card_pin_from_form(request.form)
            holder = ((request.form.get('card_holder_name') or old_card.card_holder_name
                       or owner.username).strip()[:100])
            if card_type == 'debit':
                daily = _finite_amount(request.form.get('daily_limit', old_card.daily_limit),
                                       'daily limit', 0)
                per_txn = _finite_amount(
                    request.form.get('per_transaction_limit', old_card.per_transaction_limit),
                    'per-transaction limit', 0)
                new_card = DebitCard.create(owner.id, holder, daily, per_txn, pin=pin)
            elif card_type == 'prepaid':
                new_card = PrepaidCard.create(owner.id, 0, holder, pin=pin)
            else:
                limit = _finite_amount(request.form.get('credit_limit', old_card.credit_limit),
                                       'credit limit', 1)
                rate = _finite_amount(request.form.get('interest_rate', old_card.interest_rate),
                                      'interest rate', 0, 100)
                new_card = CreditCard.create(owner.id, limit, holder, rate, pin=pin)
        except (TypeError, ValueError, RuntimeError) as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.admin_replace_card', card_type=card_type,
                                    card_number=card_number))

        audit('admin_card_replaced', target=owner.id, card_type=card_type,
              card_number=new_card.card_number, old_card_number=old_card.card_number)
        flash(f'{card_type.title()} card {new_card.card_number} issued as a replacement '
              'with the PIN you set.', 'success')
        return redirect(url_for('cards.admin_cards'))

    return render_template('admin/replace_card.html', card=old_card, card_type=card_type,
                           owner=owner)


@cards_bp.route('/admin/cards/debit/<card_number>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_edit_debit(card_number):
    card = DebitCard.get_by_card_number(card_number)
    if not card:
        flash('Card not found', 'error')
        return redirect(url_for('cards.admin_cards'))
    if request.method == 'POST':
        card_holder_name = (request.form.get('card_holder_name') or '').strip()[:100]
        pin = (request.form.get('pin') or '').strip()
        try:
            daily_limit = _finite_amount(request.form.get('daily_limit', card.daily_limit),
                                         'daily limit', 0)
            per_txn = _finite_amount(request.form.get('per_transaction_limit',
                                                       card.per_transaction_limit),
                                     'per-transaction limit', 0)
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.admin_edit_debit', card_number=card_number))
        if not card_holder_name:
            flash('Card holder name is required', 'error')
            return redirect(url_for('cards.admin_edit_debit', card_number=card_number))
        if pin and (len(pin) != 4 or not pin.isdigit()):
            flash('PIN must be exactly 4 digits.', 'error')
            return redirect(url_for('cards.admin_edit_debit', card_number=card_number))
        if card.update_details(card_holder_name=card_holder_name, pin=pin or None,
                               daily_limit=daily_limit, per_transaction_limit=per_txn):
            audit('admin_card_updated', target=card.user_id, card_type='debit',
                  card_number=card_number)
            flash('Debit card updated successfully', 'success')
            return redirect(url_for('cards.admin_cards'))
        flash('Could not update debit card', 'error')
    return render_template('admin/edit_debit_card.html', card=card)


@cards_bp.route('/admin/cards/prepaid/<card_number>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_edit_prepaid(card_number):
    """Edit prepaid details and move adjustments to/from the owner's bank account."""
    card = PrepaidCard.get_by_card_number(card_number)
    if not card:
        flash('Card not found', 'error')
        return redirect(url_for('cards.admin_cards'))

    if request.method == 'POST':
        card_holder_name = (request.form.get('card_holder_name') or '').strip()[:100]
        pin = (request.form.get('pin') or '').strip()
        try:
            balance_change = _finite_amount(request.form.get('balance_change', 0),
                                            'balance change', -1_000_000_000)
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.admin_edit_prepaid', card_number=card_number))
        if not card_holder_name:
            flash('Card holder name is required', 'error')
            return redirect(url_for('cards.admin_edit_prepaid', card_number=card_number))
        if pin and (len(pin) != 4 or not pin.isdigit()):
            flash('PIN must be exactly 4 digits.', 'error')
            return redirect(url_for('cards.admin_edit_prepaid', card_number=card_number))

        try:
            with db.atomic() as data:
                stored = next((c for c in data.get('prepaid_cards', [])
                               if str(c.get('card_number')) == str(card_number)), None)
                user = next((u for u in data.get('users', []) if u.get('id') == card.user_id), None)
                if stored is None or user is None:
                    raise ValueError('Card owner not found')
                user_balance = float(user.get('balance', 0))
                card_balance = float(stored.get('balance', 0))
                if not math.isfinite(user_balance) or not math.isfinite(card_balance):
                    raise ValueError('Card or bank balance is invalid')
                if balance_change > 0 and user_balance < balance_change:
                    raise ValueError('User bank balance is insufficient for this adjustment')
                if balance_change < 0 and card_balance < abs(balance_change):
                    raise ValueError('Card balance is insufficient for this adjustment')

                stored['card_holder_name'] = card_holder_name
                if pin:
                    from werkzeug.security import generate_password_hash
                    stored['pin_hash'] = generate_password_hash(pin)
                    stored.pop('pin', None)
                if balance_change:
                    stored['balance'] = round(card_balance + balance_change, 2)
                    user['balance'] = round(user_balance - balance_change, 2)
                    bank_direction = 'debit' if balance_change > 0 else 'credit'
                    card_direction = 'credit' if balance_change > 0 else 'debit'
                    _append_transaction(data, card.user_id, bank_direction, abs(balance_change),
                                        user['balance'], 'Admin prepaid card balance adjustment')
                    _append_card_ledger(data, card.user_id, card_number, 'prepaid',
                                        abs(balance_change), card_direction,
                                        'Admin balance adjustment')
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.admin_edit_prepaid', card_number=card_number))

        audit('admin_card_updated', target=card.user_id, card_type='prepaid',
              card_number=card_number, balance_change=balance_change)
        flash('Prepaid card updated successfully', 'success')
        return redirect(url_for('cards.admin_cards'))

    return render_template('admin/edit_prepaid_card.html', card=card)


@cards_bp.route('/admin/cards/credit/<card_number>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_edit_credit(card_number):
    card = CreditCard.get_by_card_number(card_number)
    if not card:
        flash('Card not found', 'error')
        return redirect(url_for('cards.admin_cards'))

    if request.method == 'POST':
        card_holder_name = (request.form.get('card_holder_name') or '').strip()[:100]
        pin = (request.form.get('pin') or '').strip()
        try:
            credit_limit = _finite_amount(request.form.get('credit_limit'), 'credit limit', 1)
            interest_rate = _finite_amount(request.form.get('interest_rate'), 'interest rate', 0, 100)
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.admin_edit_credit', card_number=card_number))
        if not card_holder_name:
            flash('Card holder name is required', 'error')
            return redirect(url_for('cards.admin_edit_credit', card_number=card_number))
        if pin and (len(pin) != 4 or not pin.isdigit()):
            flash('PIN must be exactly 4 digits.', 'error')
            return redirect(url_for('cards.admin_edit_credit', card_number=card_number))
        if credit_limit < card.outstanding_balance:
            flash('Credit limit cannot be below the outstanding balance.', 'error')
            return redirect(url_for('cards.admin_edit_credit', card_number=card_number))

        try:
            with db.atomic() as data:
                stored = next((c for c in data.get('credit_cards', [])
                               if str(c.get('card_number')) == str(card_number)), None)
                if stored is None:
                    raise ValueError('Card not found')
                old_limit = float(stored.get('credit_limit', 0))
                available_credit = float(stored.get('available_credit', 0))
                outstanding = float(stored.get('outstanding_balance', 0))
                if not all(math.isfinite(value) for value in (old_limit, available_credit, outstanding)):
                    raise ValueError('Card balance is invalid')
                if credit_limit < outstanding:
                    raise ValueError('Credit limit cannot be below the outstanding balance.')
                stored['card_holder_name'] = card_holder_name
                stored['credit_limit'] = round(credit_limit, 2)
                stored['available_credit'] = round(credit_limit - outstanding, 2)
                stored['interest_rate'] = interest_rate
                if pin:
                    from werkzeug.security import generate_password_hash
                    stored['pin_hash'] = generate_password_hash(pin)
                    stored.pop('pin', None)
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cards.admin_edit_credit', card_number=card_number))

        audit('admin_card_updated', target=card.user_id, card_type='credit',
              card_number=card_number, credit_limit=credit_limit)
        flash('Credit card updated successfully', 'success')
        return redirect(url_for('cards.admin_cards'))

    return render_template('admin/edit_credit_card.html', card=card)


def _set_card_status(card_type: str, card_number: str, status: str, label: str):
    card = _find_card(card_type, card_number)
    if not card:
        flash('Card not found', 'error')
        return redirect(url_for('cards.admin_cards'))
    if status == 'archived' and card_type == 'credit' and card.outstanding_balance > 0:
        flash('Cannot archive a credit card with an outstanding balance.', 'error')
        return redirect(url_for('cards.admin_cards'))
    if card._set_status(status):
        audit(f'admin_card_{status}', target=card.user_id, card_type=card_type,
              card_number=card_number)
        flash(f'{card_type.title()} card {card_number} {label}.', 'success')
    else:
        flash('Could not update card status.', 'error')
    return redirect(url_for('cards.admin_cards'))


@cards_bp.route('/admin/cards/<card_type>/<card_number>/deactivate', methods=['POST'])
@login_required
@admin_required
def admin_deactivate_card(card_type, card_number):
    return _set_card_status(card_type, card_number, 'inactive', 'deactivated')


@cards_bp.route('/admin/cards/<card_type>/<card_number>/activate', methods=['POST'])
@login_required
@admin_required
def admin_activate_card(card_type, card_number):
    return _set_card_status(card_type, card_number, 'active', 'activated')


@cards_bp.route('/admin/cards/<card_type>/<card_number>/suspend', methods=['POST'])
@login_required
@admin_required
def admin_suspend_card(card_type, card_number):
    return _set_card_status(card_type, card_number, 'suspended', 'suspended')


@cards_bp.route('/admin/cards/<card_type>/<card_number>/archive', methods=['POST'])
@login_required
@admin_required
def admin_archive_card(card_type, card_number):
    """Archive a card. A prepaid balance is refunded to the owner's bank account."""
    card = _find_card(card_type, card_number)
    if not card:
        flash('Card not found', 'error')
        return redirect(url_for('cards.admin_cards'))
    if card_type == 'credit' and card.outstanding_balance > 0:
        flash('Cannot archive a credit card with an outstanding balance.', 'error')
        return redirect(url_for('cards.admin_cards'))

    try:
        with db.atomic() as data:
            collection = {'prepaid': 'prepaid_cards', 'credit': 'credit_cards',
                          'debit': 'debit_cards'}.get(card_type)
            if collection is None:
                raise ValueError('Unsupported card type')
            stored = next((c for c in data.get(collection, [])
                           if str(c.get('card_number')) == str(card_number)), None)
            if stored is None:
                raise ValueError('Card not found')
            if card_type == 'prepaid':
                refund = float(stored.get('balance', 0) or 0)
                if not math.isfinite(refund):
                    raise ValueError('Card balance is invalid')
                if refund > 0:
                    user = next((u for u in data.get('users', []) if u.get('id') == card.user_id), None)
                    if user is None:
                        raise ValueError('Card owner not found')
                    balance = float(user.get('balance', 0))
                    if not math.isfinite(balance):
                        raise ValueError('Card owner balance is invalid')
                    stored['balance'] = 0.0
                    user['balance'] = round(balance + refund, 2)
                    _append_transaction(data, card.user_id, 'credit', refund, user['balance'],
                                        f'Prepaid card {card_number} archived refund')
                    _append_card_ledger(data, card.user_id, card_number, 'prepaid', refund,
                                        'debit', 'Card archived refund to bank account')
            stored['status'] = 'archived'
            stored['is_active'] = False
            stored['archived_at'] = datetime.utcnow().isoformat()
            for schedule in data.get('autopay_schedules', []):
                if (schedule.get('recipient_type') == 'card'
                        and str(schedule.get('recipient_id')) == str(card_number)
                        and schedule.get('status') == 'active'):
                    schedule['status'] = 'cancelled'
                    schedule['last_error'] = 'Recipient card was archived'
    except ValueError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('cards.admin_cards'))

    audit('admin_card_archived', target=card.user_id, card_type=card_type,
          card_number=card_number)
    flash(f'{card_type.title()} card {card_number} archived.', 'success')
    return redirect(url_for('cards.admin_cards'))


@cards_bp.route('/api/cards/validate/<card_number>')
@api_or_login_required
def validate_card(card_number):
    """Validate any card. Owners/admins get card details, never a foreign balance."""
    card_type, card = find_card_by_number(card_number)
    if card is None:
        return jsonify({'valid': False, 'error': 'Card not found'}), 404
    is_owner = current_user.is_authenticated and (
        card.user_id == current_user.id or current_user.is_admin
    )
    if current_user.is_authenticated and not is_owner:
        return jsonify({'valid': False, 'error': 'Not your card'}), 403
    payload = {'valid': True, 'type': card_type, 'status': _card_status(card),
               'is_active': card.is_active}
    if is_owner:
        payload.update({'holder_name': card.card_holder_name or 'N/A',
                        'expiry_date': card.expiry_date})
        if card_type == 'credit':
            payload.update({'available_credit': card.available_credit,
                            'outstanding_balance': card.outstanding_balance,
                            'credit_limit': card.credit_limit})
        elif card_type in {'prepaid', 'debit'}:
            payload['balance'] = card.balance
    return jsonify(payload)


@cards_bp.route('/api/cards/lookup/<card_number>')
@api_or_login_required
@rate_limit('card_lookup', limit=30, window_seconds=60)
def lookup_card(card_number):
    """Limited recipient lookup for transfers; never exposes balances."""
    card_type, card = find_card_by_number(card_number)
    if card is None:
        return jsonify({'valid': False, 'error': 'Card not found'}), 404
    return jsonify({'valid': True, 'type': card_type, 'holder_name': 'Recipient card',
                    'status': _card_status(card), 'is_active': card.is_active})
