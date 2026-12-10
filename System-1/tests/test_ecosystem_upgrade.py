"""Regression tests for the cross-platform payment, game and developer features."""

import re

from models import APIToken, GameResult, PaymentRequest, User
from models_extra import DebitCard
from utils.db import db
from utils.payment_links import build_upi_uri, classify_payment_payload, parse_upi_uri
from utils.payment_service import issue_nonce

from tests.conftest import login


def _nonce(html: str, name: str = "payment_nonce") -> str:
    return re.search(rf'name="{name}" value="([^"]+)"', html).group(1)


def _create_payment(client, merchant, amount=25, session="order-1"):
    token = APIToken.create(merchant.id, "Store key", "Store")
    login(client, merchant.email)
    response = client.post("/api/pay/initiate", data={
        "token": token.token, "requiredamount": str(amount),
        "session_key": session, "final_url": "https://example.com/paid",
        "description": "Test order",
    })
    assert response.status_code == 200, response.get_json()
    return token, response.get_json()


def test_api_token_is_hashed_and_only_shown_once(client, make_user):
    user = make_user("tokenowner")
    token = APIToken.create(user.id, "Hashed", "Hashed merchant")
    assert token.token.startswith("cfb_live_")
    stored = db.find_one("api_tokens", {"id": token.id})
    assert "token" not in stored
    assert stored["token_hash"] == APIToken.hash_token(token.token)
    loaded = APIToken.get_by_token(token.token)
    assert loaded and loaded.id == token.id
    assert token.masked_token.endswith("…")
    token.revoke()
    assert APIToken.get_by_token(token.token) is None


def test_developer_payment_idempotency_and_verification(client, make_user):
    merchant = make_user("devmerchant")
    token = APIToken.create(merchant.id, "Idem", "Idem merchant")
    login(client, merchant.email)
    payload = {"token": token.token, "requiredamount": "12.50",
               "session_key": "same-order", "final_url": "https://example.com/done",
               "idempotency_key": "idem-1"}
    first = client.post("/api/pay/initiate", data=payload)
    second = client.post("/api/pay/initiate", data=payload)
    assert first.status_code == second.status_code == 200
    assert first.get_json()["txn"] == second.get_json()["txn"]
    assert second.get_json()["idempotent_reuse"] is True
    verified = client.get("/api/pay/verify", query_string={
        "token": token.token, "session_key": "same-order"})
    assert verified.status_code == 200
    assert verified.get_json()["status"] == "pending"
    assert verified.get_json()["amount"] == 12.5


def test_self_payment_is_allowed_without_creating_money(client, make_user):
    merchant = make_user("selfmerchant", balance=100)
    token, payment = _create_payment(client, merchant, 25, "self-order")
    before = User.get_by_id(merchant.id).balance
    response = client.post(
        f"/api/v1/developer/payment-requests/{payment['txn']}/pay",
        json={"source_type": "balance"})
    assert response.status_code == 200, response.get_json()
    after = User.get_by_id(merchant.id).balance
    assert round(before - after, 2) == 0
    assert PaymentRequest.get_by_txn(payment["txn"]).status == "paid"


def test_guest_card_checkout_pays_exactly_once(client, make_user):
    merchant = make_user("guestmerchant", balance=0)
    payer = make_user("guestpayer", balance=500)
    card = DebitCard.create(payer.id, "Guest Payer", pin="1234")
    token, payment = _create_payment(client, merchant, 25, "guest-order")
    client.get("/auth/logout")
    page = client.get(f"/pay?q={payment['txn']}")
    assert page.status_code == 302
    assert "/pay/guest" in page.headers["Location"]
    guest_page = client.get(page.headers["Location"])
    assert guest_page.status_code == 200
    nonce = _nonce(guest_page.get_data(as_text=True))
    result = client.post("/pay/guest", data={
        "q": payment["txn"], "card_type": "debit",
        "card_number": card.card_number, "card_pin": "1234",
        "payment_nonce": nonce,
    })
    assert result.status_code == 302
    assert "status=success" in result.headers["Location"]
    assert round(User.get_by_id(merchant.id).balance, 2) == 25
    assert round(User.get_by_id(payer.id).balance, 2) == 475
    # Replaying the same request must not charge the card again.
    replay = client.post("/pay/guest", data={
        "q": payment["txn"], "card_type": "debit",
        "card_number": card.card_number, "card_pin": "1234",
        "payment_nonce": "stale",
    })
    assert replay.status_code == 200
    assert round(User.get_by_id(payer.id).balance, 2) == 475


def test_payment_cancel_and_refund_restore_balances(client, make_user):
    merchant = make_user("refundmerchant", balance=100)
    payer = make_user("refundpayer", balance=100)
    token, payment = _create_payment(client, merchant, 30, "refund-order")
    client.get("/auth/logout")
    login(client, payer.email)
    paid = client.post(f"/api/v1/developer/payment-requests/{payment['txn']}/pay",
                       json={"source_type": "balance"})
    assert paid.status_code == 200
    assert round(User.get_by_id(payer.id).balance, 2) == 70
    assert round(User.get_by_id(merchant.id).balance, 2) == 130
    client.get("/auth/logout")
    refund = client.post("/api/pay/refund", data={
        "token": token.token, "txn": payment["txn"]})
    assert refund.status_code == 200, refund.get_json()
    assert round(User.get_by_id(payer.id).balance, 2) == 100
    assert round(User.get_by_id(merchant.id).balance, 2) == 100
    assert PaymentRequest.get_by_txn(payment["txn"]).status == "refunded"
    again = client.post("/api/pay/refund", data={
        "token": token.token, "txn": payment["txn"]})
    assert again.status_code == 409


def test_cancel_pending_payment(client, make_user):
    merchant = make_user("cancelmerchant", balance=0)
    token, payment = _create_payment(client, merchant, 15, "cancel-order")
    client.get("/auth/logout")
    cancelled = client.post("/api/pay/cancel", data={
        "token": token.token, "txn": payment["txn"]})
    assert cancelled.status_code == 200
    assert cancelled.get_json()["status"] == "cancelled"
    assert PaymentRequest.get_by_txn(payment["txn"]).status == "cancelled"


def test_upi_payloads_and_links(client, make_user):
    merchant = make_user("upimerchant")
    uri = build_upi_uri(f"{merchant.id}@cfb", "UPI Merchant", 12.5, "Coffee", "ref1")
    parsed = parse_upi_uri(uri)
    assert parsed["upi_id"] == f"{merchant.id}@cfb"
    assert parsed["amount"] == 12.5
    classified = classify_payment_payload(uri)
    assert classified["kind"] == "upi"
    assert classified["supported"] is True
    assert classified["cfb_user_id"] == merchant.id
    unsupported = classify_payment_payload("https://evil.example/phish")
    assert unsupported["kind"] == "unsupported"
    response = client.get("/upi", query_string={
        "pa": f"{merchant.id}@cfb", "pn": "UPI Merchant", "am": "12.50", "tn": "Coffee"})
    assert response.status_code == 302
    assert "/pay?q=" in response.headers["Location"]


def test_skill_reward_is_shared_between_web_and_android(client, make_user):
    import time

    player = make_user("crossplay", balance=0)
    login(client, player.email)
    with client.session_transaction() as sess:
        sess["game_start_fast_typer"] = time.time() - 60
    web = client.post("/games/fast-typer/complete",
                      data={"wpm": "200", "accuracy": "100"})
    assert web.status_code == 200
    assert web.get_json()["reward"] == 25
    android = client.post("/api/v1/games/fast-typer/complete", json={"score": 100})
    assert android.status_code == 200
    assert android.get_json()["data"]["reward"] == 0
    assert User.get_by_id(player.id).balance == 25


def test_game_results_profile_leaderboard_and_score_validation(client, make_user):
    player = make_user("gameplayer")
    login(client, player.email)
    first = GameResult.create(player.id, "math-quiz", "Math Quiz", 10, won=True,
                              reward=25, duration=30, platform="web")
    duplicate = GameResult.create(player.id, "math-quiz", "Math Quiz", 10, won=True,
                                  reward=25, duration=30, platform="web",
                                  submission_key="round-1")
    same = GameResult.create(player.id, "math-quiz", "Math Quiz", 10, won=True,
                             reward=25, duration=30, platform="web",
                             submission_key="round-1")
    assert duplicate.id != first.id
    assert same.id == duplicate.id
    profile = client.get("/api/v1/games/profile")
    assert profile.status_code == 200
    data = profile.get_json()["data"]
    assert data["plays"] >= 2
    assert data["wins"] >= 2
    assert any(item["earned"] for item in data["achievements"])
    leaderboard = client.get("/api/v1/games/leaderboard")
    assert leaderboard.status_code == 200
    assert leaderboard.get_json()["data"][0]["username"] == "gameplayer"
    invalid = client.post("/api/v1/games/math-quiz/score", json={
        "score": 9999, "duration": 30})
    assert invalid.status_code == 400
    accepted = client.post("/api/v1/games/math-quiz/score",
                           json={"score": 4, "duration": 30},
                           headers={"Idempotency-Key": "android-round-1",
                                    "X-Client": "android"})
    assert accepted.status_code == 200, accepted.get_json()
    assert accepted.get_json()["data"]["result"]["platform"] == "android"


def test_developer_dashboard_and_admin_monitoring(client, admin_client, make_user):
    merchant = make_user("dashboardmerchant")
    APIToken.create(merchant.id, "Dashboard key", "Dashboard merchant")
    login(client, merchant.email)
    page = client.get("/developer")
    assert page.status_code == 200
    assert b"Complete API reference" in page.data
    admin_page = admin_client.get("/admin/developer")
    assert admin_page.status_code == 200
    assert b"Developer API monitoring" in admin_page.data
    client.get("/auth/logout")
    denied = client.get("/admin/developer")
    assert denied.status_code in {302, 403}


def test_web_games_dashboard_uses_server_history(client, make_user):
    player = make_user("webgameplayer")
    GameResult.create(player.id, "coin-flip", "Coin Flip", 10, won=True,
                      reward=10, platform="web")
    login(client, player.email)
    page = client.get("/games")
    assert page.status_code == 200
    assert b"Your recent rounds" in page.data
    assert b"coin-flip" in page.data.lower()


def test_full_reset_clears_new_payment_and_game_tables(admin_client, make_user):
    merchant = make_user("resetmerchant", balance=100)
    token = APIToken.create(merchant.id, "Reset key", "Reset merchant")
    PaymentRequest.create(merchant.id, 10, "https://example.com/done", "reset-session", "Reset")
    GameResult.create(merchant.id, "math-quiz", "Math Quiz", 5, won=True, reward=10)
    with db.atomic() as data:
        data.setdefault("api_request_log", []).append({
            "id": 1, "token_id": token.id, "user_id": merchant.id,
            "endpoint": "test", "status_code": 200, "success": True,
            "error": None, "timestamp": "2026-01-01T00:00:00",
        })
        data.setdefault("hidden_money_audit", []).append({
            "id": 1, "admin_id": merchant.id, "target_user_id": merchant.id,
            "amount": 10, "reason": "test", "timestamp": "2026-01-01T00:00:00",
        })
        data.setdefault("game_reward_claims", []).append({
            "id": 1, "user_id": merchant.id, "game": "math-quiz",
            "date": "2026-01-01", "score": 5, "reward": 25,
        })
    response = admin_client.post("/admin/reset_system", data={
        "confirmation": "RESET", "password": "TestAdminPass123"})
    assert response.status_code == 302
    with db.atomic() as data:
        assert not data.get("api_tokens")
        assert not data.get("payment_requests")
        assert not data.get("game_results")
        assert not data.get("api_request_log")
        assert not data.get("hidden_money_audit")
        assert not data.get("game_reward_claims")
        assert any(user.get("is_admin") for user in data.get("users", []))


def test_webhook_secret_is_generated_and_rotated(client, make_user):
    user = make_user("webhookowner")
    token = APIToken.create(user.id, "Webhook", "Webhook merchant")
    assert token.webhook_secret
    original = token.webhook_secret
    login(client, user.email)
    created = client.post("/api/v1/developer/tokens", json={
        "label": "Webhook API", "merchant_name": "Webhook API"})
    assert created.status_code == 201
    body = created.get_json()["data"]["token"]
    assert body["token"].startswith("cfb_live_")
    assert body["webhook_secret"]
    token.regenerate()
    assert token.webhook_secret != original


def test_signed_webhook_delivery(app):
    import hashlib
    import hmac
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            received["body"] = self.rfile.read(length)
            received["signature"] = self.headers.get("X-CFB-Signature")
            received["event"] = self.headers.get("X-CFB-Event")
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    app.config["ALLOW_PRIVATE_WEBHOOKS"] = True
    with app.app_context():
        from utils.webhooks import deliver_async
        sent = deliver_async(f"http://127.0.0.1:{server.server_port}/hook",
                             {"event": "test", "value": 1}, secret="signing-key",
                             event="webhook.test")
        assert sent is True
        thread.join(timeout=5)
    server.server_close()
    assert received["body"]
    expected = "sha256=" + hmac.new(b"signing-key", received["body"], hashlib.sha256).hexdigest()
    assert received["signature"] == expected
    assert received["event"] == "webhook.test"
    assert json.loads(received["body"])["value"] == 1


def test_partial_refunds_are_atomic_and_do_not_double_credit(client, make_user):
    merchant = make_user("partialmerchant", balance=100)
    payer = make_user("partialpayer", balance=100)
    token, payment = _create_payment(client, merchant, 30, "partial-order")
    client.get("/auth/logout")
    login(client, payer.email)
    assert client.post(f"/api/v1/developer/payment-requests/{payment['txn']}/pay",
                       json={"source_type": "balance"}).status_code == 200
    client.get("/auth/logout")
    for expected_merchant, expected_payer in ((120, 80), (110, 90), (100, 100)):
        refund = client.post("/api/pay/refund", data={
            "token": token.token, "txn": payment["txn"], "amount": "10"})
        assert refund.status_code == 200, refund.get_json()
        assert round(User.get_by_id(merchant.id).balance, 2) == expected_merchant
        assert round(User.get_by_id(payer.id).balance, 2) == expected_payer
    assert PaymentRequest.get_by_txn(payment["txn"]).status == "refunded"
    too_much = client.post("/api/pay/refund", data={
        "token": token.token, "txn": payment["txn"], "amount": "10"})
    assert too_much.status_code == 409


def test_refund_idempotency_prevents_duplicate_debit(client, make_user):
    merchant = make_user("idemmerchant", balance=100)
    payer = make_user("idempayer", balance=100)
    token, payment = _create_payment(client, merchant, 30, "idem-refund")
    client.get("/auth/logout")
    login(client, payer.email)
    assert client.post(f"/api/v1/developer/payment-requests/{payment['txn']}/pay",
                       json={"source_type": "balance"}).status_code == 200
    client.get("/auth/logout")
    first = client.post("/api/pay/refund", data={
        "token": token.token, "txn": payment["txn"], "amount": "10",
        "idempotency_key": "refund-once"})
    assert first.status_code == 200
    assert round(User.get_by_id(merchant.id).balance, 2) == 120
    replay = client.post("/api/pay/refund", data={
        "token": token.token, "txn": payment["txn"], "amount": "10",
        "idempotency_key": "refund-once"})
    assert replay.status_code == 200
    assert round(User.get_by_id(merchant.id).balance, 2) == 120
    assert round(User.get_by_id(payer.id).balance, 2) == 80


def test_developer_pay_request_accepts_card_source_alias(client, make_user):
    merchant = make_user("cardmerchant", balance=0)
    payer = make_user("cardpayer", balance=100)
    card = DebitCard.create(payer.id, "Card Payer", pin="2468")
    token, payment = _create_payment(client, merchant, 20, "card-source")
    client.get("/auth/logout")
    login(client, payer.email)
    response = client.post(f"/api/v1/developer/payment-requests/{payment['txn']}/pay",
                           json={"source_type": "debit_card",
                                 "card_number": card.card_number,
                                 "card_pin": "2468"})
    assert response.status_code == 200, response.get_json()
    assert round(User.get_by_id(merchant.id).balance, 2) == 20
    assert round(User.get_by_id(payer.id).balance, 2) == 80
    assert PaymentRequest.get_by_txn(payment["txn"]).status == "paid"


def test_webhook_delivery_refuses_redirects(app):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from utils.webhooks import _send, recent_deliveries

    hits = []

    class TargetHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(self.path)
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            return

    target = HTTPServer(("127.0.0.1", 0), TargetHandler)
    target_thread = threading.Thread(target=target.serve_forever, daemon=True)
    target_thread.start()

    class RedirectHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{target.server_port}/internal")
            self.end_headers()

        def log_message(self, *args):
            return

    redirect = HTTPServer(("127.0.0.1", 0), RedirectHandler)
    redirect_thread = threading.Thread(target=redirect.serve_forever, daemon=True)
    redirect_thread.start()
    app.config["ALLOW_PRIVATE_WEBHOOKS"] = True
    with app.app_context():
        _send(f"http://127.0.0.1:{redirect.server_port}/hook",
              {"event": "redirect.test"}, "", "redirect.test",
              allow_private=True)
    redirect.shutdown()
    target.shutdown()
    redirect.server_close()
    target.server_close()
    assert hits == []
    with app.app_context():
        assert recent_deliveries(1)[0]["status"] == "failed"
