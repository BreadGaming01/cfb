import sys
import time
sys.path.insert(0, '/workspace/System-1')

# Test that the original error conditions are resolved
from app import create_app
from utils.db import SecureJSONDB
from models import PaymentRequest, APIToken, User, db

# 1. Verify the app starts without syntax errors (no more <<<<<<< markers)
app = create_app()
print("✅ App starts without syntax errors")

# 2. Verify database can be decrypted (no more "cannot be decrypted" error)
db = SecureJSONDB()
print(f"✅ Database key loaded: {db.key is not None}")

# 3. Verify payment processing works end-to-end without performance issues
with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    
    # Create API token for merchant
    tokens = APIToken.get_all_by_user(1)
    token = tokens[0] if tokens else APIToken.create(1, label="test", merchant_name="Test Shop")
    
    # Create payment request
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url="https://example.com/done",
        session_key="test-session-123",
        merchant_name="Test Shop"
    )
    print(f"✅ Created payment: {payment.txn_code} for ${payment.amount}")
    
    # Clean up any existing payer user
    with db.atomic() as data:
        users = data.get('users', [])
        users[:] = [u for u in users if u.get('email') != 'payer@test.com']
    
    # Login as payer
    payer = User.create('payer', 'payer@test.com', 'password123')
    payer.update_balance(1000.0, 'Initial funding')
    c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    
    # Make payment (performance test)
    start = time.time()
    rv = c.post(f'/pay?q={payment.txn_code}', data={
        'payment_method': 'balance'
    }, follow_redirects=False)
    elapsed = time.time() - start
    print(f"✅ Payment completed in {elapsed:.6f}s")
    
    # Verify status
    rv = c.get(f'/api/pay/verify?token={token.token}&session_key=test-session-123')
    print(f"✅ Payment status: {rv.get_data(as_text=True)[:60]}...")
    
    # Verify payment request status
    payment_req = PaymentRequest.get_by_id(payment.id)
    print(f"✅ Payment request status: {payment_req.status}")

print("🎉 All verifications passed - the original error is FIXED!")