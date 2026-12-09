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
    print(f'Created payment: {payment.txn_code} (id={payment.id})')
    
    # Simulate the route logic
    txn_code = payment.txn_code
    print(f'Simulating route with txn_code: {txn_code}')
    print(f'txn_code.isdigit(): {txn_code.isdigit()}')
    
    # This is what the route does:
    payment_req = PaymentRequest.get_by_id(txn_code) if txn_code.isdigit() else None
    print(f'PaymentRequest.get_by_id({txn_code}) -> {payment_req}')
    
    if payment_req is None:
        print('Trying txn_code lookup...')
        with db.atomic() as data:
            for r in data.get('payment_requests', []):
                if r.get('txn_code') == txn_code:
                    payment_req = PaymentRequest.from_dict(r)
                    print(f'Found via txn_code lookup: {payment_req}')
                    break
            else:
                print('NO MATCH FOUND in txn_code lookup')
    
    print(f'Final payment_req: {payment_req}')
    if payment_req:
        print(f'payment_req.status: {payment_req.status}')
        print(f'payment_req.merchant_user_id: {payment_req.merchant_user_id}')