import sys
sys.path.insert(0, '/workspace/System-1')

from app import create_app
import time

app = create_app()

# Monkey patch _file_lock to measure timing
original_file_lock = None
original_write_to_disk = None

def debug_file_lock(self, exclusive: bool):
    start = time.time()
    result = original_file_lock(self, exclusive)
    end = time.time()
    print(f"_file_lock({exclusive}) took {end - start:.6f}s")
    return result

def debug_write_to_disk(self, data):
    start = time.time()
    result = original_write_to_disk(self, data)
    end = time.time()
    print(f"_write_to_disk took {end - start:.6f}s, data size: {len(str(data))} chars")
    return result

# Apply patches
from utils.db import SecureJSONDB
original_file_lock = SecureJSONDB._file_lock
original_write_to_disk = SecureJSONDB._write_to_disk

SecureJSONDB._file_lock = debug_file_lock
SecureJSONDB._write_to_disk = debug_write_to_disk

with app.test_client() as c:
    # Login as admin (merchant)
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    
    # Create a payment request
    from models import APIToken, PaymentRequest
    tokens = APIToken.get_all_by_user(1)
    if tokens:
        token = tokens[0]
    else:
        token = APIToken.create(1, label="test", merchant_name="Test Shop")
    
    payment = PaymentRequest.create(
        merchant_user_id=1,
        amount=50.0,
        final_url="https://example.com/done",
        session_key="test-session-123",
        merchant_name="Test Shop"
    )
    print(f'Created payment request: {payment.txn_code} for ${payment.amount}')
    
    # Login as payer
    c.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
    
    # Make payment
    start = time.time()
    rv = c.post(f'/pay?q={payment.txn_code}', data={
        'payment_method': 'balance'
    }, follow_redirects=False)
    elapsed = time.time() - start
    print(f'Payment flow took {elapsed:.6f}s, status: {rv.status_code}')