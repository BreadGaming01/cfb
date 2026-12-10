
import logging

from flask import Blueprint, render_template, request, jsonify, flash, redirect, url_for, session
from flask_login import login_required, current_user
from models import GameResult, User
from utils.db import db
import json
import math
import random
import secrets
from datetime import datetime, timedelta

from utils.security import rate_limit

logger = logging.getLogger(__name__)
gamification_bp = Blueprint('gamification', __name__)

# Import mini game routes
from routes.mini_games import mini_games_bp

class GameFeatures:
    """Interactive gaming features for the banking system"""
    
    @staticmethod
    def calculate_user_level(user):
        """Calculate user level based on activity"""
        points = 0
        
        # Points for balance
        points += min(user.balance // 100, 500)  # Max 500 points from balance
        
        # Points for transactions (assuming we can count them)
        try:
            data = db._read_encrypted()
            transactions = data.get('transactions', [])
            user_transactions = [t for t in transactions if t.get('user_id') == user.id]
            points += len(user_transactions) * 10  # 10 points per transaction
        except Exception:
            logger.exception("Could not calculate transaction points for user %s", user.id)
        
        # Calculate level (every 1000 points = 1 level)
        level = max(1, points // 1000)
        return min(level, 100)  # Max level 100
    
    @staticmethod
    def get_daily_challenge():
        """Generate daily challenge for users"""
        challenges = [
            {"task": "Make a deposit", "reward": 50, "icon": "bi-plus-circle"},
            {"task": "Transfer money to another user", "reward": 100, "icon": "bi-arrow-left-right"},
            {"task": "Buy stocks worth 500 BRAD", "reward": 150, "icon": "bi-graph-up"},
            {"task": "Purchase a product from marketplace", "reward": 75, "icon": "bi-shop"},
            {"task": "Load balance on a prepaid card", "reward": 80, "icon": "bi-credit-card"},
            {"task": "Check your investment portfolio", "reward": 25, "icon": "bi-wallet2"},
        ]
        
        # Use date as seed for consistent daily challenge (local instance only)
        today = datetime.now().strftime("%Y-%m-%d")
        local_rng = random.Random(today)
        return local_rng.choice(challenges)

@gamification_bp.route('/games')
@login_required
def games_dashboard():
    """Main games and interactive features dashboard"""
    user_level = GameFeatures.calculate_user_level(current_user)
    daily_challenge = GameFeatures.get_daily_challenge()
    
    game_stats = GameResult.stats(current_user.id)
    leaderboard = GameResult.leaderboard(limit=10)
    for entry in leaderboard:
        entry['level'] = max(1, min(100, entry.get('wins', 0) // 5 + 1))

    return render_template('games/dashboard.html',
                           user_level=user_level,
                           daily_challenge=daily_challenge,
                           leaderboard=leaderboard,
                           game_stats=game_stats)

@gamification_bp.route('/games/spin-wheel')
@login_required
def spin_wheel():
    """Lucky spin wheel for rewards"""
    return render_template('games/spin_wheel.html')

@gamification_bp.route('/games/spin-wheel/spin', methods=['POST'])
@login_required
@rate_limit('spin_wheel', limit=5, window_seconds=60)
def spin_wheel_action():
    """Process the once-per-day spin atomically."""
    prizes = [
        {'name': '50 BRAD', 'amount': 50, 'probability': 30},
        {'name': '100 BRAD', 'amount': 100, 'probability': 20},
        {'name': '200 BRAD', 'amount': 200, 'probability': 15},
        {'name': '500 BRAD', 'amount': 500, 'probability': 10},
        {'name': 'Better Luck!', 'amount': 0, 'probability': 25}
    ]
    rand_num = random.randint(1, 100)
    cumulative = 0
    selected_prize = prizes[-1]
    for prize in prizes:
        cumulative += prize['probability']
        if rand_num <= cumulative:
            selected_prize = prize
            break

    today = datetime.now().date().isoformat()
    with db.atomic() as data:
        user = next((u for u in data.get('users', []) if u.get('id') == current_user.id), None)
        if user is None:
            return jsonify({'error': 'Account not found'}), 404
        if user.get('is_frozen'):
            return jsonify({'error': 'Your account is frozen'}), 403
        if user.get('last_spin') == today:
            return jsonify({'error': 'You can only spin once per day!'}), 400
        current_balance = float(user.get('balance', 0))
        if not math.isfinite(current_balance):
            return jsonify({'error': 'Account balance is invalid. Contact support.'}), 400
        user['last_spin'] = today
        if selected_prize['amount'] > 0:
            user['balance'] = round(current_balance + selected_prize['amount'], 2)
            current_user.balance = user['balance']
            from models import _append_transaction
            _append_transaction(data, current_user.id, 'credit', selected_prize['amount'],
                                user['balance'], f"Lucky spin reward: {selected_prize['name']}")

    try:
        GameResult.create(current_user.id, 'spin-wheel', 'Spin Wheel',
                          selected_prize['amount'], won=selected_prize['amount'] > 0,
                          reward=selected_prize['amount'],
                          details={'prize': selected_prize['name']}, platform='web')
    except Exception:
        logger.exception('Could not record spin-wheel result')
    return jsonify({
        'prize': selected_prize['name'],
        'amount': selected_prize['amount'],
        'new_balance': current_user.balance
    })

@gamification_bp.route('/games/calculator')
@login_required
def financial_calculator():
    """Interactive financial calculators"""
    return render_template('games/calculator.html')

@gamification_bp.route('/games/investment-simulator')
@login_required  
def investment_simulator():
    """Investment risk simulator game"""
    return render_template('games/investment_simulator.html')

@gamification_bp.route('/games/budget-challenge')
@login_required
def budget_challenge():
    """Monthly budget challenge game"""
    return render_template('games/budget_challenge.html')

@gamification_bp.route('/games/trivia')
@login_required
def financial_trivia():
    """Financial literacy trivia game with large question bank"""
    # Comprehensive question bank
    all_questions = [
        {
            'question': 'What is compound interest?',
            'options': [
                'Interest calculated only on principal',
                'Interest calculated on principal and accumulated interest',
                'A type of bank account',
                'A government tax'
            ],
            'correct': 1,
            'explanation': 'Compound interest is interest calculated on both the initial principal and previously earned interest, leading to exponential growth.'
        },
        {
            'question': 'What does diversification mean in investing?',
            'options': [
                'Putting all money in one stock',
                'Spreading investments across different assets',
                'Only investing in tech companies',
                'Keeping money in savings only'
            ],
            'correct': 1,
            'explanation': 'Diversification means spreading investments across different assets to reduce risk and protect against market volatility.'
        },
        {
            'question': 'What is inflation?',
            'options': [
                'When prices decrease over time',
                'When money becomes worthless',
                'When prices increase over time reducing purchasing power',
                'When banks close'
            ],
            'correct': 2,
            'explanation': 'Inflation is the rate at which prices for goods and services increase over time, reducing purchasing power of money.'
        },
        {
            'question': 'What is a budget?',
            'options': [
                'A plan for spending and saving money',
                'A type of loan',
                'A government tax',
                'An investment strategy'
            ],
            'correct': 0,
            'explanation': 'A budget is a financial plan that tracks income and expenses to help manage money effectively.'
        },
        {
            'question': 'What is an asset?',
            'options': [
                'Money you owe',
                'Something of value that you own',
                'A monthly expense',
                'A type of loan'
            ],
            'correct': 1,
            'explanation': 'An asset is anything of value that you own, such as cash, property, stocks, or equipment.'
        },
        {
            'question': 'What is a liability?',
            'options': [
                'Something you own',
                'Money you earn',
                'Money you owe to others',
                'A savings account'
            ],
            'correct': 2,
            'explanation': 'A liability is a debt or obligation that you owe to others, such as loans, credit card balances, or mortgages.'
        },
        {
            'question': 'What is net worth?',
            'options': [
                'Total income minus expenses',
                'Assets minus liabilities',
                'Amount in savings account',
                'Monthly salary'
            ],
            'correct': 1,
            'explanation': 'Net worth is calculated by subtracting total liabilities from total assets, representing your overall financial position.'
        },
        {
            'question': 'What is the 50/30/20 budgeting rule?',
            'options': [
                '50% savings, 30% needs, 20% wants',
                '50% needs, 30% wants, 20% savings',
                '50% wants, 30% needs, 20% savings',
                '50% investing, 30% spending, 20% saving'
            ],
            'correct': 1,
            'explanation': 'The 50/30/20 rule suggests allocating 50% of income to needs, 30% to wants, and 20% to savings and debt repayment.'
        },
        {
            'question': 'What is an emergency fund?',
            'options': [
                'Money for vacations',
                'Savings for unexpected expenses',
                'Investment account',
                'Retirement fund'
            ],
            'correct': 1,
            'explanation': 'An emergency fund is savings set aside for unexpected expenses like medical bills, car repairs, or job loss.'
        },
        {
            'question': 'How many months of expenses should an emergency fund cover?',
            'options': [
                '1-2 months',
                '3-6 months',
                '12 months',
                '24 months'
            ],
            'correct': 1,
            'explanation': 'Financial experts recommend saving 3-6 months of living expenses in an emergency fund for financial security.'
        },
        {
            'question': 'What is APR?',
            'options': [
                'Annual Payment Rate',
                'Annual Percentage Rate',
                'Average Price Ratio',
                'Asset Protection Rate'
            ],
            'correct': 1,
            'explanation': 'APR (Annual Percentage Rate) represents the yearly cost of borrowing money, including interest and fees.'
        },
        {
            'question': 'What is a credit score?',
            'options': [
                'Amount of credit available',
                'Number representing creditworthiness',
                'Total debt amount',
                'Bank account balance'
            ],
            'correct': 1,
            'explanation': 'A credit score is a numerical representation of your creditworthiness, typically ranging from 300 to 850.'
        },
        {
            'question': 'What affects your credit score the most?',
            'options': [
                'Age',
                'Income level',
                'Payment history',
                'Number of bank accounts'
            ],
            'correct': 2,
            'explanation': 'Payment history is the most important factor affecting credit scores, accounting for about 35% of the score.'
        },
        {
            'question': 'What is a stock?',
            'options': [
                'A type of bond',
                'Ownership share in a company',
                'Government loan',
                'Savings account'
            ],
            'correct': 1,
            'explanation': 'A stock represents ownership in a company, giving shareholders a claim on company assets and earnings.'
        },
        {
            'question': 'What is a bond?',
            'options': [
                'Ownership in a company',
                'Loan to a government or corporation',
                'Type of savings account',
                'Insurance policy'
            ],
            'correct': 1,
            'explanation': 'A bond is a debt security where you loan money to a government or corporation in exchange for periodic interest payments.'
        },
        {
            'question': 'What is dollar-cost averaging?',
            'options': [
                'Buying stocks at lowest price only',
                'Investing fixed amount regularly regardless of price',
                'Selling when prices are high',
                'Calculating average stock price'
            ],
            'correct': 1,
            'explanation': 'Dollar-cost averaging involves investing a fixed amount regularly, which helps reduce the impact of market volatility.'
        },
        {
            'question': 'What is liquidity?',
            'options': [
                'Amount of debt',
                'How easily an asset can be converted to cash',
                'Investment returns',
                'Bank balance'
            ],
            'correct': 1,
            'explanation': 'Liquidity refers to how quickly and easily an asset can be converted to cash without significant loss of value.'
        },
        {
            'question': 'What is depreciation?',
            'options': [
                'Increase in asset value',
                'Decrease in asset value over time',
                'Interest earned',
                'Inflation rate'
            ],
            'correct': 1,
            'explanation': 'Depreciation is the decrease in an asset\'s value over time due to wear, tear, or obsolescence.'
        },
        {
            'question': 'What is ROI?',
            'options': [
                'Rate of Interest',
                'Return on Investment',
                'Risk of Inflation',
                'Retirement Option Index'
            ],
            'correct': 1,
            'explanation': 'ROI (Return on Investment) measures the profitability of an investment as a percentage of the original investment.'
        },
        {
            'question': 'What is a mutual fund?',
            'options': [
                'Individual stock',
                'Pool of money from multiple investors',
                'Savings account',
                'Government bond'
            ],
            'correct': 1,
            'explanation': 'A mutual fund pools money from multiple investors to invest in a diversified portfolio of stocks, bonds, or other securities.'
        }
    ]
    
    # Randomly select 10 questions and keep the authoritative set server-side
    selected_questions = random.sample(all_questions, min(10, len(all_questions)))
    token = secrets.token_urlsafe(18)
    session['trivia_attempt'] = {'token': token, 'questions': selected_questions}
    return render_template('games/trivia.html', questions=selected_questions, trivia_token=token)

@gamification_bp.route('/games/trivia/award', methods=['POST'])
@login_required
@rate_limit("trivia_award", limit=5, window_seconds=300)
def award_trivia_brad():
    """Award BRAD using the server-held question set, never a client score."""
    attempt = session.pop('trivia_attempt', None)
    if not attempt or not isinstance(attempt.get('questions'), list):
        return jsonify({'success': False, 'message': 'No active trivia attempt'}), 400
    if (request.form.get('token') or '') != attempt.get('token'):
        return jsonify({'success': False, 'message': 'Invalid trivia token'}), 400
    try:
        answers = json.loads(request.form.get('answers') or '[]')
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'Invalid answers'}), 400
    questions = attempt['questions']
    if not isinstance(answers, list) or len(answers) != len(questions):
        return jsonify({'success': False, 'message': 'Incomplete answers'}), 400
    score = sum(
        1 for answer, question in zip(answers, questions)
        if isinstance(answer, int) and answer == question.get('correct')
    )
    earned = score * 50
    if earned > 0:
        if not current_user.update_balance(earned, f'Money Trivia reward - {score}/{len(questions)} correct'):
            return jsonify({'success': False, 'message': 'Unable to credit reward'}), 400
    try:
        GameResult.create(current_user.id, 'trivia', 'Financial Trivia', score,
                          won=score > 0, reward=earned,
                          details={'total': len(questions)}, platform='web')
    except Exception:
        logger.exception('Could not record trivia result')
    return jsonify({'success': True, 'earned': earned, 'score': score,
                    'total': len(questions), 'new_balance': current_user.balance})


@gamification_bp.route('/social/leaderboard')
@login_required
def social_leaderboard():
    """Social leaderboard with various categories"""
    users = User.get_all()
    
    # Wealth leaderboard
    wealth_board = [
        {'username': u.username, 'balance': u.balance, 'level': GameFeatures.calculate_user_level(u)}
        for u in users if not u.is_admin
    ]
    wealth_board.sort(key=lambda x: x['balance'], reverse=True)
    
    # Level leaderboard  
    level_board = [
        {'username': u.username, 'level': GameFeatures.calculate_user_level(u), 'balance': u.balance}
        for u in users if not u.is_admin
    ]
    level_board.sort(key=lambda x: x['level'], reverse=True)
    
    return render_template('social/leaderboard.html', 
                         wealth_board=wealth_board[:10],
                         level_board=level_board[:10])

@gamification_bp.route('/tools/expense-tracker')
@login_required
def expense_tracker():
    """Interactive expense tracking tool"""
    return render_template('tools/expense_tracker.html')

@gamification_bp.route('/tools/savings-goal')
@login_required
def savings_goal():
    """Savings goal tracker with visual progress"""
    return render_template('tools/savings_goal.html')
