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
    payer.update_balance(1000.0, 'Initial funding')
    print(f'Using payer: payer (id={payer.id})')
    
    # Call _settle_payment directly
    from routes.payment_api import _settle_payment
    ok, message = _settle_payment(
        payment_req=payment,
        payer_id=4,
        amount=50.0,
        payment_method='balance',
        card_number='',
        card_type=''
    )
    print(f'Direct _settle_payment call: ok={ok}, message={message}')
    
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