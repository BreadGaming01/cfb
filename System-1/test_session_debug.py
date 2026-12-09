import sys
sys.path.insert(0, '.')

from app import create_app
from models import User, PaymentRequest

# Create app with CSRF enabled (default)
app = create_app()

# Set up test environment
with app.test_client() as client:
    # Login as admin first
    rv = client.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    print(f'Admin login: {rv.status_code}')
    
    # Create test payment request with MERCHANT as user_id=1 (admin)
    pr = PaymentRequest.create(
        merchant_user_id=1,  # admin is the merchant
        amount=50.0,
        final_url='https://example.com/success',
        session_key='test-session-123',
        merchant_name='Test Shop'
    )
    print(f'Created payment: {pr.txn_code} (id={pr.id})')
    
    # Login as payer
    rv = client.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    print(f'Payer login: {rv.status_code}')
    print(f'Payer login location: {rv.headers.get("Location")}')
    
    # Check session after login
    with client.session_transaction() as sess:
        print(f'Session after login: {dict(sess)}')
    
    # Get the payment page
    rv_get = client.get(f'/payment_api/pay?q={pr.txn_code}')
    print(f'GET payment page: {rv_get.status_code}')
    print(f'GET location: {rv_get.headers.get("Location")}')
    
    # Check session after GET
    with client.session_transaction() as sess:
        print(f'Session after GET: {dict(sess)}')
    
    # Try to access the session cookie directly
    print(f'Response headers: {rv_get.headers}')