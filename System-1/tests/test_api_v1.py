"""Contract tests for the versioned Android API."""

from models import APIToken, Company, CreditCard, DebitCard, Product, ShareHolding, User
from utils.db import db


def api_login(client, email, password="UserPass123"):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.get_json()
    return response.get_json()["data"]


def test_health_is_public(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.get_json()
    assert body["success"] is True
    assert body["data"]["api_version"] == "1.0"
    assert response.headers["X-Request-ID"]


def test_login_me_logout(client, make_user):
    make_user("alice", balance=125.50)
    data = api_login(client, "alice@example.com")
    assert data["user"]["username"] == "alice"
    assert data["csrf_token"]
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.get_json()["data"]["user"]["balance"] == 125.5
    logout = client.post("/api/v1/auth/logout")
    assert logout.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_transfer_is_atomic_and_idempotent(client, make_user):
    sender = make_user("sender", balance=100)
    make_user("recipient")
    api_login(client, "sender@example.com")
    payload = {"recipient_type": "username", "recipient": "recipient", "amount": 30,
               "description": "test"}
    first = client.post("/api/v1/transfers", json=payload,
                        headers={"Idempotency-Key": "same-key"})
    assert first.status_code == 201, first.get_json()
    second = client.post("/api/v1/transfers", json=payload,
                         headers={"Idempotency-Key": "same-key"})
    assert second.status_code == 201
    assert User.get_by_id(sender.id).balance == 70
    assert User.get_by_username("recipient").balance == 30
    recipient_payload = client.post("/api/v1/transfers", json={
        "recipient_type": "username", "recipient": "recipient",
        "amount": 1}).get_json()["data"]["recipient"]
    assert "balance" not in recipient_payload
    assert first.get_json()["data"]["transfer"]["debit_reference"] == \
        second.get_json()["data"]["transfer"]["debit_reference"]


def test_transfer_rejects_insufficient_balance(client, make_user):
    make_user("poor", balance=5)
    make_user("rich")
    api_login(client, "poor@example.com")
    response = client.post("/api/v1/transfers", json={
        "recipient_type": "username", "recipient": "rich", "amount": 10})
    assert response.status_code == 409
    assert response.get_json()["success"] is False


def test_qr_resolve_and_payment(client, make_user):
    sender = make_user("qrpayer", balance=50)
    recipient = make_user("qrpayee")
    api_login(client, "qrpayer@example.com")
    payload = f"CFB-PAY:{recipient.id}:12.5:Coffee"
    resolved = client.post("/api/v1/payments/resolve-qr", json={"qr_data": payload})
    assert resolved.status_code == 200
    assert resolved.get_json()["data"]["recipient"]["username"] == "qrpayee"
    paid = client.post("/api/v1/payments/qr", json={
        "qr_data": payload, "amount": 12.5, "source_type": "balance",
        "purpose": "Coffee"})
    assert paid.status_code == 201, paid.get_json()
    assert User.get_by_id(sender.id).balance == 37.5
    assert User.get_by_id(recipient.id).balance == 12.5


def test_cards_and_passbook_pdf(client, make_user):
    user = make_user("cardholder", balance=100)
    DebitCard.create(user.id, "Card Holder", pin="1234")
    api_login(client, "cardholder@example.com")
    cards = client.get("/api/v1/cards")
    assert cards.status_code == 200
    assert len(cards.get_json()["data"]) == 1
    card = cards.get_json()["data"][0]
    assert card["type"] == "debit"
    real = DebitCard.get_user_cards(user.id)[0]
    detail = client.get(f"/api/v1/cards/debit/{real.card_number}?include_pin=1")
    assert detail.status_code == 200
    assert detail.get_json()["data"]["card"]["pin"] == "1234"
    pdf = client.get("/api/v1/passbook/pdf")
    assert pdf.status_code == 200
    assert pdf.data.startswith(b"%PDF-")


def test_user_cannot_access_admin_api(client, make_user):
    make_user("normal", balance=10)
    api_login(client, "normal@example.com")
    response = client.get("/api/v1/admin/summary")
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "admin_required"


def test_admin_can_list_users_and_reset(client, make_user):
    make_user("normal", balance=10)
    api_login(client, "admin@bank.com", "TestAdminPass123")
    users = client.get("/api/v1/admin/users")
    assert users.status_code == 200
    assert any(item["username"] == "normal" for item in users.get_json()["data"])
    bad = client.post("/api/v1/admin/reset", json={"confirmation": "nope",
                                                   "password": "TestAdminPass123"})
    assert bad.status_code == 400
    good = client.post("/api/v1/admin/reset", json={"confirmation": "RESET",
                                                    "password": "TestAdminPass123"})
    assert good.status_code == 200, good.get_json()
    assert User.get_by_email("admin@bank.com") is not None
    assert client.get("/api/v1/auth/me").status_code == 200
    client.post("/api/v1/auth/logout")
    assert api_login(client, "admin@bank.com", "TestAdminPass123")["user"]["is_admin"]


def test_csrf_is_enforced_when_enabled(flask_app, client):
    flask_app.config["CSRF_ENABLED"] = True
    try:
        no_token = client.post("/api/v1/auth/login",
                               json={"email": "admin@bank.com",
                                     "password": "TestAdminPass123"})
        assert no_token.status_code == 400
        token = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
        good = client.post("/api/v1/auth/login",
                           json={"email": "admin@bank.com",
                                 "password": "TestAdminPass123"},
                           headers={"X-CSRF-Token": token})
        assert good.status_code == 200, good.get_json()
    finally:
        flask_app.config["CSRF_ENABLED"] = False


def test_card_detail_by_id_for_owner(client, make_user):
    user = make_user("byid", balance=10)
    card = DebitCard.create(user.id, "Card Holder", pin="4321")
    api_login(client, "byid@example.com")
    response = client.get(f"/api/v1/cards/id/{card.id}?include_pin=1")
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["data"]["card"]["card_number"] == card.card_number
    assert response.get_json()["data"]["card"]["pin"] == "4321"


def test_hidden_money_requires_admin_and_is_audited(client, make_user):
    target = make_user("hidden-target", balance=0)
    api_login(client, "hidden-target@example.com")
    forbidden = client.post("/api/v1/admin/hidden-money",
                            json={"user_id": target.id, "amount": 5, "reason": "x"})
    assert forbidden.status_code == 403
    client.post("/api/v1/auth/logout")
    api_login(client, "admin@bank.com", "TestAdminPass123")
    headers = {"Idempotency-Key": "hidden-credit-test-1"}
    credit = client.post("/api/v1/admin/hidden-money",
                         json={"user_id": target.id, "amount": 25, "reason": "test credit"},
                         headers=headers)
    assert credit.status_code == 201, credit.get_json()
    assert User.get_by_id(target.id).balance == 25
    replay = client.post("/api/v1/admin/hidden-money",
                         json={"user_id": target.id, "amount": 25, "reason": "test credit"},
                         headers=headers)
    assert replay.status_code == 200, replay.get_json()
    assert User.get_by_id(target.id).balance == 25
    other = make_user("hidden-target-2", balance=0)
    scoped = client.post("/api/v1/admin/hidden-money",
                         json={"user_id": other.id, "amount": 40, "reason": "second target"},
                         headers=headers)
    assert scoped.status_code == 201, scoped.get_json()
    assert User.get_by_id(other.id).balance == 40
    listing = client.get("/api/v1/admin/hidden-money")
    assert listing.status_code == 200
    assert listing.get_json()["data"]["total_injected"] == 65


def test_admin_deposit_and_withdraw_idempotency_replay(client, make_user):
    target = make_user("admin-idem-target", balance=0)
    api_login(client, "admin@bank.com", "TestAdminPass123")
    headers = {"Idempotency-Key": "admin-idem-1"}
    for _ in range(2):
        response = client.post(f"/api/v1/admin/users/{target.id}/deposit",
                               json={"amount": 30}, headers=headers)
        assert response.status_code == 200, response.get_json()
    assert User.get_by_id(target.id).balance == 30
    for _ in range(2):
        response = client.post(f"/api/v1/admin/users/{target.id}/withdraw",
                               json={"amount": 10}, headers=headers)
        assert response.status_code == 200, response.get_json()
    assert User.get_by_id(target.id).balance == 20


def test_admin_api_delete_cascades_owned_records(client, make_user):
    owner = make_user("apideleteowner", balance=100)
    company = Company.create("API Delete Corp", "ADL", "Delete test", owner.id, 10)
    ShareHolding.create(owner.id, company.id, 10)
    product = Product.create("API Delete Product", "Disposable", 10, owner.id, quantity=1)
    token = APIToken.create(owner.id, "API delete key", "Delete merchant")
    api_login(client, "admin@bank.com", "TestAdminPass123")
    response = client.delete(f"/api/v1/admin/users/{owner.id}")
    assert response.status_code == 200, response.get_json()
    assert User.get_by_id(owner.id) is None
    assert db.find_one("companies", {"id": company.id}) is None
    assert db.find_one("share_holdings", {"company_id": company.id}) is None
    assert db.find_one("products", {"id": product.id}) is None
    assert db.find_one("api_tokens", {"id": token.id}) is None
