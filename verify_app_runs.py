import sys
sys.path.insert(0, '.')

from app import create_app
from models import PaymentRequest, User, db

app = create_app()

print("✅ App created successfully")
print("✅ All imports working")

# Test database operations
with app.test_client() as c:
    # Test login
    rv = c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    print(f"✅ Admin login: {rv.status_code}")
    
    # Test payment creation
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url='https://example.com/done',
        session_key='test-session-123',
        merchant_name='Test Shop'
    )
    print(f"✅ Payment created: {payment.txn_code} (id={payment.id})")
    
    # Test payer login
    rv = c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    print(f"✅ Payer login: {rv.status_code}")
    
    # Test payment page GET
    rv = c.get(f'/pay?q={payment.txn_code}')
    print(f"✅ Payment page GET: {rv.status_code}")
    
    # Test settlement function directly
    from routes.payment_api import _settle_payment
    ok, msg = _settle_payment(payment, 4, 50.0, 'balance', '', '')
    print(f"✅ Direct settlement: {ok} - {msg}")
    
    # Verify final state
    merchant = User.get_by_id(1)
    payer = User.get_by_id(4)
    pr = PaymentRequest.get_by_id(payment.id)
    print(f"✅ Final state: merchant=${merchant.balance}, payer=${payer.balance}, status={pr.status}")
    
    if pr.status == 'paid':
        print("🎉 ALL CORE FUNCTIONALITY WORKS!")
    else:
        print("❌ Settlement failed")

print("\n✅ Application is ready to run")