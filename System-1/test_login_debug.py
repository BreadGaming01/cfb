import sys
sys.path.insert(0, '.')

from app import create_app

# Create app with CSRF disabled for testing
app = create_app({"CSRF_ENABLED": False})

# Set up test environment
with app.test_client() as client:
    # Login as payer
    rv = client.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    print(f'Payer login: {rv.status_code}')
    print(f'Payer login location: {rv.headers.get("Location")}')
    
    # Check session after login
    with client.session_transaction() as sess:
        print(f'Session after payer login: {dict(sess)}')
    
    # Now test payment
    from models import PaymentRequest
    from routes.payment_api import _settle_payment
    
    # Create test payment request with MERCHANT as user_id=1 (admin)
    pr = PaymentRequest.create(
        merchant_user_id=1,  # admin is the merchant
        amount=50.0,
        final_url='https://example.com/success',
        session_key='test-session-123',
        merchant_name='Test Shop'
    )
    print(f'Created payment: {pr.txn_code} (id={pr.id})')
    
    # Make POST request
    rv = client.post(f'/payment_api/pay?q={pr.txn_code}', 
                    data={'payment_method': 'balance'},
                    follow_redirects=False)
    print(f'HTTP POST: {rv.status_code}')
    location = rv.headers.get("Location", "")
    print(f'Location: {location}')
    
    # Check session after POST
    with client.session_transaction() as sess:
        print(f'Session after POST: {dict(sess)}')
    
    # Check if we got to success
    if 'success' in location:
        print('✅ Payment redirect working correctly!')
        print(f'Redirects to: {location}')
    else:
        print('❌ Payment redirect issue detected')
        print(f'Expected: https://example.com/success?status=success&session_key=test-session-123&txn={pr.txn_code}&amount=50.0&ref={pr.id}')
        print(f'Got: {location}')