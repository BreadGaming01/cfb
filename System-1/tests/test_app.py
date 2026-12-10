import json
import re
import time

import pytest

from models import PrepaidCard, User
from tests.conftest import login, transfer_nonce
from utils.db import db


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


def test_all_templates_compile(app):
    for name in app.jinja_env.list_templates():
        app.jinja_env.get_template(name)


def test_register_login_logout(client):
    response = client.post("/auth/register", data={
        "username": "newuser", "email": "new@example.com",
        "password": "Password123", "confirm_password": "Password123",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_email("new@example.com") is not None

    response = login(client, "new@example.com", "Password123")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")

    response = client.post("/auth/logout")
    assert response.status_code == 302


def test_login_rejects_bad_password(client, make_user):
    make_user("alice")
    response = login(client, "alice@example.com", "wrong")
    assert response.status_code == 200
    assert b"Invalid email or password" in response.data


def test_transfer_moves_money_atomically(client, make_user):
    sender = make_user("sender", balance=500)
    recipient = make_user("recipient", balance=100)
    login(client, "sender@example.com")

    response = client.post("/banking/transfer_by_username", data={
        "amount": "125.50", "recipient_username": "recipient",
        "transfer_nonce": transfer_nonce(client),
    }, follow_redirects=False)
    assert response.status_code == 302

    assert User.get_by_id(sender.id).balance == pytest.approx(374.50)
    assert User.get_by_id(recipient.id).balance == pytest.approx(225.50)
    transactions = db.find_all("transactions")
    assert any(t["user_id"] == sender.id and t["type"] == "debit" for t in transactions)
    assert any(t["user_id"] == recipient.id and t["type"] == "credit" for t in transactions)


def test_transfer_rejects_insufficient_and_self(client, make_user):
    make_user("poor", balance=10)
    make_user("other", balance=0)
    login(client, "poor@example.com")

    client.post("/banking/transfer_by_username", data={
        "amount": "100", "recipient_username": "other",
        "transfer_nonce": transfer_nonce(client),
    })
    assert User.get_by_username("poor").balance == pytest.approx(10)
    assert User.get_by_username("other").balance == pytest.approx(0)

    client.post("/banking/transfer_by_username", data={
        "amount": "5", "recipient_username": "poor",
        "transfer_nonce": transfer_nonce(client),
    })
    assert User.get_by_username("poor").balance == pytest.approx(10)


def test_withdraw_cannot_go_negative(client, make_user):
    make_user("withdrawer", balance=50)
    login(client, "withdrawer@example.com")
    client.post("/banking/withdraw", data={"amount": "60"})
    assert User.get_by_username("withdrawer").balance == pytest.approx(50)
    client.post("/banking/withdraw", data={"amount": "20"})
    assert User.get_by_username("withdrawer").balance == pytest.approx(30)


def test_self_service_deposit_is_disabled(client, make_user):
    make_user("depositor", balance=0)
    login(client, "depositor@example.com")
    client.post("/banking/deposit", data={"amount": "1000000"})
    assert User.get_by_username("depositor").balance == pytest.approx(0)


def test_admin_routes_reject_normal_users(client, make_user):
    make_user("normal")
    login(client, "normal@example.com")
    for path in ("/admin", "/admin/hidden-money", "/admin/audit-log",
                 "/admin/developer"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 302
        assert "/dashboard" in response.headers["Location"]


def test_admin_deposit_nonce_replay_does_not_duplicate(admin_client, make_user):
    target = make_user("deposit-target", balance=0)
    page = admin_client.get(f"/banking/admin/deposit/{target.id}")
    nonce = re.search(r'name="admin_deposit_nonce" value="([^"]+)"',
                      page.data.decode()).group(1)
    payload = {"amount": "25", "admin_deposit_nonce": nonce}
    first = admin_client.post(f"/banking/admin/deposit/{target.id}", data=payload)
    assert first.status_code == 302
    assert User.get_by_id(target.id).balance == pytest.approx(25)
    replay = admin_client.post(f"/banking/admin/deposit/{target.id}", data=payload)
    assert replay.status_code in (200, 302)
    assert User.get_by_id(target.id).balance == pytest.approx(25)


def test_hidden_money_requires_admin_and_is_audited(client, admin_client, make_user):
    target = make_user("target", balance=0)
    page = admin_client.get("/admin/hidden-money")
    nonce = re.search(r'name="hidden_money_nonce" value="([^"]+)"',
                      page.get_data(as_text=True)).group(1)
    response = admin_client.post("/admin/hidden-money", data={
        "user_id": str(target.id), "amount": "750", "reason": "test grant",
        "hidden_money_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(target.id).balance == pytest.approx(750)
    replay = admin_client.post("/admin/hidden-money", data={
        "user_id": str(target.id), "amount": "750", "reason": "replay",
        "hidden_money_nonce": nonce,
    }, follow_redirects=False)
    assert replay.status_code == 302
    assert User.get_by_id(target.id).balance == pytest.approx(750)
    audits = db.find_all("hidden_money_audit")
    assert len(audits) == 1
    assert audits[0]["amount"] == pytest.approx(750)
    assert not any("hidden money" in str(tx.get("description", "")).lower()
                   for tx in db.find_all("transactions", {"user_id": target.id}))


def test_database_reset_requires_confirmation_and_password(client, admin_client, make_user):
    make_user("victim", balance=100)
    assert User.get_by_username("victim") is not None

    admin_client.post("/admin/reset_system", data={"confirmation": "NO", "password": "TestAdminPass123"})
    assert User.get_by_username("victim") is not None

    admin_client.post("/admin/reset_system", data={"confirmation": "RESET", "password": "wrong"})
    assert User.get_by_username("victim") is not None

    response = admin_client.post("/admin/reset_system", data={
        "confirmation": "RESET", "password": "TestAdminPass123",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_username("victim") is None
    admin = User.get_by_email("admin@bank.com")
    assert admin is not None and admin.is_admin is True
    assert len(db.find_all("loan_types")) >= 1


def test_skill_game_reward_is_daily_capped(client, make_user):
    make_user("gamer", balance=0)
    login(client, "gamer@example.com")
    with client.session_transaction() as sess:
        sess["game_start_fast_typer"] = time.time() - 60

    first = client.post("/games/fast-typer/complete", data={"wpm": "200", "accuracy": "100"})
    assert first.get_json()["reward"] == pytest.approx(25)
    assert User.get_by_username("gamer").balance == pytest.approx(25)

    with client.session_transaction() as sess:
        sess["game_start_fast_typer"] = time.time() - 60
    second = client.post("/games/fast-typer/complete", data={"wpm": "200", "accuracy": "100"})
    assert second.get_json()["reward"] == pytest.approx(0)
    assert User.get_by_username("gamer").balance == pytest.approx(25)


def test_tycoon_save_cannot_credit_money(client, make_user):
    make_user("tycoon", balance=0)
    login(client, "tycoon@example.com")
    response = client.post("/games/business-empire/save", data={"earnings": "1000"})
    assert response.get_json()["success"] is False
    assert User.get_by_username("tycoon").balance == pytest.approx(0)


def test_card_pin_is_hashed_and_verified(client, make_user):
    user = make_user("cardholder")
    card = PrepaidCard.create(user.id, 100, "Card Holder")
    stored = db.find_one("prepaid_cards", {"id": card.id})
    assert "pin_hash" in stored
    assert "pin" not in stored
    assert stored["pin_hash"] != card.plain_pin
    assert card.verify_pin(card.plain_pin) is True
    assert card.verify_pin("0000") is False


def test_balance_and_data_persist_across_app_instances(app, make_user):
    from app import create_app

    user = make_user("persistent", balance=321.45)
    second_app = create_app({"TESTING": True, "CSRF_ENABLED": False})
    with second_app.app_context():
        reloaded = User.get_by_id(user.id)
        assert reloaded is not None
        assert reloaded.balance == pytest.approx(321.45)


def test_all_get_pages_render_for_admin(admin_client, app):
    failures = []
    for rule in sorted(app.url_map.iter_rules(), key=lambda item: str(item)):
        path = str(rule)
        if "GET" not in rule.methods or path.startswith("/static") or "<" in path:
            continue
        response = admin_client.get(path)
        if response.status_code >= 500:
            failures.append((path, response.status_code))
    assert failures == []


def test_csrf_rejects_missing_token(make_user):
    from app import create_app

    make_user("csrfuser", balance=10)
    csrf_app = create_app({"TESTING": True, "CSRF_ENABLED": True})
    client = csrf_app.test_client()
    client.get("/auth/login")
    with client.session_transaction() as sess:
        token = sess.get("_csrf_token")
    assert token
    client.post("/auth/login", data={
        "email": "csrfuser@example.com", "password": "UserPass123", "csrf_token": token,
    })
    client.get("/dashboard")
    with client.session_transaction() as sess:
        token = sess.get("_csrf_token")
    assert token

    rejected = client.post("/banking/withdraw", data={"amount": "1"})
    assert rejected.status_code in (302, 400)

    accepted = client.post("/banking/withdraw", data={"amount": "1", "csrf_token": token})
    assert accepted.status_code == 302


def test_product_purchase_is_atomic(client, make_user):
    from models import Product

    seller = make_user("seller", balance=0)
    buyer = make_user("buyer", balance=300)
    product = Product.create("Widget", "A test widget", 50, seller.id, quantity=5)
    login(client, "buyer@example.com")

    response = client.post(f"/products/buy/{product.id}/confirm?quantity=2",
                           data={"payment_method": "balance"}, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(200)
    assert User.get_by_id(seller.id).balance == pytest.approx(100)
    assert Product.get_by_id(product.id).quantity == 3
    orders = db.find_all("orders")
    assert len(orders) == 1 and orders[0]["quantity"] == 2


def test_piggy_bank_moves_money(client, make_user):
    from models import PiggyBank

    user = make_user("saver", balance=200)
    login(client, "saver@example.com")
    client.post("/piggy-banks/create", data={"name": "Holiday", "target_amount": "100"})
    bank = PiggyBank.get_user_piggy_banks(user.id)[0]

    client.post(f"/piggy-banks/{bank.id}/add", data={"amount": "40"})
    assert User.get_by_id(user.id).balance == pytest.approx(160)
    assert PiggyBank.get_user_piggy_banks(user.id)[0].current_amount == pytest.approx(40)

    client.post(f"/piggy-banks/{bank.id}/add", data={"amount": "1000"})
    assert User.get_by_id(user.id).balance == pytest.approx(160)


def test_stock_buy_and_sell_are_atomic(client, make_user):
    from models import Company, ShareHolding

    owner = make_user("owner", balance=1000)
    buyer = make_user("trader", balance=500)
    company = Company.create("Test Corp", "TST", "Test company", owner.id, 100)
    login(client, "trader@example.com")

    client.post(f"/stocks/company/{company.id}/buy", data={"shares": "10"})
    assert User.get_by_id(buyer.id).balance == pytest.approx(400)
    assert User.get_by_id(owner.id).balance == pytest.approx(1100)
    assert ShareHolding.get_holding(buyer.id, company.id).shares == 10
    assert ShareHolding.get_holding(owner.id, company.id).shares == 90

    client.post(f"/stocks/company/{company.id}/sell", data={"shares": "10"})
    assert User.get_by_id(buyer.id).balance == pytest.approx(510)
    assert User.get_by_id(owner.id).balance == pytest.approx(990)
    assert ShareHolding.get_holding(buyer.id, company.id).shares == 0


def test_stock_sell_order_purchase_is_atomic(client, make_user):
    from models import Company, ShareHolding, SellOrder

    owner = make_user("orderowner", balance=1000)
    buyer = make_user("orderbuyer", balance=500)
    company = Company.create("Order Corp", "ORD", "Order company", owner.id, 100)
    order = SellOrder.create(owner.id, company.id, 10, 10.0)
    login(client, "orderbuyer@example.com")

    client.post(f"/stocks/order/{order.id}/buy", data={"shares": "4"})
    assert User.get_by_id(buyer.id).balance == pytest.approx(460)
    assert User.get_by_id(owner.id).balance == pytest.approx(1040)
    assert ShareHolding.get_holding(buyer.id, company.id).shares == 4
    assert ShareHolding.get_holding(owner.id, company.id).shares == 96
    assert SellOrder.get_by_id(order.id).shares == 6

    # A buyer without enough funds must not move money or shares.
    poor = make_user("orderpoor", balance=5)
    client.get("/auth/logout")
    login(client, "orderpoor@example.com")
    client.post(f"/stocks/order/{order.id}/buy", data={"shares": "6"})
    assert User.get_by_id(poor.id).balance == pytest.approx(5)
    assert ShareHolding.get_holding(poor.id, company.id) is None
    assert SellOrder.get_by_id(order.id).shares == 6


def test_password_reset_token_is_single_use(client, make_user):
    from models import PasswordResetToken

    user = make_user("resetuser")
    reset = PasswordResetToken.create(user.id)
    first = client.post(f"/auth/reset-password/{reset.token}", data={
        "new_password": "FirstNewPass123", "confirm_password": "FirstNewPass123",
    })
    assert first.status_code == 302
    assert User.get_by_id(user.id).check_password("FirstNewPass123")

    second = client.post(f"/auth/reset-password/{reset.token}", data={
        "new_password": "SecondNewPass123", "confirm_password": "SecondNewPass123",
    }, follow_redirects=True)
    assert second.status_code == 200
    assert PasswordResetToken.get_by_token(reset.token).used is True
    assert not User.get_by_id(user.id).check_password("SecondNewPass123")


def test_ticket_and_voucher_models_reject_non_finite_amounts():
    from models import Ticket, Voucher

    with pytest.raises(ValueError):
        Ticket.create("Bad Ticket", "NaN price", float("nan"))
    with pytest.raises(ValueError):
        Voucher.create(float("inf"), created_by=1)


def test_coin_flip_only_changes_balance_by_bet(client, make_user):
    make_user("flipper", balance=100)
    login(client, "flipper@example.com")
    response = client.post("/games/coin-flip/play", data={"bet": "10", "choice": "heads"})
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert User.get_by_username("flipper").balance in (pytest.approx(90), pytest.approx(110))


def test_frozen_user_cannot_login_or_transfer(client, make_user):
    user = make_user("frozen", balance=100)
    make_user("friend", balance=0)
    db.update_one("users", {"id": user.id}, {"is_frozen": True})

    response = login(client, "frozen@example.com")
    assert b"frozen" in response.data.lower()

    db.update_one("users", {"id": user.id}, {"is_frozen": False})
    login(client, "frozen@example.com")
    db.update_one("users", {"id": user.id}, {"is_frozen": True})
    client.post("/banking/transfer_by_username", data={
        "amount": "10", "recipient_username": "friend",
        "transfer_nonce": transfer_nonce(client),
    })
    assert User.get_by_id(user.id).balance == pytest.approx(100)
    assert User.get_by_username("friend").balance == pytest.approx(0)


def test_course_purchase_is_atomic_and_not_duplicated(client, make_user):
    from models import Course, CourseEnrollment

    creator = make_user("teacher", balance=0)
    student = make_user("student", balance=100)
    course = Course.create("Flask 101", "Learn Flask", creator.id, 30)
    login(client, "student@example.com")

    client.post(f"/courses/{course.id}/checkout", data={"payment_method": "account_balance"})
    assert User.get_by_id(student.id).balance == pytest.approx(70)
    assert User.get_by_id(creator.id).balance == pytest.approx(30)
    assert CourseEnrollment.check_enrollment(student.id, course.id) is True

    client.post(f"/courses/{course.id}/checkout", data={"payment_method": "account_balance"})
    assert User.get_by_id(student.id).balance == pytest.approx(70)
    assert User.get_by_id(creator.id).balance == pytest.approx(30)


def test_course_checkout_rejects_unimplemented_card_payment(client, make_user):
    from models import Course, CourseEnrollment

    creator = make_user("teacher2", balance=0)
    student = make_user("student2", balance=100)
    course = Course.create("Paid Course", "Learn things", creator.id, 30)
    login(client, "student2@example.com")

    client.post(f"/courses/{course.id}/checkout", data={"payment_method": "card_1"})
    assert User.get_by_id(student.id).balance == pytest.approx(100)
    assert User.get_by_id(creator.id).balance == pytest.approx(0)
    assert CourseEnrollment.check_enrollment(student.id, course.id) is False


def test_payment_api_is_atomic_and_single_use(client, make_user):
    from models import APIToken, PaymentRequest

    merchant = make_user("merchant", balance=0)
    payer = make_user("payer", balance=200)
    token = APIToken.create(merchant.id, label="shop", merchant_name="Shop")
    payment = PaymentRequest.create(merchant.id, 75, "https://example.com/done", "sess-1", "Shop")
    login(client, "payer@example.com")

    first = client.post(f"/pay?q={payment.txn_code}", data={"payment_method": "balance"},
                        follow_redirects=False)
    assert first.status_code == 302
    assert User.get_by_id(payer.id).balance == pytest.approx(125)
    assert User.get_by_id(merchant.id).balance == pytest.approx(75)

    second = client.post(f"/pay?q={payment.txn_code}", data={"payment_method": "balance"},
                         follow_redirects=False)
    assert User.get_by_id(payer.id).balance == pytest.approx(125)
    assert User.get_by_id(merchant.id).balance == pytest.approx(75)


def test_payment_api_rejects_non_http_final_url(client):
    response = client.get("/api/pay/initiate", query_string={
        "token": "whatever", "requiredamount": "10",
        "session_key": "x", "final_url": "javascript:alert(1)",
    })
    assert response.status_code == 400


def test_card_validation_is_owner_only(client, make_user):
    owner = make_user("cardowner")
    other = make_user("nosy")
    card = PrepaidCard.create(owner.id, 50, "Owner Card")
    login(client, "nosy@example.com")
    response = client.get(f"/api/cards/validate/{card.card_number}")
    assert response.status_code == 403

    client.get("/auth/logout")
    login(client, "cardowner@example.com")
    response = client.get(f"/api/cards/validate/{card.card_number}")
    assert response.status_code == 200
    assert response.get_json()["valid"] is True


def test_card_transfer_lookup_does_not_leak_balance(client, make_user):
    from models import PrepaidCard

    sender = make_user("lookupsender", balance=0)
    recipient = make_user("lookuprecipient", balance=0)
    sender_card = PrepaidCard.create(sender.id, 10, "Sender")
    recipient_card = PrepaidCard.create(recipient.id, 90, "Recipient")
    login(client, "lookupsender@example.com")

    assert client.get(f"/api/cards/validate/{recipient_card.card_number}").status_code == 403
    payload = client.get(f"/api/cards/lookup/{recipient_card.card_number}").get_json()
    assert payload["valid"] is True and payload["type"] == "prepaid"
    assert "balance" not in payload
    assert client.get(f"/api/cards/lookup/{sender_card.card_number}").status_code == 200


def test_card_load_and_transfer_are_atomic(client, make_user):
    sender = make_user("cardsender", balance=100)
    recipient = make_user("cardrecipient", balance=0)
    sender_card = PrepaidCard.create(sender.id, 0, "Sender", pin="1234")
    recipient_card = PrepaidCard.create(recipient.id, 0, "Recipient")
    login(client, "cardsender@example.com")

    client.post("/cards/load_balance", data={
        "card_number": sender_card.card_number, "amount": "40",
    })
    assert User.get_by_id(sender.id).balance == pytest.approx(60)
    assert PrepaidCard.get_by_card_number(sender_card.card_number).balance == pytest.approx(40)

    client.post("/cards/transfer", data={
        "sender_card": sender_card.card_number,
        "receiver_card": recipient_card.card_number,
        "amount": "15",
        "card_pin": "1234",
    })
    assert PrepaidCard.get_by_card_number(sender_card.card_number).balance == pytest.approx(25)
    assert PrepaidCard.get_by_card_number(recipient_card.card_number).balance == pytest.approx(15)

    client.post("/cards/transfer", data={
        "sender_card": sender_card.card_number,
        "receiver_card": recipient_card.card_number,
        "amount": "1000",
        "card_pin": "1234",
    })
    assert PrepaidCard.get_by_card_number(sender_card.card_number).balance == pytest.approx(25)


def test_credit_card_payment_uses_its_own_nonce_scope(client, make_user):
    from models import CreditCard

    user = make_user("creditnonce", balance=100)
    card = CreditCard.create(user.id, 1000, "Credit Nonce", pin="1234")
    db.update_one("credit_cards", {"id": card.id},
                  {"outstanding_balance": 50.0, "available_credit": 950.0})
    login(client, "creditnonce@example.com")
    client.get("/cards/withdraw")
    page = client.get("/cards/pay-credit")
    nonce = re.search(r'name="credit_payment_nonce" value="([^"]+)"',
                      page.get_data(as_text=True)).group(1)
    client.post("/cards/pay-credit", data={
        "card_number": card.card_number, "amount": "20",
        "credit_payment_nonce": nonce,
    })
    assert User.get_by_id(user.id).balance == pytest.approx(80)
    updated = CreditCard.get_by_card_number(card.card_number)
    assert updated.outstanding_balance == pytest.approx(30)
    assert updated.available_credit == pytest.approx(970)


def test_card_load_nonce_is_independent_and_single_use(client, make_user):
    from models import PrepaidCard

    user = make_user("cardnonce", balance=100)
    card = PrepaidCard.create(user.id, 0, "Nonce Card")
    login(client, "cardnonce@example.com")
    client.get("/cards/withdraw")
    page = client.get("/cards/load_balance")
    nonce = re.search(r'name="card_load_nonce" value="([^"]+)"',
                      page.get_data(as_text=True)).group(1)
    payload = {"card_number": card.card_number, "amount": "25",
               "card_load_nonce": nonce}
    client.post("/cards/load_balance", data=payload)
    assert User.get_by_id(user.id).balance == pytest.approx(75)
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(25)
    replay = client.post("/cards/load_balance", data=payload, follow_redirects=True)
    assert replay.status_code == 200
    assert User.get_by_id(user.id).balance == pytest.approx(75)
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(25)


def test_prepaid_card_withdraw_is_atomic(client, make_user):
    from models import PrepaidCard

    user = make_user("cardwithdrawer", balance=10)
    card = PrepaidCard.create(user.id, 50, "Withdrawer")
    login(client, "cardwithdrawer@example.com")

    client.post("/cards/withdraw", data={"card_number": card.card_number, "amount": "20"})
    assert User.get_by_id(user.id).balance == pytest.approx(30)
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(30)

    client.post("/cards/withdraw", data={"card_number": card.card_number, "amount": "1000"})
    assert User.get_by_id(user.id).balance == pytest.approx(30)
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(30)


def test_credit_card_bill_payment_is_atomic_and_capped(client, make_user):
    from models import CreditCard

    user = make_user("creditpayer", balance=100)
    card = CreditCard.create(user.id, 200, "Payer")
    assert card.make_purchase(50, "Test purchase")
    login(client, "creditpayer@example.com")

    client.post("/cards/pay-credit", data={"card_number": card.card_number, "amount": "30"})
    assert User.get_by_id(user.id).balance == pytest.approx(70)
    refreshed = CreditCard.get_by_card_number(card.card_number)
    assert refreshed.outstanding_balance == pytest.approx(20)
    assert refreshed.available_credit == pytest.approx(180)

    client.post("/cards/pay-credit", data={"card_number": card.card_number, "amount": "100"})
    assert User.get_by_id(user.id).balance == pytest.approx(50)
    refreshed = CreditCard.get_by_card_number(card.card_number)
    assert refreshed.outstanding_balance == pytest.approx(0)
    assert refreshed.available_credit == pytest.approx(200)

    client.post("/cards/pay-credit", data={"card_number": card.card_number, "amount": "10"})
    assert User.get_by_id(user.id).balance == pytest.approx(50)


def test_card_request_approval_debits_balance(admin_client, make_user):
    from models import CardRequest

    user = make_user("cardrequester", balance=80)
    request = CardRequest.create(user.id, "prepaid", 30, 0)
    response = admin_client.post(f"/admin/cards/requests/{request.id}/approve",
                                 data={"admin_notes": "approved"}, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(user.id).balance == pytest.approx(50)
    cards = PrepaidCard.get_user_cards(user.id)
    assert len(cards) == 1
    assert cards[0].balance == pytest.approx(30)


def test_cart_checkout_charges_once_and_pays_seller(client, make_user):
    from models import CartItem, Product

    seller = make_user("cartseller", balance=0)
    buyer = make_user("cartbuyer", balance=200)
    product = Product.create("Cart Widget", "Widget", 50, seller.id, quantity=5)
    CartItem.create(buyer.id, "product", product.id, 2)
    login(client, "cartbuyer@example.com")

    response = client.post("/cart/checkout", data={"payment_method": "balance"},
                           follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(82)
    assert User.get_by_id(seller.id).balance == pytest.approx(100)
    assert Product.get_by_id(product.id).quantity == 3
    assert CartItem.get_user_cart(buyer.id) == []
    assert len(db.find_all("orders")) == 1


def test_loan_application_and_approval(client, make_user):
    from models import LoanType, LoanApplication, Loan

    borrower = make_user("loanborrower", balance=10)
    login(client, "loanborrower@example.com")
    client.get("/loans")
    loan_type = LoanType.get_all()[0]
    amount = max(loan_type.min_amount, 500.0)
    term = loan_type.min_term_days if loan_type.term_type == "days" else loan_type.min_term_months
    response = client.post(f"/loans/apply/{loan_type.id}", data={
        "amount": str(amount), "term_days": str(term), "term_months": str(term),
        "purpose": "Buy a new laptop for studies", "monthly_income": "5000",
        "employment_status": "employed",
    }, follow_redirects=False)
    assert response.status_code == 302
    applications = LoanApplication.get_by_user(borrower.id)
    assert len(applications) == 1

    client.get("/auth/logout")
    login(client, "admin@bank.com", "TestAdminPass123")
    response = client.post(f"/admin/loans/approve/{applications[0].id}", data={
        "approved_amount": str(amount), "approved_rate": "2.0", "admin_notes": "ok",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(borrower.id).balance == pytest.approx(10 + amount)
    loans = Loan.get_by_user(borrower.id)
    assert len(loans) == 1
    assert loans[0].outstanding_balance > amount


def test_ticket_purchase_is_atomic_and_credits_admins(client, make_user):
    from models import Ticket, UserTicket

    buyer = make_user("ticketbuyer", balance=100)
    ticket = Ticket.create("Concert", "Live show", 40)
    admin = User.get_by_email("admin@bank.com")
    login(client, "ticketbuyer@example.com")

    client.post(f"/tickets/buy/{ticket.id}", data={"attendee_name": "Buyer"})
    assert User.get_by_id(buyer.id).balance == pytest.approx(60)
    assert User.get_by_id(admin.id).balance == pytest.approx(40)
    assert len(UserTicket.get_user_tickets(buyer.id)) == 1


def test_trivia_rewards_require_server_attempt(client, make_user):
    user = make_user("triviagamer", balance=0)
    login(client, "triviagamer@example.com")
    client.get("/games/trivia")
    with client.session_transaction() as sess:
        attempt = sess["trivia_attempt"]
    answers = [q["correct"] for q in attempt["questions"]]

    forged = client.post("/games/trivia/award", data={"score": "100", "total": "100"})
    assert forged.status_code == 400
    assert User.get_by_id(user.id).balance == pytest.approx(0)

    client.get("/games/trivia")
    with client.session_transaction() as sess:
        attempt = sess["trivia_attempt"]
    answers = [q["correct"] for q in attempt["questions"]]
    awarded = client.post("/games/trivia/award", data={
        "token": attempt["token"], "answers": json.dumps(answers),
    })
    assert awarded.status_code == 200
    assert awarded.get_json()["earned"] == len(answers) * 50
    assert User.get_by_id(user.id).balance == pytest.approx(len(answers) * 50)

    replay = client.post("/games/trivia/award", data={
        "token": attempt["token"], "answers": json.dumps(answers),
    })
    assert replay.status_code == 400


def test_login_uses_named_session_and_remember_cookies(client, make_user):
    from datetime import timedelta

    make_user("sessionuser", balance=0)
    response = login(client, "sessionuser@example.com")
    cookies = response.headers.getlist("Set-Cookie")
    assert any(cookie.startswith("cfb_session=") for cookie in cookies)
    assert any(cookie.startswith("cfb_remember=") for cookie in cookies)
    assert client.application.config["PERMANENT_SESSION_LIFETIME"] >= timedelta(days=30)
    assert client.application.config["REMEMBER_COOKIE_DURATION"] >= timedelta(days=30)
    assert client.get("/dashboard").status_code == 200


def test_transfer_page_has_camera_and_local_qr_decoder(client, make_user):
    make_user("camerauser", balance=0)
    login(client, "camerauser@example.com")
    response = client.get("/banking/transfer")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'id="qrImageInput"' in body
    assert "Take Photo / Upload QR" in body
    assert "/static/vendor/jsQR.min.js" in body


def test_logout_clears_persistent_login(client, make_user):
    make_user("logoutuser", balance=0)
    login(client, "logoutuser@example.com")
    assert client.get("/dashboard").status_code == 200
    response = client.get("/auth/logout")
    assert response.status_code == 302
    assert any(
        cookie.startswith("cfb_remember=") and "Expires=Thu, 01 Jan 1970" in cookie
        for cookie in response.headers.getlist("Set-Cookie")
    )
    assert client.get("/dashboard").status_code == 302


def test_payment_link_returns_to_payment_after_login(client, make_user):
    from models import PaymentRequest

    merchant = make_user("merchantpay")
    payer = make_user("payerpay", balance=100)
    payment = PaymentRequest.create(merchant.id, 25, "https://example.com/done", "sess-pay", "Shop")

    response = client.get(f"/pay?q={payment.txn_code}")
    assert response.status_code == 302
    assert "/pay/guest" in response.headers["Location"]
    assert client.get(response.headers["Location"]).status_code == 200

    login(client, "payerpay@example.com")
    response = client.get(f"/pay?q={payment.txn_code}")
    assert response.status_code == 200
    assert client.get("/dashboard").status_code == 200


def test_camera_qr_decoder_asset_is_served(client):
    response = client.get("/static/vendor/jsQR.min.js")
    assert response.status_code == 200
    assert b"jsQR" in response.data


def test_qr_transfer_moves_money_atomically(client, make_user):
    sender = make_user("qrsender", balance=100)
    recipient = make_user("qrrecipient", balance=0)
    login(client, "qrsender@example.com")
    page = client.get("/banking/transfer")
    assert page.status_code == 200
    nonce = page.data.decode().split('name="qr_nonce" value="', 1)[1].split('"', 1)[0]
    response = client.post("/banking/transfer_by_qr", data={
        "qr_data": f"CFB-PAY:{recipient.id}:25.50:Test payment",
        "amount": "25.50",
        "qr_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(sender.id).balance == pytest.approx(74.50)
    assert User.get_by_id(recipient.id).balance == pytest.approx(25.50)
    location = response.headers["Location"]
    assert "/banking/receipt/" in location
    receipt = client.get(location)
    assert receipt.status_code == 200
    assert b"Payment Successful" in receipt.data
    client.post("/auth/logout")
    login(client, "qrrecipient@example.com")
    assert client.get(location).status_code == 404


def test_qr_transfer_rejects_replayed_nonce(client, make_user):
    sender = make_user("qrreplay", balance=100)
    recipient = make_user("qrreplaytarget", balance=0)
    login(client, "qrreplay@example.com")
    page = client.get("/banking/transfer")
    nonce = page.data.decode().split('name="qr_nonce" value="', 1)[1].split('"', 1)[0]
    payload = {"qr_data": f"CFB-PAY:{recipient.id}:10:Test", "amount": "10", "qr_nonce": nonce}
    assert client.post("/banking/transfer_by_qr", data=payload).status_code == 302
    assert User.get_by_id(sender.id).balance == pytest.approx(90)
    assert client.post("/banking/transfer_by_qr", data=payload).status_code == 302
    assert User.get_by_id(sender.id).balance == pytest.approx(90)


def test_qr_resolve_returns_verified_recipient(client, make_user):
    make_user("qrresolver", balance=10)
    recipient = make_user("qrresolved", balance=0)
    login(client, "qrresolver@example.com")
    response = client.post("/api/qr/resolve", data={
        "qr_data": f"CFB-PAY:{recipient.id}:0:Payment",
    })
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["recipient"]["username"] == "qrresolved"
    assert "account_number" in payload["recipient"]


def test_passbook_page_renders_realistic_statement(client, make_user):
    user = make_user("passbookuser", balance=100)
    user.update_balance(-25, "Coffee at Central Cafe")
    login(client, "passbookuser@example.com")

    response = client.get("/banking/passbook")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "CHADDI FUN BANK" in body
    assert "PASSBOOK" in body
    assert "Opening Balance" in body
    assert "Coffee at Central Cafe" in body
    assert "Print Passbook" in body
    assert "Quantum" not in body


def test_passbook_date_filter_and_pdf_download(client, make_user):
    user = make_user("passbookdates", balance=100)
    user.update_balance(50, "Recent credit")
    login(client, "passbookdates@example.com")

    empty = client.get("/banking/passbook?start=2099-01-01&end=2099-12-31")
    assert empty.status_code == 200
    assert "No transactions recorded for this period." in empty.get_data(as_text=True)

    invalid = client.get("/banking/passbook?start=2099-12-31&end=2099-01-01")
    assert invalid.status_code == 200
    assert "Start date must be on or before the end date." in invalid.get_data(as_text=True)

    pdf = client.get("/banking/download_passbook")
    assert pdf.status_code == 200
    assert pdf.mimetype == "application/pdf"
    assert pdf.data.startswith(b"%PDF-")
    assert len(pdf.data) > 1000

    filtered_pdf = client.get("/banking/download_passbook?start=2099-01-01&end=2099-12-31")
    assert filtered_pdf.status_code == 200
    assert filtered_pdf.data.startswith(b"%PDF-")


# ─── Card system and admin controls ─────────────────────────────────────────

def test_admin_delete_user_cascades_owned_records(admin_client, make_user):
    from models import APIToken, Company, GameResult, Product, ShareHolding

    owner = make_user("deleteowner", balance=100)
    company = Company.create("Delete Corp", "DEL", "Delete test", owner.id, 10)
    ShareHolding.create(owner.id, company.id, 10)
    product = Product.create("Delete Product", "Disposable", 10, owner.id, quantity=1)
    token = APIToken.create(owner.id, "Delete key", "Delete merchant")
    GameResult.create(owner.id, "math-quiz", "Math Quiz", 5, won=True, reward=1)

    response = admin_client.post(f"/admin/delete_user/{owner.id}", follow_redirects=True)
    assert response.status_code == 200
    assert User.get_by_id(owner.id) is None
    assert db.find_one("companies", {"id": company.id}) is None
    assert db.find_one("share_holdings", {"company_id": company.id}) is None
    assert db.find_one("products", {"id": product.id}) is None
    assert db.find_one("api_tokens", {"id": token.id}) is None
    assert db.find_one("game_results", {"user_id": owner.id}) is None
    assert User.get_by_email("admin@bank.com") is not None


def test_admin_creates_prepaid_card_and_debits_owner(admin_client, make_user):
    user = make_user("cardcreated", balance=200)
    response = admin_client.post("/admin/cards/prepaid/create", data={
        "user_id": str(user.id), "initial_balance": "50",
        "card_holder_name": "Card Created", "card_pin": "1234",
        "card_pin_confirm": "1234",
    }, follow_redirects=False)
    assert response.status_code == 302
    cards = PrepaidCard.get_user_cards(user.id)
    assert len(cards) == 1
    assert cards[0].balance == pytest.approx(50)
    assert cards[0].card_holder_name == "Card Created"
    assert cards[0].verify_pin("1234") is True
    assert User.get_by_id(user.id).balance == pytest.approx(150)
    assert any(t["user_id"] == user.id and t["type"] == "debit"
               for t in db.find_all("transactions"))


def test_admin_prepaid_adjustment_records_correct_bank_direction(admin_client, make_user):
    user = make_user("cardadjust", balance=100)
    admin_client.post("/admin/cards/prepaid/create", data={
        "user_id": str(user.id), "initial_balance": "20", "card_holder_name": "Adjust",
        "card_pin": "1234", "card_pin_confirm": "1234",
    })
    card = PrepaidCard.get_user_cards(user.id)[0]

    admin_client.post(f"/admin/cards/prepaid/{card.card_number}/edit", data={
        "card_holder_name": "Adjust", "balance_change": "10",
    })
    assert User.get_by_id(user.id).balance == pytest.approx(70)
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(30)
    bank_tx = [item for item in db.find_all("transactions")
               if item["description"] == "Admin prepaid card balance adjustment"]
    assert bank_tx[-1]["type"] == "debit"

    admin_client.post(f"/admin/cards/prepaid/{card.card_number}/edit", data={
        "card_holder_name": "Adjust", "balance_change": "-5",
    })
    assert User.get_by_id(user.id).balance == pytest.approx(75)
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(25)
    bank_tx = [item for item in db.find_all("transactions")
               if item["description"] == "Admin prepaid card balance adjustment"]
    assert bank_tx[-1]["type"] == "credit"


def test_admin_can_issue_multiple_prepaid_cards(admin_client, make_user):
    user = make_user("cardduplicate", balance=200)
    payload = {"user_id": str(user.id), "initial_balance": "10", "card_holder_name": "Owner",
               "card_pin": "1234", "card_pin_confirm": "1234"}
    admin_client.post("/admin/cards/prepaid/create", data=payload)
    admin_client.post("/admin/cards/prepaid/create", data=payload)
    assert len(PrepaidCard.get_user_cards(user.id)) == 2
    assert User.get_by_id(user.id).balance == pytest.approx(180)


def test_admin_card_creation_requires_admin(client, make_user):
    user = make_user("notadmin", balance=100)
    login(client, "notadmin@example.com")
    client.post("/admin/cards/prepaid/create", data={
        "user_id": str(user.id), "initial_balance": "10", "card_holder_name": "Nope",
        "card_pin": "1234", "card_pin_confirm": "1234",
    })
    assert PrepaidCard.get_user_cards(user.id) == []


def test_admin_can_suspend_activate_and_archive_card(admin_client, make_user):
    user = make_user("cardlifecycle", balance=100)
    admin_client.post("/admin/cards/prepaid/create", data={
        "user_id": str(user.id), "initial_balance": "40", "card_holder_name": "Lifecycle",
        "card_pin": "1234", "card_pin_confirm": "1234",
    })
    card = PrepaidCard.get_user_cards(user.id)[0]

    admin_client.post(f"/admin/cards/prepaid/{card.card_number}/suspend")
    assert PrepaidCard.get_by_card_number(card.card_number).status == "suspended"
    assert PrepaidCard.get_by_card_number(card.card_number).is_active is False

    admin_client.post(f"/admin/cards/prepaid/{card.card_number}/activate")
    assert PrepaidCard.get_by_card_number(card.card_number).status == "active"

    admin_client.post(f"/admin/cards/prepaid/{card.card_number}/archive")
    archived = PrepaidCard.get_by_card_number(card.card_number)
    assert archived.status == "archived"
    assert archived.balance == pytest.approx(0)
    assert User.get_by_id(user.id).balance == pytest.approx(100)


def test_card_request_approval_rolls_back_when_funds_missing(admin_client, make_user):
    from models import CardRequest
    user = make_user("poorrequester", balance=10)
    request = CardRequest.create(user.id, "prepaid", 50, 0)
    admin_client.post(f"/admin/cards/requests/{request.id}/approve", data={"admin_notes": "no"})
    assert CardRequest.get_by_id(request.id).status == "pending"
    assert PrepaidCard.get_user_cards(user.id) == []
    assert User.get_by_id(user.id).balance == pytest.approx(10)


def test_user_card_request_rejects_duplicate_pending(client, make_user):
    user = make_user("requestduplicate", balance=100)
    login(client, "requestduplicate@example.com")
    payload = {"card_type": "prepaid", "initial_balance": "10",
               "card_pin": "1234", "card_pin_confirm": "1234"}
    client.post("/cards/request", data=payload)
    client.post("/cards/request", data=payload)
    assert len([r for r in __import__("models").CardRequest.get_user_requests(user.id)
                if r.status == "pending"]) == 1


def test_admin_credit_card_creation_and_limit_validation(admin_client, make_user):
    from models import CreditCard
    user = make_user("creditowner", balance=0)
    response = admin_client.post("/admin/cards/credit/create", data={
        "user_id": str(user.id), "credit_limit": "500", "interest_rate": "18",
        "card_holder_name": "Credit Owner", "card_pin": "1234",
        "card_pin_confirm": "1234",
    }, follow_redirects=False)
    assert response.status_code == 302
    cards = CreditCard.get_user_cards(user.id)
    assert len(cards) == 1 and cards[0].credit_limit == pytest.approx(500)
    assert cards[0].verify_pin("1234") is True
    admin_client.post(f"/admin/cards/credit/{cards[0].card_number}/archive")
    assert CreditCard.get_by_card_number(cards[0].card_number).status == "archived"


def test_admin_dashboard_contains_card_and_payment_metrics(admin_client, make_user):
    make_user("metricuser", balance=50)
    response = admin_client.get("/admin")
    assert response.status_code == 200
    body = response.data.decode()
    assert "Issued Cards" in body
    assert "Paid Payments" in body
    assert "API Integration Status" in body


# ─── Games ─────────────────────────────────────────────────────────────────

def test_every_game_page_opens(client, make_user):
    make_user("allgames", balance=100)
    login(client, "allgames@example.com")
    paths = [
        "/games", "/games/coin-flip", "/games/dice-roll", "/games/card-draw",
        "/games/lucky-number", "/games/slot-machine", "/games/mystery-box",
        "/games/lightning-strike", "/games/fast-typer", "/games/pattern-match",
        "/games/color-match", "/games/reaction-time", "/games/word-scramble",
        "/games/number-memory", "/games/math-quiz", "/games/business-empire",
        "/games/bank-tycoon", "/games/spin-wheel", "/games/calculator",
        "/games/investment-simulator", "/games/budget-challenge", "/games/trivia",
    ]
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, path


def test_luck_games_are_server_authoritative(client, make_user):
    user = make_user("luckgames", balance=1000)
    login(client, "luckgames@example.com")
    for path, payload in [
        ("/games/coin-flip/play", {"bet": "10", "choice": "heads"}),
        ("/games/dice-roll/play", {"bet": "10", "guess": "3"}),
        ("/games/card-draw/play", {"bet": "10"}),
        ("/games/lucky-number/play", {"bet": "10", "guess": "5"}),
        ("/games/slot-machine/play", {"bet": "10"}),
        ("/games/lightning-strike/play", {"bet": "10"}),
    ]:
        response = client.post(path, data=payload)
        assert response.status_code == 200, path
        assert response.get_json()["success"] is True, path
    assert User.get_by_id(user.id).balance >= 0
    # A card-draw tie is a push and intentionally writes no ledger entry.
    assert len(db.find_all("transactions")) >= 5


def test_reaction_time_completion_after_real_elapsed_time(client, make_user):
    user = make_user("reactgamer", balance=0)
    login(client, "reactgamer@example.com")
    client.get("/games/reaction-time")
    with client.session_transaction() as sess:
        sess["game_start_reaction_time"] = time.time() - 10
    response = client.post("/games/reaction-time/complete", data={"avg_time": "250"})
    assert response.status_code == 200
    assert response.get_json()["success"] is True
    assert User.get_by_id(user.id).balance > 0

    # Client-submitted timing cannot mint another payout on the same day.
    balance = User.get_by_id(user.id).balance
    client.get("/games/reaction-time")
    with client.session_transaction() as sess:
        sess["game_start_reaction_time"] = time.time() - 10
    replay = client.post("/games/reaction-time/complete", data={"avg_time": "120"})
    assert replay.get_json()["reward"] == 0
    assert User.get_by_id(user.id).balance == pytest.approx(balance)


def test_spin_wheel_can_only_pay_once_per_day(client, make_user):
    user = make_user("spinner", balance=0)
    login(client, "spinner@example.com")
    first = client.post("/games/spin-wheel/spin")
    assert first.status_code == 200
    balance_after_first = User.get_by_id(user.id).balance
    second = client.post("/games/spin-wheel/spin")
    assert second.status_code == 400
    assert User.get_by_id(user.id).balance == pytest.approx(balance_after_first)


def test_payment_api_is_idempotent_for_same_session(client, make_user):
    from models import APIToken, PaymentRequest
    merchant = make_user("idempotentmerchant", balance=0)
    token = APIToken.create(merchant.id, "shop", "Shop")
    params = {
        "token": token.token, "requiredamount": "75", "session_key": "same-session",
        "final_url": "https://example.com/done", "idempotency_key": "same-idempotency",
    }
    first = client.get("/api/pay/initiate", query_string=params)
    second = client.get("/api/pay/initiate", query_string=params)
    assert first.status_code == 200 and second.status_code == 200
    assert first.get_json()["txn"] == second.get_json()["txn"]
    assert len(PaymentRequest.get_by_merchant(merchant.id)) == 1

    conflict = client.get("/api/pay/initiate", query_string={
        **params, "requiredamount": "99",
    })
    assert conflict.status_code == 409


def test_qr_transfer_creates_receipt_for_sender(client, make_user):
    sender = make_user("receiptsender", balance=100)
    recipient = make_user("receiptrecipient", balance=0)
    login(client, "receiptsender@example.com")
    page = client.get("/banking/transfer")
    nonce = page.data.decode().split('name="qr_nonce" value="', 1)[1].split('"', 1)[0]
    response = client.post("/banking/transfer_by_qr", data={
        "qr_data": f"CFB-PAY:{recipient.id}:0:Receipt test", "amount": "12.50",
        "qr_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "/banking/receipt/" in response.headers["Location"]
    assert "/banking/banking/" not in response.headers["Location"]
    receipt = client.get(response.headers["Location"])
    assert receipt.status_code == 200
    assert b"Payment Successful" in receipt.data
    assert b"12.50" in receipt.data
    assert User.get_by_id(sender.id).balance == pytest.approx(87.50)


def test_qr_transfer_requires_nonce(client, make_user):
    sender = make_user("noncesender", balance=100)
    recipient = make_user("noncerecipient", balance=0)
    login(client, "noncesender@example.com")
    client.post("/banking/transfer_by_qr", data={
        "qr_data": f"CFB-PAY:{recipient.id}:0:No nonce", "amount": "5",
    })
    assert User.get_by_id(sender.id).balance == pytest.approx(100)
    assert User.get_by_id(recipient.id).balance == pytest.approx(0)


def test_user_card_page_shows_card_activity_after_load(client, admin_client, make_user):
    user = make_user("activityowner", balance=100)
    admin_client.post("/admin/cards/prepaid/create", data={
        "user_id": str(user.id), "initial_balance": "10", "card_holder_name": "Activity",
        "card_pin": "1234", "card_pin_confirm": "1234",
    })
    card = PrepaidCard.get_user_cards(user.id)[0]
    admin_client.post("/auth/logout")
    login(client, "activityowner@example.com")
    response = client.post("/cards/load_balance", data={
        "card_number": card.card_number, "amount": "5",
    })
    assert response.status_code == 302
    page = client.get("/cards")
    assert page.status_code == 200
    assert b"Recent Card Activity" in page.data
    assert card.card_number.encode() in page.data
    assert b"Balance loaded from bank account" in page.data


def test_user_can_request_and_admin_can_approve_credit_card(client, make_user):
    from models import CreditCard
    user = make_user("creditrequester", balance=0)
    login(client, "creditrequester@example.com")
    response = client.post("/cards/request", data={
        "card_type": "credit", "credit_limit": "750", "initial_balance": "0",
        "card_pin": "1234", "card_pin_confirm": "1234",
    })
    assert response.status_code == 302
    pending = __import__("models").CardRequest.get_pending()
    assert len(pending) == 1 and pending[0].card_type == "credit"
    client.post("/auth/logout")
    login(client, "admin@bank.com", "TestAdminPass123")
    client.post(f"/admin/cards/requests/{pending[0].id}/approve", data={"admin_notes": "ok"})
    cards = CreditCard.get_user_cards(user.id)
    assert len(cards) == 1
    assert cards[0].credit_limit == pytest.approx(750)


def test_payment_api_charges_prepaid_card_atomically(client, make_user):
    from models import PaymentRequest, PrepaidCard
    merchant = make_user("cardmerchant", balance=0)
    payer = make_user("cardpayer", balance=0)
    card = PrepaidCard.create(payer.id, 100, "Card Payer")
    payment = PaymentRequest.create(merchant.id, 40, "https://example.com/done",
                                    "sess-card", "Card Shop")
    login(client, "cardpayer@example.com")
    response = client.post(f"/pay?q={payment.txn_code}", data={
        "payment_method": "prepaid_card", "card_number": card.card_number,
        "card_pin": card.plain_pin,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(60)
    assert User.get_by_id(merchant.id).balance == pytest.approx(40)
    assert PaymentRequest.get_by_txn(payment.txn_code).status == "paid"

    client.post(f"/pay?q={payment.txn_code}", data={
        "payment_method": "prepaid_card", "card_number": card.card_number,
        "card_pin": card.plain_pin,
    }, follow_redirects=False)
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(60)
    assert User.get_by_id(merchant.id).balance == pytest.approx(40)


def test_transfer_form_nonce_prevents_duplicate_submission(client, make_user):
    sender = make_user("dupsender", balance=100)
    recipient = make_user("duprecipient", balance=0)
    login(client, "dupsender@example.com")
    nonce = transfer_nonce(client)
    payload = {"amount": "30", "recipient_username": "duprecipient",
               "transfer_nonce": nonce}
    assert client.post("/banking/transfer_by_username", data=payload).status_code == 302
    assert User.get_by_id(sender.id).balance == pytest.approx(70)
    assert User.get_by_id(recipient.id).balance == pytest.approx(30)
    assert client.post("/banking/transfer_by_username", data=payload).status_code == 302
    assert User.get_by_id(sender.id).balance == pytest.approx(70)
    assert User.get_by_id(recipient.id).balance == pytest.approx(30)


def test_transfer_without_form_nonce_is_rejected(client, make_user):
    sender = make_user("noncesender", balance=100)
    recipient = make_user("noncerecipient", balance=0)
    login(client, "noncesender@example.com")
    client.post("/banking/transfer_by_username", data={
        "amount": "30", "recipient_username": "noncerecipient",
    })
    assert User.get_by_id(sender.id).balance == pytest.approx(100)
    assert User.get_by_id(recipient.id).balance == pytest.approx(0)


def test_card_checkout_rolls_back_all_items_on_failure(client, make_user):
    from models import CartItem, PrepaidCard, Product
    seller = make_user("checkoutseller", balance=0)
    buyer = make_user("checkoutbuyer", balance=0)
    card = PrepaidCard.create(buyer.id, 100, "Checkout Buyer")
    first = Product.create("First", "Available", 10, seller.id, quantity=1)
    second = Product.create("Second", "Out of stock", 10, seller.id, quantity=0)
    CartItem.create(buyer.id, "product", first.id, 1)
    CartItem.create(buyer.id, "product", second.id, 1)
    login(client, "checkoutbuyer@example.com")
    response = client.post("/cards/checkout", data={
        "card_number": card.card_number, "card_type": "prepaid",
        "card_pin": card.plain_pin,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(100)
    assert Product.get_by_id(first.id).quantity == 1
    assert Product.get_by_id(second.id).quantity == 0
    assert len(CartItem.get_user_cart(buyer.id)) == 2
    assert db.find_all("orders") == []


def test_cart_checkout_rolls_back_after_partial_failure(client, make_user):
    from models import CartItem, Product

    seller_one = make_user("rollbackseller1", balance=0)
    seller_two = make_user("rollbackseller2", balance=0)
    buyer = make_user("rollbackbuyer", balance=200)
    first = Product.create("Rollback One", "Available", 10, seller_one.id, quantity=1)
    second = Product.create("Rollback Two", "Seller removed", 10, seller_two.id, quantity=1)
    CartItem.create(buyer.id, "product", first.id, 1)
    CartItem.create(buyer.id, "product", second.id, 1)
    with db.atomic() as data:
        data["users"] = [u for u in data.get("users", []) if u.get("id") != seller_two.id]
    login(client, "rollbackbuyer@example.com")

    response = client.post("/cart/checkout", data={"payment_method": "balance"},
                           follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(200)
    assert User.get_by_id(seller_one.id).balance == pytest.approx(0)
    assert Product.get_by_id(first.id).quantity == 1
    assert Product.get_by_id(second.id).quantity == 1
    assert len(CartItem.get_user_cart(buyer.id)) == 2
    assert db.find_all("orders") == []


def test_non_finite_transfer_amount_is_rejected(client, make_user):
    sender = make_user("nansender", balance=100)
    make_user("nanrecipient", balance=0)
    login(client, "nansender@example.com")
    client.post("/banking/transfer_by_username", data={
        "amount": "nan", "recipient_username": "nanrecipient",
        "transfer_nonce": transfer_nonce(client),
    })
    assert User.get_by_id(sender.id).balance == pytest.approx(100)
    assert User.get_by_username("nanrecipient").balance == pytest.approx(0)


def test_payment_page_accepts_its_prefixed_card_fields(client, make_user):
    from models import PaymentRequest, PrepaidCard
    merchant = make_user("uimerchant", balance=0)
    payer = make_user("uipayer", balance=0)
    card = PrepaidCard.create(payer.id, 80, "UI Payer")
    payment = PaymentRequest.create(merchant.id, 25, "https://example.com/done",
                                    "sess-ui", "UI Shop")
    login(client, "uipayer@example.com")
    response = client.post(f"/pay?q={payment.txn_code}", data={
        "payment_method": "prepaid_card",
        "card_number_prepaid": card.card_number,
        "card_pin_prepaid": card.plain_pin,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "example.com/done" in response.headers["Location"]
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(55)
    assert User.get_by_id(merchant.id).balance == pytest.approx(25)


def test_admin_card_approval_works_with_csrf_enabled(admin_client, make_user):
    from models import CardRequest
    user = make_user("csrfrequester", balance=0)
    request = CardRequest.create(user.id, "credit", 0, 500)
    app = admin_client.application
    app.config["CSRF_ENABLED"] = True
    try:
        page = admin_client.get("/admin/cards")
        token = page.data.decode().split('name="csrf-token" content="', 1)[1].split('"', 1)[0]
        response = admin_client.post(
            f"/admin/cards/requests/{request.id}/approve",
            data={"admin_notes": "csrf ok", "csrf_token": token},
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert CardRequest.get_by_id(request.id).status == "approved"
    finally:
        app.config["CSRF_ENABLED"] = False


def test_payment_initiation_api_accepts_post_without_browser_csrf(client, make_user):
    from models import APIToken
    merchant = make_user("postmerchant", balance=0)
    token = APIToken.create(merchant.id, "post-key", "POST Shop")
    app = client.application
    app.config["CSRF_ENABLED"] = True
    try:
        response = client.post("/api/pay/initiate", data={
            "token": token.token, "requiredamount": "12.50",
            "session_key": "post-session", "final_url": "https://example.com/done",
        })
        assert response.status_code == 200
        assert response.get_json()["status"] == "pending"
    finally:
        app.config["CSRF_ENABLED"] = False


def test_card_developer_api_requires_auth_and_never_leaks_balance(client, make_user):
    from models import APIToken, PrepaidCard

    merchant = make_user("cardapimerchant")
    owner = make_user("cardapiowner")
    stranger = make_user("cardapistranger")
    card = PrepaidCard.create(owner.id, 77, "API Owner")
    token = APIToken.create(merchant.id, label="card-api", merchant_name="Card API")

    unauth = client.get(f"/api/cards/validate/{card.card_number}", headers={"Accept": "application/json"})
    assert unauth.status_code == 401
    assert unauth.is_json

    login(client, "cardapistranger@example.com")
    forbidden = client.get(f"/api/cards/validate/{card.card_number}")
    assert forbidden.status_code == 403
    assert forbidden.is_json

    client.get("/auth/logout")
    limited = client.get(f"/api/cards/validate/{card.card_number}", query_string={"token": token.token})
    assert limited.status_code == 200
    payload = limited.get_json()
    assert payload["valid"] is True and payload["type"] == "prepaid"
    assert "balance" not in payload and "holder_name" not in payload

    lookup = client.get(f"/api/cards/lookup/{card.card_number}", query_string={"token": token.token})
    assert lookup.status_code == 200
    assert "balance" not in lookup.get_json()


def test_cart_card_checkout_requires_correct_pin(client, make_user):
    from models import CartItem, PrepaidCard, Product

    seller = make_user("pinseller")
    buyer = make_user("pinbuyer")
    product = Product.create("PIN Widget", "Needs a PIN", 10, seller.id, 5, "", "General")
    card = PrepaidCard.create(buyer.id, 100, "PIN Buyer")
    CartItem.create(buyer.id, "product", product.id, 1)
    login(client, "pinbuyer@example.com")

    response = client.post("/cart/checkout", data={
        "payment_method": "prepaid_card",
        "card_number": card.card_number,
        "card_pin": "0000" if card.plain_pin != "0000" else "1111",
    })
    assert response.status_code == 302
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(100)
    assert User.get_by_id(seller.id).balance == pytest.approx(0)

    response = client.post("/cart/checkout", data={
        "payment_method": "prepaid_card",
        "card_number": card.card_number,
        "card_pin": card.plain_pin,
    })
    assert response.status_code == 302
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(100 - 11.80)
    assert User.get_by_id(seller.id).balance == pytest.approx(10)
    assert CartItem.get_user_cart(buyer.id) == []


def test_loan_repayment_reduces_balance_and_outstanding(client, make_user):
    from models import Loan, LoanApplication, LoanType

    borrower = make_user("loanpayer", balance=10)
    login(client, "loanpayer@example.com")
    client.get("/loans")
    loan_type = LoanType.get_all()[0]
    amount = max(loan_type.min_amount, 500.0)
    term = loan_type.min_term_days
    client.post(f"/loans/apply/{loan_type.id}", data={
        "amount": str(amount), "term_days": str(term), "purpose": "Buy a laptop for study",
        "monthly_income": "5000", "employment_status": "employed",
    })
    application = LoanApplication.get_by_user(borrower.id)[0]

    client.get("/auth/logout")
    login(client, "admin@bank.com", "TestAdminPass123")
    client.post(f"/admin/loans/approve/{application.id}", data={
        "approved_amount": str(amount), "approved_rate": "2.0", "admin_notes": "ok",
    })
    loan = Loan.get_by_user(borrower.id)[0]
    assert loan.outstanding_balance > amount

    client.get("/auth/logout")
    login(client, "loanpayer@example.com")
    before = User.get_by_id(borrower.id).balance
    response = client.post(f"/loans/pay/{loan.id}", data={"amount": "100"})
    assert response.status_code == 302
    after = User.get_by_id(borrower.id).balance
    assert after == pytest.approx(before - 100)
    refreshed = Loan.get_by_id(loan.id)
    assert refreshed.total_paid == pytest.approx(100)
    assert refreshed.outstanding_balance == pytest.approx(loan.outstanding_balance - 100)


def test_remember_cookie_restores_session_in_a_new_app_instance(app, make_user):
    from app import create_app

    make_user("restartuser", balance=0)
    client = app.test_client()
    login(client, "restartuser@example.com")
    remember = client.get_cookie("cfb_remember")
    assert remember is not None

    second_app = create_app({"TESTING": True, "CSRF_ENABLED": False})
    second_client = second_app.test_client()
    second_client.set_cookie("cfb_remember", remember.value)
    assert second_client.get("/dashboard").status_code == 200


def test_withdraw_replay_nonce_is_rejected(client, make_user):
    make_user("noncewithdrawer", balance=100)
    login(client, "noncewithdrawer@example.com")
    page = client.get("/banking/withdraw")
    nonce = page.data.decode().split('name="withdraw_nonce" value="', 1)[1].split('"', 1)[0]
    first = client.post("/banking/withdraw", data={"amount": "10", "withdraw_nonce": nonce})
    assert first.status_code == 302
    assert User.get_by_username("noncewithdrawer").balance == pytest.approx(90)
    client.post("/banking/withdraw", data={"amount": "10", "withdraw_nonce": nonce})
    assert User.get_by_username("noncewithdrawer").balance == pytest.approx(90)


def test_card_creation_requires_a_four_digit_pin(admin_client, client, make_user):
    from models import CardRequest, PrepaidCard

    user = make_user("pinrequired", balance=100)
    missing = admin_client.post("/admin/cards/prepaid/create", data={
        "user_id": str(user.id), "initial_balance": "10", "card_holder_name": "No PIN",
    }, follow_redirects=True)
    assert missing.status_code == 200
    assert "4-digit card PIN" in missing.data.decode()
    assert PrepaidCard.get_user_cards(user.id) == []

    client.post("/auth/logout")
    login(client, "pinrequired@example.com")
    missing_request = client.post("/cards/request", data={
        "card_type": "prepaid", "initial_balance": "0",
    }, follow_redirects=True)
    assert missing_request.status_code == 200
    assert "4-digit card PIN" in missing_request.data.decode()
    assert CardRequest.get_user_requests(user.id) == []


def test_user_chosen_pin_is_used_when_admin_approves_request(admin_client, client, make_user):
    from models import CardRequest, DebitCard

    user = make_user("chosenpin", balance=0)
    client.post("/auth/logout")
    login(client, "chosenpin@example.com")
    client.post("/cards/request", data={
        "card_type": "debit", "card_pin": "2468", "card_pin_confirm": "2468",
    })
    request = CardRequest.get_user_requests(user.id)[0]
    client.post("/auth/logout")
    login(client, "admin@bank.com", "TestAdminPass123")
    approved = client.post(f"/admin/cards/requests/{request.id}/approve",
                           data={"admin_notes": "ok"}, follow_redirects=True)
    assert approved.status_code == 200
    assert "PIN chosen by the cardholder is active" in approved.data.decode()

    card = DebitCard.get_user_cards(user.id)[0]
    assert card.verify_pin("2468") is True
    assert card.verify_pin("0000") is False


def test_admin_replaces_archived_debit_card_and_it_can_pay(admin_client, client, make_user):
    from models import DebitCard, Product

    user = make_user("replaceowner", balance=200)
    seller = make_user("replaceseller", balance=0)
    created = admin_client.post("/admin/cards/debit/create", data={
        "user_id": str(user.id), "card_holder_name": "Replace Owner",
        "daily_limit": "5000", "per_transaction_limit": "1000",
        "card_pin": "1234", "card_pin_confirm": "1234",
    })
    assert created.status_code == 302
    old_card = DebitCard.get_user_cards(user.id)[0]
    assert old_card.verify_pin("1234") is True

    admin_client.post(f"/admin/cards/debit/{old_card.card_number}/archive")
    archived = DebitCard.get_by_card_number(old_card.card_number)
    assert archived.status == "archived"

    page = admin_client.get(f"/admin/cards/debit/{old_card.card_number}/replace")
    assert page.status_code == 200
    assert "Issue replacement card" in page.data.decode()

    missing_pin = admin_client.post(
        f"/admin/cards/debit/{old_card.card_number}/replace",
        data={"card_holder_name": "Replace Owner", "daily_limit": "5000",
              "per_transaction_limit": "1000"}, follow_redirects=True)
    assert "4-digit card PIN" in missing_pin.data.decode()
    assert len(DebitCard.get_user_cards(user.id)) == 1

    replaced = admin_client.post(f"/admin/cards/debit/{old_card.card_number}/replace", data={
        "card_holder_name": "Replace Owner", "daily_limit": "5000",
        "per_transaction_limit": "1000", "card_pin": "5678", "card_pin_confirm": "5678",
    }, follow_redirects=True)
    assert replaced.status_code == 200
    cards = DebitCard.get_user_cards(user.id)
    assert len(cards) == 2
    new_card = next(card for card in cards if card.card_number != old_card.card_number)
    assert new_card.status == "active"
    assert new_card.verify_pin("5678") is True
    assert new_card.verify_pin("1234") is False
    assert DebitCard.get_by_card_number(old_card.card_number).status == "archived"

    product = Product.create("Replacement Product", "Widget", 40, seller.id, quantity=5)
    client.post("/auth/logout")
    login(client, "replaceowner@example.com")
    page = client.get(f"/products/buy/{product.id}/confirm?quantity=1")
    nonce = page.data.decode().split('name="payment_nonce" value="', 1)[1].split('"', 1)[0]
    paid = client.post(f"/products/buy/{product.id}/confirm?quantity=1", data={
        "payment_method": "debit_card", "card_number": new_card.card_number,
        "card_pin": "5678", "payment_nonce": nonce,
    }, follow_redirects=False)
    assert paid.status_code == 302
    assert User.get_by_id(user.id).balance == pytest.approx(160)
    assert User.get_by_id(seller.id).balance == pytest.approx(40)
    assert Product.get_by_id(product.id).quantity == 4


def test_admin_replaces_archived_prepaid_and_credit_cards(admin_client, make_user):
    from models import CreditCard, PrepaidCard

    user = make_user("replaceothers", balance=100)
    admin_client.post("/admin/cards/prepaid/create", data={
        "user_id": str(user.id), "initial_balance": "20", "card_holder_name": "Prepaid Old",
        "card_pin": "1111", "card_pin_confirm": "1111",
    })
    old_prepaid = PrepaidCard.get_user_cards(user.id)[0]
    admin_client.post(f"/admin/cards/prepaid/{old_prepaid.card_number}/archive")
    admin_client.post(f"/admin/cards/prepaid/{old_prepaid.card_number}/replace", data={
        "card_holder_name": "Prepaid New", "card_pin": "2222", "card_pin_confirm": "2222",
    })
    prepaid_cards = PrepaidCard.get_user_cards(user.id)
    assert len(prepaid_cards) == 2
    new_prepaid = next(c for c in prepaid_cards if c.card_number != old_prepaid.card_number)
    assert new_prepaid.status == "active" and new_prepaid.verify_pin("2222") is True
    assert new_prepaid.balance == pytest.approx(0)

    admin_client.post("/admin/cards/credit/create", data={
        "user_id": str(user.id), "credit_limit": "500", "interest_rate": "18",
        "card_holder_name": "Credit Old", "card_pin": "3333", "card_pin_confirm": "3333",
    })
    old_credit = CreditCard.get_user_cards(user.id)[0]
    admin_client.post(f"/admin/cards/credit/{old_credit.card_number}/archive")
    admin_client.post(f"/admin/cards/credit/{old_credit.card_number}/replace", data={
        "card_holder_name": "Credit New", "credit_limit": "700", "interest_rate": "20",
        "card_pin": "4444", "card_pin_confirm": "4444",
    })
    credit_cards = CreditCard.get_user_cards(user.id)
    assert len(credit_cards) == 2
    new_credit = next(c for c in credit_cards if c.card_number != old_credit.card_number)
    assert new_credit.status == "active" and new_credit.verify_pin("4444") is True
    assert new_credit.credit_limit == pytest.approx(700)
    assert new_credit.interest_rate == pytest.approx(20)


def test_another_admin_can_replace_an_archived_card(admin_client, client, make_user):
    from models import DebitCard

    admin2 = make_user("admin2", is_admin=True)
    user = make_user("otheradminreplace", balance=50)
    admin_client.post("/admin/cards/debit/create", data={
        "user_id": str(user.id), "card_holder_name": "Owner",
        "daily_limit": "5000", "per_transaction_limit": "1000",
        "card_pin": "1357", "card_pin_confirm": "1357",
    })
    old_card = DebitCard.get_user_cards(user.id)[0]
    admin_client.post(f"/admin/cards/debit/{old_card.card_number}/archive")

    client.post("/auth/logout")
    login(client, admin2.email)
    response = client.post(f"/admin/cards/debit/{old_card.card_number}/replace", data={
        "card_holder_name": "Owner", "daily_limit": "5000",
        "per_transaction_limit": "1000", "card_pin": "9753", "card_pin_confirm": "9753",
    }, follow_redirects=True)
    assert response.status_code == 200
    cards = DebitCard.get_user_cards(user.id)
    assert len(cards) == 2
    new_card = next(c for c in cards if c.card_number != old_card.card_number)
    assert new_card.verify_pin("9753") is True


def test_user_sees_pin_and_can_lock_and_unlock_own_card(client, make_user):
    from models import PrepaidCard

    user = make_user("pinvisible")
    recipient = make_user("pinvisiblerecipient")
    card = PrepaidCard.create(user.id, 25, "PIN Visible", pin="2468")
    receiver = PrepaidCard.create(recipient.id, 0, "Receiver")
    login(client, "pinvisible@example.com")

    page = client.get("/cards")
    assert page.status_code == 200
    assert b"2468" in page.data
    assert card.card_number.encode() in page.data

    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert b"2468" in dashboard.data
    assert card.card_number.encode() in dashboard.data

    client.post(f"/cards/prepaid/{card.card_number}/lock", follow_redirects=True)
    assert PrepaidCard.get_by_card_number(card.card_number).status == "locked"
    page = client.get("/cards")
    assert b"Unlock" in page.data

    client.post("/cards/transfer", data={
        "sender_card": card.card_number, "receiver_card": receiver.card_number,
        "amount": "5", "card_pin": "2468",
    }, follow_redirects=True)
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(25)
    assert PrepaidCard.get_by_card_number(receiver.card_number).balance == pytest.approx(0)

    client.post(f"/cards/prepaid/{card.card_number}/unlock", follow_redirects=True)
    assert PrepaidCard.get_by_card_number(card.card_number).status == "active"


def test_any_user_can_transfer_from_a_shared_card(client, make_user):
    from models import PrepaidCard

    owner = make_user("sharedsender")
    payer = make_user("sharedpayer")
    recipient = make_user("sharedreceiver")
    sender_card = PrepaidCard.create(owner.id, 50, "Owner", pin="1111")
    receiver_card = PrepaidCard.create(recipient.id, 0, "Receiver")
    login(client, "sharedpayer@example.com")

    response = client.post("/cards/transfer", data={
        "sender_card": sender_card.card_number,
        "receiver_card": receiver_card.card_number,
        "amount": "15", "card_pin": "1111",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert PrepaidCard.get_by_card_number(sender_card.card_number).balance == pytest.approx(35)
    assert PrepaidCard.get_by_card_number(receiver_card.card_number).balance == pytest.approx(15)


@pytest.mark.parametrize("card_type", ["prepaid", "debit", "credit"])
def test_any_card_type_can_pay_with_shared_details_and_pin(
        client, make_user, card_type):
    from models import CreditCard, DebitCard, PrepaidCard, Product

    owner = make_user(f"shared{card_type}owner", balance=100)
    payer = make_user(f"shared{card_type}payer")
    seller = make_user(f"shared{card_type}seller")
    if card_type == "prepaid":
        card = PrepaidCard.create(owner.id, 100, "Owner", pin="4321")
    elif card_type == "debit":
        card = DebitCard.create(owner.id, "Owner", 5000, 1000, pin="4321")
    else:
        card = CreditCard.create(owner.id, 100, "Owner", pin="4321")
    product = Product.create("Shared Card Product", "Widget", 10, seller.id, quantity=5)
    login(client, f"shared{card_type}payer@example.com")

    page = client.get(f"/products/buy/{product.id}/confirm?quantity=1")
    nonce = page.data.decode().split('name="payment_nonce" value="', 1)[1].split('"', 1)[0]
    response = client.post(f"/products/buy/{product.id}/confirm?quantity=1", data={
        "payment_method": "other_card",
        "other_card_type": card_type,
        "other_card_number": card.card_number,
        "other_card_pin": "4321",
        "payment_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(seller.id).balance == pytest.approx(10)

    if card_type == "prepaid":
        assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(90)
    elif card_type == "debit":
        assert User.get_by_id(owner.id).balance == pytest.approx(90)
    else:
        refreshed = CreditCard.get_by_card_number(card.card_number)
        assert refreshed.available_credit == pytest.approx(90)
        assert refreshed.outstanding_balance == pytest.approx(10)


def test_user_can_request_multiple_debit_cards_with_different_limits(client, make_user):
    from models import CardRequest, DebitCard

    user = make_user("multidebit")
    login(client, "multidebit@example.com")
    for daily, per_txn in (("1000", "500"), ("3000", "750")):
        response = client.post("/cards/request", data={
            "card_type": "debit", "card_pin": "2468", "card_pin_confirm": "2468",
            "daily_limit": daily, "per_transaction_limit": per_txn,
        }, follow_redirects=True)
        assert response.status_code == 200

    pending = CardRequest.get_pending()
    assert len(pending) == 2
    client.post("/auth/logout")
    login(client, "admin@bank.com", "TestAdminPass123")
    for request in pending:
        client.post(f"/admin/cards/requests/{request.id}/approve", follow_redirects=True)

    cards = DebitCard.get_user_cards(user.id)
    assert len(cards) == 2
    assert {(card.daily_limit, card.per_transaction_limit) for card in cards} == {
        (1000.0, 500.0), (3000.0, 750.0)}


def test_universal_pay_accepts_any_card_details_and_pin(client, make_user):
    from models import PrepaidCard

    owner = make_user("payanyowner")
    payer = make_user("payanypayer")
    recipient = make_user("payanyrecipient", balance=0)
    card = PrepaidCard.create(owner.id, 50, "Owner", pin="9876")
    login(client, "payanypayer@example.com")

    page = client.get("/pay")
    nonce = page.data.decode().split('name="payment_nonce" value="', 1)[1].split('"', 1)[0]
    response = client.post("/pay", data={
        "amount": "20", "recipient": "payanyrecipient",
        "source_type": "other", "other_card_type": "prepaid",
        "other_card_number": card.card_number, "other_card_pin": "9876",
        "payment_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 200
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(30)
    assert User.get_by_id(recipient.id).balance == pytest.approx(20)


def test_payment_api_accepts_another_owners_card_details(client, make_user):
    from models import PaymentRequest, PrepaidCard

    owner = make_user("apicardowner")
    payer = make_user("apicardpayer", balance=0)
    merchant = make_user("apicardmerchant", balance=0)
    card = PrepaidCard.create(owner.id, 70, "API Owner", pin="1357")
    payment = PaymentRequest.create(merchant.id, 30, "https://example.com/done",
                                    "sess-api-other", "API Shop")
    login(client, "apicardpayer@example.com")
    response = client.post(f"/pay?q={payment.txn_code}", data={
        "payment_method": "other_card", "other_card_type": "prepaid",
        "other_card_number": card.card_number, "other_card_pin": "1357",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(40)
    assert User.get_by_id(merchant.id).balance == pytest.approx(30)
    assert PaymentRequest.get_by_txn(payment.txn_code).status == "paid"
