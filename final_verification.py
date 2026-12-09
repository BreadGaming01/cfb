import sys
import time
sys.path.insert(0, '.')

from app import create_app
from models import APIToken, PaymentRequest, User, db

app = create_app()

with app.test_client() as c:
    print('🧪 Starting full payment flow test...')
    
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    print('✅ Admin logged in')
    
    # Create payment request
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url='https://example.com/done',
        session_key='test-session-123',
        merchant_name='Test Shop'
    )
    print(f'✅ Created payment: {payment.txn_code} for ${payment.amount}')
    print(f'   Payment status: {payment.status}')
    
    # Use existing payer user (id=4)
    payer = User.get_by_id(4)
    print(f'✅ Using payer: payer (id={payer.id})')
    
    # Login as payer
    c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    print('✅ Payer logged in')
    
    # Check payer balance before
    payer_before = payer.balance
    print(f'   Payer balance BEFORE: ${payer_before}')
    
    # Make payment (POST to /pay)
    start = time.time()
    rv = c.post(f'/pay?q={payment.txn_code}', data={'payment_method': 'balance'})
    elapsed = time.time() - start
    print(f'✅ POST /pay: {rv.status_code} in {elapsed:.6f}s')
    
    # Check final state
    merchant = User.get_by_id(1)
    payer_user = User.get_by_id(4)
    pr = PaymentRequest.get_by_id(payment.id)
    
    print(f'✅ Final checks:')
    print(f'   Merchant balance: ${merchant.balance}')
    print(f'   Payer balance: ${payer_user.balance}')
    print(f'   Payment status: {pr.status}')
    print(f'   Paid by: {pr.paid_by_user_id}')
    print(f'   Paid at: {pr.paid_at}')
    
    # Verify correctness
    expected_merchant = 100.0  # was 50, now +50
    expected_payer = 950.0      # was 1000, now 1000-50=950
    if (abs(merchant.balance - expected_merchant) < 0.01 and 
        abs(payer_user.balance - expected_payer) < 0.01 and 
        pr.status == 'paid'):
        print('🎉 ALL CHECKS PASSED - PAYMENT SETTLEMENT WORKS!')
    else:
        print('❌ CHECKS FAILED')
        print(f'   Expected merchant: {expected_merchant}, got: {merchant.balance}')
        print(f'   Expected payer: {expected_payer}, got: {payer_user.balance}')
        print(f'   Expected status: paid, got: {pr.status}')
        
print('✅ Test completed.')