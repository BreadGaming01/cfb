from cryptography.fernet import Fernet
import json

key = open('data/.key','rb').read().strip()
raw = open('data/db.json','rb').read()
dec = Fernet(key).decrypt(raw)
data = json.loads(dec)

for k, v in data.items():
    if isinstance(v, list):
        print(f'{k}: {len(v)} records')
    else:
        print(f'{k}: {type(v).__name__}')

# Check payment_requests specifically
prs = data.get('payment_requests', [])
print(f'\nPayment requests: {len(prs)}')
if prs:
    print(f'Sample keys: {list(prs[0].keys())}')

# Check transactions
txs = data.get('transactions', [])
print(f'\nTransactions: {len(txs)}')

# Check users
users = data.get('users', [])
print(f'\nUsers: {len(users)}')
