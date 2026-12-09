import sys
import time
sys.path.insert(0, '.')

from app import create_app
from models import APIToken, PaymentRequest, User, db
from models import _settle_payment
from utils.db import SecureJSONDB

app = create_app()

with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    
    # Create payment request
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url='https://example.com/done',
        session_key='test-session-123',
        merchant_name='Test Shop'
    )
    print(f'Created payment: {payment.txn_code} (id={payment.id}) for ${payment.amount}')
    
    # Use existing payer user
    payer = User.get_by_id(4)
    payer.update_balance(1000.0, 'Initial funding')
    print(f'Using payer: payer (id={payer.id})')
    
    # Call _settle_payment directly
    print("\n--- Calling _settle_payment directly ---")
    ok, message = _settle_payment(
        payment_req=payment,
        payer_id=4,
        amount=50.0,
        payment_method='balance',
        card_number='',
        card_type=''
    )
    print(f"Result: ok={ok}, message={message}")
    
    # Check final state
    merchant = User.get_by_id(1)
    payer_user = User.get_by_id(4)
    pr = PaymentRequest.get_by_id(payment.id)
    print(f'Merchant balance AFTER: ${merchant.balance}')
    print(f'Payer balance AFTER: ${payer_user.balance}')
    print(f'Payment status: {pr.status}')
    print(f'Payment paid_by: {pr.paid_by_user_id}')
    print(f'Payment paid_at: {pr.paid_at}')