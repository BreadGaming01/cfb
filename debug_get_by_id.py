import sys
sys.path.insert(0, '.')

from app import create_app
from models import PaymentRequest, db

app = create_app()

with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    
    # Create payment request
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url='https://example.com/done',
        session_key='test-session-123',
        merchant_name='Test Shop'
    )
    print(f'Created payment: {payment.txn_code} (id={payment.id}) for ${payment.amount}')
    print(f'Payment txn_code: {payment.txn_code} (type: {type(payment.txn_code)})')
    
    # Check if txn_code is digit
    print(f'txn_code.isdigit(): {payment.txn_code.isdigit()}')
    
    # Try get_by_id (numeric)
    try:
        pr1 = PaymentRequest.get_by_id(payment.id)
        print(f'get_by_id({payment.id}) -> status: {pr1.status}')
    except Exception as e:
        print(f'get_by_id error: {e}')
        
    # Try get_by_txn (string)
    try:
        pr2 = PaymentRequest.get_by_txn(payment.txn_code)
        print(f'get_by_txn("{payment.txn_code}") -> status: {pr2.status}')
    except Exception as e:
        print(f'get_by_txn error: {e}')
        
    # Show what's in DB
    with db.atomic() as data:
        requests = data.get('payment_requests', [])
        matching = [r for r in requests if r.get('txn_code') == payment.txn_code]
        print(f'DB requests count: {len(requests)}')
        for r in matching:
            print(f'  Matching request: {r}')