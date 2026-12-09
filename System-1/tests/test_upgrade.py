"""Integration tests for the universal payment and business upgrade."""

from datetime import datetime, timedelta

import pytest
from werkzeug.datastructures import MultiDict

from models import (AutopaySchedule, Company, CompanyJob, DebitCard, EmploymentContract,
                    JobApplication, Movie, MovieAccessory, MovieBooking, PrepaidCard,
                    Showtime, User)
from tests.conftest import login
from utils.db import db


def _nonce(client, path="/pay"):
    page = client.get(path)
    assert page.status_code == 200
    return page.data.decode().split('name="payment_nonce" value="', 1)[1].split('"', 1)[0]


def test_debit_card_issue_pdf_qr_and_resolve(admin_client, client, make_user):
    user = make_user("debitowner", balance=250)
    other = make_user("debitpayer", balance=100)
    response = admin_client.post("/admin/cards/debit/create", data={
        "user_id": str(user.id), "card_holder_name": "Debit Owner",
        "daily_limit": "5000", "per_transaction_limit": "1000",
        "card_pin": "1234", "card_pin_confirm": "1234",
    }, follow_redirects=False)
    assert response.status_code == 302
    card = DebitCard.get_user_cards(user.id)[0]
    assert card.card_token and card.verify_pin("1234")
    admin_client.post("/auth/logout")
    login(client, "debitowner@example.com")
    page = client.get("/cards")
    assert page.status_code == 200
    assert b"Debit Cards" in page.data
    pdf = client.get(f"/cards/debit/{card.card_number}/pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    qr = client.get(f"/cards/debit/{card.card_number}/qr.png")
    assert qr.status_code == 200 and qr.data.startswith(b"\x89PNG")
    client.post("/auth/logout")
    login(client, "debitpayer@example.com")
    resolved = client.post("/api/cards/resolve", json={"qr_data": f"CFB-CARD:{card.card_token}"})
    payload = resolved.get_json()
    assert resolved.status_code == 200 and payload["success"]
    assert payload["recipient"]["card_type"] == "debit"
    assert "balance" not in payload["recipient"]


def test_universal_pay_from_bank_and_debit_card(client, make_user):
    payer = make_user("qrpayer", balance=100)
    receiver = make_user("qrreceiver", balance=0)
    receiver_card = DebitCard.create(receiver.id, "Receiver")
    payer_card = DebitCard.create(payer.id, "Payer")
    login(client, "qrpayer@example.com")

    nonce = _nonce(client)
    response = client.post("/pay", data={
        "payment_nonce": nonce, "recipient_qr": f"CFB-CARD:{receiver_card.card_token}",
        "amount": "25", "source_type": "balance", "purpose": "Lunch",
    })
    assert response.status_code == 200
    assert User.get_by_id(payer.id).balance == pytest.approx(75)
    assert User.get_by_id(receiver.id).balance == pytest.approx(25)

    nonce = _nonce(client)
    response = client.post("/pay", data={
        "payment_nonce": nonce, "recipient_qr": f"CFB-CARD:{receiver_card.card_token}",
        "amount": "20", "source_type": "debit", "source_id": payer_card.card_number,
        "pin": payer_card.plain_pin, "purpose": "Coffee",
    })
    assert response.status_code == 200
    assert User.get_by_id(payer.id).balance == pytest.approx(55)
    assert User.get_by_id(receiver.id).balance == pytest.approx(45)

    # Replaying the same form nonce must not move money again.
    replay = client.post("/pay", data={
        "payment_nonce": nonce, "recipient_qr": f"CFB-CARD:{receiver_card.card_token}",
        "amount": "20", "source_type": "debit", "source_id": payer_card.card_number,
        "pin": payer_card.plain_pin,
    })
    assert replay.status_code == 302
    assert User.get_by_id(payer.id).balance == pytest.approx(55)


def test_company_salary_is_atomic_and_does_not_duplicate(make_user):
    owner = make_user("companyowner", balance=1000)
    employee = make_user("companyemployee", balance=0)
    company = Company.create("Lania Widgets", "LNW", "Widgets", owner.id, 1000)
    past = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    contract = EmploymentContract.create(company.id, employee.id, "Engineer", 100, 7, past)

    first = EmploymentContract.process_due(datetime.utcnow())
    assert first["paid"] == 1
    assert User.get_by_id(owner.id).balance == pytest.approx(900)
    assert User.get_by_id(employee.id).balance == pytest.approx(100)
    second = EmploymentContract.process_due(datetime.utcnow())
    assert second["paid"] == 0
    assert User.get_by_id(owner.id).balance == pytest.approx(900)
    assert len([p for p in db.find_all("salary_payments") if p["contract_id"] == contract.id]) == 1


def test_autopay_is_idempotent(make_user):
    payer = make_user("autopayer", balance=100)
    receiver = make_user("autoreceiver", balance=0)
    past = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    schedule = AutopaySchedule.create(payer.id, "Weekly rent", "user", receiver.id,
                                      50, 7, past)
    first = AutopaySchedule.process_due(datetime.utcnow())
    assert first["paid"] == 1
    assert User.get_by_id(payer.id).balance == pytest.approx(50)
    assert User.get_by_id(receiver.id).balance == pytest.approx(50)
    second = AutopaySchedule.process_due(datetime.utcnow())
    assert second["paid"] == 0
    assert User.get_by_id(payer.id).balance == pytest.approx(50)
    assert schedule.id


def test_movie_booking_refund_pdf_and_validation(client, admin_client, make_user):
    user = make_user("movieuser", balance=1000)
    movie = Movie.create("The Lania Job", "A heist", 120, "PG")
    show = Showtime.create(movie.id, datetime.utcnow().isoformat(), "Screen 1", 250, 4, 5)
    MovieAccessory.create("Popcorn", 100, "Snacks")
    client.post("/auth/logout")
    login(client, "movieuser@example.com")
    assert client.get(f"/movies/showtime/{show.id}").status_code == 200
    data = MultiDict([("seats", "A1"), ("seats", "A2"),
                      ("source_type", "balance")])
    response = client.post(f"/movies/showtime/{show.id}", data=data)
    assert response.status_code == 302
    booking = MovieBooking.get_for_user(user.id)[0]
    assert booking.total == pytest.approx(500)
    assert User.get_by_id(user.id).balance == pytest.approx(500)
    assert {s["seat_label"]: s["status"] for s in show.seats()}["A1"] == "booked"
    pdf = client.get(f"/movies/bookings/{booking.id}/pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")

    client.post("/auth/logout")
    login(client, "admin@bank.com", "TestAdminPass123")
    admin_client.post("/admin/movies/validate", data={"booking_code": booking.booking_code})
    second = admin_client.post("/admin/movies/validate", data={"booking_code": booking.booking_code})
    assert b"already been used" in second.data

    client.post("/auth/logout")
    login(client, "movieuser@example.com")
    client.post(f"/movies/bookings/{booking.id}/cancel")
    assert User.get_by_id(user.id).balance == pytest.approx(500)
    assert {s["seat_label"]: s["status"] for s in show.seats()}["A1"] == "booked"
    assert MovieBooking.get_by_id(booking.id).status == "confirmed"

    second_booking = client.post(f"/movies/showtime/{show.id}", data=MultiDict([
        ("seats", "A3"), ("source_type", "balance")]))
    assert second_booking.status_code == 302
    active = MovieBooking.get_for_user(user.id)[0]
    client.post(f"/movies/bookings/{active.id}/cancel")
    assert User.get_by_id(user.id).balance == pytest.approx(500)
    assert {s["seat_label"]: s["status"] for s in show.seats()}["A3"] == "available"
    assert MovieBooking.get_by_id(active.id).status == "cancelled"


def test_company_job_application_and_hire(admin_client, client, make_user):
    owner = make_user("jobowner", balance=1000)
    applicant = make_user("jobapplicant", balance=0)
    company = Company.create("Hiring Co", "HIR", "Hiring", owner.id, 100)
    job = CompanyJob.create(company.id, "Analyst", "Analyse", 1, 100, 200)
    client.post("/auth/logout")
    login(client, "jobapplicant@example.com")
    response = client.post(f"/companies/{company.id}/jobs/{job.id}/apply", data={
        "skills": "Python", "qualifications": "Degree", "experience": "2 years",
        "message": "Hello",
    })
    assert response.status_code == 302
    application = JobApplication.get_for_user(applicant.id)[0]
    assert application.status == "submitted"

    client.post("/auth/logout")
    login(client, "jobowner@example.com")
    assert client.get(f"/companies/{company.id}/applications").status_code == 200
    client.post(f"/companies/{company.id}/applications/{application.id}/hire", data={
        "salary_amount": "150", "interval_days": "7",
    })
    contract = EmploymentContract.get_for_company(company.id)[0]
    assert contract.employee_id == applicant.id
    assert client.get(f"/companies/{company.id}/employees").status_code == 200
    client.post(f"/companies/{company.id}/employees/{contract.id}/update", data={
        "salary_amount": "175", "interval_days": "15", "position": "Senior Analyst",
    })
    assert EmploymentContract.get_by_id(contract.id).salary_amount == pytest.approx(175)
    client.post(f"/companies/{company.id}/employees/{contract.id}/pause")
    assert EmploymentContract.get_by_id(contract.id).status == "paused"
    assert client.get(f"/stocks/company/{company.id}").status_code == 200


def test_admin_passbook_and_new_reset(admin_client, make_user):
    user = make_user("passbookuser", balance=50)
    assert admin_client.get("/admin/passbook").status_code == 200
    pdf = admin_client.get("/admin/passbook/pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")

    receiver = make_user("resetreceiver", balance=0)
    DebitCard.create(user.id, "Reset Card")
    past = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    AutopaySchedule.create(user.id, "Reset autopay", "user", receiver.id, 5, 7, past)
    response = admin_client.post("/admin/reset_system", data={
        "confirmation": "RESET", "password": "TestAdminPass123",
    })
    assert response.status_code == 302
    assert db.count("debit_cards") == 0
    assert db.count("autopay_schedules") == 0
    assert db.count("users") == 1
    assert User.get_all()[0].balance == pytest.approx(0)


def test_debit_card_lifecycle_and_admin_pages(client, admin_client, make_user):
    from models import AutopaySchedule, CardRequest, DebitCard

    user = make_user("debitlife", balance=1000)
    receiver = make_user("debitreceiver", balance=0)

    client.post("/auth/logout")
    login(client, "debitlife@example.com")
    assert client.get("/cards/request").status_code == 200
    client.post("/cards/request", data={"card_type": "debit", "card_pin": "2468",
                                        "card_pin_confirm": "2468"})
    card_request = CardRequest.get_user_requests(user.id)[0]
    assert card_request.card_type == "debit"

    client.post("/auth/logout")
    login(client, "admin@bank.com", "TestAdminPass123")
    client.post(f"/admin/cards/requests/{card_request.id}/approve")
    card = DebitCard.get_user_cards(user.id)[0]
    assert card.is_active
    assert client.get("/admin/cards").status_code == 200
    assert client.get(f"/admin/cards/debit/{card.card_number}/edit").status_code == 200

    card.update_details(pin="1234")
    client.post("/auth/logout")
    login(client, "debitlife@example.com")
    assert client.get("/cards").status_code == 200
    pdf = client.get(f"/cards/debit/{card.card_number}/pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    client.post(f"/cards/debit/{card.card_number}/pin", data={
        "current_pin": "1234", "new_pin": "5678", "confirm_pin": "5678",
    })
    assert DebitCard.get_by_card_number(card.card_number).verify_pin("5678")
    assert client.get(f"/api/cards/validate/{card.card_number}").get_json()["type"] == "debit"

    AutopaySchedule.create(user.id, "Rent", "user", receiver.id, 10, 7)
    assert client.get("/autopay").status_code == 200

    client.post("/auth/logout")
    login(client, "admin@bank.com", "TestAdminPass123")
    assert client.get("/admin/autopay").status_code == 200
    assert client.get("/admin/payroll").status_code == 200
    client.post(f"/admin/cards/debit/{card.card_number}/archive")
    assert DebitCard.get_by_card_number(card.card_number).status == "archived"


def test_product_checkout_accepts_debit_card(client, make_user):
    from models import Product

    seller = make_user("debitseller", balance=0)
    buyer = make_user("debitbuyer", balance=200)
    product = Product.create("Debit Widget", "Widget", 50, seller.id, quantity=2)
    card = DebitCard.create(buyer.id, "Debit Buyer")
    login(client, "debitbuyer@example.com")

    page = client.get(f"/products/buy/{product.id}/confirm?quantity=1")
    assert page.status_code == 200
    assert card.card_number.encode() in page.data

    response = client.post(
        f"/products/buy/{product.id}/confirm?quantity=1",
        data={"payment_method": "debit_card", "card_number": card.card_number,
              "card_pin": card.plain_pin},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert User.get_by_id(buyer.id).balance == pytest.approx(150)
    assert User.get_by_id(seller.id).balance == pytest.approx(50)
    assert Product.get_by_id(product.id).quantity == 1


def test_merchant_payment_api_accepts_debit_card_and_enforces_limit(client, make_user):
    from models import PaymentRequest

    merchant = make_user("debitmerchant", balance=0)
    payer = make_user("debitmerchantpayer", balance=100)
    card = DebitCard.create(payer.id, "Merchant Payer")
    payment = PaymentRequest.create(merchant.id, 30, "https://example.com/paid",
                                    merchant_name="Test Merchant")
    login(client, "debitmerchantpayer@example.com")

    card.update_details(daily_limit=10)
    blocked = client.post(f"/pay?q={payment.txn_code}", data={
        "payment_method": "debit_card", "card_number": card.card_number,
        "card_pin": card.plain_pin,
    }, follow_redirects=True)
    assert blocked.status_code == 200
    assert User.get_by_id(payer.id).balance == pytest.approx(100)
    assert PaymentRequest.get_by_txn(payment.txn_code).status == "pending"

    card.update_details(daily_limit=5000, per_transaction_limit=1000)
    paid = client.post(f"/pay?q={payment.txn_code}", data={
        "payment_method": "debit_card", "card_number": card.card_number,
        "card_pin": card.plain_pin,
    }, follow_redirects=False)
    assert paid.status_code == 302
    assert User.get_by_id(payer.id).balance == pytest.approx(70)
    assert User.get_by_id(merchant.id).balance == pytest.approx(30)
    assert PaymentRequest.get_by_txn(payment.txn_code).status == "paid"


def test_product_checkout_enforces_debit_card_limits(client, make_user):
    from models import Product

    seller = make_user("limit seller", balance=0)
    buyer = make_user("limitbuyer", balance=500)
    product = Product.create("Limit Widget", "Widget", 100, seller.id, quantity=3)
    card = DebitCard.create(buyer.id, "Limit Buyer")
    card.update_details(daily_limit=50, per_transaction_limit=50)
    login(client, "limitbuyer@example.com")

    blocked = client.post(f"/products/buy/{product.id}/confirm?quantity=1", data={
        "payment_method": "debit_card", "card_number": card.card_number,
        "card_pin": card.plain_pin,
    }, follow_redirects=True)
    assert blocked.status_code == 200
    assert User.get_by_id(buyer.id).balance == pytest.approx(500)
    assert Product.get_by_id(product.id).quantity == 3
    assert db.find_all("orders") == []


def test_autopay_to_card_is_atomic_and_rolls_back(client, make_user):
    from datetime import datetime, timedelta

    payer = make_user("autopayer", balance=100)
    recipient = make_user("cardreceiver", balance=0)
    card = PrepaidCard.create(recipient.id, 0)
    schedule = AutopaySchedule.create(
        payer.id, "Card autopay", "card", card.card_number, 30, 7,
        (datetime.utcnow() - timedelta(minutes=1)).isoformat(),
    )
    results = AutopaySchedule.process_due()
    assert results["paid"] == 1
    assert User.get_by_id(payer.id).balance == pytest.approx(70)
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(30)
    assert AutopaySchedule.get_by_id(schedule.id).status == "active"

    poor = make_user("poorautopayer", balance=10)
    failing = AutopaySchedule.create(
        poor.id, "Too expensive", "card", card.card_number, 500, 7,
        (datetime.utcnow() - timedelta(minutes=1)).isoformat(),
    )
    results = AutopaySchedule.process_due()
    assert results["failed"] == 1
    assert User.get_by_id(poor.id).balance == pytest.approx(10)
    assert PrepaidCard.get_by_card_number(card.card_number).balance == pytest.approx(30)
    assert AutopaySchedule.get_by_id(failing.id).last_error
