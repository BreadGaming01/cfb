import io

from models import APIToken, Company, Course, Movie, Product, Showtime, User
from models_extra import CompanyJob
from tests.conftest import login


def test_stock_buy_sell_and_portfolio(client, make_user):
    owner = make_user("stockowner", balance=1000)
    buyer = make_user("stockbuyer", balance=1000)
    company = Company.create("Acme", "ACME", "Test company", owner.id, 1000)
    login(client, buyer.email)
    response = client.post(f"/api/v1/stocks/company/{company.id}/buy", json={"shares": 5})
    assert response.status_code == 200, response.get_json()
    assert User.get_by_id(buyer.id).balance == 995.0
    portfolio = client.get("/api/v1/stocks/portfolio").get_json()["data"]
    assert portfolio["holdings"][0]["shares"] == 5
    response = client.post(f"/api/v1/stocks/company/{company.id}/sell", json={"shares": 2})
    assert response.status_code == 200, response.get_json()
    assert abs(User.get_by_id(buyer.id).balance - 997.01) < 0.02
    assert abs(User.get_by_id(owner.id).balance - 1002.99) < 0.02


def test_stock_rejects_insufficient_balance(client, make_user):
    owner = make_user("stockowner2", balance=10000)
    buyer = make_user("stockbuyer2", balance=1)
    company = Company.create("Expensive", "EXP", "Pricey", owner.id, 100)
    login(client, buyer.email)
    response = client.post(f"/api/v1/stocks/company/{company.id}/buy", json={"shares": 1})
    assert response.status_code == 400
    assert User.get_by_id(buyer.id).balance == 1.0


def test_course_checkout_enrolls_once(client, make_user):
    creator = make_user("teacher", balance=0)
    student = make_user("student", balance=500)
    course = Course.create("Finance", "Learn finance", creator.id, 100)
    login(client, student.email)
    first = client.post(f"/api/v1/courses/{course.id}/checkout", json={"source_type": "balance"})
    assert first.status_code == 200, first.get_json()
    second = client.post(f"/api/v1/courses/{course.id}/checkout", json={"source_type": "balance"})
    assert second.status_code == 409
    assert User.get_by_id(student.id).balance == 400.0
    assert User.get_by_id(creator.id).balance == 100.0


def test_course_idempotency_key_is_scoped_per_user(client, make_user):
    creator = make_user("coursecreator", balance=0)
    first = make_user("coursebuyer1", balance=500)
    second = make_user("coursebuyer2", balance=500)
    course = Course.create("Scoped Idempotency", "Per-user keys", creator.id, 100)
    headers = {"Idempotency-Key": "shared-browser-key"}
    login(client, first.email)
    assert client.post(f"/api/v1/courses/{course.id}/checkout", json={"source_type": "balance"},
                       headers=headers).status_code == 200
    client.post("/api/v1/auth/logout")
    login(client, second.email)
    response = client.post(f"/api/v1/courses/{course.id}/checkout", json={"source_type": "balance"},
                           headers=headers)
    assert response.status_code == 200, response.get_json()
    assert User.get_by_id(first.id).balance == 400.0
    assert User.get_by_id(second.id).balance == 400.0
    assert User.get_by_id(creator.id).balance == 200.0


def test_movie_booking_and_cancel_refunds(client, make_user):
    user = make_user("cinephile", balance=1000)
    movie = Movie.create("Test Film", "A film", 120, "PG")
    showtime = Showtime.create(movie.id, "2027-01-01T18:00:00", price=250, rows=2, cols=2)
    login(client, user.email)
    response = client.post(f"/api/v1/movies/showtimes/{showtime.id}/book",
                           json={"seats": ["A1"], "source_type": "balance"})
    assert response.status_code == 201, response.get_json()
    assert User.get_by_id(user.id).balance == 750.0
    booking = response.get_json()["data"]["booking"]
    duplicate = client.post(f"/api/v1/movies/showtimes/{showtime.id}/book",
                            json={"seats": ["A1"], "source_type": "balance"})
    assert duplicate.status_code == 400
    cancelled = client.post(f"/api/v1/movies/bookings/{booking['id']}/cancel")
    assert cancelled.status_code == 200, cancelled.get_json()
    assert User.get_by_id(user.id).balance == 1000.0


def test_cart_checkout_credits_seller_and_reduces_stock(client, make_user):
    seller = make_user("seller", balance=0)
    buyer = make_user("buyer", balance=500)
    product = Product.create("Widget", "A widget", 50, seller.id, 5)
    login(client, buyer.email)
    assert client.post("/api/v1/cart/add", json={"product_id": product.id, "quantity": 2}).status_code == 200
    response = client.post("/api/v1/cart/checkout", json={"source_type": "balance"})
    assert response.status_code == 200, response.get_json()
    assert User.get_by_id(buyer.id).balance == 382.0
    assert User.get_by_id(seller.id).balance == 100.0
    assert Product.get_by_id(product.id).quantity == 3


def test_games_are_server_authoritative(client, make_user):
    user = make_user("player", balance=100)
    login(client, user.email)
    response = client.post("/api/v1/games/coin-flip/play", json={"bet": 10, "choice": "heads"})
    assert response.status_code == 200, response.get_json()
    assert User.get_by_id(user.id).balance in (90.0, 110.0)


def test_employment_apply_and_owner_visibility(client, make_user):
    owner = make_user("employer", balance=100)
    applicant = make_user("applicant", balance=100)
    company = Company.create("Employer Co", "EMP", "Hiring", owner.id, 100)
    job = CompanyJob.create(company.id, "Analyst", "Analyse", 1, 100, 200)
    login(client, applicant.email)
    response = client.post(f"/api/v1/employment/jobs/{job.id}/apply",
                           json={"position": "Analyst", "skills": "Python"})
    assert response.status_code == 201, response.get_json()
    client.get("/auth/logout")
    login(client, owner.email)
    data = client.get(f"/api/v1/employment/company/{company.id}").get_json()["data"]
    assert len(data["applications"]) == 1


def test_payment_request_create_and_pay(client, make_user):
    merchant = make_user("merchant", balance=0)
    payer = make_user("payer", balance=500)
    token = APIToken.create(merchant.id, "Store", "Store")
    login(client, merchant.email)
    created = client.post("/api/v1/developer/payment-requests", json={
        "token": token.token, "amount": 25, "final_url": "https://example.com/paid",
        "session_key": "sess-1",
    })
    assert created.status_code == 201, created.get_json()
    txn = created.get_json()["data"]["payment_request"]["txn"]
    client.get("/auth/logout")
    login(client, payer.email)
    paid = client.post(f"/api/v1/developer/payment-requests/{txn}/pay",
                       json={"source_type": "balance"})
    assert paid.status_code == 200, paid.get_json()
    assert User.get_by_id(payer.id).balance == 475.0
    assert User.get_by_id(merchant.id).balance == 25.0


def test_admin_endpoints_require_admin(client, make_user):
    user = make_user("plainuser", balance=10)
    login(client, user.email)
    assert client.get("/api/v1/admin/cards").status_code == 403
    assert client.get("/api/v1/admin/identity").status_code == 403
    assert client.post("/api/v1/admin/bulk/accounts", json={"count": 1}).status_code == 403


def test_admin_identity_and_bulk(client, admin_client, make_user):
    user = make_user("target", balance=10)
    response = admin_client.post(f"/api/v1/admin/identity/{user.id}/generate",
                                 json={"regenerate": True})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["data"]["card"]["user_id"] == user.id
    bulk = admin_client.post("/api/v1/admin/bulk/accounts",
                             json={"count": 2, "prefix": "batch", "opening_balance": 5})
    assert bulk.status_code == 201, bulk.get_json()
    assert bulk.get_json()["data"]["created_count"] == 2


def test_profile_photo_upload(client, make_user):
    from PIL import Image
    user = make_user("photo", balance=10)
    login(client, user.email)
    image = Image.new("RGB", (20, 20), "blue")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    response = client.post("/api/v1/auth/photo",
                           data={"photo": (buffer, "me.png")},
                           content_type="multipart/form-data")
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["data"]["user"]["profile_photo"].startswith("profile_photos/")


def test_admin_read_endpoints(admin_client):
    for path in ("/api/v1/admin/cards", "/api/v1/admin/payroll",
                 "/api/v1/admin/stocks", "/api/v1/admin/movies",
                 "/api/v1/admin/bulk/summary"):
        response = admin_client.get(path)
        assert response.status_code == 200, (path, response.get_json())
