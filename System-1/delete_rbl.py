from utils.db import SecureJSONDB

def delete_reserve_bank_of_lania():
    """Delete the Reserve Bank of Lania account from the system"""
    db = SecureJSONDB()
    data = db._read_encrypted()
    users = data.get('users', [])
    
    # Check if the RBL account exists (check for various possible usernames)
    rbl_users = [u for u in users if u.get('id') == 5 or 
                 u.get('username') in ['Reserve Bank of Lania', 'Reserve Bank of Lania '] or
                 'Reserve Bank of Lania' in u.get('username', '')]
    
    if not rbl_users:
        print("Reserve Bank of Lania account not found")
        return False
    
    # Get the RBL user ID for reference
    rbl_user_id = rbl_users[0].get('id')
    rbl_username = rbl_users[0].get('username')
    
    # Remove the RBL user from the users collection
    data['users'] = [u for u in users if u.get('id') != rbl_user_id and 
                     not ('Reserve Bank of Lania' in u.get('username', ''))]
    
    # Clean up related data - transactions involving RBL
    if 'transactions' in data:
        data['transactions'] = [t for t in data.get('transactions', []) 
                               if t.get('user_id') != rbl_user_id]
    
    # Clean up other collections where RBL might be referenced
    for collection in ['products', 'tickets', 'user_tickets', 'vouchers', 
                      'reports', 'stocks', 'user_stocks', 'piggy_banks', 
                      'budgets', 'orders', 'messages']:
        if collection in data:
            # Filter out any items where RBL is referenced
            data[collection] = [item for item in data.get(collection, []) 
                               if item.get('user_id') != rbl_user_id 
                               and item.get('sender_id') != rbl_user_id
                               and item.get('receiver_id') != rbl_user_id
                               and item.get('buyer_id') != rbl_user_id
                               and item.get('seller_id') != rbl_user_id
                               and item.get('created_by') != rbl_user_id
                               and item.get('redeemed_by') != rbl_user_id]
    
    # Save the updated data
    db._write_encrypted(data)
    print(f"Reserve Bank of Lania account (ID: {rbl_user_id}, Username: {rbl_username}) has been deleted")
    return True

if __name__ == "__main__":
    delete_reserve_bank_of_lania()