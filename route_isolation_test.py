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
    
    # Simulate route logic
    txn_code = payment.txn_code
    print(f'txn_code: {txn_code}')
    print(f'txn_code.isdigit(): {txn_code.isdigit()}')
    
    # This is what the route does:
    payment_req = PaymentRequest.get_by_id(txn_code) if txn_code.isdigit() else None
    print(f'PaymentRequest.get_by_id({txn_code}) -> {payment_req}')
    
    if payment_req is None:
        print('Trying txn_code lookup...')
        with db.atomic() as data:
            found = False
            for r in data.get('payment_requests', []):
                print(f'  Checking r: {r}')
                if r.get('txn_code') == txn_code:
                    print(f'  Found match! Creating PaymentRequest from: {r}')
                    payment_req = PaymentRequest(**r)
                    found = True
                    break
            if not found:
                print('No match found in txn_code lookup')
    
    print(f'Final payment_req: {payment_req}')
    if payment_req:
        print(f'payment_req.status: {payment_req.status}')
        print(f'payment_req.merchant_user_id: {payment_req.merchant_user_id}')
        print(f'payment_req.id: {payment_req.id}')
    
    # Now call _settle_payment directly
    from routes.payment_api import _settle_payment
    print("\n--- Calling _settle_payment directly ---")
    ok, message = _settle_payment(
        payment_req=payment,
        payer_id=4,
        amount=50.0,
        payment_method='balance',
        card_number='',
        card_type=''
    )
    print(f'Direct call result: ok={ok}, message={message}')
    
    # Check final state
    merchant = User.get_by_id(1)
    payer_user = User.get_by_id(4)
    pr = PaymentRequest.get_by_id(payment.id)
    print(f'Final state:')
    print(f'  Merchant balance: ${merchant.balance}')
    print(f'  Payer balance: ${payer_user.balance}')
    print(f'  Payment status: {pr.status}')
    print(f'  Payment paid_by: {pr.paid_by_user_id}')
    print(f'  Payment paid_at: {pr.paid_at}')
    
    if pr.status == 'paid':
        print('✅ DIRECT SETTLEMENT WORKS!')
    else:
        print('❌ DIRECT SETTLEMENT FAILED!')