import json
import time

import pytest

from models import PrepaidCard, User
from tests.conftest import login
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

    client.post("/banking/transfer_by_username", data={"amount": "100", "recipient_username": "other"})
    assert User.get_by_username("poor").balance == pytest.approx(10)
    assert User.get_by_username("other").balance == pytest.approx(0)

    client.post("/banking/transfer_by_username", data={"amount": "5", "recipient_username": "poor"})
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
    for path in ("/admin", "/admin/hidden-money", "/admin/audit-log"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 302
        assert "/dashboard" in response.headers["Location"]


def test_hidden_money_requires_admin_and_is_audited(client, admin_client, make_user):
    target = make_user("target", balance=0)
    response = admin_client.post("/admin/hidden-money", data={
        "user_id": str(target.id), "amount": "750", "reason": "test grant",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(target.id).balance == pytest.approx(750)
    audits = db.find_all("hidden_money_audit")
    assert len(audits) == 1
    assert audits[0]["amount"] == pytest.approx(750)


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
    client.post("/banking/transfer_by_username", data={"amount": "10", "recipient_username": "friend"})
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


def test_card_load_and_transfer_are_atomic(client, make_user):
    sender = make_user("cardsender", balance=100)
    recipient = make_user("cardrecipient", balance=0)
    sender_card = PrepaidCard.create(sender.id, 0, "Sender")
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
    })
    assert PrepaidCard.get_by_card_number(sender_card.card_number).balance == pytest.approx(25)
    assert PrepaidCard.get_by_card_number(recipient_card.card_number).balance == pytest.approx(15)

    client.post("/cards/transfer", data={
        "sender_card": sender_card.card_number,
        "receiver_card": recipient_card.card_number,
        "amount": "1000",
    })
    assert PrepaidCard.get_by_card_number(sender_card.card_number).balance == pytest.approx(25)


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


def test_login_uses_long_lived_named_session_and_remember_cookies(client, make_user):
    from datetime import timedelta

    make_user("sessionuser", balance=0)
    response = login(client, "sessionuser@example.com")
    cookies = response.headers.getlist("Set-Cookie")
    assert any(cookie.startswith("cfb_session=") for cookie in cookies)
    assert any(cookie.startswith("cfb_remember=") for cookie in cookies)
    assert client.application.config["PERMANENT_SESSION_LIFETIME"] >= timedelta(days=3650)
    assert client.application.config["REMEMBER_COOKIE_DURATION"] >= timedelta(days=3650)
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
    assert "/auth/login" in response.headers["Location"]
    from urllib.parse import parse_qs, urlparse

    location = urlparse(response.headers["Location"])
    assert parse_qs(location.query)["next"][0] == f"/pay?q={payment.txn_code}"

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
    response = client.post("/banking/transfer_by_qr", data={
        "qr_data": f"CFB-PAY:{recipient.id}:25.50:Test payment",
        "amount": "25.50",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(sender.id).balance == pytest.approx(74.50)
    assert User.get_by_id(recipient.id).balance == pytest.approx(25.50)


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
