import sys
sys.path.insert(0, '.')

from app import create_app
from models import PaymentRequest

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
    print(f'final_url: {pr.final_url}')
    
    # Test POST request (simulate payer logging in)
    with client.session_transaction() as sess:
        sess['user_id'] = 4  # payer
        
    rv = client.post(f'/payment_api/pay?q={pr.txn_code}', 
                    data={'payment_method': 'balance'},
                    follow_redirects=False)
    print(f'Payment POST: {rv.status_code}')
    location = rv.headers.get("Location", "")
    print(f'Redirect Location: {location}')
    print(f'Expected: https://example.com/success?status=success&session_key=test-session-123&txn={pr.txn_code}&amount=50.0&ref={pr.id}')
" 2>&1 | grep -v "WARNING\|INFO"