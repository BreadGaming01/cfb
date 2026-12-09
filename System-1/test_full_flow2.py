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
    
    # Check initial balances
    admin = User.get_by_id(1)
    payer = User.get_by_id(4)
    print(f'Initial balances - Admin: {admin.balance}, Payer: {payer.balance}')
    
    # Login as payer
    rv = client.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    print(f'Payer login: {rv.status_code}')
    print(f'Payer login location: {rv.headers.get("Location")}')
    
    # Get the payment page (this should set CSRF token in session)
    rv_get = client.get(f'/payment_api/pay?q={pr.txn_code}')
    print(f'GET payment page: {rv_get.status_code}')
    print(f'GET location: {rv_get.headers.get("Location")}')
    
    # Check session after GET
    with client.session_transaction() as sess:
        print(f'Session after GET: {dict(sess)}')
    
    # Extract CSRF token from the form
    import re
    csrf_match = re.search(r'name="csrf_token" value="([^"]+)"', rv_get.get_data(as_text=True))
    if csrf_match:
        csrf_token = csrf_match.group(1)
        print(f'CSRF token: {csrf_token[:20]}...')
        
        # Make POST request with CSRF token
        rv = client.post(f'/payment_api/pay?q={pr.txn_code}', 
                        data={'payment_method': 'balance', 'csrf_token': csrf_token},
                        follow_redirects=False)
        print(f'HTTP POST: {rv.status_code}')
        location = rv.headers.get("Location", "")
        print(f'Location: {location}')
        
        # Check if we got to success
        if 'success' in location:
            print('✅ Payment redirect working correctly!')
            print(f'Redirects to: {location}')
        else:
            print('❌ Payment redirect issue detected')
            print(f'Expected: https://example.com/success?status=success&session_key=test-session-123&txn={pr.txn_code}&amount=50.0&ref={pr.id}')
            print(f'Got: {location}')
    else:
        print('❌ Could not find CSRF token in form')
        print(f'Response: {rv_get.get_data(as_text=True)[:500]}')
    
    # Check final balances
    admin = User.get_by_id(1)
    payer = User.get_by_id(4)
    print(f'Final balances - Admin: {admin.balance}, Payer: {payer.balance}')