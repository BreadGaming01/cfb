import sys
sys.path.insert(0, '/workspace/System-1')

from app import create_app
from models import APIToken, PaymentRequest, User
import time

app = create_app()

with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    
    # Create a separate payer user
    payer = User.create('payer', 'payer@test.com', 'password123')
    payer.update_balance(1000.0, 'Initial funding')
    print(f'Created payer: {payer.username} (id={payer.id})')
    
    # Create API token for admin (merchant)
    tokens = APIToken.get_all_by_user(1)
    if tokens:
        token = tokens[0]
    else:
        token = APIToken.create(1, label="test", merchant_name="Test Shop")
    
    # Create a payment request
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
    
    # Test the payment page load
    start = time.time()
    rv = c.get(f'/pay?q={payment.txn_code}')
    elapsed = time.time() - start
    print(f'GET /pay: {rv.status_code} in {elapsed:.3f}s')
    
    # Test the payment POST (using balance)
    start = time.time()
    rv = c.post(f'/pay?q={payment.txn_code}', data={
        'payment_method': 'balance'
    }, follow_redirects=False)
    elapsed = time.time() - start
    print(f'POST /pay: {rv.status_code} in {elapsed:.3f}s')
    if rv.status_code == 302:
        print(f'  Redirect to: {rv.headers.get("Location")}')
    else:
        print(f'  Response: {rv.get_data(as_text=True)[:200]}')
    
    # Verify payment status
    start = time.time()
    rv = c.get(f'/api/pay/verify?token={token.token}&session_key=test-session-123')
    elapsed = time.time() - start
    print(f'GET /api/pay/verify: {rv.status_code} in {elapsed:.3f}s')
    print(f'  Response: {rv.get_data(as_text=True)[:200]}')
    
    # Check merchant balance updated
    merchant = User.get_by_id(1)
    print(f'  Merchant balance: ${merchant.balance}')
