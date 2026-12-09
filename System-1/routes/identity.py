"""User and administrator identity-card workflows."""

from __future__ import annotations

import math
import os
import re
import tempfile
from datetime import datetime

from flask import (Blueprint, abort, after_this_request, current_app, flash,
                   redirect, render_template, request, send_file, url_for)
from flask_login import current_user, login_required

from models import User
from models_identity import (CARD_COLLECTION, VALID_STATUSES, IdentityCard,
                             build_card_view, card_stats, create_bulk_job,
                             get_bulk_job, recent_bulk_jobs, recent_events)
from utils.db import db
from utils.identity_card_pdf import LAYOUTS, generate_identity_card_pdf
from utils.qr_generator import generate_qr_data
from utils.security import admin_required, audit

identity_bp = Blueprint("identity", __name__)
PER_PAGE = 25
MAX_BULK = 5000


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "user")).strip("._")
    return cleaned[:80] or "user"


def _ids(values) -> list[int]:
    result = []
    for value in values or []:
        text = str(value).strip()
        if text.isdigit():
            number = int(text)
            if number not in result:
                result.append(number)
    return result


def _base_url() -> str:
    configured = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
    if configured:
        return configured
    try:
        return request.url_root.rstrip("/")
    except RuntimeError:
        return ""


def _card_view(user: User, card: IdentityCard | None, theme: str = "light") -> dict:
    view = build_card_view(user, card, _base_url())
    view["photo_url"] = (url_for("static", filename=view["photo_path"])
                         if view.get("photo_path") else "")
    view["qr_data"] = generate_qr_data(view["qr_payload"]) if card else ""
    view["theme"] = "dark" if str(theme).lower() == "dark" else "light"
    return view


def _card_for(user: User) -> IdentityCard:
    card, _ = IdentityCard.ensure_for_user(user.id, current_user.id)
    return card


def _pdf_response(user: User, card: IdentityCard, *, download: bool,
                  actor_action: str = "identity_card_pdf") -> object:
    data = _card_view(user, card)
    data["qr_payload"] = f"{_base_url().rstrip('/')}/identity/verify/{card.verification_token}"
    fd = tempfile.NamedTemporaryFile(prefix="cfb-identity-", suffix=".pdf", delete=False)
    path = fd.name
    fd.close()
    try:
        generate_identity_card_pdf(
            [data], path, layout="1", orientation="portrait",
            design=request.args.get("design") or "institutional",
            cutting_guides=request.args.get("cutting_guides", "1") != "0",
            include_qr=request.args.get("include_qr", "1") != "0",
            title=f"Identity Card {user.username}",
        )
        audit(actor_action, target=user.id, card_number=card.card_number,
              download=download)
        response = send_file(
            path, mimetype="application/pdf", as_attachment=download,
            download_name=f"ID_Card_{_safe_filename(user.username)}.pdf",
            max_age=0, conditional=False, etag=False,
        )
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
        current_app.logger.exception("Identity card PDF generation failed for user %s", user.id)
        raise


def _card_rows(users: list, cards: dict | None = None) -> list:
    cards = cards if cards is not None else {
        int(card.get("user_id") or 0): IdentityCard(**card)
        for card in db.find_all(CARD_COLLECTION)
    }
    return [{"user": user, "card": cards.get(user.id)} for user in users]


def _filter_users(*, q: str = "", category: str = "", account_status: str = "",
                  card_status: str = "", generation_status: str = "",
                  target: str = "all") -> list:
    users = User.get_all()
    cards = {int(card.get("user_id") or 0): card
             for card in db.find_all(CARD_COLLECTION)}
    needle = (q or "").strip().casefold()
    filtered = []
    for user in users:
        card = cards.get(user.id)
        if needle:
            haystack = " ".join([
                str(user.display_name or ""), str(user.username or ""),
                str(user.id), str(user.account_number or ""), str(user.cif_number or ""),
            ]).casefold()
            if needle not in haystack:
                continue
        if category and str(user.account_category or "").lower() != category.lower():
            continue
        if account_status:
            actual = "frozen" if user.is_frozen else str(user.account_status or "active").lower()
            if actual != account_status.lower():
                continue
        if card_status:
            actual = str(card.get("status") if card else "missing").lower()
            if actual != card_status.lower():
                continue
        if generation_status == "generated" and not card:
            continue
        if generation_status == "missing" and card:
            continue
        filtered.append(user)

    if target == "active":
        filtered = [u for u in filtered if not u.is_frozen and u.account_status == "active"]
    elif target == "inactive":
        filtered = [u for u in filtered if u.is_frozen or u.account_status != "active"]
    elif target == "no_card":
        filtered = [u for u in filtered if u.id not in cards]
    filtered.sort(key=lambda u: ((u.display_name or u.username or "").casefold(), u.id))
    return filtered


def _filters_from_request() -> dict:
    return {
        "q": (request.values.get("q") or "").strip(),
        "category": (request.values.get("category") or "").strip(),
        "account_status": (request.values.get("account_status") or "").strip(),
        "card_status": (request.values.get("card_status") or "").strip(),
        "generation_status": (request.values.get("generation_status") or "").strip(),
        "target": (request.values.get("target") or "all").strip(),
    }


def _options_from_request() -> dict:
    layout = str(request.values.get("layout") or "4")
    if layout not in {"1", "2", "4", "6", "8"}:
        layout = "4"
    orientation = ("landscape" if str(request.values.get("orientation") or "").lower()
                   == "landscape" else "portrait")
    if layout in {"6", "8"}:
        orientation = "landscape"
    return {
        "layout": layout,
        "orientation": orientation,
        "design": str(request.values.get("design") or "institutional"),
        "cutting_guides": request.values.get("cutting_guides", "1") != "0",
        "include_qr": request.values.get("include_qr", "1") != "0",
        "preview_theme": "dark" if request.values.get("preview_theme") == "dark" else "light",
    }


def _paginate(items: list, page: int, per_page: int = PER_PAGE) -> dict:
    total = len(items)
    pages = max(1, math.ceil(total / per_page))
    page = min(max(1, page), pages)
    start = (page - 1) * per_page
    return {
        "items": items[start:start + per_page],
        "page": page,
        "pages": pages,
        "total": total,
        "start": start + 1 if total else 0,
        "end": min(start + per_page, total),
    }


def _user_or_404(user_id: int) -> User:
    user = User.get_by_id(user_id)
    if not user:
        abort(404)
    return user


# ── User-facing card ────────────────────────────────────────────────────────

@identity_bp.route("/identity")
@login_required
def my_card():
    card = _card_for(current_user)
    theme = request.args.get("theme", "light")
    return render_template("identity/my_card.html", card=_card_view(current_user, card, theme),
                           events=recent_events(current_user.id, 8), theme=theme)


@identity_bp.route("/identity/card.pdf")
@login_required
def my_card_pdf():
    card = _card_for(current_user)
    download = request.args.get("download", "1") != "0"
    return _pdf_response(current_user, card, download=download,
                         actor_action="identity_card_pdf_self")


@identity_bp.route("/identity/refresh", methods=["POST"])
@login_required
def refresh_my_card():
    card = _card_for(current_user)
    audit("identity_card_refreshed", target=current_user.id, card_number=card.card_number)
    flash("Your identity card has been refreshed from your current profile.", "success")
    return redirect(url_for("identity.my_card"))


@identity_bp.route("/identity/verify/<token>")
def verify(token):
    card = IdentityCard.get_by_token(token)
    if not card:
        abort(404)
    user = User.get_by_id(card.user_id)
    if not user:
        abort(404)
    return render_template("identity/verify.html", card=_card_view(user, card))


# ── Administrator card management ───────────────────────────────────────────

@identity_bp.route("/admin/identity")
@login_required
@admin_required
def admin_dashboard():
    filters = _filters_from_request()
    users = _filter_users(**filters)
    cards = {int(card.get("user_id") or 0): IdentityCard(**card)
             for card in db.find_all(CARD_COLLECTION)}
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        page = 1
    pagination = _paginate(users, page)
    categories = sorted({str(user.account_category or "").lower()
                         for user in User.get_all() if user.account_category})
    return render_template(
        "identity/admin_dashboard.html",
        rows=_card_rows(pagination["items"], cards),
        pagination=pagination, filters=filters, stats=card_stats(User.get_all()),
        categories=categories, recent_jobs=recent_bulk_jobs(5),
    )


@identity_bp.route("/admin/identity/<int:user_id>")
@login_required
@admin_required
def admin_card(user_id):
    user = _user_or_404(user_id)
    card = IdentityCard.get_for_user(user.id)
    theme = request.args.get("theme", "light")
    return render_template(
        "identity/admin_card.html", user=user, card=_card_view(user, card, theme),
        card_record=card, events=recent_events(user.id, 20), theme=theme,
        statuses=VALID_STATUSES,
    )


@identity_bp.route("/admin/identity/<int:user_id>/generate", methods=["POST"])
@login_required
@admin_required
def admin_generate(user_id):
    user = _user_or_404(user_id)
    regenerate = request.form.get("regenerate") == "1"
    department = request.form.get("department")
    designation = request.form.get("designation")
    try:
        card, action = IdentityCard.ensure_for_user(
            user.id, current_user.id, regenerate=regenerate,
            department=department, designation=designation,
        )
    except (ValueError, RuntimeError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("identity.admin_card", user_id=user.id))
    audit("identity_card_" + action, target=user.id, card_number=card.card_number)
    flash(f"Identity card {action} for {user.display_name}.", "success")
    return redirect(url_for("identity.admin_card", user_id=user.id))


@identity_bp.route("/admin/identity/<int:user_id>/status", methods=["POST"])
@login_required
@admin_required
def admin_status(user_id):
    user = _user_or_404(user_id)
    try:
        card = IdentityCard.set_status(user.id, request.form.get("status") or "",
                                       current_user.id)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("identity.admin_card", user_id=user.id))
    audit("identity_card_status_changed", target=user.id, card_number=card.card_number,
          status=card.status)
    flash(f"Card status changed to {card.status.upper()}.", "success")
    return redirect(url_for("identity.admin_card", user_id=user.id))


@identity_bp.route("/admin/identity/<int:user_id>/update", methods=["POST"])
@login_required
@admin_required
def admin_update(user_id):
    user = _user_or_404(user_id)
    fields = {
        "department": request.form.get("department", ""),
        "designation": request.form.get("designation", ""),
        "issued_at": request.form.get("issued_at", ""),
        "expires_at": request.form.get("expires_at", ""),
        "notes": request.form.get("notes", ""),
    }
    try:
        card = IdentityCard.update_card(user.id, current_user.id, **fields)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("identity.admin_card", user_id=user.id))
    audit("identity_card_updated", target=user.id, card_number=card.card_number,
          fields=",".join(sorted(key for key, value in fields.items() if value)))
    flash("Identity card information updated.", "success")
    return redirect(url_for("identity.admin_card", user_id=user.id))


@identity_bp.route("/admin/identity/<int:user_id>/pdf")
@login_required
@admin_required
def admin_card_pdf(user_id):
    user = _user_or_404(user_id)
    card = IdentityCard.get_for_user(user.id)
    if not card:
        flash("Generate the identity card before downloading it.", "error")
        return redirect(url_for("identity.admin_card", user_id=user.id))
    download = request.args.get("download", "1") != "0"
    return _pdf_response(user, card, download=download,
                         actor_action="identity_card_pdf_admin")


# ── Bulk generation ─────────────────────────────────────────────────────────

def _bulk_users(filters: dict) -> list:
    target = filters.get("target") or "all"
    if target == "selected":
        ids = _ids(request.values.getlist("user_ids"))
        return [u for u in (User.get_by_id(uid) for uid in ids) if u]
    return _filter_users(**filters)


def _bulk_summary(users: list, cards: list, options: dict, *,
                  generated: int = 0, reused: int = 0,
                  failures: list | None = None) -> dict:
    grid = LAYOUTS[options["orientation"]].get(options["layout"], (2, 2))
    per_page = grid[0] * grid[1]
    return {
        "selected": len(users),
        "cards": len(cards),
        "generated": generated,
        "reused": reused,
        "failed": len(failures or []),
        "pages": math.ceil(len(cards) / per_page) if cards else 0,
        "failures": failures or [],
    }


@identity_bp.route("/admin/identity/bulk", methods=["GET", "POST"])
@login_required
@admin_required
def admin_bulk():
    filters = _filters_from_request()
    options = _options_from_request()
    if request.method == "GET":
        users = _filter_users(**filters)
        categories = sorted({str(user.account_category or "").lower()
                             for user in User.get_all() if user.account_category})
        return render_template(
            "identity/admin_bulk.html", rows=_card_rows(users), users=users,
            filters=filters, options=options, selected_ids=[],
            summary=None, failures=[], max_bulk=MAX_BULK, categories=categories,
        )

    users = _bulk_users(filters)
    if not users:
        flash("Select at least one user or choose a filter that matches users.", "error")
        return redirect(url_for("identity.admin_bulk"))
    if len(users) > MAX_BULK:
        flash(f"Select no more than {MAX_BULK} users in one operation.", "error")
        return redirect(url_for("identity.admin_bulk"))
    selected_ids = [u.id for u in users]
    action = request.form.get("action") or "preview"
    if action not in {"preview", "generate"}:
        abort(400)

    if action == "preview":
        cards = [IdentityCard.get_for_user(u.id) for u in users]
        rows = [{"user": user, "card": card,
                 "view": _card_view(user, card, options["preview_theme"])}
                for user, card in zip(users, cards)]
        summary = _bulk_summary(users, users, options,
                                generated=0, reused=sum(1 for c in cards if c))
        return render_template(
            "identity/bulk_preview.html", rows=rows, users=users, filters=filters,
            options=options, selected_ids=selected_ids, summary=summary,
            failures=[], max_bulk=MAX_BULK,
        )

    cards = []
    failures = []
    generated = 0
    reused = 0
    for user in users:
        try:
            card, outcome = IdentityCard.ensure_for_user(user.id, current_user.id)
            cards.append(card)
            if outcome == "generated":
                generated += 1
            else:
                reused += 1
        except Exception as exc:
            current_app.logger.exception("Bulk identity card failed for user %s", user.id)
            failures.append({"user_id": user.id, "username": user.username,
                             "error": str(exc)[:240]})
    summary = _bulk_summary(users, cards, options, generated=generated,
                            reused=reused, failures=failures)
    if failures:
        rows = [{"user": user, "card": IdentityCard.get_for_user(user.id),
                 "view": _card_view(user, IdentityCard.get_for_user(user.id),
                                    options["preview_theme"])}
                for user in users]
        flash("Some cards could not be generated. No partial PDF was created.", "error")
        return render_template(
            "identity/bulk_preview.html", rows=rows, users=users, filters=filters,
            options=options, selected_ids=selected_ids, summary=summary,
            failures=failures, max_bulk=MAX_BULK,
        ), 400

    job = create_bulk_job(current_user.id, selected_ids, options, summary)
    audit("identity_bulk_generated", target=job["job_id"], users=len(users),
          generated=generated, reused=reused, pages=summary["pages"])
    return redirect(url_for("identity.bulk_result", job_id=job["job_id"]))


@identity_bp.route("/admin/identity/bulk/result/<job_id>")
@login_required
@admin_required
def bulk_result(job_id):
    job = get_bulk_job(job_id)
    if not job:
        abort(404)
    return render_template("identity/bulk_result.html", job=job,
                           summary=job.get("summary") or {},
                           options=job.get("options") or {})


@identity_bp.route("/admin/identity/bulk/pdf/<job_id>")
@login_required
@admin_required
def bulk_pdf(job_id):
    job = get_bulk_job(job_id)
    if not job:
        abort(404)
    options = job.get("options") or {}
    users = [u for u in (User.get_by_id(uid) for uid in job.get("user_ids", [])) if u]
    if not users:
        flash("No users remain for this bulk job.", "error")
        return redirect(url_for("identity.admin_dashboard"))
    views = []
    for user in users:
        card = IdentityCard.get_for_user(user.id)
        if not card:
            flash(f"Identity card missing for {user.username}; regenerate the job.", "error")
            return redirect(url_for("identity.bulk_result", job_id=job_id))
        view = _card_view(user, card)
        view["qr_payload"] = f"{_base_url().rstrip('/')}/identity/verify/{card.verification_token}"
        views.append(view)
    fd = tempfile.NamedTemporaryFile(prefix="cfb-identity-bulk-", suffix=".pdf", delete=False)
    path = fd.name
    fd.close()
    try:
        generate_identity_card_pdf(
            views, path, layout=options.get("layout", "4"),
            orientation=options.get("orientation", "portrait"),
            design=options.get("design", "institutional"),
            cutting_guides=bool(options.get("cutting_guides", True)),
            include_qr=bool(options.get("include_qr", True)),
            title=f"Bulk Identity Cards {datetime.utcnow():%Y-%m-%d}",
        )
        audit("identity_bulk_pdf_downloaded", target=job_id, users=len(views))
        response = send_file(
            path, mimetype="application/pdf", as_attachment=True,
            download_name=f"Bulk_ID_Cards_{datetime.utcnow():%Y-%m-%d}.pdf",
            max_age=0, conditional=False, etag=False,
        )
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
        current_app.logger.exception("Bulk identity PDF failed for job %s", job_id)
        flash("Could not generate the bulk identity-card PDF.", "error")
        return redirect(url_for("identity.bulk_result", job_id=job_id))
