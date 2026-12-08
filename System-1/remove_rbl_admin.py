from utils.db import SecureJSONDB

def remove_rbl_admin():
    """Remove admin status from Reserve Bank of Lania"""
    db = SecureJSONDB()
    data = db._read_encrypted()
    users = data.get('users', [])
    
    for user in users:
        # Find Reserve Bank of Lania by both ID and username
        if user.get('id') == 5 or user.get('username') == 'Reserve Bank of Lania':
            # Remove admin status if currently an admin
            if user.get('is_admin', False):
                user['is_admin'] = False
                db._write_encrypted(data)
                print('Admin status removed from Reserve Bank of Lania')
                return True
            else:
                print('Reserve Bank of Lania is not an admin')
                return False
    
    print('Reserve Bank of Lania account not found')
    return False


if __name__ == "__main__":
    remove_rbl_admin()