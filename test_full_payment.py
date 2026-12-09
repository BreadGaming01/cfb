import sys
import time
sys.path.insert(0, '.')

from app import create_app
from models import APIToken, PaymentRequest, User, db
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
    print(f'Created payment: {payment.txn_code} for ${payment.amount}')
    
    # Check merchant balance before
    merchant = User.get_by_id(1)
    print(f'Merchant balance BEFORE: ${merchant.balance}')
    
    # Use existing payer user
    payer = User.get_by_id(4)
    payer.update_balance(1000.0, 'Initial funding')
    print(f'Using payer: payer (id={payer.id})')
    
    # Login as payer
    c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    
    # Make payment
    start = time.time()
    rv = c.post(f'/pay?q={payment.txn_code}', data={'payment_method': 'balance'})
    elapsed = time.time() - start
    print(f'POST /pay: {rv.status_code} in {elapsed:.6f}s')
    
    # Check balances after
    merchant = User.get_by_id(1)
    payer_user = User.get_by_id(4)
    print(f'Merchant balance AFTER: ${merchant.balance}')
    print(f'Payer balance AFTER: ${payer_user.balance}')
    
    # Check payment status
    pr = PaymentRequest.get_by_id(payment.id)
    print(f'Payment status: {pr.status}')
    print(f'Payment paid_by: {pr.paid_by_user_id}')
    print(f'Payment paid_at: {pr.paid_at}')
    
    if merchant.balance == 50.0 and pr.status == 'paid':
        print('🎉 PAYMENT SETTLEMENT WORKS!')
    else:
        print('❌ PAYMENT SETTLEMENT FAILED')
        print(f'   Expected merchant balance: 50.0, got: {merchant.balance}')
        print(f'   Expected status: paid, got: {pr.status}')