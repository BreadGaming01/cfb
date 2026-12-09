import sys
sys.path.insert(0, '.')

from app import create_app
from models import User, PaymentRequest, PaymentMethod
from utils.db import SecureJSONDB

# Create app
app = create_app()

# Set up test environment
with app.test_client() as client:
    # Login as admin first to create admin user if needed
    with client.session_transaction() as sess:
        sess['user_id'] = 1  # admin
    
    # Create test payment request
    pr = PaymentRequest.create(
        merchant_user_id=4,  # payer is user_id 4
        amount=50.0,
        final_url='https://example.com/success',
        session_key='test-session-123',
        merchant_name='Test Shop'
    )
    print(f'Created payment: {pr.txn_code} (id={pr.id})')
    
    # Test GET request (should show payment form)
    rv = client.get(f'/payment_api/pay?q={pr.txn_code}')
    print(f'Payment page GET: {rv.status_code}')
    
    # Test POST request (simulate payer logging in)
    with client.session_transaction() as sess:
        sess['user_id'] = 4  # payer
        
    rv = client.post(f'/payment_api/pay?q={pr.txn_code}', 
                    data={'payment_method': 'balance'},
                    follow_redirects=True)
    print(f'Payment POST: {rv.status_code}')
    print(f'Final URL: {rv.url}')
    
    # Check if we got to success
    if 'success' in rv.url:
        print('✅ Payment redirect working correctly!')
    else:
        print('❌ Payment redirect issue detected')
        print(f'Final URL: {rv.url}')