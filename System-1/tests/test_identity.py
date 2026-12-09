import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from models import User
from models_identity import (BULK_COLLECTION, CARD_COLLECTION, EVENT_COLLECTION,
                             IdentityCard)
from utils.db import db


def _login(client, email, password="UserPass123"):
    return client.post("/auth/login", data={"email": email, "password": password})


def _pdf_text(response) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(response.data)
        path = handle.name
    try:
        return subprocess.run(["pdftotext", "-layout", path, "-"],
                              check=True, capture_output=True).stdout.decode("utf-8")
    finally:
        Path(path).unlink(missing_ok=True)


def _pdf_pages(response) -> int:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(response.data)
        path = handle.name
    try:
        info = subprocess.run(["pdfinfo", path], check=True,
                              capture_output=True).stdout.decode()
        for line in info.splitlines():
            if line.startswith("Pages:"):
                return int(line.split(":", 1)[1].strip())
    finally:
        Path(path).unlink(missing_ok=True)
    return 0


def test_user_can_view_and_download_own_identity_card(client, make_user):
    user = make_user("alice")
    _login(client, "alice@example.com")
    page = client.get("/identity")
    assert page.status_code == 200
    assert b"PRIVATE IDENTITY CARD" in page.data
    assert user.username.encode() in page.data
    pdf = client.get("/identity/card.pdf")
    assert pdf.status_code == 200
    assert pdf.mimetype == "application/pdf"
    assert pdf.data.startswith(b"%PDF")
    text = _pdf_text(pdf)
    assert "PRIVATE IDENTITY CARD" in text
    assert user.cif_number in text
    assert user.account_number in text
    assert "PRIVATE APPLICATION CREDENTIAL" in text


def test_user_cannot_open_admin_or_other_users_cards(client, make_user):
    user = make_user("bob")
    other = make_user("mallory")
    _login(client, "bob@example.com")
    assert client.get("/admin/identity").status_code in {302, 403}
    assert client.post("/admin/identity/bulk", data={"action": "preview"}).status_code in {302, 403}
    assert client.get(f"/admin/identity/{other.id}").status_code in {302, 403}
    # The user PDF route has no user-id parameter to manipulate.
    assert client.get(f"/identity/card.pdf?user_id={other.id}").status_code == 200
    assert IdentityCard.get_for_user(other.id) is None


def test_admin_can_generate_update_regenerate_and_verify(admin_client, make_user):
    user = make_user("carol")
    dashboard = admin_client.get("/admin/identity")
    assert dashboard.status_code == 200
    assert b"Identity Card Registry" in dashboard.data
    detail = admin_client.get(f"/admin/identity/{user.id}")
    assert detail.status_code == 200
    assert b"does not have an identity card" in detail.data

    generated = admin_client.post(f"/admin/identity/{user.id}/generate",
                                  data={"regenerate": "0"}, follow_redirects=True)
    assert generated.status_code == 200
    card = IdentityCard.get_for_user(user.id)
    assert card is not None
    assert card.status == "active"
    assert card.version == 1

    pdf = admin_client.get(f"/admin/identity/{user.id}/pdf")
    assert pdf.status_code == 200
    assert user.cif_number in _pdf_text(pdf)

    updated = admin_client.post(f"/admin/identity/{user.id}/update", data={
        "department": "Archive Operations",
        "designation": "Senior Archivist",
        "issued_at": card.issued_at[:10],
        "expires_at": card.expires_at[:10],
        "notes": "test update",
    }, follow_redirects=True)
    assert updated.status_code == 200
    card = IdentityCard.get_for_user(user.id)
    assert card.department == "Archive Operations"
    assert card.designation == "Senior Archivist"

    status = admin_client.post(f"/admin/identity/{user.id}/status",
                               data={"status": "suspended"}, follow_redirects=True)
    assert status.status_code == 200
    assert IdentityCard.get_for_user(user.id).status == "suspended"

    old_number = card.card_number
    regenerated = admin_client.post(f"/admin/identity/{user.id}/generate",
                                    data={"regenerate": "1"}, follow_redirects=True)
    assert regenerated.status_code == 200
    card = IdentityCard.get_for_user(user.id)
    assert card.version == 2
    assert card.card_number != old_number
    assert card.status == "active"

    verify = admin_client.get(f"/identity/verify/{card.verification_token}")
    assert verify.status_code == 200
    assert b"Identity card verified" in verify.data
    assert user.display_name.encode() in verify.data
    assert user.cif_number.encode() not in verify.data
    assert user.account_number.encode() not in verify.data


def test_identity_card_handles_long_name_and_missing_photo(admin_client):
    user = User.create(
        username="longname",
        email="longname@example.com",
        password="UserPass123",
        full_name="Alexandria Cassandra Montgomery-Worthington the Third",
        profile_photo=None,
    )
    card, _ = IdentityCard.ensure_for_user(user.id, user.id)
    pdf = admin_client.get(f"/admin/identity/{user.id}/pdf")
    assert pdf.status_code == 200
    text = _pdf_text(pdf)
    assert "NO PHOTO" in text
    assert "PRIVATE IDENTITY CARD" in text
    # The long name is either fully rendered or safely wrapped; never silently blank.
    assert "ALEXANDRIA" in text


def test_bulk_generation_selected_users_and_pagination(admin_client, make_user):
    users = [make_user(f"bulk{i}") for i in range(5)]
    selected = users[:3]
    response = admin_client.post("/admin/identity/bulk", data={
        "action": "preview",
        "target": "selected",
        "user_ids": [str(user.id) for user in selected],
        "layout": "2",
        "orientation": "portrait",
        "design": "institutional",
        "cutting_guides": "1",
        "include_qr": "1",
    })
    assert response.status_code == 200
    assert b"Preview before generation" in response.data
    for user in selected:
        assert user.username.encode() in response.data

    generated = admin_client.post("/admin/identity/bulk", data={
        "action": "generate",
        "target": "selected",
        "user_ids": [str(user.id) for user in selected],
        "layout": "2",
        "orientation": "portrait",
        "design": "institutional",
        "cutting_guides": "1",
        "include_qr": "1",
    }, follow_redirects=False)
    assert generated.status_code == 302
    result_url = generated.headers["Location"]
    result = admin_client.get(result_url)
    assert result.status_code == 200
    assert b"Bulk job ready" in result.data

    cards = db.find_all(CARD_COLLECTION)
    selected_ids = {user.id for user in selected}
    card_user_ids = [card["user_id"] for card in cards if card["user_id"] in selected_ids]
    assert sorted(card_user_ids) == sorted(selected_ids)
    assert len(card_user_ids) == len(set(card_user_ids))

    job_id = result_url.rsplit("/", 1)[-1]
    pdf = admin_client.get(f"/admin/identity/bulk/pdf/{job_id}")
    assert pdf.status_code == 200
    text = _pdf_text(pdf)
    for user in selected:
        assert user.cif_number in text
    assert _pdf_pages(pdf) == 2  # 3 cards at 2 per page

    # Re-running generation must reuse the existing cards, not duplicate them.
    admin_client.post("/admin/identity/bulk", data={
        "action": "generate",
        "target": "selected",
        "user_ids": [str(user.id) for user in selected],
        "layout": "2",
        "orientation": "portrait",
    })
    cards_after = [card for card in db.find_all(CARD_COLLECTION)
                   if card["user_id"] in selected_ids]
    assert len(cards_after) == len(selected_ids)
    assert len({card["card_number"] for card in cards_after}) == len(selected_ids)


def test_bulk_generation_rejects_empty_selection(admin_client):
    response = admin_client.post("/admin/identity/bulk", data={
        "action": "generate",
        "target": "selected",
        "user_ids": [],
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"Select at least one user" in response.data


def test_legacy_admin_id_card_route_returns_the_new_pdf(admin_client, make_user):
    user = make_user("legacyid")
    response = admin_client.get(f"/admin/generate_id_card/{user.id}", follow_redirects=True)
    assert response.status_code == 200
    assert response.mimetype == "application/pdf", (
        response.request.path, [h.status_code for h in response.history],
        response.headers.get("Content-Type"), response.data[:200])
    assert user.cif_number in _pdf_text(response)


def test_identity_card_generation_is_idempotent(admin_client, make_user):
    user = make_user("idempotent")
    first, action = IdentityCard.ensure_for_user(user.id, user.id)
    second, second_action = IdentityCard.ensure_for_user(user.id, user.id)
    assert action == "generated"
    assert second_action == "existing"
    assert first.card_number == second.card_number
    assert len([c for c in db.find_all(CARD_COLLECTION) if c["user_id"] == user.id]) == 1
    assert len([e for e in db.find_all(EVENT_COLLECTION) if e["user_id"] == user.id]) == 1


def test_qr_code_is_scannable_and_contains_no_private_account_data(client, make_user):
    import pytest
    if not shutil.which("pdftoppm") or not shutil.which("zbarimg"):
        pytest.skip("PDF raster/QR tools are unavailable")
    user = make_user("qruser")
    _login(client, "qruser@example.com")
    pdf = client.get("/identity/card.pdf")
    assert pdf.status_code == 200
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "card.pdf"
        source.write_bytes(pdf.data)
        stem = Path(folder) / "card-page"
        subprocess.run(["pdftoppm", "-r", "600", "-png", "-singlefile",
                        str(source), str(stem)], check=True)
        scanned = subprocess.run(["zbarimg", "--raw", str(stem) + ".png"],
                                 check=True, capture_output=True).stdout.decode()
    card = IdentityCard.get_for_user(user.id)
    assert f"/identity/verify/{card.verification_token}" in scanned
    assert user.account_number not in scanned
    assert user.cif_number not in scanned
    assert "PRIVATE IDENTITY CARD" in _pdf_text(pdf)


def test_verification_rejects_unknown_token(client):
    response = client.get("/identity/verify/not-a-real-token")
    assert response.status_code == 404


def test_verification_reports_inactive_and_expired_cards(admin_client, make_user):
    user = make_user("expiring")
    card, _ = IdentityCard.ensure_for_user(user.id, user.id)
    IdentityCard.set_status(user.id, "suspended", user.id)
    suspended = admin_client.get(f"/identity/verify/{card.verification_token}")
    assert suspended.status_code == 200
    assert b"Identity card not active" in suspended.data

    IdentityCard.update_card(user.id, user.id, status="active",
                             issued_at="2020-01-01", expires_at="2021-01-01")
    expired = admin_client.get(f"/identity/verify/{card.verification_token}")
    assert expired.status_code == 200
    assert b"Identity card expired" in expired.data


def test_identity_mutations_require_csrf(admin_client, make_user):
    user = make_user("csrfuser")
    admin_client.application.config["CSRF_ENABLED"] = True
    try:
        blocked = admin_client.post(f"/admin/identity/{user.id}/generate", data={})
        assert blocked.status_code == 302
        assert IdentityCard.get_for_user(user.id) is None

        page = admin_client.get(f"/admin/identity/{user.id}")
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
        assert token
        allowed = admin_client.post(f"/admin/identity/{user.id}/generate",
                                    data={"csrf_token": token.group(1).decode()})
        assert allowed.status_code == 302
        assert IdentityCard.get_for_user(user.id) is not None
    finally:
        admin_client.application.config["CSRF_ENABLED"] = False


def test_identity_card_rejects_expiry_before_issue(admin_client, make_user):
    user = make_user("dates")
    IdentityCard.ensure_for_user(user.id, user.id)
    response = admin_client.post(f"/admin/identity/{user.id}/update", data={
        "issued_at": "2030-01-02",
        "expires_at": "2029-01-01",
    }, follow_redirects=True)
    assert response.status_code == 200
    card = IdentityCard.get_for_user(user.id)
    assert card.issued_at != "2030-01-02"
    assert b"Expiry date cannot be before the issue date" in response.data


def test_bulk_generation_failure_creates_no_partial_job(admin_client, make_user, monkeypatch):
    users = [make_user("fail-a"), make_user("fail-b")]
    before = len(db.find_all(BULK_COLLECTION))
    original = IdentityCard.ensure_for_user

    def flaky(user_id, actor_id=None, **kwargs):
        if int(user_id) == users[1].id:
            raise RuntimeError("simulated card failure")
        return original(user_id, actor_id, **kwargs)

    monkeypatch.setattr(IdentityCard, "ensure_for_user", staticmethod(flaky))
    response = admin_client.post("/admin/identity/bulk", data={
        "action": "generate", "target": "selected",
        "user_ids": [str(user.id) for user in users], "layout": "4",
    })
    assert response.status_code == 400
    assert len(db.find_all(BULK_COLLECTION)) == before


def test_database_reset_clears_identity_cards_events_and_bulk_jobs(admin_client, make_user):
    user = make_user("resetid")
    admin_client.post(f"/admin/identity/{user.id}/generate")
    admin_client.post("/admin/identity/bulk", data={
        "action": "generate", "target": "selected", "user_ids": [str(user.id)],
    })
    assert db.find_all(CARD_COLLECTION)
    assert db.find_all(EVENT_COLLECTION)
    assert db.find_all(BULK_COLLECTION)

    response = admin_client.post("/admin/reset_system", data={
        "confirmation": "RESET", "password": "TestAdminPass123",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert db.find_all(CARD_COLLECTION) == []
    assert db.find_all(EVENT_COLLECTION) == []
    assert db.find_all(BULK_COLLECTION) == []
    admin = User.get_by_email("admin@bank.com")
    assert admin and admin.is_admin
    assert admin_client.get("/admin/identity").status_code == 200


def test_bulk_preview_respects_active_and_no_card_targets(admin_client, make_user):
    active = make_user("activebulk")
    frozen = make_user("frozenbulk")
    admin_client.post(f"/admin/toggle_freeze/{frozen.id}")
    active_response = admin_client.post("/admin/identity/bulk", data={
        "action": "preview", "target": "active", "layout": "4",
    })
    assert active_response.status_code == 200
    assert b"activebulk" in active_response.data
    assert b"frozenbulk" not in active_response.data

    no_card_response = admin_client.post("/admin/identity/bulk", data={
        "action": "preview", "target": "no_card", "layout": "4",
    })
    assert no_card_response.status_code == 200
    assert b"activebulk" in no_card_response.data
