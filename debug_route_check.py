import sys
sys.path.insert(0, '.')

from app import create_app
from models import PaymentRequest, User, db

# Check if the route exists
app = create_app()
print('Routes in payment_api_bp:')
for rule in app.url_map.iter_rules():
    if 'payment_api' in str(rule):
        print(f'  {rule}')
        
print('--- Testing direct route access ---')
with app.test_client() as c:
    # Login as admin
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    print('Admin logged in')
    
    # Create payment request
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url='https://example.com/done',
        session_key='test-session-123',
        merchant_name='Test Shop'
    )
    print(f'Created payment: {payment.txn_code} (id={payment.id})')
    
    # Login as payer
    rv = c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    print(f'Payer logged in: {rv.status_code}')
    
    # Check current_user directly
    from flask_login import current_user
    print(f'current_user.is_authenticated: {current_user.is_authenticated}')
    print(f'current_user.id: {getattr(current_user, "id", "NOT_SET")}')
    
    # Make payment request
    print('--- Making payment request ---')
    rv = c.post(f'/pay?q={payment.txn_code}', data={'payment_method': 'balance'})
    print(f'Response: {rv.status_code}')
    print(f'Redirect: {rv.headers.get("Location")}')