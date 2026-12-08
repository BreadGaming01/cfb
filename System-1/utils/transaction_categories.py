"""
Transaction categories utility for categorizing transactions and providing
appropriate icons and animations.
"""

from typing import Dict, Tuple

# Transaction categories with their associated icons and colors
TRANSACTION_CATEGORIES = {
    # Income categories
    'salary': {'icon': 'fa-money-bill-wave', 'color': '#28a745', 'animation': 'tada'},
    'deposit': {'icon': 'fa-arrow-down', 'color': '#28a745', 'animation': 'bounceIn'},
    'interest': {'icon': 'fa-percentage', 'color': '#28a745', 'animation': 'fadeIn'},
    'gift': {'icon': 'fa-gift', 'color': '#28a745', 'animation': 'swing'},
    'voucher': {'icon': 'fa-ticket-alt', 'color': '#28a745', 'animation': 'flipInY'},
    
    # Expense categories
    'withdrawal': {'icon': 'fa-arrow-up', 'color': '#dc3545', 'animation': 'bounceOut'},
    'transfer': {'icon': 'fa-exchange-alt', 'color': '#dc3545', 'animation': 'slideInRight'},
    'shopping': {'icon': 'fa-shopping-cart', 'color': '#dc3545', 'animation': 'shake'},
    'food': {'icon': 'fa-utensils', 'color': '#dc3545', 'animation': 'rubberBand'},
    'entertainment': {'icon': 'fa-film', 'color': '#dc3545', 'animation': 'pulse'},
    'travel': {'icon': 'fa-plane', 'color': '#dc3545', 'animation': 'fadeInLeft'},
    'health': {'icon': 'fa-heartbeat', 'color': '#dc3545', 'animation': 'heartBeat'},
    'utilities': {'icon': 'fa-bolt', 'color': '#dc3545', 'animation': 'flash'},
    'education': {'icon': 'fa-graduation-cap', 'color': '#dc3545', 'animation': 'rotateIn'},
    
    # Investment categories
    'stocks': {'icon': 'fa-chart-line', 'color': '#17a2b8', 'animation': 'bounce'},
    'bonds': {'icon': 'fa-file-invoice-dollar', 'color': '#17a2b8', 'animation': 'fadeIn'},
    'mutual_funds': {'icon': 'fa-coins', 'color': '#17a2b8', 'animation': 'wobble'},
    'real_estate': {'icon': 'fa-home', 'color': '#17a2b8', 'animation': 'zoomIn'},
    
    # Default category
    'default': {'icon': 'fa-question-circle', 'color': '#6c757d', 'animation': 'fadeIn'}
}

def categorize_transaction(description: str) -> Tuple[str, Dict]:
    """
    Categorize a transaction based on keywords in the description.
    Returns a tuple of (category_name, category_info)
    
    Args:
        description: The transaction description
        
    Returns:
        A tuple containing the category name and its properties (icon, color, animation)
    """
    description = description.lower() if description else ""
    
    # Check for specific transaction types first
    if any(word in description for word in ['salary', 'paycheck', 'income']):
        return 'salary', TRANSACTION_CATEGORIES['salary']
    
    if any(word in description for word in ['deposit', 'credited']):
        return 'deposit', TRANSACTION_CATEGORIES['deposit']
    
    if 'interest' in description:
        return 'interest', TRANSACTION_CATEGORIES['interest']
    
    if any(word in description for word in ['gift', 'received']):
        return 'gift', TRANSACTION_CATEGORIES['gift']
    
    if 'voucher' in description:
        return 'voucher', TRANSACTION_CATEGORIES['voucher']
    
    if 'withdraw' in description:
        return 'withdrawal', TRANSACTION_CATEGORIES['withdrawal']
    
    if any(word in description for word in ['transfer', 'sent', 'payment']):
        return 'transfer', TRANSACTION_CATEGORIES['transfer']
    
    if any(word in description for word in ['shopping', 'purchase', 'buy', 'bought', 'store']):
        return 'shopping', TRANSACTION_CATEGORIES['shopping']
    
    if any(word in description for word in ['food', 'restaurant', 'grocery', 'meal']):
        return 'food', TRANSACTION_CATEGORIES['food']
    
    if any(word in description for word in ['entertainment', 'movie', 'game', 'music']):
        return 'entertainment', TRANSACTION_CATEGORIES['entertainment']
    
    if any(word in description for word in ['travel', 'flight', 'hotel', 'trip']):
        return 'travel', TRANSACTION_CATEGORIES['travel']
    
    if any(word in description for word in ['health', 'medical', 'doctor', 'pharmacy']):
        return 'health', TRANSACTION_CATEGORIES['health']
    
    if any(word in description for word in ['utilities', 'bill', 'electricity', 'water', 'gas']):
        return 'utilities', TRANSACTION_CATEGORIES['utilities']
    
    if any(word in description for word in ['education', 'school', 'tuition', 'book']):
        return 'education', TRANSACTION_CATEGORIES['education']
    
    if any(word in description for word in ['stock', 'share']):
        return 'stocks', TRANSACTION_CATEGORIES['stocks']
    
    if 'bond' in description:
        return 'bonds', TRANSACTION_CATEGORIES['bonds']
    
    if 'fund' in description:
        return 'mutual_funds', TRANSACTION_CATEGORIES['mutual_funds']
    
    if any(word in description for word in ['property', 'real estate', 'house']):
        return 'real_estate', TRANSACTION_CATEGORIES['real_estate']
    
    # Default category if no match is found
    return 'default', TRANSACTION_CATEGORIES['default']