from cryptography.fernet import Fernet
import json

key = open('data/.key','rb').read().strip()
print('Key is valid Fernet:', len(key) == 44 and key.isalnum() or 'invalid')

raw = open('data/db.json','rb').read()
start = raw.find(b'<<<<<<< LOCAL (Your changes)\n') + len(b'<<<<<<< LOCAL (Your changes)\n')
end = start + raw[start:].find(b'=======')
payload = raw[start:end]
print('payload length:', len(payload))
try:
    dec = Fernet(key).decrypt(payload)
    print('Decrypt succeeded, length:', len(dec))
    data = json.loads(dec)
    print('Database keys:', list(data.keys()))
except Exception as e:
    print('Decrypt failed:', e)