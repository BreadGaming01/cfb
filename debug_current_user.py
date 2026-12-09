import sys
sys.path.insert(0, '.')

from app import create_app
from models import APIToken, PaymentRequest, User, db
from flask import session
from flask_login import current_user

app = create_app()

with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    print('Admin logged in, current_user.id:', getattr(current_user, 'id', 'NOT_AUTHENTICATED'))
    
    # Create payment request
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url='https://example.com/done',
        session_key='test-session-123',
        merchant_name='Test Shop'
    )
    print(f'Created payment: {payment.txn_code} (id={payment.id}) for ${payment.amount}')
    print(f'Payment merchant_user_id: {payment.merchant_user_id}')
    
    # Use existing payer user
    payer = User.get_by_id(4)
    print(f'Using payer: payer (id={payer.id})')
    
    # Login as payer
    c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    print('Payer logged in, current_user.id:', getattr(current_user, 'id', 'NOT_AUTHENTICATED'))
    print('Session data:', dict(session))
    
    # Check payer details
    print(f'Payer details: {payer.username} (id={payer.id}, balance={payer.balance})')