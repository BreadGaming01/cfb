import sys
sys.path.insert(0, '/workspace/System-1')

from app import create_app
from models import APIToken, PaymentRequest, User, db
import time

app = create_app()

with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    
    # Create API token for admin (merchant)
    tokens = APIToken.get_all_by_user(1)
    if tokens:
        token = tokens[0]
    else:
        token = APIToken.create(1, label="test", merchant_name="Test Shop")
    
    # Create a payment request
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url="https://example.com/done",
        session_key="test-session-123",
        merchant_name="Test Shop"
    )
    print(f'Created payment request: {payment.txn_code} for ${payment.amount}')
    print(f'Payment request status: {payment.status}')
    
    # Create a payer user
    with db.atomic() as data:
        users = data.get('users', [])
        # remove any existing payer with same email
        users[:] = [u for u in users if u.get('email') != 'payer@test.com']
    payer = User.create('payer', 'payer@test.com', 'password123')
    payer.update_balance(1000.0, 'Initial funding')
    print(f'Created payer: {payer.username} (id={payer.id})')
    
    # Login as payer
    c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    
    # Check merchant balance before payment
    merchant = User.get_by_id(1)
    print(f'  Merchant balance BEFORE: ${merchant.balance}')
    
    # Make payment as payer
    start = time.time()
    rv = c.post(f'/pay?q={payment.txn_code}', data={
        'payment_method': 'balance'
    }, follow_redirects=False)
    elapsed = time.time() - start
    print(f'POST /pay status: {rv.status_code} in {elapsed:.3f}s')
    if rv.status_code == 302:
        print(f'  Redirect to: {rv.headers.get("Location")}')
    
    # Check merchant balance after payment
    merchant = User.get_by_id(1)
    print(f'  Merchant balance AFTER: ${merchant.balance}')
    
    # Check payment status
    rv = c.get(f'/api/pay/verify?token={token.token}&session_key=test-session-123')
    print(f'Payment status: {rv.get_data(as_text=True)}')
    
    # Check payment request status directly
    payment_req = PaymentRequest.get_by_id(payment.id)
    print(f'Payment request status: {payment_req.status}')
    print(f'Payment request paid_by_user_id: {payment_req.paid_by_user_id}')
    print(f'Payment request paid_at: {payment_req.paid_at}')
    
    # Debug: inspect the data directly
    print('--- DB state after payment ---')
    with db.atomic() as data:
        users = data.get('users', [])
        # find payer and merchant
        payer_user = next((u for u in users if u.get('id') == payer.id), None)
        merchant_user = next((u for u in users if u.get('id') == payment_req.merchant_user_id), None)
        pay_req = next((r for r in data.get('payment_requests', []) if r.get('id') == payment.id), None)
        print(f'  Payer user found: {payer_user is not None}')
        if payer_user:
            print(f'    Payer balance: {payer_user.get("balance")}')
        if merchant_user:
            print(f'    Merchant balance: {merchant_user.get("balance")}')
        if pay_req:
            print(f'  Payment request status: {pay_req.get("status")}')
            print(f'  Payment request paid_by_user_id: {pay_req.get("paid_by_user_id")}')
            print(f'  Payment request paid_at: {pay_req.get("paid_at")}')