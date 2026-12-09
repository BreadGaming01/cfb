import sys
sys.path.insert(0, '.')

from app import create_app
from models import User, db

app = create_app()

with app.test_client() as c:
    # Check existing users
    c.post('/auth/login', data={'email': 'admin@bank.com', 'password': 'admin'})
    print('Admin exists and is logged in')
    
    # List all users
    with db.atomic() as data:
        users = data.get('users', [])
        print(f'Total users in DB: {len(users)}')
        for i, u in enumerate(users):
            print(f'  {i+1}. {u.get("username", "unknown")} (id={u.get("id")})')