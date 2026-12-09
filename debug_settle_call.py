import sys
sys.path.insert(0, '.')

from app import create_app
from models import APIToken, PaymentRequest, User, db
from flask_login import current_user

app = create_app()

with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    print(f'Admin login, current_user: {current_user}')
    print(f'current_user.is_authenticated: {current_user.is_authenticated}')
    print(f'current_user.id: {getattr(current_user, "id", "NOT_SET")}')
    
    # Create payment request
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url='https://example.com/done',
        session_key='test-session-123',
        merchant_name='Test Shop'
    )
    print(f'Created payment: {payment.txn_code} (id={payment.id}) for ${payment.amount}')
    
    # Use existing payer user
    payer = User.get_by_id(4)
    payer.update_balance(1000.0, 'Initial funding')
    print(f'Using payer: payer (id={payer.id})')
    
    # Login as payer
    c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    print(f'Payer login, current_user: {current_user}')
    print(f'current_user.is_authenticated: {current_user.is_authenticated}')
    print(f'current_user.id: {getattr(current_user, "id", "NOT_SET")}')
    
    # Check payer details
    print(f'Payer details: {payer.username} (id={payer.id}, balance={payer.balance})')
    
    # Check if current_user.id matches payer.id
    if current_user.is_authenticated:
        print(f'current_user.id == payer.id: {current_user.id == payer.id}')
    else:
        print('current_user NOT authenticated!')