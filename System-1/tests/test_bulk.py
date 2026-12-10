"""Functional tests for the administrator bulk-management module."""

import io
import re
import shutil
import subprocess

import pytest

from models import CreditCard, User
from models_extra import DebitCard
from utils.bulk_service import (cards_for_users, create_accounts, create_cards,
                                get_credentials)
from utils.db import db
from utils.ledger import LedgerError, charge_card


def _batch(kind="accounts"):
    rows = [row for row in db.find_all("bulk_batches") if row.get("kind") == kind]
    return rows[-1]


def _pdf_pages(payload):
    return len(re.findall(rb"/Type\s*/Page\b", payload))


def test_bulk_pages_require_admin(admin_client, client, make_user):
    make_user("bulknormal")
    assert admin_client.get("/admin/bulk").status_code == 200
    assert admin_client.get("/admin/bulk/accounts").status_code == 200
    assert admin_client.get("/admin/bulk/cards").status_code == 200
    client.get("/auth/logout")
    client.post("/auth/login", data={"email": "bulknormal@example.com",
                                     "password": "UserPass123"})
    assert client.get("/admin/bulk").status_code == 302
    assert client.post("/admin/bulk/cards/pdf", data={
        "target": "all", "include_pin": "1", "layout": "4",
    }).status_code == 302


def test_bulk_account_generation_route_creates_unique_accounts_and_credentials(admin_client):
    response = admin_client.post("/admin/bulk/accounts/generate", data={
        "count": "10", "prefix": "batch", "email_domain": "example.com",
        "account_type": "premium", "account_category": "vip",
        "opening_balance": "125.50", "permissions": ["transfers", "cards"],
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"Generation summary" in response.data

    batch = _batch("accounts")
    assert batch["requested"] == 10
    assert batch["created_count"] == 10
    assert batch["failed_count"] == 0
    assert len(set(batch["account_numbers"])) == 10
    assert len(set(batch["user_ids"])) == 10

    users = [User.get_by_id(uid) for uid in batch["user_ids"]]
    assert all(user.account_type == "premium" for user in users)
    assert all(user.account_category == "vip" for user in users)
    assert all(user.must_change_password for user in users)
    assert all(user.balance == pytest.approx(125.50) for user in users)
    assert len({user.cif_number for user in users}) == 10
    assert all(user.permissions == ["transfers", "cards"] for user in users)

    record, credentials = get_credentials(batch["batch_id"])
    assert record and len(credentials) == 10
    assert all(row["temporary_password"] for row in credentials)
    assert not any("pin" in row for row in credentials)


def test_temporary_password_forces_profile_password_change(client, admin_client):
    admin_client.post("/admin/bulk/accounts/generate", data={"count": "1"})
    batch = _batch("accounts")
    _, credentials = get_credentials(batch["batch_id"])
    row = credentials[0]
    client.get("/auth/logout")
    login = client.post("/auth/login", data={"email": row["email"],
                                             "password": row["temporary_password"]})
    assert login.status_code == 302
    assert "/auth/profile" in login.headers["Location"]
    response = client.post("/auth/profile", data={
        "username": row["username"], "email": row["email"],
        "current_password": row["temporary_password"],
        "new_password": "NewPrivatePass123", "confirm_password": "NewPrivatePass123",
    }, follow_redirects=True)
    assert response.status_code == 200
    user = User.get_by_username(row["username"])
    assert user.must_change_password is False
    assert user.check_password("NewPrivatePass123")


def test_csv_import_creates_accounts(admin_client):
    payload = (
        "full_name,username,email,opening_balance,account_type\n"
        "Asha Kumar,asha.csv,asha.csv@example.com,40,standard\n"
        "Ravi Singh,ravi.csv,ravi.csv@example.com,0,savings\n"
    ).encode("utf-8")
    response = admin_client.post("/admin/bulk/accounts/import", data={
        "import_file": (io.BytesIO(payload), "accounts.csv"),
        "account_type": "standard", "account_category": "retail",
    }, content_type="multipart/form-data", follow_redirects=True)
    assert response.status_code == 200
    assert User.get_by_username("asha.csv").balance == pytest.approx(40)
    assert User.get_by_username("ravi.csv").account_type == "savings"


def test_bulk_account_actions_and_confirmation(admin_client, make_user):
    first = make_user("bulkaction1", balance=10)
    second = make_user("bulkaction2", balance=20)
    response = admin_client.post("/admin/bulk/accounts/action", data={
        "user_ids": [str(first.id), str(second.id)], "action": "freeze",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert User.get_by_id(first.id).account_status == "frozen"
    assert User.get_by_id(second.id).is_frozen is True

    admin_client.post("/admin/bulk/accounts/action", data={
        "user_ids": [str(first.id)], "action": "unfreeze"})
    assert User.get_by_id(first.id).account_status == "active"

    admin_client.post("/admin/bulk/accounts/action", data={
        "user_ids": [str(first.id)], "action": "adjust_balance",
        "amount": "15.25", "description": "Bulk bonus"})
    assert User.get_by_id(first.id).balance == pytest.approx(25.25)

    admin_client.post("/admin/bulk/accounts/action", data={
        "user_ids": [str(first.id)], "action": "notify",
        "notice_title": "Bulk notice", "notice_message": "Hello"})
    assert any(notice.get("recipient_id") == first.id for notice in db.find_all("notices"))

    admin_client.post("/admin/bulk/accounts/action", data={
        "user_ids": [str(second.id)], "action": "delete", "confirm_delete": "NO"})
    assert User.get_by_id(second.id) is not None
    admin_client.post("/admin/bulk/accounts/action", data={
        "user_ids": [str(second.id)], "action": "delete", "confirm_delete": "DELETE"})
    assert User.get_by_id(second.id) is None


def test_bulk_card_generation_links_cards_and_prevents_duplicates(admin_client, make_user):
    users = [make_user(f"bulkcard{i}", balance=100) for i in range(3)]
    response = admin_client.post("/admin/bulk/cards/generate", data={
        "target": "selected", "user_ids": [str(user.id) for user in users],
        "design": "premium", "is_premium": "1", "expiry_months": "24",
        "daily_limit": "1000", "per_transaction_limit": "500",
    }, follow_redirects=True)
    assert response.status_code == 200
    cards = DebitCard.get_all()
    assert len(cards) == 3
    assert {card.user_id for card in cards} == {user.id for user in users}
    assert all(card.activation_status == "pending" and card.pin_set is False for card in cards)
    assert all(card.design == "premium" and card.is_premium for card in cards)

    batch = _batch("cards")
    _, credentials = get_credentials(batch["batch_id"])
    assert len(credentials) == 3
    assert all(len(row["initial_pin"]) == 4 for row in credentials)

    again = admin_client.post("/admin/bulk/cards/generate", data={
        "target": "selected", "user_ids": [str(user.id) for user in users],
    }, follow_redirects=True)
    assert again.status_code == 200
    assert len(DebitCard.get_all()) == 3
    assert _batch("cards")["duplicate_count"] == 3


def test_pending_bulk_card_cannot_charge_until_activated(admin_client, make_user):
    user = make_user("pendingcharge", balance=100)
    admin_client.post("/admin/bulk/cards/generate", data={
        "target": "selected", "user_ids": [str(user.id)]})
    card = DebitCard.get_all()[0]
    _, credentials = get_credentials(_batch("cards")["batch_id"])
    initial_pin = credentials[0]["initial_pin"]
    with pytest.raises(LedgerError, match="activated"):
        with db.atomic() as data:
            charge_card(data, user.id, "debit", card.card_number, 5,
                        "Pending card test", pin=initial_pin)

    assert card.update_details(pin="4321")
    with db.atomic() as data:
        result = charge_card(data, user.id, "debit", card.card_number, 5,
                             "Activated card test", pin="4321")
    assert result["success"] is True
    assert User.get_by_id(user.id).balance == pytest.approx(95)


def test_card_pdf_all_layouts_and_page_counts(admin_client, make_user):
    users = [make_user(f"pdfbulk{i}", balance=50) for i in range(4)]
    admin_client.post("/admin/bulk/cards/generate", data={
        "target": "selected", "user_ids": [str(user.id) for user in users]})
    for layout, per_page in [("1", 1), ("2", 2), ("4", 4), ("8", 8)]:
        for orientation in ("portrait", "landscape"):
            response = admin_client.post("/admin/bulk/cards/pdf", data={
                "user_ids": [str(user.id) for user in users],
                "layout": layout, "orientation": orientation,
                "design": "classic", "ensure_cards": "1", "cutting_guides": "1",
            })
            assert response.status_code == 200
            assert response.data.startswith(b"%PDF")
            assert _pdf_pages(response.data) == (len(users) + per_page - 1) // per_page


def test_bulk_debit_and_credit_cards_for_admins_and_eight_per_page(admin_client, make_user):
    users = [make_user(f"multicard{i}", balance=100) for i in range(5)]
    admin = User.get_by_username("admin")
    ids = [str(user.id) for user in users] + [str(admin.id)]
    response = admin_client.post("/admin/bulk/cards/generate", data={
        "target": "selected", "user_ids": ids, "card_type": "both",
        "include_admins": "1", "design": "premium", "is_premium": "1",
        "expiry_months": "24", "daily_limit": "1000",
        "per_transaction_limit": "500", "credit_limit": "250000",
        "interest_rate": "20",
    }, follow_redirects=True)
    assert response.status_code == 200

    debit_cards = DebitCard.get_all()
    credit_cards = CreditCard.get_all()
    assert len(debit_cards) == 6
    assert len(credit_cards) == 6
    assert {card.user_id for card in debit_cards} == {int(uid) for uid in ids}
    assert {card.user_id for card in credit_cards} == {int(uid) for uid in ids}
    assert all(card.credit_limit == pytest.approx(250000) for card in credit_cards)
    assert all(card.interest_rate == pytest.approx(20) for card in credit_cards)
    assert all(card.activation_status == "pending" and card.pin_set is False
               for card in credit_cards)

    batch = _batch("cards")
    assert batch["card_type"] == "both"
    assert batch["created_count"] == 12
    _, credentials = get_credentials(batch["batch_id"])
    assert len(credentials) == 12
    assert {row["card_type"] for row in credentials} == {"debit", "credit"}

    pdf = admin_client.post("/admin/bulk/cards/pdf", data={
        "user_ids": ids, "card_type": "both", "layout": "8",
        "orientation": "portrait", "design": "classic", "ensure_cards": "0",
        "cutting_guides": "1",
    })
    assert pdf.status_code == 200
    assert pdf.data.startswith(b"%PDF")
    assert _pdf_pages(pdf.data) == 2
    if shutil.which("pdftotext"):
        text = subprocess.run(["pdftotext", "-layout", "-", "-"], input=pdf.data,
                              stdout=subprocess.PIPE, check=True).stdout.decode("utf-8")
        pages = [page for page in text.split("\f") if page.strip()]
        assert len(pages) == 2
        grouped = {
            " ".join(card.card_number[i:i + 4]
                     for i in range(0, len(card.card_number), 4))
            for card in debit_cards + credit_cards
        }
        assert sum(1 for number in grouped if number in pages[0]) == 8
        assert "CREDIT" in text and "DEBIT" in text

    credit_page = admin_client.get("/admin/bulk/cards?card_type=credit")
    assert credit_page.status_code == 200
    assert b"Credit cards" in credit_page.data
    assert credit_cards[0].card_number.encode() in credit_page.data

    suspended = admin_client.post("/admin/bulk/cards/action", data={
        "card_type": "credit", "card_ids": [str(credit_cards[0].id)],
        "action": "suspend",
    }, follow_redirects=True)
    assert suspended.status_code == 200
    assert CreditCard.get_by_card_number(credit_cards[0].card_number).status == "suspended"
    admin_client.post("/admin/bulk/cards/action", data={
        "card_type": "credit", "card_ids": [str(credit_cards[0].id)],
        "action": "activate",
    }, follow_redirects=True)

    print_all = admin_client.post("/admin/bulk/cards/print-all", data={
        "card_type": "both", "include_admins": "1", "layout": "8",
        "orientation": "portrait", "design": "classic", "cutting_guides": "1",
    })
    assert print_all.status_code == 200
    assert print_all.data.startswith(b"%PDF")
    assert _pdf_pages(print_all.data) == 2

    credit_card = credit_cards[0]
    _, credentials = get_credentials(batch["batch_id"])
    initial_pin = next(row["initial_pin"] for row in credentials
                       if row["card_number"] == credit_card.card_number)
    assert credit_card.verify_pin(initial_pin)
    assert credit_card.update_details(pin="4321")
    refreshed = CreditCard.get_by_card_number(credit_card.card_number)
    assert refreshed.activation_status == "active"
    assert refreshed.pin_set is True
    assert refreshed.verify_pin("4321")


def test_bulk_pin_pdf_is_admin_opt_in_and_audited(admin_client, make_user):
    users = [make_user(f"pinprint{i}", balance=75) for i in range(2)]
    admin_client.post("/admin/bulk/cards/generate", data={
        "target": "selected", "user_ids": [str(user.id) for user in users]})
    batch = _batch("cards")
    _, credentials = get_credentials(batch["batch_id"])
    pins = {row["card_number"]: row["initial_pin"] for row in credentials}
    cards = [next(card for card in DebitCard.get_all() if card.user_id == user.id)
             for user in users]
    assert all(card.card_number in pins for card in cards)

    default = admin_client.post("/admin/bulk/cards/pdf", data={
        "user_ids": [str(user.id) for user in users], "layout": "1",
        "orientation": "portrait", "design": "classic", "ensure_cards": "1",
        "cutting_guides": "1",
    })
    assert default.status_code == 200
    assert default.data.startswith(b"%PDF")
    default_audit = db.find_all("audit_log")[-1]
    assert default_audit["action"] == "bulk_cards_pdf_created"
    assert default_audit["details"]["include_pin"] == "False"

    included = admin_client.post("/admin/bulk/cards/pdf", data={
        "user_ids": [str(user.id) for user in users], "layout": "1",
        "orientation": "portrait", "design": "classic", "ensure_cards": "1",
        "cutting_guides": "1", "include_pin": "1",
    })
    assert included.status_code == 200
    assert included.data.startswith(b"%PDF")
    included_audit = db.find_all("audit_log")[-1]
    assert included_audit["action"] == "bulk_cards_pdf_created"
    assert included_audit["details"]["include_pin"] == "True"

    if shutil.which("pdftotext"):
        text = subprocess.run(
            ["pdftotext", "-layout", "-", "-"], input=included.data,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
        ).stdout.decode("utf-8")
        assert "CONFIDENTIAL - CONTAINS CARD PINS" in text
        pages = [page for page in text.split("\f") if page.strip()]
        assert len(pages) == len(cards)
        for card in cards:
            grouped = " ".join(card.card_number[i:i + 4]
                               for i in range(0, len(card.card_number), 4))
            page = next((item for item in pages if grouped in item), None)
            assert page is not None
            assert "CARD PIN" in page
            assert pins[card.card_number] in page


def test_bulk_pin_pdf_refuses_cards_without_print_pin(admin_client, make_user):
    user = make_user("pinmissing", balance=25)
    admin_client.post("/admin/bulk/cards/generate", data={
        "target": "selected", "user_ids": [str(user.id)]})
    card = next(card for card in DebitCard.get_all() if card.user_id == user.id)
    db.update_one("debit_cards", {"id": card.id}, {"pin_print_enc": None})

    response = admin_client.post("/admin/bulk/cards/pdf", data={
        "user_ids": [str(user.id)], "layout": "4", "ensure_cards": "1",
        "include_pin": "1",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"no printable PIN is stored" in response.data


def test_preview_and_print_all_workflow(admin_client, make_user):
    users = [make_user(f"previewall{i}", balance=25) for i in range(2)]
    preview = admin_client.post("/admin/bulk/cards/preview", data={
        "target": "all", "ensure_cards": "1", "layout": "4",
        "orientation": "portrait", "design": "classic"})
    assert preview.status_code == 200
    assert b"Card preview" in preview.data
    assert b"bulk-card" in preview.data

    pdf = admin_client.post("/admin/bulk/cards/print-all", data={
        "layout": "4", "orientation": "portrait", "design": "classic",
        "cutting_guides": "1"})
    assert pdf.status_code == 200
    assert pdf.data.startswith(b"%PDF")
    assert len(DebitCard.get_all()) >= len(users)


def test_credential_report_is_one_time(admin_client):
    admin_client.post("/admin/bulk/accounts/generate", data={"count": "3"})
    batch = _batch("accounts")
    page = admin_client.get(f"/admin/bulk/credentials/{batch['batch_id']}")
    assert page.status_code == 200
    assert b"Temporary password" in page.data
    download = admin_client.get(f"/admin/bulk/credentials/{batch['batch_id']}/download")
    assert download.status_code == 200
    assert download.data.startswith(b"\xef\xbb\xbf")
    again = admin_client.get(f"/admin/bulk/credentials/{batch['batch_id']}")
    assert b"already been downloaded" in again.data


def test_bulk_create_one_thousand_accounts_and_cards(admin_client):
    admin = User.get_by_email("admin@bank.com")
    accounts = create_accounts(admin.id, 1000, opening_balance=1,
                               hash_method="pbkdf2:sha256:100000")
    assert accounts["created_count"] == 1000
    assert accounts["failed_count"] == 0
    assert len(set(accounts["account_numbers"])) == 1000
    assert len(set(accounts["user_ids"])) == 1000

    cards = create_cards(admin.id, target="all")
    assert cards["created_count"] == 1000
    assert cards["duplicate_count"] == 0
    all_cards = DebitCard.get_all()
    assert len(all_cards) == 1000
    assert len({card.card_number for card in all_cards}) == 1000
    assert len({card.card_reference for card in all_cards}) == 1000
    assert len({card.user_id for card in all_cards}) == 1000
    selected, _ = cards_for_users(accounts["user_ids"])
    assert len(selected) == 1000


def test_database_reset_clears_bulk_data_and_preserves_admin(admin_client, make_user):
    make_user("resetbulk", balance=50)
    admin_client.post("/admin/bulk/accounts/generate", data={"count": "2"})
    admin_client.post("/admin/bulk/cards/generate", data={"target": "all"})
    assert len(DebitCard.get_all()) >= 1
    assert db.find_all("bulk_batches")

    response = admin_client.post("/admin/reset_system", data={
        "confirmation": "RESET", "password": "TestAdminPass123",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert len(User.get_all()) == 1
    assert User.get_all()[0].is_admin is True
    assert DebitCard.get_all() == []
    assert db.find_all("bulk_batches") == []
    assert admin_client.get("/admin/bulk").status_code == 200


def test_admin_freeze_toggle_keeps_account_status_in_sync(admin_client, make_user):
    user = make_user("freezesync")
    admin_client.post(f"/admin/toggle_freeze/{user.id}")
    assert User.get_by_id(user.id).is_frozen is True
    assert User.get_by_id(user.id).account_status == "frozen"
    assert User.get_by_id(user.id).can_login is False
    admin_client.post(f"/admin/toggle_freeze/{user.id}")
    assert User.get_by_id(user.id).is_frozen is False
    assert User.get_by_id(user.id).account_status == "active"
    assert User.get_by_id(user.id).can_login is True


def test_cardholder_activates_pending_bulk_card_via_pin_page(client, admin_client, make_user):
    user = make_user("activatebulk", balance=100)
    admin = User.get_by_email("admin@bank.com")
    create_cards(admin.id, target="selected", user_ids=[user.id])
    card = DebitCard.get_all()[0]
    _, credentials = get_credentials(_batch("cards")["batch_id"])
    initial_pin = credentials[0]["initial_pin"]
    client.get("/auth/logout")
    client.post("/auth/login", data={"email": user.email, "password": "UserPass123"})
    response = client.post(f"/cards/debit/{card.card_number}/pin", data={
        "current_pin": initial_pin, "new_pin": "2468", "confirm_pin": "2468",
    }, follow_redirects=True)
    assert response.status_code == 200
    fresh = DebitCard.get_by_card_number(card.card_number)
    assert fresh.pin_set is True
    assert fresh.activation_status == "active"
    assert fresh.verify_pin("2468")


def test_bulk_temporary_password_login_forces_password_change(client, admin_client):
    admin = User.get_by_email("admin@bank.com")
    summary = create_accounts(admin.id, 1, prefix="temp", email_domain="example.com")
    _, credentials = get_credentials(summary["batch_id"])
    record = credentials[0]
    client.get("/auth/logout")
    response = client.post("/auth/login", data={
        "email": record["email"], "password": record["temporary_password"],
    })
    assert response.status_code == 302
    assert "/auth/profile" in response.headers["Location"]
    blocked = client.get("/dashboard")
    assert blocked.status_code == 302
    assert "/auth/profile" in blocked.headers["Location"]
    response = client.post("/auth/profile", data={
        "username": record["username"], "email": record["email"], "dob": "",
        "current_password": record["temporary_password"],
        "new_password": "NewPass12345", "confirm_password": "NewPass12345",
    }, follow_redirects=True)
    assert response.status_code == 200
    user = User.get_by_username(record["username"])
    assert user.must_change_password is False
    assert user.check_password("NewPass12345")
    assert client.get("/dashboard").status_code == 200
