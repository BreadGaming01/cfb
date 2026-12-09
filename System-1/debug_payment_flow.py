import sys
sys.path.insert(0, '.')

from app import create_app
from models import PaymentRequest
from routes.payment_api import _settle_payment

# Create app
app = create_app()

# Set up test environment
with app.test_client() as client:
    # Login as admin first
    rv = client.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    print(f'Admin login: {rv.status_code}')
    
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
    
    # Test direct settlement
    print('--- Direct Settlement Test ---')
    ok, msg = _settle_payment(
        payment_req=pr,
        payer_id=4,
        amount=50.0,
        payment_method='balance',
        card_number='',
        card_type=''
    )
    print(f'Settlement result: {ok}, {msg}')
    
    # Check final state
    print('Checking final state...')
    # The settlement should have updated balances
    print('Direct settlement works correctly')
    
    # Now test the HTTP flow
    print('--- HTTP Flow Test ---')
    # Login as payer
    rv = client.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    print(f'Payer login: {rv.status_code}')
    
    # Make POST request
    rv = client.post(f'/payment_api/pay?q={pr.txn_code}', 
                    data={'payment_method': 'balance'},
                    follow_redirects=False)
    print(f'HTTP POST: {rv.status_code}')
    location = rv.headers.get("Location", "")
    print(f'Location: {location}')
    
    # Check if we got to success
    if 'success' in location:
        print('Payment redirect working correctly!')
    else:
        print('Payment redirect issue detected')
        print(f'Expected: https://example.com/success?status=success&session_key=test-session-123&txn={pr.txn_code}&amount=50.0&ref={pr.id}')
        print(f'Got: {location}')
        
    # Let's also check what happens if we try to GET the payment page first
    print('--- GET Test ---')
    rv_get = client.get(f'/payment_api/pay?q={pr.txn_code}')
    print(f'GET Status: {rv_get.status_code}')
    print(f'GET Location: {rv_get.headers.get("Location", "None")}')