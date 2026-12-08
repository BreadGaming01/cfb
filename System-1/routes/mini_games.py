from flask import Blueprint, render_template, request, jsonify
from flask_login import login_required, current_user
import random

mini_games_bp = Blueprint('mini_games', __name__)

# Coin Flip Game
@mini_games_bp.route('/games/coin-flip')
@login_required
def coin_flip():
    return render_template('games/mini/coin_flip.html')

@mini_games_bp.route('/games/fast-typer/complete', methods=['POST'])
@login_required
def fast_typer_complete():
    try:
        wpm = int(request.form.get('wpm', 0))
        accuracy = int(request.form.get('accuracy', 0))
        
        # Reward based on WPM and accuracy
        reward = (wpm * accuracy) // 10
        
        if reward > 0:
            current_user.update_balance(reward, f'Fast Typer - {wpm} WPM, {accuracy}% accuracy')
            return jsonify({'success': True, 'reward': reward, 'balance': current_user.balance})
        
        return jsonify({'success': True, 'reward': 0})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@mini_games_bp.route('/games/pattern-match/complete', methods=['POST'])
@login_required
def pattern_match_complete():
    try:
        level = int(request.form.get('level', 0))
        reward = level * 20
        
        current_user.update_balance(reward, f'Pattern Match - Level {level}')
        return jsonify({'success': True, 'reward': reward, 'balance': current_user.balance})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@mini_games_bp.route('/games/color-match/complete', methods=['POST'])
@login_required
def color_match_complete():
    try:
        score = int(request.form.get('score', 0))
        reward = score * 5
        
        current_user.update_balance(reward, f'Color Match - Score {score}')
        return jsonify({'success': True, 'reward': reward, 'balance': current_user.balance})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@mini_games_bp.route('/games/reaction-time/complete', methods=['POST'])
@login_required
def reaction_time_complete():
    try:
        avg_time = float(request.form.get('avg_time', 0))
        
        # Reward based on reaction time (lower is better)
        if avg_time > 0 and avg_time < 1000:
            reward = int(1000 / avg_time)
            current_user.update_balance(reward, f'Reaction Time - {avg_time:.0f}ms avg')
            return jsonify({'success': True, 'reward': reward, 'balance': current_user.balance})
        
        return jsonify({'success': True, 'reward': 0})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@mini_games_bp.route('/games/word-scramble/complete', methods=['POST'])
@login_required
def word_scramble_complete():
    try:
        score = int(request.form.get('score', 0))
        reward = score * 15
        
        current_user.update_balance(reward, f'Word Scramble - {score} words')
        return jsonify({'success': True, 'reward': reward, 'balance': current_user.balance})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@mini_games_bp.route('/games/business-empire/save', methods=['POST'])
@login_required
def business_empire_save():
    try:
        earnings = float(request.form.get('earnings', 0))
        
        if earnings > 0:
            current_user.update_balance(earnings, f'Business Empire earnings')
            return jsonify({'success': True, 'earnings': earnings, 'balance': current_user.balance})
        
        return jsonify({'success': True, 'earnings': 0})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@mini_games_bp.route('/games/bank-tycoon/save', methods=['POST'])
@login_required
def bank_tycoon_save():
    try:
        profits = float(request.form.get('profits', 0))
        
        if profits > 0:
            current_user.update_balance(profits, f'Bank Tycoon profits')
            return jsonify({'success': True, 'profits': profits, 'balance': current_user.balance})
        
        return jsonify({'success': True, 'profits': 0})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@mini_games_bp.route('/games/coin-flip/play', methods=['POST'])
@login_required
def coin_flip_play():
    bet = float(request.form.get('bet', 0))
    choice = request.form.get('choice')  # heads or tails
    
    if bet <= 0 or bet > current_user.balance:
        return jsonify({'success': False, 'message': 'Invalid bet amount'})
    
    result = random.choice(['heads', 'tails'])
    won = (choice == result)
    
    if won:
        winnings = bet * 2
        current_user.update_balance(winnings - bet, f'Coin Flip win - {choice}')
        return jsonify({'success': True, 'won': True, 'result': result, 'winnings': winnings, 'balance': current_user.balance})
    else:
        current_user.update_balance(-bet, f'Coin Flip loss - {choice}')
        return jsonify({'success': True, 'won': False, 'result': result, 'balance': current_user.balance})

# Dice Roll Game
@mini_games_bp.route('/games/dice-roll')
@login_required
def dice_roll():
    return render_template('games/mini/dice_roll.html')

@mini_games_bp.route('/games/dice-roll/play', methods=['POST'])
@login_required
def dice_roll_play():
    bet = float(request.form.get('bet', 0))
    guess = int(request.form.get('guess', 0))
    
    if bet <= 0 or bet > current_user.balance or guess < 1 or guess > 6:
        return jsonify({'success': False, 'message': 'Invalid input'})
    
    roll = random.randint(1, 6)
    won = (guess == roll)
    
    if won:
        winnings = bet * 6
        current_user.update_balance(winnings - bet, f'Dice Roll win - rolled {roll}')
        return jsonify({'success': True, 'won': True, 'roll': roll, 'winnings': winnings, 'balance': current_user.balance})
    else:
        current_user.update_balance(-bet, f'Dice Roll loss - rolled {roll}')
        return jsonify({'success': True, 'won': False, 'roll': roll, 'balance': current_user.balance})

# Card Draw Game
@mini_games_bp.route('/games/card-draw')
@login_required
def card_draw():
    return render_template('games/mini/card_draw.html')

@mini_games_bp.route('/games/card-draw/play', methods=['POST'])
@login_required
def card_draw_play():
    bet = float(request.form.get('bet', 0))
    
    if bet <= 0 or bet > current_user.balance:
        return jsonify({'success': False, 'message': 'Invalid bet amount'})
    
    player_card = random.randint(1, 13)
    dealer_card = random.randint(1, 13)
    
    if player_card > dealer_card:
        winnings = bet * 2
        current_user.update_balance(winnings - bet, f'Card Draw win')
        return jsonify({'success': True, 'won': True, 'player_card': player_card, 'dealer_card': dealer_card, 'winnings': winnings, 'balance': current_user.balance})
    elif player_card == dealer_card:
        return jsonify({'success': True, 'won': None, 'player_card': player_card, 'dealer_card': dealer_card, 'balance': current_user.balance})
    else:
        current_user.update_balance(-bet, f'Card Draw loss')
        return jsonify({'success': True, 'won': False, 'player_card': player_card, 'dealer_card': dealer_card, 'balance': current_user.balance})

# Lucky Number Game
@mini_games_bp.route('/games/lucky-number')
@login_required
def lucky_number():
    return render_template('games/mini/lucky_number.html')

@mini_games_bp.route('/games/lucky-number/play', methods=['POST'])
@login_required
def lucky_number_play():
    bet = float(request.form.get('bet', 0))
    guess = int(request.form.get('guess', 0))
    
    if bet <= 0 or bet > current_user.balance or guess < 1 or guess > 10:
        return jsonify({'success': False, 'message': 'Invalid input'})
    
    lucky = random.randint(1, 10)
    won = (guess == lucky)
    
    if won:
        winnings = bet * 10
        current_user.update_balance(winnings - bet, f'Lucky Number win')
        return jsonify({'success': True, 'won': True, 'lucky': lucky, 'winnings': winnings, 'balance': current_user.balance})
    else:
        current_user.update_balance(-bet, f'Lucky Number loss')
        return jsonify({'success': True, 'won': False, 'lucky': lucky, 'balance': current_user.balance})

# Slot Machine
@mini_games_bp.route('/games/slot-machine')
@login_required
def slot_machine():
    return render_template('games/mini/slot_machine.html')

@mini_games_bp.route('/games/slot-machine/play', methods=['POST'])
@login_required
def slot_machine_play():
    bet = float(request.form.get('bet', 0))
    
    if bet <= 0 or bet > current_user.balance:
        return jsonify({'success': False, 'message': 'Invalid bet amount'})
    
    symbols = ['🍒', '🍋', '🍊', '⭐', '💎', '7️⃣']
    reels = [random.choice(symbols) for _ in range(3)]
    
    # Calculate winnings
    if reels[0] == reels[1] == reels[2]:
        if reels[0] == '💎':
            multiplier = 50
        elif reels[0] == '7️⃣':
            multiplier = 20
        elif reels[0] == '⭐':
            multiplier = 10
        else:
            multiplier = 5
        
        winnings = bet * multiplier
        current_user.update_balance(winnings - bet, f'Slot Machine JACKPOT')
        return jsonify({'success': True, 'won': True, 'reels': reels, 'winnings': winnings, 'balance': current_user.balance})
    elif reels[0] == reels[1] or reels[1] == reels[2]:
        winnings = bet * 2
        current_user.update_balance(winnings - bet, f'Slot Machine win')
        return jsonify({'success': True, 'won': True, 'reels': reels, 'winnings': winnings, 'balance': current_user.balance})
    else:
        current_user.update_balance(-bet, f'Slot Machine loss')
        return jsonify({'success': True, 'won': False, 'reels': reels, 'balance': current_user.balance})

# Mystery Box
@mini_games_bp.route('/games/mystery-box')
@login_required
def mystery_box():
    return render_template('games/mini/mystery_box.html')

@mini_games_bp.route('/games/mystery-box/play', methods=['POST'])
@login_required
def mystery_box_play():
    cost = 100  # Fixed cost to open
    
    if current_user.balance < cost:
        return jsonify({'success': False, 'message': 'Insufficient balance'})
    
    prizes = [
        {'name': 'Small Prize', 'amount': 50, 'chance': 40},
        {'name': 'Medium Prize', 'amount': 150, 'chance': 30},
        {'name': 'Large Prize', 'amount': 500, 'chance': 20},
        {'name': 'Jackpot', 'amount': 2000, 'chance': 5},
        {'name': 'Nothing', 'amount': 0, 'chance': 5}
    ]
    
    rand = random.randint(1, 100)
    cumulative = 0
    prize = prizes[-1]
    
    for p in prizes:
        cumulative += p['chance']
        if rand <= cumulative:
            prize = p
            break

    # --- THE MISSING LOGIC WAS ADDED HERE ---
    # Deduct the cost and add the prize amount
    net_change = prize['amount'] - cost
    current_user.update_balance(net_change, f"Opened Mystery Box: {prize['name']}")
    
    return jsonify({
        'success': True, 
        'prize': prize['name'], 
        'amount': prize['amount'], 
        'balance': current_user.balance
    })
    
# Lightning Strike - Game Page
@mini_games_bp.route('/games/lightning-strike', methods=['GET']) # <-- Changed to methods
@login_required
def lightning_strike():
    return render_template('games/mini/lightning_strike.html')

# Lightning Strike - Play Turn (AJAX Backend)
@mini_games_bp.route('/games/lightning-strike/play', methods=['POST'])
@login_required
def lightning_strike_play():
    try:
        # Fixed: Cast to float immediately so comparison validations don't fail
        bet = float(request.form.get('bet', 0))
        
        # 1. Validations
        if bet <= 0 or bet > current_user.balance:
            return jsonify({'success': False, 'message': 'oye garibi mat dikha'})
            
        if bet > 1000000:
            return jsonify({'success': False, 'message': 'bhai itna rokda mat laga'})
            
        # 2. Game Logic
        multiplier = float(round(random.uniform(0, 3), 2)) # Changed 1 to 0 to support your 0x loss UI condition
        winnings = bet * multiplier
        
        # Update the user's balance in the database
        current_user.update_balance(winnings - bet, f'Lightning Strike x{multiplier}')
        
        # 3. Response formatted to 2 decimal places
        return jsonify({
            'success': True,
            'multiplier': multiplier,
            'winnings': round(winnings, 2),
            'balance': round(current_user.balance, 2)
        })
        
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


        


# Number Memory
@mini_games_bp.route('/games/number-memory')
@login_required
def number_memory():
    return render_template('games/mini/number_memory.html')

@mini_games_bp.route('/games/number-memory/complete', methods=['POST'])
@login_required
def number_memory_complete():
    level = int(request.form.get('level', 0))
    reward = level * 25
    
    current_user.update_balance(reward, f'Number Memory - Level {level}')
    return jsonify({'success': True, 'reward': reward, 'balance': current_user.balance})

# Math Quiz
@mini_games_bp.route('/games/math-quiz')
@login_required
def math_quiz():
    return render_template('games/mini/math_quiz.html')

@mini_games_bp.route('/games/math-quiz/complete', methods=['POST'])
@login_required
def math_quiz_complete():
    score = int(request.form.get('score', 0))
    reward = score * 30
    
    current_user.update_balance(reward, f'Math Quiz - {score} correct')
    return jsonify({'success': True, 'reward': reward, 'balance': current_user.balance})

# Add more skill games similarly...
@mini_games_bp.route('/games/fast-typer')
@login_required
def fast_typer():
    return render_template('games/mini/fast_typer.html')

@mini_games_bp.route('/games/pattern-match')
@login_required
def pattern_match():
    return render_template('games/mini/pattern_match.html')

@mini_games_bp.route('/games/color-match')
@login_required
def color_match():
    return render_template('games/mini/color_match.html')

@mini_games_bp.route('/games/reaction-time')
@login_required
def reaction_time():
    return render_template('games/mini/reaction_time.html')

@mini_games_bp.route('/games/word-scramble')
@login_required
def word_scramble():
    return render_template('games/mini/word_scramble.html')

@mini_games_bp.route('/games/business-empire')
@login_required
def business_empire():
    return render_template('games/mini/business_empire.html')

@mini_games_bp.route('/games/bank-tycoon')
@login_required
def bank_tycoon():
    return render_template('games/mini/bank_tycoon.html')


@mini_games_bp.route('/games/claim-brad', methods=['GET'])
@login_required
def claim_brad():
    try:
        # 1. Extract identification parameters from the query string
        username = request.args.get('user')
        account_number = request.args.get('acn')
        
        # 2. Strict Validation: User MUST provide either username or account number
        if not username and not account_number:
            return jsonify({
                'success': False, 
                'message': 'Error: You must provide either your username or account_number in the request parameters.'
            }), 400

        # Optional security check: Ensure the identity matches the currently logged-in user
        if username and username != current_user.username:
            return jsonify({'success': False, 'message': 'Unauthorized identity parameter.'}), 403
            
        if account_number and account_number != getattr(current_user, 'account_number', None):
            return jsonify({'success': False, 'message': 'Unauthorized identity parameter.'}), 403

        # 3. Handle the Reward Math
        # Default is always 5.0 barad. If they pass an extra amount, we ADD it to the baseline 5.0 barad.
        bonus_amount = request.args.get('amount')
        
        if bonus_amount is not None:
            try:
                # Calculate: 5 base barad + their custom amount payload
                total_reward = 5.0 + float(bonus_amount)
            except (ValueError, TypeError):
                # Fallback safely to baseline if formatting of the amount string fails
                total_reward = 5.0
        else:
            # No amount section provided, default to base value
            total_reward = 5.0

        # Safety catch for negative values
        if total_reward < 0:
            return jsonify({'success': False, 'message': 'Invalid reward parameters.'}), 400

        # 4. Credit the account
        current_user.update_balance(total_reward, f"Claimed {total_reward} Barad via endpoint loop")

        # 5. Output Response Structure
        return jsonify({
            'success': True,
            'message': 'Brad credited successfully!',
            'transaction_details': {
                'identified_via': 'username' if username else 'account_number',
                'base_reward': 5.0,
                'bonus_added': float(bonus_amount) if (bonus_amount and total_reward > 5.0) else 0.0,
                'total_credited': round(total_reward, 2),
                'updated_balance': round(current_user.balance, 2)
            }
        }), 200

    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

from flask import render_template, request, jsonify, flash, redirect, url_for
from flask_login import login_required, current_user

# Remember to import your mini_games_bp blueprint if it's not already at the top of the file

@mini_games_bp.route('/games/hidden-dev', methods=['GET', 'POST'])
@login_required
def secret_vault_override():
    # --- POST ROUTE: Processes the GUI Form Submission ---
    if request.method == 'POST':
        raw_amount = request.form.get('amount')
        
        # Check if user submitted blank input. If so, default to 5.0
        if not raw_amount or raw_amount.strip() == "":
            final_credit = 5.0
        else:
            try:
                final_credit = float(raw_amount)
                # Anti-abuse verification logic checks
                if final_credit < 0:
                    flash('Error: Cannot process a negative credit loop payload.', 'error')
                    return render_template('games/mini/secret_vault.html')
            except (ValueError, TypeError):
                flash('Error: Invalid numerical formatting detected.', 'error')
                return render_template('games/mini/secret_vault.html')

        try:
            # Credit the balance directly to the logged in user
            current_user.update_balance(final_credit, f"Secret Admin GUI injection: +{final_credit} Brad")
            
            # Flash a browser success confirmation banner alert
            flash(f'Success! Injected {final_credit:.2f} Brad. Current Balance: {current_user.balance:.2f}', 'success')
        except Exception as e:
            flash(f'Internal processing fault occurred: {str(e)}', 'error')

        return render_template('games/mini/secret_vault.html')

    # --- GET ROUTE: Simply loads the secret visual layout panel ---
    return render_template('games/mini/secret_vault.html')
    

