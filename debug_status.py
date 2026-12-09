import sys
import time
sys.path.insert(0, '.')

from app import create_app
from models import APIToken, PaymentRequest, User, db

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
    print(f'Payment initial status: {payment.status}')
    
    # Use existing payer user
    payer = User.get_by_id(4)
    print(f'Using payer: payer (id={payer.id})')
    
    # Check payment request status directly from DB
    with db.atomic() as data:
        requests = data.get('payment_requests', [])
        matching = [r for r in requests if r.get('id') == payment.id]
        if matching:
            print(f'DB request status: {matching[0].get("status")}')
        else:
            print('No matching request in DB')
            
    # Use existing payer user
    payer = User.get_by_id(4)
    payer.update_balance(1000.0, 'Initial funding')
    print(f'Using payer: payer (id={payer.id})')
    
    # Check payment request status directly from DB again
    with db.atomic() as data:
        requests = data.get('payment_requests', [])
        for r in requests:
            if r.get('id') == payment.id:
                print(f'DB request status: {r.get("status")}')
                print(f'Request dict: {r}')