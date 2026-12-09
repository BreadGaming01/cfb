import sys
sys.path.insert(0, '/workspace/System-1')

# Monkey patch _settle_payment to add debug info
import types

original_settle_payment = None

def debug_settle_payment(payment_req, payer_id: int, amount: float, payment_method: str,
                         card_number: str, card_type: str) -> tuple[bool, str]:
    print(f"DEBUG _settle_payment called:")
    print(f"  payment_req id: {payment_req.id}, type: {type(payment_req)}")
    print(f"  payment_req status: {payment_req.status}")
    print(f"  payment_req merchant_user_id: {payment_req.merchant_user_id}")
    print(f"  payer_id: {payer_id}")
    print(f"  amount: {amount}")
    print(f"  payment_method: {payment_method}")
    
    # Recreate the data context to see what's in it
    with db.atomic() as data:
        users = data.get('users', [])
        print(f"  Total users in DB: {len(users)}")
        
        payer = next((u for u in users if u.get('id') == payer_id), None)
        merchant = next((u for u in users if u.get('id') == payment_req.merchant_user_id), None)
        request = next((r for r in data.get('payment_requests', []) if r.get('id') == payment_req.id), None)
        
        print(f"  Found payer: {payer is not None}")
        print(f"  Found merchant: {merchant is not None}")
        print(f"  Found request: {request is not None}")
        
        if request:
            print(f"  Request status: {request.get('status')}")
            print(f"  Request id: {request.get('id')}")
            print(f"  Request payment_req_id: {request.get('payment_req_id') if 'payment_req_id' in request else 'N/A'}")
            
        if payer:
            print(f"  Payer balance: {payer.get('balance', 'N/A')}")
        if merchant:
            print(f"  Merchant balance: {merchant.get('balance', 'N/A')}")
            
        if request and request.get('status') != 'pending':
            print(f"  Request not pending: {request.get('status')}")
            return False, 'This payment request is no longer pending.'
            
        if not payer or not merchant:
            print(f"  Missing user: payer={payer is not None}, merchant={merchant is not None}")
            return False, 'Account not found.'
            
        if payer.get('is_frozen') or merchant.get('is_frozen'):
            print(f"  Frozen accounts: payer.frozen={payer.get('is_frozen')}, merchant.frozen={merchant.get('is_frozen')}")
            return False, 'One of the accounts is frozen.'
            
        if float(payer.get('balance', 0)) < amount and payment_method == 'balance':
            print(f"  Insufficient balance: payer has {payer.get('balance', 0)}, need {amount}")
            return False, 'Insufficient account balance.'
            
        print("  All checks passed, proceeding to update...")
        
        # Original logic continues...
        if payment_method == 'balance':
            payer['balance'] = round(float(payer.get('balance', 0)) - amount, 2)
            _append_transaction(data, payer_id, 'debit', amount, payer['balance'],
                                f'Merchant payment to {merchant.get("username")} (Ref #{request["id"]})')
        elif payment_method == 'prepaid_card':
            card = next((c for c in data.get('prepaid_cards', [])
                         if str(c.get('card_number')) == str(card_number)), None)
            if card is None or card.get('user_id') != payer_id or not card.get('is_active', True):
                return False, 'Invalid prepaid card.'
            if float(card.get('balance', 0)) < amount:
                return False, 'Insufficient card balance.'
            card['balance'] = round(float(card.get('balance', 0)) - amount, 2)
            _append_card_ledger(data, payer_id, card_number, 'prepaid', amount, 'debit',
                                f'Merchant payment to {merchant.get("username")} (Ref #{request["id"]})')
        elif payment_method == 'credit_card':
            card = next((c for c in data.get('credit_cards', [])
                         if str(c.get('card_number')) == str(card_number)), None)
            if card is None or card.get('user_id') != payer_id or not card.get('is_active', True):
                return False, 'Invalid credit card.'
            if float(card.get('available_credit', 0)) < amount:
                return False, 'Insufficient available credit.'
            card['available_credit'] = round(float(card.get('available_credit', 0)) - amount, 2)
            card['outstanding_balance'] = round(float(card.get('outstanding_balance', 0)) + amount, 2)
            _append_card_ledger(data, payer_id, card_number, 'credit', amount, 'debit',
                                f'Merchant payment to {merchant.get("username")} (Ref #{request["id"]})')
        else:
            return False, 'Invalid payment method selected.'

        merchant['balance'] = round(float(merchant.get('balance', 0)) + amount, 2)
        _append_transaction(data, merchant['id'], 'credit', amount, merchant['balance'],
                            f'Payment received from {payer.get("username")} (Ref #{request["id"]})')
        request['status'] = 'paid'
        
        print(f"  Updated request status to: {request['status']}")
        return True, 'Payment completed.'

# Apply monkey patch
import sys
sys.modules['models'] = types.ModuleType('models')
# Actually, let's patch the function in payment_api.py directly by reading and modifying it