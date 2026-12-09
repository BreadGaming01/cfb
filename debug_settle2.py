import sys
import time
sys.path.insert(0, '/workspace/System-1')

from app import create_app
from models import APIToken, PaymentRequest, User, db

app = create_app()

with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    
    # Create API token for merchant
    tokens = APIToken.get_all_by_user(1)
    token = tokens[0] if tokens else APIToken.create(1, label="test", merchant_name="Test Shop")
    
    # Create payment request
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url="https://example.com/done",
        session_key="test-session-123",
        merchant_name="Test Shop"
    )
    print(f"Created payment: {payment.txn_code} for ${payment.amount}")
    print(f"Payment request id: {payment.id}")
    print(f"Payment request merchant_user_id: {payment.merchant_user_id}")
    
    # Clean up payer
    with db.atomic() as data:
        users = data.get('users', [])
        users[:] = [u for u in users if u.get('email') != 'payer@test.com']
    
    payer = User.create('payer', 'payer@test.com', 'password123')
    payer.update_balance(1000.0, 'Initial funding')
    print(f"Created payer: {payer.username} (id={payer.id})")
    
    # Login as payer
    c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    
    # Check balances before
    merchant = User.get_by_id(1)
    payer_user = User.get_by_id(payer.id)
    print(f"Merchant balance BEFORE: ${merchant.balance}")
    print(f"Payer balance BEFORE: ${payer_user.balance}")
    
    # Make payment
    rv = c.post(f'/pay?q={payment.txn_code}', data={
        'payment_method': 'balance'
    }, follow_redirects=False)
    print(f"POST /pay status: {rv.status_code}")
    print(f"Redirect Location: {rv.headers.get('Location')}")
    
    # Check flash messages
    with c.session_transaction() as sess:
        flashes = sess.get('_flashes', [])
        print(f"Flash messages: {flashes}")
    
    # Check balances after
    merchant = User.get_by_id(1)
    payer_user = User.get_by_id(payer.id)
    print(f"Merchant balance AFTER: ${merchant.balance}")
    print(f"Payer balance AFTER: ${payer_user.balance}")
    
    # Check payment request status
    payment_req = PaymentRequest.get_by_id(payment.id)
    print(f"Payment request status: {payment_req.status}")
    print(f"Payment request paid_by_user_id: {payment_req.paid_by_user_id}")
    
    # Directly test _settle_payment
    from routes.payment_api import _settle_payment
    print("\n--- Direct _settle_payment test ---")
    ok, message = _settle_payment(
        payment_req=payment,
        payer_id=payer.id,
        amount=50.0,
        payment_method='balance',
        card_number='',
        card_type=None
    )
    print(f"_settle_payment result: ok={ok}, message='{message}'")
    
    # Check balances after direct settle
    merchant = User.get_by_id(1)
    payer_user = User.get_by_id(payer.id)
    print(f"Merchant balance AFTER settle: ${merchant.balance}")
    print(f"Payer balance AFTER settle: ${payer_user.balance}")
    
    payment_req = PaymentRequest.get_by_id(payment.id)
    print(f"Payment request status after settle: {payment_req.status}")