import sys
sys.path.insert(0, '.')

from app import create_app
from models import User

app = create_app()

with app.test_client() as client:
    # Check if payer user exists
    payer = User.get_by_email('payer@test.com')
    print(f'Payer user: {payer}')
    if payer:
        print(f'Payer ID: {payer.id}')
        print(f'Payer username: {payer.username}')
        
        # Try to verify password
        from werkzeug.security import check_password_hash
        print(f'Password hash: {payer.password_hash[:20]}...')
        
        # Try login
        rv = client.post('/auth/login', data={'email': 'payer@test.com', 'password': 'password123'})
        print(f'Login result: {rv.status_code}')
        print(f'Login location: {rv.headers.get("Location")}')
        
        # Check session
        with client.session_transaction() as sess:
            print(f'Session: {dict(sess)}')
    else:
        print('Payer user does not exist')
        
        # List all users
        from utils.db import SecureJSONDB
        db = SecureJSONDB()
        with db.atomic() as data:
            users = data.get('users', [])
            for u in users:
                print(f'User: {u.get("username")} ({u.get("email")})')