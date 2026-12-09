"""Integration coverage for the shared balance / card / QR payment selector."""

import pytest
from werkzeug.datastructures import MultiDict

from models import (CartItem, Course, CourseEnrollment, DebitCard, Movie,
                    MovieBooking, PaymentRequest, PrepaidCard, Product, Showtime,
                    User)
from tests.conftest import login


def _nonce(client, path):
    page = client.get(path)
    assert page.status_code == 200, page.data[:300]
    html = page.data.decode()
    assert 'data-payment-widget' in html
    return html.split('name="payment_nonce" value="', 1)[1].split('"', 1)[0]


def test_payment_widget_is_shared_and_includes_scanner(client, make_user):
    seller = make_user("widgetseller")
    make_user("widgetbuyer", balance=500)
    product = Product.create("Widget", "Shared selector", 50, seller.id, quantity=5)
    login(client, "widgetbuyer@example.com")

    page = client.get(f"/products/buy/{product.id}/confirm?quantity=1")
    assert page.status_code == 200
    html = page.data.decode()
    assert 'data-payment-widget' in html
    assert 'QR scanner' in html
    assert 'Scan card to pay from' in html
    assert '/api/cards/source' in html
    assert '/api/pay/resolve' in html
    assert '/static/js/payment-widget.js' in html
    assert '/static/css/payment-widget.css' in html
    assert '/static/js/qr-scanner.js' in html


def test_scanner_assets_are_present_and_wired(client):
    scanner = client.get('/static/js/qr-scanner.js')
    assert scanner.status_code == 200
    body = scanner.data.decode()
    assert 'jsQR' in body and 'getUserMedia' in body and 'track.stop' in body

    widget = client.get('/static/js/payment-widget.js')
    assert widget.status_code == 200
    assert 'data-payment-widget' in widget.data.decode()


def test_product_nonce_blocks_duplicate_purchase(client, make_user):
    seller = make_user("nonceseller")
    buyer = make_user("noncebuyer", balance=300)
    product = Product.create("Nonce Widget", "One shot", 50, seller.id, quantity=5)
    login(client, "noncebuyer@example.com")
    nonce = _nonce(client, f"/products/buy/{product.id}/confirm?quantity=1")

    payload = {"payment_method": "balance", "payment_nonce": nonce}
    first = client.post(f"/products/buy/{product.id}/confirm?quantity=1",
                        data=payload, follow_redirects=False)
    assert first.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(250)
    assert Product.get_by_id(product.id).quantity == 4

    second = client.post(f"/products/buy/{product.id}/confirm?quantity=1",
                         data=payload, follow_redirects=False)
    assert second.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(250)
    assert Product.get_by_id(product.id).quantity == 4


def test_movie_checkout_rejects_qr_recipient_selection(client, make_user):
    payer = make_user("movieqrpayer", balance=1000)
    receiver = make_user("movieqrreceiver", balance=0)
    receiver_card = DebitCard.create(receiver.id, "Movie Receiver")
    movie = Movie.create("QR Night", "Scanner test", 90, "PG")
    show = Showtime.create(movie.id, "2030-01-01T20:00:00", "Screen 1", 250, 4, 5)
    login(client, "movieqrpayer@example.com")
    nonce = _nonce(client, f"/movies/showtime/{show.id}")

    response = client.post(f"/movies/showtime/{show.id}", data=MultiDict([
        ("seats", "A1"), ("seats", "A2"),
        ("payment_method", "qr"),
        ("recipient_qr", f"CFB-CARD:{receiver_card.card_token}"),
        ("qr_source_type", "balance"),
        ("payment_nonce", nonce),
    ]), follow_redirects=False)
    assert response.status_code == 302
    assert MovieBooking.get_for_user(payer.id) == []
    assert User.get_by_id(payer.id).balance == pytest.approx(1000)
    assert User.get_by_id(receiver.id).balance == pytest.approx(0)


def test_cart_checkout_rejects_qr_recipient_selection(client, make_user):
    seller = make_user("cartqrseller", balance=0)
    buyer = make_user("cartqrbuyer", balance=1000)
    product = Product.create("QR Cart Widget", "Widget", 100, seller.id, quantity=5)
    CartItem.create(buyer.id, "product", product.id, 2)
    login(client, "cartqrbuyer@example.com")
    nonce = _nonce(client, "/cart/checkout")

    response = client.post("/cart/checkout", data={
        "payment_method": "qr",
        "recipient_qr": f"CFB-PAY:{seller.id}:0:Cart",
        "qr_source_type": "balance",
        "payment_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(1000)
    assert User.get_by_id(seller.id).balance == pytest.approx(0)
    assert Product.get_by_id(product.id).quantity == 5
    assert len(CartItem.get_user_cart(buyer.id)) == 1


def test_product_qr_payment_must_target_the_seller(client, make_user):
    seller = make_user("productqrseller", balance=0)
    stranger = make_user("productqrstranger", balance=0)
    buyer = make_user("productqrbuyer", balance=1000)
    product = Product.create("QR Product", "Widget", 50, seller.id, quantity=5)
    login(client, "productqrbuyer@example.com")

    nonce = _nonce(client, f"/products/buy/{product.id}/confirm?quantity=1")
    rejected = client.post(f"/products/buy/{product.id}/confirm?quantity=1", data={
        "payment_method": "qr",
        "recipient_qr": f"CFB-PAY:{stranger.id}:0:Wrong",
        "qr_source_type": "balance",
        "payment_nonce": nonce,
    })
    assert rejected.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(1000)

    nonce = _nonce(client, f"/products/buy/{product.id}/confirm?quantity=1")
    accepted = client.post(f"/products/buy/{product.id}/confirm?quantity=1", data={
        "payment_method": "qr",
        "recipient_qr": f"CFB-PAY:{seller.id}:0:Seller",
        "qr_source_type": "balance",
        "payment_nonce": nonce,
    })
    assert accepted.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(950)
    assert User.get_by_id(seller.id).balance == pytest.approx(50)
    assert User.get_by_id(stranger.id).balance == pytest.approx(0)


def test_course_checkout_accepts_debit_card(client, make_user):
    creator = make_user("cardcoursecreator", balance=0)
    student = make_user("cardcoursestudent", balance=100)
    course = Course.create("Card Course", "Pay by card", creator.id, 30)
    card = DebitCard.create(student.id, "Course Student")
    login(client, "cardcoursestudent@example.com")
    nonce = _nonce(client, f"/courses/{course.id}/checkout")

    response = client.post(f"/courses/{course.id}/checkout", data={
        "payment_method": "debit_card",
        "card_number": card.card_number,
        "card_pin": card.plain_pin,
        "payment_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert CourseEnrollment.check_enrollment(student.id, course.id) is True
    assert User.get_by_id(student.id).balance == pytest.approx(70)
    assert User.get_by_id(creator.id).balance == pytest.approx(30)


def test_merchant_payment_api_accepts_merchant_qr(client, make_user):
    merchant = make_user("qrmerchant", balance=0)
    payer = make_user("qrmerchantpayer", balance=200)
    merchant_card = DebitCard.create(merchant.id, "Merchant")
    payment = PaymentRequest.create(merchant.id, 75, "https://example.com/paid",
                                    merchant_name="QR Merchant")
    login(client, "qrmerchantpayer@example.com")

    response = client.post(f"/pay?q={payment.txn_code}", data={
        "payment_method": "qr",
        "recipient_qr": f"CFB-CARD:{merchant_card.card_token}",
        "qr_source_type": "balance",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(payer.id).balance == pytest.approx(125)
    assert User.get_by_id(merchant.id).balance == pytest.approx(75)
    assert PaymentRequest.get_by_txn(payment.txn_code).status == "paid"


def test_card_pdf_pin_requires_confirmation_and_contains_pin(client, make_user):
    from utils.card_pdf import _pin, generate_card_pdf

    owner = make_user("pdfpinowner", balance=100)
    card = PrepaidCard.create(owner.id, 25, "PDF Owner")
    login(client, "pdfpinowner@example.com")

    plain = client.get(f"/cards/prepaid/{card.card_number}/pdf")
    assert plain.status_code == 200 and plain.data.startswith(b"%PDF")
    blocked = client.get(f"/cards/prepaid/{card.card_number}/pdf?include_pin=1")
    assert blocked.status_code == 302

    unlock = client.post(f"/cards/prepaid/{card.card_number}/pdf/unlock")
    assert unlock.status_code == 204
    with_pin = client.get(f"/cards/prepaid/{card.card_number}/pdf?include_pin=1")
    assert with_pin.status_code == 200 and with_pin.data.startswith(b"%PDF")

    assert _pin(card, False) is None
    assert _pin(card, True) == card.plain_pin


def test_prepaid_card_limit_is_enforced(admin_client, make_user, monkeypatch):
    monkeypatch.setenv("MAX_PREPAID_CARDS_PER_USER", "2")
    user = make_user("prepaidlimit", balance=200)
    payload = {"user_id": str(user.id), "initial_balance": "5", "card_holder_name": "Limit",
               "card_pin": "1234", "card_pin_confirm": "1234"}
    for _ in range(2):
        admin_client.post("/admin/cards/prepaid/create", data=payload)
    admin_client.post("/admin/cards/prepaid/create", data=payload)
    assert len(PrepaidCard.get_user_cards(user.id)) == 2




def test_card_source_resolver_allows_another_users_active_card(client, make_user):
    owner = make_user("sourcecardowner", balance=100)
    make_user("sourcecardscanner", balance=10)
    card = DebitCard.create(owner.id, "Source Owner")
    login(client, "sourcecardscanner@example.com")

    response = client.post("/api/cards/source", json={
        "qr_data": f"CFB-CARD:{card.card_token}",
    })
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["recipient"]["card_type"] == "debit"
    assert payload["recipient"]["card_number"].endswith(card.card_number[-4:])
    assert "balance" not in payload["recipient"]
    assert payload["recipient"]["is_own"] is False


def test_scanned_card_can_fund_a_product_purchase_from_another_owner(client, make_user):
    seller = make_user("scanproductseller", balance=0)
    card_owner = make_user("scanproductcardowner", balance=500)
    buyer = make_user("scanproductbuyer", balance=100)
    card = DebitCard.create(card_owner.id, "Scanned Funding Card")
    product = Product.create("Scanned Card Product", "Funded by QR", 40, seller.id, quantity=5)
    login(client, "scanproductbuyer@example.com")
    nonce = _nonce(client, f"/products/buy/{product.id}/confirm?quantity=1")

    response = client.post(f"/products/buy/{product.id}/confirm?quantity=1", data={
        "payment_method": "balance",
        "source_qr": f"CFB-CARD:{card.card_token}",
        "card_pin": card.plain_pin,
        "payment_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(100)
    assert User.get_by_id(card_owner.id).balance == pytest.approx(460)
    assert User.get_by_id(seller.id).balance == pytest.approx(40)
    assert Product.get_by_id(product.id).quantity == 4


def test_scanned_card_funding_requires_the_card_pin(client, make_user):
    seller = make_user("scanpinseller", balance=0)
    card_owner = make_user("scanpincardowner", balance=500)
    buyer = make_user("scanpinbuyer", balance=100)
    card = DebitCard.create(card_owner.id, "PIN Funding Card")
    product = Product.create("PIN Card Product", "Needs PIN", 40, seller.id, quantity=5)
    login(client, "scanpinbuyer@example.com")
    nonce = _nonce(client, f"/products/buy/{product.id}/confirm?quantity=1")

    response = client.post(f"/products/buy/{product.id}/confirm?quantity=1", data={
        "payment_method": "balance",
        "source_qr": f"CFB-CARD:{card.card_token}",
        "card_pin": "0000",
        "payment_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(100)
    assert User.get_by_id(card_owner.id).balance == pytest.approx(500)
    assert User.get_by_id(seller.id).balance == pytest.approx(0)
    assert Product.get_by_id(product.id).quantity == 5


def test_scanned_source_card_cannot_pay_itself(client, make_user):
    seller = make_user("selfcardseller", balance=0)
    buyer = make_user("selfcardbuyer", balance=1000)
    seller_card = DebitCard.create(seller.id, "Seller Card")
    product = Product.create("Self Card Product", "Should reject", 50, seller.id, quantity=5)
    login(client, "selfcardbuyer@example.com")
    nonce = _nonce(client, f"/products/buy/{product.id}/confirm?quantity=1")

    response = client.post(f"/products/buy/{product.id}/confirm?quantity=1", data={
        "payment_method": "qr",
        "recipient_qr": f"CFB-CARD:{seller_card.card_token}",
        "source_qr": f"CFB-CARD:{seller_card.card_token}",
        "qr_pin": seller_card.plain_pin,
        "payment_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(1000)
    assert User.get_by_id(seller.id).balance == pytest.approx(0)
    assert Product.get_by_id(product.id).quantity == 5

    nonce = _nonce(client, f"/products/buy/{product.id}/confirm?quantity=1")
    account_target = client.post(f"/products/buy/{product.id}/confirm?quantity=1", data={
        "payment_method": "qr",
        "recipient_qr": f"CFB-PAY:{seller.id}:0:Seller",
        "source_qr": f"CFB-CARD:{seller_card.card_token}",
        "qr_pin": seller_card.plain_pin,
        "payment_nonce": nonce,
    }, follow_redirects=False)
    assert account_target.status_code == 302
    assert User.get_by_id(seller.id).balance == pytest.approx(0)
    assert Product.get_by_id(product.id).quantity == 5


def test_scanned_source_card_funds_a_merchant_payment(client, make_user):
    merchant = make_user("scanmerchant", balance=0)
    card_owner = make_user("scanmerchantcardowner", balance=500)
    payer = make_user("scanmerchantpayer", balance=100)
    card = DebitCard.create(card_owner.id, "Merchant Funding Card")
    payment = PaymentRequest.create(merchant.id, 75, "https://example.com/paid",
                                    merchant_name="Scanned Card Merchant")
    login(client, "scanmerchantpayer@example.com")

    response = client.post(f"/pay?q={payment.txn_code}", data={
        "payment_method": "debit_card",
        "source_qr": f"CFB-CARD:{card.card_token}",
        "card_pin": card.plain_pin,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(payer.id).balance == pytest.approx(100)
    assert User.get_by_id(card_owner.id).balance == pytest.approx(425)
    assert User.get_by_id(merchant.id).balance == pytest.approx(75)
    assert PaymentRequest.get_by_txn(payment.txn_code).status == "paid"


def test_scanned_source_card_funds_universal_pay(client, make_user):
    card_owner = make_user("scanuniversalcardowner", balance=500)
    payer = make_user("scanuniversalpayer", balance=100)
    recipient = make_user("scanuniversalrecipient", balance=0)
    card = DebitCard.create(card_owner.id, "Universal Funding Card")
    login(client, "scanuniversalpayer@example.com")

    page = client.get("/pay")
    assert page.status_code == 200
    html = page.data.decode()
    nonce = html.split('name="payment_nonce" value="', 1)[1].split('"', 1)[0]
    response = client.post("/pay", data={
        "amount": "40",
        "recipient": recipient.username,
        "source_type": "balance",
        "source_qr": f"CFB-CARD:{card.card_token}",
        "pin": card.plain_pin,
        "payment_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 200
    assert User.get_by_id(payer.id).balance == pytest.approx(100)
    assert User.get_by_id(card_owner.id).balance == pytest.approx(460)
    assert User.get_by_id(recipient.id).balance == pytest.approx(40)


def test_scanned_source_card_funds_cart_checkout(client, make_user):
    seller = make_user("scancartseller", balance=0)
    card_owner = make_user("scancartcardowner", balance=500)
    buyer = make_user("scancartbuyer", balance=200)
    card = DebitCard.create(card_owner.id, "Cart Funding Card")
    product = Product.create("Scanned Cart Widget", "Widget", 50, seller.id, quantity=5)
    CartItem.create(buyer.id, "product", product.id, 2)
    login(client, "scancartbuyer@example.com")
    nonce = _nonce(client, "/cart/checkout")

    response = client.post("/cart/checkout", data={
        "payment_method": "balance",
        "source_qr": f"CFB-CARD:{card.card_token}",
        "card_pin": card.plain_pin,
        "payment_nonce": nonce,
    }, follow_redirects=False)
    assert response.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(200)
    assert User.get_by_id(card_owner.id).balance == pytest.approx(382)
    assert User.get_by_id(seller.id).balance == pytest.approx(100)
    assert Product.get_by_id(product.id).quantity == 3
    assert CartItem.get_user_cart(buyer.id) == []
