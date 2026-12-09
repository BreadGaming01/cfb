import sys
sys.path.insert(0, '.')

from app import create_app
from flask import session
from flask_login import current_user

app = create_app()

with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    print('Admin login attempt')
    print(f'  current_user.is_authenticated: {current_user.is_authenticated}')
    print(f'  current_user.id: {getattr(current_user, "id", "NOT_SET")}')
    print(f'  session: {dict(session)}')
    
    # Create payment request
    from models import PaymentRequest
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
    print(f'Payer login attempt: {rv.status_code}')
    print(f'  current_user.is_authenticated: {current_user.is_authenticated}')
    print(f'  current_user.id: {getattr(current_user, "id", "NOT_SET")}')
    print(f'  session: {dict(session)}')
    
    # Make payment
    rv = c.post(f'/pay?q={payment.txn_code}', data={'payment_method': 'balance'})
    print(f'POST /pay: {rv.status_code}')
    print(f'  current_user.is_authenticated: {current_user.is_authenticated}')
    print(f'  current_user.id: {getattr(current_user, "id", "NOT_SET")}')
    print(f'  session: {dict(session)}')