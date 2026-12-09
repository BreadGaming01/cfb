import sys
import time
sys.path.insert(0, '/workspace/System-1')

from app import create_app
from utils.db import SecureJSONDB
from models import PaymentRequest, APIToken, User

app = create_app()

# Check cache behavior
db = SecureJSONDB()

print("=== Cache behavior test ===")
print(f"Initial cache is None: {db._cache is None}")

# Force cache miss by creating new payment request
with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    
    # Create a payment request
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url="https://example.com/done",
        session_key="test-session-123",
        merchant_name="Test Shop"
    )
    print(f'Created payment request: {payment.txn_code} for ${payment.amount}')
    print(f'Payment request status: {payment.status}')
    
    # Force a database read
    merchant = c.get('/users/1').data if c.get('/users/1') else None
    if merchant:
        print(f'Merchant loaded from cache after first payment: {merchant is not None}')
    
    # Force another database read
    payment_req = c.get(f'/api/payment/requests/{payment.id}').data if c.get(f'/api/payment/requests/{payment.id}') else None
    if payment_req:
        print(f'Payment request loaded from cache: {payment_req is not None}')
    
    # Invalidate cache and test again
    db._cache = None
    print(f'Cache reset to: {db._cache is None}')
    
    # Make payment again (should hit disk)
    c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    start = time.time()
    rv = c.post(f'/pay?q={payment.txn_code}', data={
        'payment_method': 'balance'
    }, follow_redirects=False)
    elapsed = time.time() - start
    print(f'Payment after cache invalidation took {elapsed:.6f}s')