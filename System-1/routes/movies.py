"""Movie catalogue, seat booking, accessories, and ticket validation."""

from __future__ import annotations

import math
import secrets
import tempfile
from datetime import datetime

from flask import (Blueprint, abort, flash, redirect, render_template, request,
                   send_file, url_for)
from flask_login import current_user, login_required

from models import (CreditCard, DebitCard, Movie, MovieAccessory, MovieBooking,
                    PrepaidCard, Showtime, _next_id)
from utils.db import db
from utils.ledger import LedgerError, refund_payment
from utils.payment_service import cards_for, issue_nonce, pay_from_form, require_nonce
from utils.payment_targets import reverse_target, target_from_record
from utils.security import admin_required, audit, rate_limit

movies_bp = Blueprint("movies", __name__)

MAX_SEATS = 10


def _showtime_or_404(showtime_id: int) -> Showtime:
    showtime = Showtime.get_by_id(showtime_id)
    if not showtime or not showtime.is_active:
        abort(404)
    return showtime


def _accessory_totals(form) -> tuple[list, float]:
    selected = []
    total = 0.0
    for accessory in MovieAccessory.get_all():
        try:
            quantity = int(form.get(f"accessory_{accessory.id}", 0) or 0)
        except (TypeError, ValueError):
            quantity = 0
        if quantity > 0:
            quantity = min(quantity, 20)
            line_total = round(accessory.price * quantity, 2)
            total += line_total
            selected.append({"id": accessory.id, "name": accessory.name,
                             "price": accessory.price, "quantity": quantity,
                             "total": line_total})
    return selected, round(total, 2)


@movies_bp.route("/movies")
def movie_list():
    movies = Movie.get_all()
    data = []
    for movie in movies:
        data.append({"movie": movie, "showtimes": Showtime.get_for_movie(movie.id)})
    return render_template("movies/list.html", movie_data=data)


@movies_bp.route("/movies/<int:movie_id>")
def movie_detail(movie_id):
    movie = Movie.get_by_id(movie_id)
    if not movie or not movie.is_active:
        abort(404)
    return render_template("movies/detail.html", movie=movie,
                           showtimes=Showtime.get_for_movie(movie_id))


@movies_bp.route("/movies/showtime/<int:showtime_id>", methods=["GET", "POST"])
@login_required
@rate_limit("movie_booking", limit=20, window_seconds=60)
def book(showtime_id):
    showtime = _showtime_or_404(showtime_id)
    movie = Movie.get_by_id(showtime.movie_id)
    if not movie:
        abort(404)
    seats = showtime.seats()
    accessories = MovieAccessory.get_all()

    if request.method == "POST":
        selected_labels = request.form.getlist("seats")
        if not selected_labels:
            flash("Choose at least one seat.", "error")
            return redirect(url_for("movies.book", showtime_id=showtime_id))
        if len(selected_labels) > MAX_SEATS:
            flash(f"Choose at most {MAX_SEATS} seats per booking.", "error")
            return redirect(url_for("movies.book", showtime_id=showtime_id))
        if len(selected_labels) != len(set(selected_labels)):
            flash("Duplicate seats are not allowed.", "error")
            return redirect(url_for("movies.book", showtime_id=showtime_id))
        selected_accessories, accessory_total = _accessory_totals(request.form)
        try:
            require_nonce(request.form.get("payment_nonce"))
        except LedgerError as exc:
            flash(str(exc), "error")
            return redirect(url_for("movies.book", showtime_id=showtime_id))
        seat_total = round(showtime.price * len(selected_labels), 2)
        total = round(seat_total + accessory_total, 2)

        try:
            with db.atomic() as data:
                live_showtime = next((s for s in data.get("showtimes", [])
                                      if s.get("id") == showtime_id), None)
                if live_showtime is None or not live_showtime.get("is_active", True):
                    raise LedgerError("This showtime is no longer available")
                seat_rows = [s for s in data.get("movie_seats", [])
                             if s.get("showtime_id") == showtime_id
                             and s.get("seat_label") in selected_labels]
                if len(seat_rows) != len(set(selected_labels)):
                    raise LedgerError("One or more seats no longer exist")
                if any(s.get("status") != "available" for s in seat_rows):
                    raise LedgerError("One or more selected seats are already booked")
                if total <= 0 or not math.isfinite(total):
                    raise LedgerError("Booking total is invalid")
                payment = pay_from_form(
                    data, current_user.id, total,
                    f"Movie booking: {movie.title} seats {', '.join(selected_labels)}",
                    request.form,
                    idempotency_key=f"movie:{current_user.id}:{request.form.get('payment_nonce')}",
                    allow_qr=False,
                )
                reference = payment["source_reference"]
                bookings = data.setdefault("movie_bookings", [])
                booking_id = _next_id(bookings)
                booking = {
                    "id": booking_id, "booking_code": MovieBooking.generate_code(),
                    "user_id": current_user.id, "showtime_id": showtime_id,
                    "seats": selected_labels, "accessories": selected_accessories,
                    "subtotal": seat_total, "total": total,
                    "payment_method": payment["method"], "payment_reference": reference,
                    "payment_source_type": payment.get("source_type"),
                    "payment_source_id": payment.get("source_card_number"),
                    "payment_target_kind": (payment.get("target").kind
                                            if payment.get("target") else None),
                    "payment_target_user_id": (payment.get("target").user_id
                                               if payment.get("target") else None),
                    "payment_target_card_type": (payment.get("target").card_type
                                                 if payment.get("target") else None),
                    "payment_target_card_number": (payment.get("target").card.card_number
                                                   if payment.get("target") else None),
                    "status": "confirmed", "created_at": datetime.utcnow().isoformat(),
                    "qr_token": secrets.token_urlsafe(24), "cancelled_at": None,
                    "checked_in_at": None,
                }
                bookings.append(booking)
                for seat in seat_rows:
                    seat["status"] = "booked"
                    seat["booking_id"] = booking_id
                current_user.balance = next(
                    u["balance"] for u in data.get("users", []) if u.get("id") == current_user.id)
            audit("movie_booking_created", target=booking_id, total=total,
                  seats=selected_labels)
            flash(f"Booking confirmed! {booking['booking_code']} · seats {', '.join(selected_labels)}",
                  "success")
            return redirect(url_for("movies.my_bookings"))
        except LedgerError as exc:
            flash(str(exc), "error")
            return redirect(url_for("movies.book", showtime_id=showtime_id))

    return render_template("movies/seats.html", showtime=showtime, movie=movie,
                           seats=seats, accessories=accessories,
                           debit_cards=DebitCard.get_user_cards(current_user.id),
                           prepaid_cards=PrepaidCard.get_user_cards(current_user.id),
                           credit_cards=CreditCard.get_user_cards(current_user.id),
                           payment_cards=cards_for(current_user.id),
                           payment_nonce=issue_nonce())


@movies_bp.route("/movies/bookings")
@login_required
def my_bookings():
    bookings = MovieBooking.get_for_user(current_user.id)
    showtimes = {s.id: s for s in [Showtime(**s) for s in db.find_all("showtimes")]}
    movies = {m.id: m for m in [Movie(**m) for m in db.find_all("movies")]}
    return render_template("movies/my_bookings.html", bookings=bookings,
                           showtimes=showtimes, movies=movies)


@movies_bp.route("/movies/bookings/<int:booking_id>/cancel", methods=["POST"])
@login_required
def cancel_booking(booking_id):
    booking = MovieBooking.get_by_id(booking_id)
    if not booking or (booking.user_id != current_user.id and not current_user.is_admin):
        abort(404)
    if booking.status == "cancelled":
        flash("This booking is already cancelled.", "warning")
        return redirect(url_for("movies.my_bookings"))
    if booking.status != "confirmed" or booking.checked_in_at:
        flash("This ticket has already been used and cannot be cancelled.", "error")
        return redirect(url_for("movies.my_bookings"))
    try:
        with db.atomic() as data:
            live = next((b for b in data.get("movie_bookings", [])
                         if b.get("id") == booking_id), None)
            if live is None or live.get("status") != "confirmed" or live.get("checked_in_at"):
                raise LedgerError("Booking is no longer active or has been used")
            live["status"] = "cancelled"
            live["cancelled_at"] = datetime.utcnow().isoformat()
            for seat in data.get("movie_seats", []):
                if seat.get("booking_id") == booking_id:
                    seat["status"] = "available"
                    seat["booking_id"] = None
            if booking.payment_method == "qr":
                target = target_from_record(
                    getattr(booking, "payment_target_kind", None),
                    getattr(booking, "payment_target_user_id", None),
                    getattr(booking, "payment_target_card_type", None),
                    getattr(booking, "payment_target_card_number", None))
                reverse_target(data, target, booking.total,
                               f"Movie booking QR reversal: {booking.booking_code}")
            refund_payment(
                data, booking.user_id,
                getattr(booking, "payment_source_type", None) or booking.payment_method,
                booking.total,
                f"Movie booking refund: {booking.booking_code}",
                source_id=booking.payment_source_id,
                idempotency_key=f"movie-refund:{booking_id}")
        audit("movie_booking_cancelled", target=booking_id, total=booking.total)
        flash(f"Booking cancelled. {booking.total:.2f} BRAD refunded to the original payment method.",
              "success")
    except LedgerError as exc:
        flash(str(exc), "error")
    return redirect(url_for("movies.my_bookings"))


@movies_bp.route("/movies/bookings/<int:booking_id>/pdf")
@login_required
def booking_pdf(booking_id):
    from utils.ticket_pdf import generate_movie_ticket_pdf
    booking = MovieBooking.get_by_id(booking_id)
    if not booking or (booking.user_id != current_user.id and not current_user.is_admin):
        abort(404)
    showtime = Showtime.get_by_id(booking.showtime_id)
    movie = Movie.get_by_id(showtime.movie_id) if showtime else None
    if not showtime or not movie:
        abort(404)
    fd = tempfile.NamedTemporaryFile(prefix="cfb-movie-", suffix=".pdf", delete=False)
    path = fd.name
    fd.close()
    try:
        generate_movie_ticket_pdf(booking, movie, showtime, path)
        from flask import after_this_request
        @after_this_request
        def _cleanup(response):
            try:
                import os
                os.unlink(path)
            except OSError:
                pass
            return response
        return send_file(path, mimetype="application/pdf", as_attachment=True,
                         download_name=f"{booking.booking_code}.pdf")
    except Exception:
        try:
            import os
            os.unlink(path)
        except OSError:
            pass
        flash("Could not generate the ticket PDF.", "error")
        return redirect(url_for("movies.my_bookings"))


@movies_bp.route("/admin/movies")
@login_required
@admin_required
def admin_movies():
    movies = [Movie(**m) for m in db.find_all("movies")]
    showtimes = [Showtime(**s) for s in db.find_all("showtimes")]
    accessories = [MovieAccessory(**a) for a in db.find_all("movie_accessories")]
    bookings = MovieBooking.get_all()[:100]
    return render_template("admin/movies.html", movies=movies, showtimes=showtimes,
                           accessories=accessories, bookings=bookings)


@movies_bp.route("/admin/movies/create", methods=["POST"])
@login_required
@admin_required
def admin_create_movie():
    try:
        Movie.create(request.form.get("title", ""), request.form.get("description", ""),
                     int(request.form.get("duration_minutes", 120) or 120),
                     request.form.get("rating", "PG"))
        flash("Movie created.", "success")
    except (ValueError, TypeError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("movies.admin_movies"))


@movies_bp.route("/admin/movies/showtime/create", methods=["POST"])
@login_required
@admin_required
def admin_create_showtime():
    try:
        showtime = Showtime.create(int(request.form.get("movie_id")),
                                   request.form.get("starts_at", ""),
                                   request.form.get("screen", "Screen 1"),
                                   float(request.form.get("price", 250)),
                                   int(request.form.get("rows", 8)),
                                   int(request.form.get("cols", 10)))
        flash(f"Showtime created for {showtime.starts_at}.", "success")
    except (ValueError, TypeError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("movies.admin_movies"))


@movies_bp.route("/admin/movies/accessory/create", methods=["POST"])
@login_required
@admin_required
def admin_create_accessory():
    try:
        MovieAccessory.create(request.form.get("name", ""),
                              float(request.form.get("price", 0)),
                              request.form.get("category", "Snacks"))
        flash("Accessory created.", "success")
    except (ValueError, TypeError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("movies.admin_movies"))


@movies_bp.route("/admin/movies/validate", methods=["GET", "POST"])
@login_required
@admin_required
def admin_validate():
    result = None
    if request.method == "POST":
        code = (request.form.get("booking_code") or "").strip()
        qr = (request.form.get("qr_data") or "").strip()
        token = qr.split(":", 1)[1] if qr.startswith("CFB-MOVIE:") else qr
        booking = MovieBooking.get_by_code(code) if code else None
        if booking is None and token:
            data = db.find_one("movie_bookings", {"qr_token": token})
            booking = MovieBooking(**data) if data else None
        if booking is None:
            result = ("Booking not found", "error")
        elif booking.status != "confirmed":
            result = (f"Booking is {booking.status}", "error")
        elif booking.checked_in_at:
            result = ("This ticket has already been used.", "error")
        else:
            with db.atomic() as data:
                live = next((b for b in data.get("movie_bookings", [])
                             if b.get("id") == booking.id), None)
                if live is None or live.get("status") != "confirmed":
                    result = ("Booking is no longer valid", "error")
                elif live.get("checked_in_at"):
                    result = ("This ticket has already been used.", "error")
                else:
                    live["checked_in_at"] = datetime.utcnow().isoformat()
                    result = ("Booking is valid. Admit the guest.", "success")
    return render_template("admin/validate_movie_ticket.html", result=result)
