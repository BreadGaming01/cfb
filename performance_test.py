import sys
sys.path.insert(0, '/workspace/System-1')

from app import create_app
import time

app = create_app()

with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    
    # Create a payment request
    from models import APIToken, PaymentRequest
    tokens = APIToken.get_all_by_user(1)
    if tokens:
        token = tokens[0]
    else:
        token = APIToken.create(1, label="test", merchant_name="Test Shop")
    
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url="https://example.com/done",
        session_key="test-session-123",
        merchant_name="Test Shop"
    )
    print(f'Created payment request: {payment.txn_code} for ${payment.amount}')
    
    # Login as payer
    c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    
    # Make payment (first time - should hit disk)
    start = time.time()
    rv = c.post(f'/pay?q={payment.txn_code}', data={
        'payment_method': 'balance'
    }, follow_redirects=False)
    elapsed = time.time() - start
    print(f'First payment flow took {elapsed:.6f}s, status: {rv.status_code}')
    
    # Second payment (should use cache, no disk I/O)
    start = time.time()
    rv = c.post(f'/pay?q={payment.txn_code}', data={
        'payment_method': 'balance'
    }, follow_redirects=False)
    elapsed = time.time() - start
    print(f'Second payment flow took {elapsed:.6f}s, status: {rv.status_code}')
    
    # Check payment status
    rv = c.get(f'/api/pay/verify?token={token.token}&session_key=test-session-123')
    print(f'Payment status: {rv.get_data(as_text=True)}')