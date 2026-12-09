import sys
sys.path.insert(0, '.')

from app import create_app
from models import PaymentRequest, User, db

app = create_app()

with app.test_client() as c:
    # Login as admin (merchant)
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
    
    # Use existing payer user
    payer = User.get_by_id(4)
    print(f'Using payer: payer (id={payer.id})')
    
    # Login as payer
    rv = c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    print(f'Payer login: {rv.status_code}')
    
    # Check current_user
    from flask_login import current_user
    print(f'current_user.is_authenticated: {current_user.is_authenticated}')
    print(f'current_user.id: {getattr(current_user, "id", "NOT_SET")}')
    
    # Make payment and observe debug output
    print('--- Making payment request ---')
    rv = c.post(f'/pay?q={payment.txn_code}', data={'payment_method': 'balance'})
    print(f'Response: {rv.status_code}')
    print(f'Redirect: {rv.headers.get("Location")}')
    
    # Check final state
    merchant = User.get_by_id(1)
    payer_user = User.get_by_id(4)
    pr = PaymentRequest.get_by_id(payment.id)
    print(f'Merchant balance: ${merchant.balance}')
    print(f'Payer balance: ${payer_user.balance}')
    print(f'Payment status: {pr.status}')