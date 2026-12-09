"""Recurring autopay schedules backed by the central ledger."""

from __future__ import annotations

import math
from datetime import datetime

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from models import AutopaySchedule, User, find_card_by_number
from utils.db import db
from utils.security import admin_required, audit, rate_limit

autopay_bp = Blueprint("autopay", __name__)


def _parse_date(raw: str):
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw).isoformat()
    except ValueError as exc:
        raise ValueError("Enter a valid date and time") from exc


@autopay_bp.route("/autopay")
@login_required
def index():
    schedules = sorted(AutopaySchedule.get_for_user(current_user.id),
                       key=lambda s: s.next_run_at or "")
    upcoming = [s for s in schedules if s.status == "active"]
    return render_template("autopay/index.html", schedules=schedules,
                           upcoming=upcoming,
                           now=datetime.utcnow().isoformat())


@autopay_bp.route("/autopay/create", methods=["POST"])
@login_required
@rate_limit("autopay_create", limit=10, window_seconds=60)
def create():
    try:
        name = (request.form.get("name") or "").strip()
        recipient_raw = (request.form.get("recipient") or "").strip()
        amount = float(request.form.get("amount", 0))
        interval_days = int(request.form.get("interval_days", 7))
        start_at = _parse_date(request.form.get("start_at"))
        end_at = _parse_date(request.form.get("end_at"))
        if start_at and end_at and end_at <= start_at:
            raise ValueError("End date must be after the start date")
        if not name:
            raise ValueError("Give this autopay a name")
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("Enter a valid amount")
        if interval_days < 1 or interval_days > 365:
            raise ValueError("Interval must be between 1 and 365 days")
        if recipient_raw.startswith("CFB-CARD:"):
            card_type, card = find_card_by_number(recipient_raw.split(":", 1)[1])
            if card is None:
                raise ValueError("Recipient card not found")
            schedule = AutopaySchedule.create(current_user.id, name, "card",
                                              card.card_number, amount, interval_days,
                                              start_at, end_at, card_type)
        else:
            recipient = User.get_by_username(recipient_raw)
            if recipient is None:
                data = db.find_one("users", {"account_number": recipient_raw})
                recipient = User(**data) if data else None
            if recipient is None:
                raise ValueError("Recipient username or account not found")
            if recipient.id == current_user.id:
                raise ValueError("You cannot autopay yourself")
            schedule = AutopaySchedule.create(current_user.id, name, "user",
                                              recipient.id, amount, interval_days,
                                              start_at, end_at)
        audit("autopay_created", target=schedule.id, amount=amount)
        flash(f"Autopay '{schedule.name}' created. Next run: {schedule.next_run_at}",
              "success")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("autopay.index"))


@autopay_bp.route("/autopay/<int:schedule_id>/pause", methods=["POST"])
@login_required
def pause(schedule_id):
    schedule = AutopaySchedule.get_by_id(schedule_id)
    if not schedule or schedule.user_id != current_user.id:
        flash("Autopay not found", "error")
    elif schedule.pause():
        flash("Autopay paused.", "success")
    return redirect(url_for("autopay.index"))


@autopay_bp.route("/autopay/<int:schedule_id>/resume", methods=["POST"])
@login_required
def resume(schedule_id):
    schedule = AutopaySchedule.get_by_id(schedule_id)
    if not schedule or schedule.user_id != current_user.id:
        flash("Autopay not found", "error")
    elif schedule.resume():
        flash("Autopay resumed.", "success")
    return redirect(url_for("autopay.index"))


@autopay_bp.route("/autopay/<int:schedule_id>/cancel", methods=["POST"])
@login_required
def cancel(schedule_id):
    schedule = AutopaySchedule.get_by_id(schedule_id)
    if not schedule or schedule.user_id != current_user.id:
        flash("Autopay not found", "error")
    elif schedule.cancel():
        audit("autopay_cancelled", target=schedule_id)
        flash("Autopay cancelled.", "success")
    return redirect(url_for("autopay.index"))


@autopay_bp.route("/admin/autopay")
@login_required
@admin_required
def admin_autopay():
    schedules = sorted([AutopaySchedule(**s) for s in db.find_all("autopay_schedules")],
                       key=lambda s: s.next_run_at or "")
    return render_template("admin/autopay.html", schedules=schedules)


@autopay_bp.route("/admin/autopay/process", methods=["POST"])
@login_required
@admin_required
def admin_process():
    results = AutopaySchedule.process_due()
    flash(f"Autopay processed: {results['paid']} paid, {results['failed']} failed.",
          "success" if not results["failed"] else "warning")
    audit("autopay_manual_process", paid=results["paid"], failed=results["failed"])
    return redirect(url_for("autopay.admin_autopay"))
