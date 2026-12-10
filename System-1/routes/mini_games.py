"""Mini games with server-validated rewards and persistent game saves."""

from __future__ import annotations

import json
import math
import random
import time

from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

from utils.db import db
from models import GameResult
from utils.security import admin_required, audit, rate_limit

mini_games_bp = Blueprint("mini_games", __name__)

MAX_BET = 1_000_000
GAME_TYPES = {"business_empire", "bank_tycoon"}


def _form_int(name: str, default: int = 0) -> int:
    try:
        return int(request.form.get(name, default))
    except (TypeError, ValueError):
        return default


def _form_float(name: str, default: float = 0.0) -> float:
    try:
        value = float(request.form.get(name, default))
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def _start_clock(game: str) -> None:
    session.setdefault(f"game_start_{game}", time.time())


def _elapsed(game: str) -> float:
    started = session.get(f"game_start_{game}")
    if not started:
        return 0.0
    return max(0.0, time.time() - float(started))


def _reward(amount: float, description: str) -> dict:
    if amount <= 0:
        return {"success": True, "reward": 0, "balance": current_user.balance}
    if not current_user.update_balance(amount, description):
        return {"success": False, "message": "Could not credit reward"}
    return {"success": True, "reward": round(amount, 2), "balance": current_user.balance}


def _record_game(game: str, score: float, won: bool, reward: float,
                 details: dict = None) -> None:
    try:
        game = (game or "game").replace("_", "-")
        GameResult.create(current_user.id, game, game.replace("-", " ").title(),
                          score, won=won, reward=reward, details=details or {},
                          platform="web")
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Could not save game result for %s", game)


def _bet_response(net_change: float, description: str, payload: dict,
                  game: str = "game") -> dict:
    if not current_user.update_balance(net_change, description):
        return {"success": False, "message": "Insufficient balance"}
    payload.update({"success": True, "balance": current_user.balance})
    won = bool(payload.get("won"))
    _record_game(game, abs(net_change), won, max(0.0, net_change), payload)
    return payload


def _valid_bet(bet: float) -> bool:
    return math.isfinite(bet) and 0 < bet <= MAX_BET and bet <= current_user.balance


@mini_games_bp.route("/games/coin-flip")
@login_required
def coin_flip():
    return render_template("games/mini/coin_flip.html")


@mini_games_bp.route("/games/coin-flip/play", methods=["POST"])
@login_required
@rate_limit("coin_flip", limit=60, window_seconds=60)
def coin_flip_play():
    bet = _form_float("bet")
    choice = request.form.get("choice")
    if not _valid_bet(bet) or choice not in ("heads", "tails"):
        return jsonify({"success": False, "message": "Invalid bet amount"})

    result = random.choice(["heads", "tails"])
    won = choice == result
    net = bet if won else -bet
    return jsonify(_bet_response(net, f"Coin Flip {'win' if won else 'loss'} - {choice}",
                                 {"won": won, "result": result,
                                  "winnings": round(bet * 2, 2) if won else 0}, game="coin-flip"))


@mini_games_bp.route("/games/dice-roll")
@login_required
def dice_roll():
    return render_template("games/mini/dice_roll.html")


@mini_games_bp.route("/games/dice-roll/play", methods=["POST"])
@login_required
@rate_limit("dice_roll", limit=60, window_seconds=60)
def dice_roll_play():
    bet = _form_float("bet")
    guess = _form_int("guess")
    if not _valid_bet(bet) or guess < 1 or guess > 6:
        return jsonify({"success": False, "message": "Invalid input"})

    roll = random.randint(1, 6)
    won = guess == roll
    net = bet * 5 if won else -bet
    return jsonify(_bet_response(net, f"Dice Roll {'win' if won else 'loss'} - rolled {roll}",
                                 {"won": won, "roll": roll,
                                  "winnings": round(bet * 6, 2) if won else 0}, game="dice-roll"))


@mini_games_bp.route("/games/card-draw")
@login_required
def card_draw():
    return render_template("games/mini/card_draw.html")


@mini_games_bp.route("/games/card-draw/play", methods=["POST"])
@login_required
@rate_limit("card_draw", limit=60, window_seconds=60)
def card_draw_play():
    bet = _form_float("bet")
    if not _valid_bet(bet):
        return jsonify({"success": False, "message": "Invalid bet amount"})

    player_card = random.randint(1, 13)
    dealer_card = random.randint(1, 13)
    if player_card > dealer_card:
        return jsonify(_bet_response(bet, "Card Draw win",
                                     {"won": True, "player_card": player_card,
                                      "dealer_card": dealer_card, "winnings": round(bet * 2, 2)}, game="card-draw"))
    if player_card == dealer_card:
        return jsonify({"success": True, "won": None, "player_card": player_card,
                        "dealer_card": dealer_card, "balance": current_user.balance})
    return jsonify(_bet_response(-bet, "Card Draw loss",
                                 {"won": False, "player_card": player_card,
                                  "dealer_card": dealer_card, "winnings": 0}, game="card-draw"))


@mini_games_bp.route("/games/lucky-number")
@login_required
def lucky_number():
    return render_template("games/mini/lucky_number.html")


@mini_games_bp.route("/games/lucky-number/play", methods=["POST"])
@login_required
@rate_limit("lucky_number", limit=60, window_seconds=60)
def lucky_number_play():
    bet = _form_float("bet")
    guess = _form_int("guess")
    if not _valid_bet(bet) or guess < 1 or guess > 10:
        return jsonify({"success": False, "message": "Invalid input"})

    lucky = random.randint(1, 10)
    won = guess == lucky
    net = bet * 9 if won else -bet
    return jsonify(_bet_response(net, f"Lucky Number {'win' if won else 'loss'}",
                                 {"won": won, "lucky": lucky,
                                  "winnings": round(bet * 10, 2) if won else 0}, game="lucky-number"))


@mini_games_bp.route("/games/slot-machine")
@login_required
def slot_machine():
    return render_template("games/mini/slot_machine.html")


@mini_games_bp.route("/games/slot-machine/play", methods=["POST"])
@login_required
@rate_limit("slot_machine", limit=60, window_seconds=60)
def slot_machine_play():
    bet = _form_float("bet")
    if not _valid_bet(bet):
        return jsonify({"success": False, "message": "Invalid bet amount"})

    symbols = ["🍒", "🍋", "🍊", "⭐", "💎", "7️⃣"]
    reels = [random.choice(symbols) for _ in range(3)]

    if reels[0] == reels[1] == reels[2]:
        multiplier = {"💎": 50, "7️⃣": 20, "⭐": 10}.get(reels[0], 5)
        net = bet * (multiplier - 1)
        return jsonify(_bet_response(net, "Slot Machine JACKPOT",
                                     {"won": True, "reels": reels,
                                      "winnings": round(bet * multiplier, 2)}, game="slot-machine"))
    if reels[0] == reels[1] or reels[1] == reels[2]:
        return jsonify(_bet_response(bet, "Slot Machine win",
                                     {"won": True, "reels": reels, "winnings": round(bet * 2, 2)}, game="slot-machine"))
    return jsonify(_bet_response(-bet, "Slot Machine loss",
                                 {"won": False, "reels": reels, "winnings": 0}, game="slot-machine"))


@mini_games_bp.route("/games/mystery-box")
@login_required
def mystery_box():
    return render_template("games/mini/mystery_box.html")


@mini_games_bp.route("/games/mystery-box/play", methods=["POST"])
@login_required
@rate_limit("mystery_box", limit=30, window_seconds=60)
def mystery_box_play():
    cost = 100
    if current_user.balance < cost:
        return jsonify({"success": False, "message": "Insufficient balance"})

    prizes = [
        {"name": "Nothing", "amount": 0, "chance": 50},
        {"name": "Small Prize", "amount": 50, "chance": 25},
        {"name": "Medium Prize", "amount": 100, "chance": 15},
        {"name": "Large Prize", "amount": 200, "chance": 8},
        {"name": "Jackpot", "amount": 500, "chance": 2},
    ]
    roll = random.randint(1, 100)
    cumulative = 0
    prize = prizes[0]
    for candidate in prizes:
        cumulative += candidate["chance"]
        if roll <= cumulative:
            prize = candidate
            break

    net = prize["amount"] - cost
    if not current_user.update_balance(net, f"Opened Mystery Box: {prize['name']}"):
        return jsonify({"success": False, "message": "Could not process the box"})
    _record_game("mystery-box", prize["amount"], prize["amount"] > 0,
                 max(0.0, net), {"prize": prize["name"]})
    return jsonify({"success": True, "prize": prize["name"], "amount": prize["amount"],
                    "balance": current_user.balance})


@mini_games_bp.route("/games/lightning-strike")
@login_required
def lightning_strike():
    return render_template("games/mini/lightning_strike.html")


@mini_games_bp.route("/games/lightning-strike/play", methods=["POST"])
@login_required
@rate_limit("lightning_strike", limit=60, window_seconds=60)
def lightning_strike_play():
    bet = _form_float("bet")
    if not _valid_bet(bet):
        return jsonify({"success": False, "message": "Invalid bet amount"})

    multiplier = random.choices([0, 0.5, 1, 1.5, 2, 3], weights=[40, 25, 20, 10, 4, 1])[0]
    net = round(bet * multiplier - bet, 2)
    if not current_user.update_balance(net, f"Lightning Strike x{multiplier}"):
        return jsonify({"success": False, "message": "Insufficient balance"})
    _record_game("lightning-strike", abs(net), net > 0, max(0.0, net),
                 {"multiplier": multiplier})
    return jsonify({"success": True, "multiplier": multiplier,
                    "winnings": round(bet * multiplier, 2),
                    "balance": round(current_user.balance, 2)})


SKILL_GAME_DAILY_REWARD = 25.0


def _skill_reward(game: str, score: int, min_seconds: float, max_score: int,
                  per_point: float, max_reward: float, description: str) -> dict:
    """Pay a small, server-tracked daily participation reward.

    Client-submitted scores are never used to calculate money. They only decide
    whether the round counts, so a forged score cannot inflate the payout.
    """
    _start_clock(game)
    if _elapsed(game) < min_seconds:
        return {"success": False, "message": "Game finished too quickly to be valid"}
    score = max(0, min(int(score), max_score))
    session.pop(f"game_start_{game}", None)
    if score <= 0:
        _record_game(game.replace("_", "-"), score, False, 0, {"description": description})
        return {"success": True, "reward": 0, "balance": current_user.balance,
                "message": "No reward for a zero score"}

    today = __import__("datetime").datetime.utcnow().date().isoformat()
    game_key = game.replace("_", "-")
    aliases = {game, game_key, game.replace("-", "_")}
    with db.atomic() as data:
        claims = data.setdefault("game_reward_claims", [])
        already = any(c.get("user_id") == current_user.id
                      and c.get("game") in aliases
                      and c.get("date") == today for c in claims)
        if already:
            _record_game(game_key, score, score > 0, 0, {"description": description,
                                                           "daily_reward_claimed": True})
            return {"success": True, "reward": 0, "balance": current_user.balance,
                    "message": "Daily reward already claimed for this game"}
        user = next((u for u in data.get("users", []) if u.get("id") == current_user.id), None)
        if user is None or user.get("is_frozen"):
            return {"success": False, "message": "Account cannot receive rewards"}
        current_balance = float(user.get("balance", 0))
        if not math.isfinite(current_balance):
            return {"success": False, "message": "Account balance is invalid. Contact support."}
        claims.append({"id": max([c.get("id", 0) for c in claims] + [0]) + 1,
                       "user_id": current_user.id, "game": game_key, "date": today,
                       "score": score, "reward": SKILL_GAME_DAILY_REWARD,
                       "created_at": __import__("datetime").datetime.utcnow().isoformat()})
        user["balance"] = round(current_balance + SKILL_GAME_DAILY_REWARD, 2)
        current_user.balance = user["balance"]
        from models import _append_transaction
        _append_transaction(data, current_user.id, "credit", SKILL_GAME_DAILY_REWARD,
                            user["balance"], description)
    _record_game(game_key, score, score > 0, SKILL_GAME_DAILY_REWARD,
                 {"description": description, "daily_limit": True})
    return {"success": True, "reward": SKILL_GAME_DAILY_REWARD,
            "balance": current_user.balance, "daily_limit": True}


@mini_games_bp.route("/games/fast-typer")
@login_required
def fast_typer():
    _start_clock("fast_typer")
    return render_template("games/mini/fast_typer.html")


@mini_games_bp.route("/games/fast-typer/complete", methods=["POST"])
@login_required
@rate_limit("fast_typer", limit=10, window_seconds=300)
def fast_typer_complete():
    wpm = _form_int("wpm")
    accuracy = _form_int("accuracy")
    if wpm < 0 or wpm > 250 or accuracy < 0 or accuracy > 100:
        return jsonify({"success": False, "message": "Invalid score"})
    return jsonify(_skill_reward("fast_typer", (wpm * accuracy) // 10, 10, 2500, 1, 2500,
                                 f"Fast Typer - {wpm} WPM, {accuracy}% accuracy"))


@mini_games_bp.route("/games/pattern-match")
@login_required
def pattern_match():
    _start_clock("pattern_match")
    return render_template("games/mini/pattern_match.html")


@mini_games_bp.route("/games/pattern-match/complete", methods=["POST"])
@login_required
@rate_limit("pattern_match", limit=10, window_seconds=300)
def pattern_match_complete():
    level = _form_int("level")
    if level < 0 or level > 50:
        return jsonify({"success": False, "message": "Invalid level"})
    return jsonify(_skill_reward("pattern_match", level, 3, 50, 20, 1000,
                                 f"Pattern Match - Level {level}"))


@mini_games_bp.route("/games/color-match")
@login_required
def color_match():
    _start_clock("color_match")
    return render_template("games/mini/color_match.html")


@mini_games_bp.route("/games/color-match/complete", methods=["POST"])
@login_required
@rate_limit("color_match", limit=10, window_seconds=300)
def color_match_complete():
    score = _form_int("score")
    if score < 0 or score > 500:
        return jsonify({"success": False, "message": "Invalid score"})
    return jsonify(_skill_reward("color_match", score, 10, 500, 2, 1000,
                                 f"Color Match - Score {score}"))


@mini_games_bp.route("/games/reaction-time")
@login_required
def reaction_time():
    _start_clock("reaction_time")
    return render_template("games/mini/reaction_time.html")


@mini_games_bp.route("/games/reaction-time/complete", methods=["POST"])
@login_required
@rate_limit("reaction_time", limit=10, window_seconds=300)
def reaction_time_complete():
    avg_time = _form_float("avg_time")
    if avg_time < 120 or avg_time > 5000:
        return jsonify({"success": False, "message": "Invalid reaction time"})
    return jsonify(_skill_reward("reaction_time", 1, 2, 1, 0, 0,
                                 f"Reaction Time - {avg_time:.0f}ms avg"))


@mini_games_bp.route("/games/word-scramble")
@login_required
def word_scramble():
    _start_clock("word_scramble")
    return render_template("games/mini/word_scramble.html")


@mini_games_bp.route("/games/word-scramble/complete", methods=["POST"])
@login_required
@rate_limit("word_scramble", limit=10, window_seconds=300)
def word_scramble_complete():
    score = _form_int("score")
    if score < 0 or score > 50:
        return jsonify({"success": False, "message": "Invalid score"})
    return jsonify(_skill_reward("word_scramble", score, 15, 50, 15, 750,
                                 f"Word Scramble - {score} words"))


@mini_games_bp.route("/games/number-memory")
@login_required
def number_memory():
    _start_clock("number_memory")
    return render_template("games/mini/number_memory.html")


@mini_games_bp.route("/games/number-memory/complete", methods=["POST"])
@login_required
@rate_limit("number_memory", limit=10, window_seconds=300)
def number_memory_complete():
    level = _form_int("level")
    if level < 0 or level > 30:
        return jsonify({"success": False, "message": "Invalid level"})
    return jsonify(_skill_reward("number_memory", level, 10, 30, 25, 750,
                                 f"Number Memory - Level {level}"))


@mini_games_bp.route("/games/math-quiz")
@login_required
def math_quiz():
    _start_clock("math_quiz")
    return render_template("games/mini/math_quiz.html")


@mini_games_bp.route("/games/math-quiz/complete", methods=["POST"])
@login_required
@rate_limit("math_quiz", limit=10, window_seconds=300)
def math_quiz_complete():
    score = _form_int("score")
    if score < 0 or score > 50:
        return jsonify({"success": False, "message": "Invalid score"})
    return jsonify(_skill_reward("math_quiz", score, 10, 50, 30, 1500,
                                 f"Math Quiz - {score} correct"))


@mini_games_bp.route("/games/business-empire")
@login_required
def business_empire():
    return render_template("games/mini/business_empire.html")


@mini_games_bp.route("/games/bank-tycoon")
@login_required
def bank_tycoon():
    return render_template("games/mini/bank_tycoon.html")


def _convert_game_earnings(raw_amount: str, label: str, game_type: str) -> dict:
    """Tycoon games keep their own currency; it is never convertible to BRAD."""
    return {"success": False,
            "message": "In-game cash cannot be converted to BRAD. Progress is saved automatically."}


@mini_games_bp.route("/games/business-empire/save", methods=["POST"])
@login_required
@rate_limit("business_empire_save", limit=10, window_seconds=60)
def business_empire_save():
    return jsonify(_convert_game_earnings(request.form.get("earnings"), "Business Empire", "business_empire"))


@mini_games_bp.route("/games/bank-tycoon/save", methods=["POST"])
@login_required
@rate_limit("bank_tycoon_save", limit=10, window_seconds=60)
def bank_tycoon_save():
    return jsonify(_convert_game_earnings(request.form.get("profits"), "Bank Tycoon", "bank_tycoon"))


@mini_games_bp.route("/games/state/<game_type>", methods=["GET", "POST"])
@login_required
def game_state(game_type):
    if game_type not in GAME_TYPES:
        return jsonify({"success": False, "message": "Unknown game"}), 404

    if request.method == "GET":
        save = db.find_one("game_saves", {"user_id": current_user.id, "game_type": game_type})
        resets = db.find_all("game_resets", {"user_id": current_user.id, "game_type": game_type})
        latest_reset = max([r.get("reset_at", "") for r in resets] + [""])
        return jsonify({
            "success": True,
            "state": save.get("data") if save else None,
            "updated_at": save.get("updated_at") if save else None,
            "reset_at": latest_reset or None,
        })

    payload = request.get_json(silent=True) or {}
    state = payload.get("state")
    if not isinstance(state, dict):
        return jsonify({"success": False, "message": "State must be a JSON object"}), 400
    if len(json.dumps(state)) > 200_000:
        return jsonify({"success": False, "message": "State is too large"}), 400

    existing = db.find_one("game_saves", {"user_id": current_user.id, "game_type": game_type})
    now = __import__("datetime").datetime.utcnow().isoformat()
    if existing:
        db.update_one("game_saves", {"id": existing["id"]}, {"data": state, "updated_at": now})
    else:
        db.insert("game_saves", {"user_id": current_user.id, "game_type": game_type,
                                 "data": state, "updated_at": now})
    return jsonify({"success": True, "updated_at": now})


@mini_games_bp.route("/games/claim-brad")
@login_required
@admin_required
def claim_brad():
    """Legacy endpoint kept only as a redirect to the audited admin console."""
    flash("Use the hidden money console to credit accounts.", "info")
    return redirect(url_for("admin.hidden_money"))


@mini_games_bp.route("/games/hidden-dev", methods=["GET", "POST"])
@login_required
@admin_required
def secret_vault_override():
    flash("Use the hidden money console to credit accounts.", "info")
    return redirect(url_for("admin.hidden_money"))
