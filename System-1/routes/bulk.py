"""Administrator bulk management: accounts, cards, credentials and PDFs."""

from __future__ import annotations

import csv
import io
import logging
import os
import tempfile
from datetime import datetime

from flask import (Blueprint, after_this_request, flash, make_response,
                   redirect, render_template, request, send_file, url_for)
from flask_login import current_user, login_required

from models import CreditCard, User
from models_extra import DebitCard
from utils.bulk_card_pdf import generate_bulk_card_pdf
from utils.qr_generator import card_qr_payload, generate_qr_data
from utils.bulk_service import (ACCOUNT_CATEGORIES, ACCOUNT_TYPES, CARD_DESIGNS,
                                BulkError, bulk_stats, bulk_update_cards,
                                bulk_update_users, cards_for_printing, create_accounts,
                                create_cards, export_accounts_csv,
                                export_credentials_csv, get_credentials,
                                mark_credentials_downloaded, parse_import_file,
                                recent_batches)
from utils.db import db
from utils.security import admin_required, audit

bulk_bp = Blueprint("bulk", __name__)
PER_PAGE = 50
logger = logging.getLogger(__name__)


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _ids(values) -> list:
    result = []
    for value in values:
        for part in str(value or "").replace(" ", ",").split(","):
            if part.isdigit() and int(part) not in result:
                result.append(int(part))
    return result


def _filter_users() -> list:
    q = (request.values.get("q") or "").strip().lower()
    status = (request.values.get("status") or "").strip().lower()
    account_type = (request.values.get("account_type") or "").strip().lower()
    category = (request.values.get("category") or "").strip().lower()
    sort = (request.values.get("sort") or "newest").strip().lower()
    users = User.get_all()
    if q:
        users = [u for u in users if q in " ".join([
            str(u.username or ""), str(u.full_name or ""), str(u.email or ""),
            str(u.account_number or ""), str(u.cif_number or ""),
        ]).lower()]
    if status in {"active", "inactive", "frozen"}:
        users = [u for u in users if u.account_status == status]
    if account_type in ACCOUNT_TYPES:
        users = [u for u in users if u.account_type == account_type]
    if category in ACCOUNT_CATEGORIES:
        users = [u for u in users if u.account_category == category]
    if sort == "oldest":
        users.sort(key=lambda u: (u.created_at or "", u.id))
    elif sort == "name":
        users.sort(key=lambda u: (u.full_name or u.username or "").lower())
    elif sort == "balance":
        users.sort(key=lambda u: u.balance, reverse=True)
    else:
        users.sort(key=lambda u: (u.created_at or "", u.id), reverse=True)
    return users


def _filter_cards() -> list:
    q = (request.values.get("q") or "").strip().lower()
    status = (request.values.get("status") or "").strip().lower()
    activation = (request.values.get("activation") or "").strip().lower()
    user_id = _int(request.values.get("user_id"), 0)
    sort = (request.values.get("sort") or "newest").strip().lower()
    card_type = (request.values.get("card_type") or "debit").strip().lower()
    cards = CreditCard.get_all() if card_type == "credit" else DebitCard.get_all()
    users = {u.id: u for u in User.get_all()}
    if q:
        cards = [c for c in cards if q in " ".join([
            str(c.card_number or ""), str(c.card_reference or ""),
            str(c.card_holder_name or ""), str(users.get(c.user_id).username
                                                if users.get(c.user_id) else ""),
        ]).lower()]
    if status in {"active", "inactive", "suspended", "locked", "archived"}:
        cards = [c for c in cards if c.status == status]
    if activation == "pending":
        cards = [c for c in cards if c.activation_status == "pending" or not c.pin_set]
    elif activation == "active":
        cards = [c for c in cards if c.activation_status == "active" and c.pin_set]
    if user_id:
        cards = [c for c in cards if c.user_id == user_id]
    if sort == "oldest":
        cards.sort(key=lambda c: (c.created_at or "", c.id))
    elif sort == "holder":
        cards.sort(key=lambda c: (c.card_holder_name or "").lower())
    else:
        cards.sort(key=lambda c: (c.created_at or "", c.id), reverse=True)
    return cards


def _paginate(items: list) -> tuple[list, dict]:
    page = max(1, _int(request.args.get("page"), 1))
    total = len(items)
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = min(page, pages)
    start = (page - 1) * PER_PAGE
    return items[start:start + PER_PAGE], {
        "page": page, "pages": pages, "total": total,
        "has_prev": page > 1, "has_next": page < pages,
        "prev": page - 1, "next": page + 1,
    }


def _selected_user_ids() -> list:
    if request.values.get("select_all") == "1":
        return [u.id for u in _filter_users()]
    return _ids(request.values.getlist("user_ids") + request.values.getlist("user_id"))


def _selected_card_ids() -> list:
    if request.values.get("select_all") == "1":
        return [c.id for c in _filter_cards()]
    return _ids(request.values.getlist("card_ids") + request.values.getlist("card_id"))


def _batch_user_ids(batch_id: str) -> list:
    batch = db.find_one("bulk_batches", {"batch_id": batch_id})
    if not batch:
        return []
    ids = [uid for uid in batch.get("user_ids", []) if uid]
    if ids:
        return ids
    return [row.get("id") for row in batch.get("created", []) if row.get("id")]


def _selected_card_rows(user_ids: list, *, card_type: str = "debit",
                        ensure: bool = True,
                        design: str = "classic", is_premium: bool = False,
                        expiry_months: int = 48, daily_limit: float = 50000.0,
                        per_transaction_limit: float = 25000.0,
                        credit_limit: float = 100000.0, interest_rate: float = 18.0,
                        include_pin_data: bool = False) -> tuple[list, dict | None]:
    selected, summary = cards_for_printing(
        user_ids, card_type, ensure=ensure, admin_id=current_user.id,
        design=design, is_premium=is_premium, expiry_months=expiry_months,
        daily_limit=daily_limit, per_transaction_limit=per_transaction_limit,
        credit_limit=credit_limit, interest_rate=interest_rate)
    rows = []
    for uid, card, kind in selected:
        user = User.get_by_id(uid)
        rows.append({
            "id": card.id,
            "user_id": uid,
            "username": user.username if user else "",
            "full_name": user.display_name if user else card.card_holder_name,
            "email": user.email if user else "",
            "account_number": user.account_number if user else "",
            "card_number": card.card_number,
            "card_type": kind,
            "card_holder_name": card.card_holder_name,
            "expiry_date": card.expiry_date,
            "card_reference": card.card_reference,
            "card_token": card.card_token,
            "status": card.status,
            "design": card.design,
            "is_premium": card.is_premium,
            "activation_status": card.activation_status,
            "pin_set": card.pin_set,
            "credit_limit": getattr(card, "credit_limit", None),
            "available_credit": getattr(card, "available_credit", None),
            "interest_rate": getattr(card, "interest_rate", None),
            "pin_print_enc": getattr(card, "pin_print_enc", None) if include_pin_data else None,
        })
    return rows, summary


def _resolve_print_user_ids(card_type: str = "debit") -> list:
    target = request.values.get("target") or "selected"
    include_admins = request.values.get("include_admins") == "1"
    types = ["debit", "credit"] if card_type == "both" else [card_type]
    users = [u for u in User.get_all() if include_admins or not u.is_admin]
    if target == "all":
        return [u.id for u in users]
    if target == "no_card":
        with_cards = {
            kind: {c.user_id for c in (CreditCard.get_all() if kind == "credit"
                                       else DebitCard.get_all())
                   if c.status != "archived"}
            for kind in types
        }
        return [u.id for u in users
                if any(u.id not in with_cards[kind] for kind in types)]
    if target == "batch":
        return _batch_user_ids(request.values.get("batch_id") or "")
    return _selected_user_ids()


def _decrypt_print_pin(encrypted) -> str | None:
    if not encrypted:
        return None
    try:
        return db.fernet.decrypt(str(encrypted).encode()).decode()
    except Exception:
        logger.exception("Could not decrypt a card PIN for bulk printing")
        return None


def _pdf_response(rows: list, *, layout: str, orientation: str,
                  template: str, cutting_guides: bool,
                  include_pin: bool = False) -> object:
    if include_pin:
        missing = []
        for row in rows:
            row["plain_pin"] = _decrypt_print_pin(row.get("pin_print_enc"))
            if not row["plain_pin"]:
                missing.append(row.get("card_number") or row.get("card_reference") or "unknown")
        if missing:
            shown = ", ".join(missing[:5])
            if len(missing) > 5:
                shown += f" and {len(missing) - 5} more"
            raise BulkError(
                "PIN-inclusive PDF requested, but no printable PIN is stored for: "
                + shown + ". Generate or reset those cards first, or exclude PINs."
            )
    kinds = {row.get("card_type") for row in rows if row.get("card_type")}
    label = "credit" if kinds == {"credit"} else "debit-credit" if len(kinds) > 1 else "debit"
    fd = tempfile.NamedTemporaryFile(prefix="cfb-bulk-cards-", suffix=".pdf", delete=False)
    path = fd.name
    fd.close()
    try:
        generate_bulk_card_pdf(rows, path, layout=layout, orientation=orientation,
                               template=template, cutting_guides=cutting_guides,
                               include_pin=include_pin,
                               title=f"Chaddi Fun Bank {label.title()} Cards")
        response = send_file(path, mimetype="application/pdf", as_attachment=True,
                             download_name=f"cfb-{label}-cards-{datetime.utcnow():%Y%m%d-%H%M}.pdf",
                             max_age=0, conditional=False, etag=False)
        response.headers["Cache-Control"] = "no-store"

        @after_this_request
        def _cleanup(result):
            try:
                os.unlink(path)
            except OSError:
                pass
            return result

        return response
    except Exception:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


@bulk_bp.route("/admin/bulk")
@login_required
@admin_required
def dashboard():
    return render_template(
        "admin/bulk_dashboard.html",
        stats=bulk_stats(),
        recent_batches=recent_batches(8),
        account_types=ACCOUNT_TYPES,
        account_categories=ACCOUNT_CATEGORIES,
        card_designs=CARD_DESIGNS,
    )


@bulk_bp.route("/admin/bulk/accounts")
@login_required
@admin_required
def bulk_accounts():
    users, pagination = _paginate(_filter_users())
    return render_template("admin/bulk_accounts.html", users=users,
                           pagination=pagination, filters=request.args,
                           account_types=ACCOUNT_TYPES,
                           account_categories=ACCOUNT_CATEGORIES,
                           recent_batches=recent_batches(6))


@bulk_bp.route("/admin/bulk/accounts/generate", methods=["POST"])
@login_required
@admin_required
def generate_accounts():
    try:
        count = _int(request.form.get("count"), 0)
        names = [line.strip() for line in (request.form.get("names") or "").splitlines()
                 if line.strip()]
        permissions = request.form.getlist("permissions")
        summary = create_accounts(
            current_user.id, count, names=names,
            prefix=(request.form.get("prefix") or "bulk").strip(),
            email_domain=(request.form.get("email_domain") or "example.com").strip(),
            account_type=request.form.get("account_type") or "standard",
            account_category=request.form.get("account_category") or "retail",
            permissions=permissions,
            opening_balance=request.form.get("opening_balance") or 0,
        )
    except (BulkError, ValueError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("bulk.dashboard"))
    audit("bulk_accounts_generated", batch_id=summary["batch_id"],
          requested=summary["requested"], created=summary["created_count"],
          failed=summary["failed_count"], duplicates=summary["duplicate_count"])
    return render_template("admin/bulk_result.html", summary=summary,
                           credential_batch=summary["batch_id"],
                           title="Bulk account generation")


@bulk_bp.route("/admin/bulk/accounts/import", methods=["POST"])
@login_required
@admin_required
def import_accounts():
    upload = request.files.get("import_file")
    if not upload or not upload.filename:
        flash("Choose a CSV or XLSX file to import.", "error")
        return redirect(url_for("bulk.dashboard"))
    try:
        rows = parse_import_file(upload)
        summary = create_accounts(
            current_user.id, rows=rows,
            account_type=request.form.get("account_type") or "standard",
            account_category=request.form.get("account_category") or "retail",
            opening_balance=request.form.get("opening_balance") or 0,
            email_domain=request.form.get("email_domain") or "example.com",
        )
    except (BulkError, ValueError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("bulk.dashboard"))
    audit("bulk_accounts_imported", batch_id=summary["batch_id"],
          requested=summary["requested"], created=summary["created_count"],
          failed=summary["failed_count"])
    return render_template("admin/bulk_result.html", summary=summary,
                           credential_batch=summary["batch_id"],
                           title="CSV / Excel account import")


@bulk_bp.route("/admin/bulk/accounts/export")
@login_required
@admin_required
def export_accounts():
    ids = set(_selected_user_ids())
    users = [u for u in _filter_users() if u.id in ids] if ids else _filter_users()
    payload = export_accounts_csv([{
        "id": u.id, "full_name": u.full_name, "username": u.username,
        "email": u.email, "account_number": u.account_number,
        "cif_number": u.cif_number, "account_type": u.account_type,
        "account_category": u.account_category, "balance": u.balance,
        "account_status": u.account_status, "permissions": u.permissions,
        "created_at": u.created_at,
    } for u in users])
    audit("bulk_accounts_exported", count=len(users))
    response = make_response(payload)
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = "attachment; filename=cfb-accounts.csv"
    response.headers["Cache-Control"] = "no-store"
    return response


@bulk_bp.route("/admin/bulk/accounts/transactions")
@login_required
@admin_required
def export_transactions():
    ids = set(_selected_user_ids())
    entries = db.find_all("transactions")
    if ids:
        entries = [entry for entry in entries if entry.get("user_id") in ids]
    entries.sort(key=lambda entry: entry.get("timestamp", ""), reverse=True)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["transaction_id", "user_id", "type", "amount", "balance",
                     "description", "payment_method", "timestamp"])
    for entry in entries:
        writer.writerow([entry.get("id"), entry.get("user_id"), entry.get("type"),
                         entry.get("amount"), entry.get("balance"),
                         entry.get("description"), entry.get("payment_method"),
                         entry.get("timestamp")])
    audit("bulk_transactions_exported", count=len(entries))
    response = make_response("\ufeff" + buffer.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = "attachment; filename=cfb-transactions.csv"
    response.headers["Cache-Control"] = "no-store"
    return response


@bulk_bp.route("/admin/bulk/accounts/action", methods=["POST"])
@login_required
@admin_required
def account_action():
    ids = _selected_user_ids()
    action = (request.form.get("action") or "").strip()
    if action == "export":
        return export_accounts()
    if action == "transactions":
        return export_transactions()
    if action == "delete" and request.form.get("confirm_delete") != "DELETE":
        flash("Type DELETE to confirm bulk account deletion.", "error")
        return redirect(url_for("bulk.bulk_accounts"))
    try:
        result = bulk_update_users(
            current_user.id, ids, action,
            amount=request.form.get("amount") or 0,
            description=request.form.get("description") or "",
            title=request.form.get("notice_title") or "",
            message=request.form.get("notice_message") or "",
            account_type=request.form.get("account_type") or None,
            account_category=request.form.get("account_category") or None,
            permissions=request.form.getlist("permissions"),
        )
    except (BulkError, ValueError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("bulk.bulk_accounts"))
    audit("bulk_account_action", operation=action, count=result["changed"],
          selected=len(ids), skipped=len(result["skipped"]))
    flash(f"Bulk action completed for {result['changed']} account(s).", "success")
    if result.get("skipped"):
        flash(f"{len(result['skipped'])} account(s) were skipped.", "warning")
    if result.get("credential_batch_id"):
        return redirect(url_for("bulk.credentials",
                                batch_id=result["credential_batch_id"]))
    return redirect(url_for("bulk.bulk_accounts"))


@bulk_bp.route("/admin/bulk/cards")
@login_required
@admin_required
def bulk_cards():
    card_type = (request.args.get("card_type") or "debit").strip().lower()
    if card_type not in {"debit", "credit"}:
        card_type = "debit"
    cards, pagination = _paginate(_filter_cards())
    users = {u.id: u for u in User.get_all()}
    return render_template("admin/bulk_cards.html", cards=cards, users=users,
                           pagination=pagination, filters=request.args,
                           card_designs=CARD_DESIGNS, card_type=card_type,
                           recent_batches=recent_batches(6))


@bulk_bp.route("/admin/bulk/cards/generate", methods=["POST"])
@login_required
@admin_required
def generate_cards():
    target = (request.form.get("target") or "selected").strip()
    user_ids = _selected_user_ids()
    if target == "selected" and not user_ids and not _int(request.form.get("new_accounts_count"), 0):
        flash("Select at least one user for card generation.", "error")
        return redirect(url_for("bulk.bulk_cards"))
    account_summary = None
    try:
        new_accounts = _int(request.form.get("new_accounts_count"), 0)
        if new_accounts:
            account_summary = create_accounts(
                current_user.id, new_accounts,
                prefix=(request.form.get("new_account_prefix") or "card").strip(),
                email_domain=(request.form.get("email_domain") or "example.com").strip(),
                account_type=request.form.get("new_account_type") or "standard",
                account_category=request.form.get("new_account_category") or "retail",
                opening_balance=request.form.get("new_account_balance") or 0,
            )
            user_ids = list(dict.fromkeys(user_ids + [row["id"] for row in account_summary["created"]]))
            target = "selected"
        elif target == "batch":
            user_ids = _batch_user_ids(request.form.get("batch_id") or "")
            target = "selected"
        summary = create_cards(
            current_user.id, target=target, user_ids=user_ids,
            allow_multiple=request.form.get("allow_multiple") == "1",
            design=request.form.get("design") or "classic",
            is_premium=request.form.get("is_premium") == "1",
            expiry_months=_int(request.form.get("expiry_months"), 48),
            daily_limit=request.form.get("daily_limit") or 50000,
            per_transaction_limit=request.form.get("per_transaction_limit") or 25000,
            name_source=request.form.get("name_source") or "full_name",
            include_admins=request.form.get("include_admins") == "1",
            card_type=request.form.get("card_type") or "debit",
            credit_limit=request.form.get("credit_limit") or 100000,
            interest_rate=request.form.get("interest_rate") or 18,
        )
    except (BulkError, ValueError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("bulk.dashboard"))
    audit("bulk_cards_generated", batch_id=summary["batch_id"],
          requested=summary["requested"], created=summary["created_count"],
          failed=summary["failed_count"], duplicates=summary["duplicate_count"])
    return render_template("admin/bulk_result.html", summary=summary,
                           account_summary=account_summary,
                           credential_batch=summary["batch_id"],
                           title="Bulk card generation")


@bulk_bp.route("/admin/bulk/cards/export")
@login_required
@admin_required
def export_cards():
    ids = set(_selected_card_ids())
    cards = [c for c in _filter_cards() if c.id in ids] if ids else _filter_cards()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["card_id", "user_id", "cardholder", "card_number",
                     "card_reference", "expiry", "status", "activation",
                     "design", "created_at"])
    for card in cards:
        writer.writerow([card.id, card.user_id, card.card_holder_name,
                         card.card_number, card.card_reference, card.expiry_date,
                         card.status, card.activation_status, card.design,
                         card.created_at])
    audit("bulk_cards_exported", count=len(cards))
    response = make_response("\ufeff" + buffer.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = "attachment; filename=cfb-cards.csv"
    response.headers["Cache-Control"] = "no-store"
    return response


@bulk_bp.route("/admin/bulk/cards/action", methods=["POST"])
@login_required
@admin_required
def card_action():
    ids = _selected_card_ids()
    action = (request.form.get("action") or "").strip()
    if action == "export":
        return export_cards()
    card_type = (request.form.get("card_type") or "debit").strip().lower()
    if card_type not in {"debit", "credit"}:
        card_type = "debit"
    if action == "print":
        model = CreditCard if card_type == "credit" else DebitCard
        selected = {card.id: card for card in model.get_all()}
        user_ids = []
        for card_id in ids:
            card = selected.get(card_id)
            if card and card.user_id not in user_ids:
                user_ids.append(card.user_id)
        if not user_ids:
            flash("Select at least one card to preview.", "error")
            return redirect(url_for("bulk.bulk_cards", card_type=card_type))
        return redirect(url_for("bulk.preview_cards", target="selected",
                                user_ids=",".join(str(uid) for uid in user_ids),
                                card_type=card_type, ensure_cards="0", layout="8",
                                include_pin="1" if request.form.get("include_pin") == "1" else "0"))
    try:
        result = bulk_update_cards(current_user.id, ids, action, card_type=card_type)
    except (BulkError, ValueError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("bulk.bulk_cards"))
    audit("bulk_card_action", operation=action, count=result["changed"],
          selected=len(ids))
    flash(f"Bulk card action completed for {result['changed']} card(s).", "success")
    if result.get("credential_batch_id"):
        return redirect(url_for("bulk.credentials",
                                batch_id=result["credential_batch_id"]))
    return redirect(url_for("bulk.bulk_cards", card_type=card_type))


@bulk_bp.route("/admin/bulk/cards/preview", methods=["GET", "POST"])
@login_required
@admin_required
def preview_cards():
    card_type = (request.values.get("card_type") or "debit").strip().lower()
    if card_type not in {"debit", "credit", "both"}:
        card_type = "debit"
    user_ids = _resolve_print_user_ids(card_type)
    if not user_ids:
        flash("Select at least one user or choose all users.", "error")
        return redirect(url_for("bulk.bulk_cards", card_type=card_type))
    ensure = request.values.get("ensure_cards", "1") == "1"
    design = request.values.get("design") or "classic"
    is_premium = request.values.get("is_premium") == "1"
    include_pin = request.values.get("include_pin") == "1"
    rows, summary = _selected_card_rows(
        user_ids, card_type=card_type, ensure=ensure, design=design,
        is_premium=is_premium,
        expiry_months=_int(request.values.get("expiry_months"), 48),
        daily_limit=request.values.get("daily_limit") or 50000,
        per_transaction_limit=request.values.get("per_transaction_limit") or 25000,
        credit_limit=request.values.get("credit_limit") or 100000,
        interest_rate=request.values.get("interest_rate") or 18)
    for row in rows:
        row["qr_data"] = generate_qr_data(card_qr_payload(row["card_token"]))
    return render_template(
        "admin/bulk_card_preview.html", cards=rows, summary=summary,
        user_ids=",".join(str(uid) for uid in user_ids),
        layout=request.values.get("layout") or "8",
        orientation=request.values.get("orientation") or "portrait",
        design=design, is_premium=is_premium, card_type=card_type,
        cutting_guides=request.values.get("cutting_guides", "1") == "1",
        include_pin=include_pin,
        ensure_cards=ensure,
        expiry_months=_int(request.values.get("expiry_months"), 48),
        daily_limit=request.values.get("daily_limit") or 50000,
        per_transaction_limit=request.values.get("per_transaction_limit") or 25000,
    )


@bulk_bp.route("/admin/bulk/cards/pdf", methods=["GET", "POST"])
@login_required
@admin_required
def cards_pdf():
    card_type = (request.values.get("card_type") or "debit").strip().lower()
    if card_type not in {"debit", "credit", "both"}:
        card_type = "debit"
    user_ids = _ids(request.values.getlist("user_ids")) or _resolve_print_user_ids(card_type)
    if not user_ids:
        flash("Select at least one user or choose all users.", "error")
        return redirect(url_for("bulk.bulk_cards", card_type=card_type))
    ensure = request.values.get("ensure_cards", "1") == "1"
    design = request.values.get("design") or "classic"
    is_premium = request.values.get("is_premium") == "1"
    include_pin = request.values.get("include_pin") == "1"
    try:
        rows, summary = _selected_card_rows(
            user_ids, card_type=card_type, ensure=ensure, design=design,
            is_premium=is_premium,
            expiry_months=_int(request.values.get("expiry_months"), 48),
            daily_limit=request.values.get("daily_limit") or 50000,
            per_transaction_limit=request.values.get("per_transaction_limit") or 25000,
            credit_limit=request.values.get("credit_limit") or 100000,
            interest_rate=request.values.get("interest_rate") or 18,
            include_pin_data=include_pin)
        if not rows:
            raise BulkError("No cards were available for the selected users")
        response = _pdf_response(
            rows, layout=request.values.get("layout") or "8",
            orientation=request.values.get("orientation") or "portrait",
            template=design,
            cutting_guides=request.values.get("cutting_guides", "1") == "1",
            include_pin=include_pin)
        if summary:
            response.headers["X-CFB-Credential-Batch"] = summary.get("batch_id", "")
            audit("bulk_cards_pdf_created", count=len(rows),
                  card_type=card_type,
                  created=summary.get("created_count", 0),
                  credential_batch=summary.get("batch_id"),
                  include_pin=include_pin)
        else:
            audit("bulk_cards_pdf_created", count=len(rows),
                  card_type=card_type, include_pin=include_pin)
        return response
    except (BulkError, ValueError) as exc:
        audit("bulk_cards_pdf_failed", requested=len(user_ids),
              include_pin=include_pin, error=str(exc))
        flash(str(exc), "error")
        return redirect(url_for("bulk.bulk_cards", card_type=card_type))


@bulk_bp.route("/admin/bulk/cards/print-all", methods=["POST"])
@login_required
@admin_required
def print_all_cards():
    card_type = (request.form.get("card_type") or "debit").strip().lower()
    if card_type not in {"debit", "credit", "both"}:
        card_type = "debit"
    include_admins = request.form.get("include_admins") == "1"
    user_ids = [u.id for u in User.get_all() if include_admins or not u.is_admin]
    include_pin = request.form.get("include_pin") == "1"
    try:
        rows, summary = _selected_card_rows(
            user_ids, card_type=card_type, ensure=True,
            design=request.form.get("design") or "classic",
            is_premium=request.form.get("is_premium") == "1",
            expiry_months=_int(request.form.get("expiry_months"), 48),
            daily_limit=request.form.get("daily_limit") or 50000,
            per_transaction_limit=request.form.get("per_transaction_limit") or 25000,
            credit_limit=request.form.get("credit_limit") or 100000,
            interest_rate=request.form.get("interest_rate") or 18,
            include_pin_data=include_pin)
        if not rows:
            raise BulkError("There are no users eligible for cards")
        response = _pdf_response(
            rows, layout=request.form.get("layout") or "8",
            orientation=request.form.get("orientation") or "portrait",
            template=request.form.get("design") or "classic",
            cutting_guides=request.form.get("cutting_guides", "1") == "1",
            include_pin=include_pin)
        if summary:
            response.headers["X-CFB-Credential-Batch"] = summary.get("batch_id", "")
        audit("bulk_cards_print_all", count=len(rows), card_type=card_type,
              created=(summary or {}).get("created_count", 0),
              include_pin=include_pin)
        return response
    except (BulkError, ValueError) as exc:
        audit("bulk_cards_print_all_failed", requested=len(user_ids),
              include_pin=include_pin, error=str(exc))
        flash(str(exc), "error")
        return redirect(url_for("bulk.dashboard"))


@bulk_bp.route("/admin/bulk/credentials/<batch_id>")
@login_required
@admin_required
def credentials(batch_id):
    record, rows = get_credentials(batch_id)
    if not record:
        flash("Credential report not found.", "error")
        return redirect(url_for("bulk.dashboard"))
    response = make_response(render_template(
        "admin/bulk_credentials.html", record=record, rows=rows,
        batch_id=batch_id, kind=record.get("kind")))
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@bulk_bp.route("/admin/bulk/credentials/<batch_id>/download")
@login_required
@admin_required
def download_credentials(batch_id):
    record, rows = get_credentials(batch_id)
    if not record or not rows:
        flash("This one-time credential report has already been downloaded or expired.",
              "error")
        return redirect(url_for("bulk.dashboard"))
    payload = export_credentials_csv(rows)
    mark_credentials_downloaded(batch_id)
    audit("bulk_credentials_downloaded", batch_id=batch_id,
          count=len(rows), kind=record.get("kind"))
    response = make_response(payload)
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = (
        f"attachment; filename=cfb-credentials-{batch_id}.csv")
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@bulk_bp.route("/admin/bulk/batches")
@login_required
@admin_required
def batches():
    return render_template("admin/bulk_batches.html", batches=recent_batches(200))
