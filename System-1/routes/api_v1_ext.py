"""Additional JSON API endpoints used by the native Android client.

These routes reuse the same models and ledger as the web application; they do
not duplicate business rules or create an Android-only database.
"""

from __future__ import annotations

import math
import os
import random
import secrets
import tempfile
from datetime import datetime, timedelta

from flask import Blueprint, current_app, g, request, send_file
from flask_login import current_user

from models import (APIToken, CartItem, Company, Course, CourseContent,
                    CourseEnrollment, CreditCard, DebitCard, GameResult, Order, PaymentRequest,
                    PrepaidCard, Product, SellOrder, ShareHolding, StockPriceHistory,
                    Ticket, User, UserTicket, Voucher, _append_transaction,
                    _next_id, find_card_by_token, find_card_by_number)
from models_extra import (CompanyJob, EmploymentContract, JobApplication, Movie,
                          MovieAccessory, MovieBooking, Showtime)
from models_identity import IdentityCard
from utils.db import db
from utils.ledger import LedgerError, charge_card, credit, refund_payment
from utils.payment_service import charge_source
from utils.payment_targets import reverse_target, target_from_record
from utils.security import audit, rate_limit
from routes.api_v1 import (_absolute, _body, _fail, _number, _ok,
                           _require_api_admin, _require_api_login, _user_payload)

api_v1_ext_bp = Blueprint("api_v1_ext", __name__)


@api_v1_ext_bp.before_request
def _request_context():
    g.api_request_id = (request.headers.get("X-Request-ID") or secrets.token_hex(16))[:80]


@api_v1_ext_bp.after_request
def _headers(response):
    response.headers["X-Request-ID"] = getattr(g, "api_request_id", "")
    response.headers.setdefault("Cache-Control", "no-store")
    return response


@api_v1_ext_bp.errorhandler(Exception)
def _unexpected(error):
    current_app.logger.exception("Unhandled extended API error: %s", error)
    return _fail("Internal server error", 500, "internal_error")


def _company_payload(company: Company, *, include_holdings: bool = False) -> dict:
    history = StockPriceHistory.get_recent(company.id, 40)
    prices = [h.price for h in history]
    change = 0.0
    if len(prices) >= 2 and prices[0]:
        change = round((prices[-1] - prices[0]) / prices[0] * 100, 2)
    owner = company.get_owner()
    data = {
        "id": company.id, "name": company.name, "symbol": company.symbol,
        "description": company.description, "owner_id": company.owner_id,
        "owner": owner.username if owner else None,
        "total_shares": company.total_shares, "price": round(company.current_price, 6),
        "market_cap": round(company.market_cap, 2),
        "owner_shares": company.get_owner_shares(),
        "public_float": company.get_public_float(),
        "change_pct": change, "sparkline": prices[-20:],
    }
    if include_holdings and current_user.is_authenticated:
        holding = ShareHolding.get_holding(current_user.id, company.id)
        data["my_shares"] = holding.shares if holding else 0
    return data


def _course_payload(course: Course) -> dict:
    creator = course.get_creator()
    content = []
    for item in course.get_content():
        url = item.content_url or ""
        if not str(url).startswith(("http://", "https://")):
            url = _absolute("static/" + str(url))
        content.append({"id": item.id, "type": item.content_type,
                        "title": item.title, "url": url})
    return {
        "id": course.id, "name": course.name, "description": course.description,
        "creator_id": course.creator_id, "creator": creator.username if creator else None,
        "price": round(float(course.price or 0), 2),
        "thumbnail_url": _absolute(course.thumbnail) if course.thumbnail else None,
        "enrollment_count": course.get_enrollment_count(),
        "enrolled": (current_user.is_authenticated and
                     CourseEnrollment.check_enrollment(current_user.id, course.id)),
        "content": content,
    }


def _movie_payload(movie: Movie) -> dict:
    return {
        "id": movie.id, "title": movie.title, "description": movie.description,
        "duration_minutes": movie.duration_minutes, "rating": movie.rating,
        "poster_url": movie.poster_url,
        "showtimes": [
            {"id": s.id, "starts_at": s.starts_at, "screen": s.screen,
             "price": round(s.price, 2), "rows": s.rows, "cols": s.cols}
            for s in Showtime.get_for_movie(movie.id)
        ],
    }


def _booking_payload(booking: MovieBooking) -> dict:
    showtime = Showtime.get_by_id(booking.showtime_id)
    movie = Movie.get_by_id(showtime.movie_id) if showtime else None
    return {
        "id": booking.id, "code": booking.booking_code, "user_id": booking.user_id,
        "showtime_id": booking.showtime_id,
        "movie": movie.title if movie else None,
        "starts_at": showtime.starts_at if showtime else None,
        "screen": showtime.screen if showtime else None,
        "seats": booking.seats, "accessories": booking.accessories,
        "subtotal": booking.subtotal, "total": booking.total,
        "status": booking.status, "created_at": booking.created_at,
        "qr_token": booking.qr_token, "checked_in_at": booking.checked_in_at,
    }


def _stock_trade(data: dict, buyer_id: int, seller_id: int, amount: float,
                 description: str) -> None:
    buyer = next((u for u in data.get("users", []) if u.get("id") == buyer_id), None)
    seller = next((u for u in data.get("users", []) if u.get("id") == seller_id), None)
    if not buyer or not seller or buyer.get("is_frozen") or seller.get("is_frozen"):
        raise LedgerError("One of the accounts is unavailable")
    if float(buyer.get("balance", 0)) < amount:
        raise LedgerError("Insufficient balance")
    buyer["balance"] = round(float(buyer.get("balance", 0)) - amount, 2)
    seller["balance"] = round(float(seller.get("balance", 0)) + amount, 2)
    _append_transaction(data, buyer_id, "debit", amount, buyer["balance"], description)
    _append_transaction(data, seller_id, "credit", amount, seller["balance"], description)
    current_user.balance = buyer["balance"]


@api_v1_ext_bp.route("/stocks", methods=["GET"])
@_require_api_login
def stocks_market():
    return _ok([_company_payload(c, include_holdings=True) for c in Company.get_all()])


@api_v1_ext_bp.route("/stocks/portfolio", methods=["GET"])
@_require_api_login
def stocks_portfolio():
    holdings = []
    total_value = total_invested = 0.0
    for h in ShareHolding.get_user_holdings(current_user.id):
        company = Company.get_by_id(h.company_id)
        if not company or not company.is_active:
            continue
        value = h.shares * company.current_price
        invested = h.shares * float(h.avg_buy_price or 0)
        total_value += value
        total_invested += invested
        holdings.append({
            "company": _company_payload(company), "shares": h.shares,
            "avg_buy_price": round(float(h.avg_buy_price or 0), 6),
            "current_value": round(value, 2), "invested": round(invested, 2),
            "pnl": round(value - invested, 2),
            "pnl_pct": round((value - invested) / invested * 100, 2) if invested else 0,
        })
    orders = []
    for order in SellOrder.get_user_orders(current_user.id):
        company = Company.get_by_id(order.company_id)
        if company:
            orders.append({"id": order.id, "company_id": company.id,
                           "company": company.name, "symbol": company.symbol,
                           "shares": order.shares,
                           "price_per_share": round(order.price_per_share, 6),
                           "is_active": order.is_active})
    return _ok({"holdings": holdings, "orders": orders,
                "total_value": round(total_value, 2),
                "total_invested": round(total_invested, 2),
                "total_pnl": round(total_value - total_invested, 2)})


@api_v1_ext_bp.route("/stocks/company/<int:company_id>", methods=["GET"])
@_require_api_login
def stock_company(company_id: int):
    company = Company.get_by_id(company_id)
    if not company or not company.is_active:
        return _fail("Company not found", 404, "not_found")
    payload = _company_payload(company, include_holdings=True)
    payload["holders"] = []
    for h in company.get_all_holders():
        user = User.get_by_id(h.user_id)
        if user:
            payload["holders"].append({"user_id": user.id, "username": user.username,
                                       "shares": h.shares,
                                       "pct": round(h.shares / company.total_shares * 100, 2)})
    payload["orders"] = []
    for order in SellOrder.get_company_orders(company.id):
        seller = User.get_by_id(order.seller_id)
        payload["orders"].append({"id": order.id, "shares": order.shares,
                                  "price_per_share": round(order.price_per_share, 6),
                                  "seller": seller.username if seller else "Seller"})
    payload["is_owner"] = company.owner_id == current_user.id
    payload["jobs"] = [{"id": j.id, "title": j.title, "description": j.description,
                        "positions": j.positions, "salary_min": j.salary_min,
                        "salary_max": j.salary_max, "is_active": j.is_active}
                       for j in CompanyJob.get_by_company(company.id)]
    return _ok(payload)


@api_v1_ext_bp.route("/stocks/company", methods=["POST"])
@_require_api_login
@rate_limit("api_stock_create", limit=5, window_seconds=3600)
def stock_create_company():
    payload = _body()
    if Company.get_by_owner(current_user.id):
        return _fail("You already own a company", 409, "company_exists")
    name = str(payload.get("name") or "").strip()
    symbol = str(payload.get("symbol") or "").strip().upper()
    try:
        total_shares = int(payload.get("total_shares") or 0)
    except (TypeError, ValueError):
        total_shares = 0
    if len(name) < 3:
        return _fail("Company name must be at least 3 characters", 400, "invalid_name")
    if not (2 <= len(symbol) <= 5 and symbol.isalpha()):
        return _fail("Symbol must be 2-5 letters", 400, "invalid_symbol")
    if Company.get_by_symbol(symbol):
        return _fail("Symbol is already taken", 409, "symbol_taken")
    if total_shares < 100 or total_shares > 10_000_000:
        return _fail("Issue between 100 and 10,000,000 shares", 400, "invalid_shares")
    if current_user.balance <= 0:
        return _fail("You need a positive balance to set an initial price", 400, "no_balance")
    company = Company.create(name, symbol, str(payload.get("description") or ""),
                             current_user.id, total_shares)
    audit("api_company_created", target=company.id, symbol=company.symbol)
    return _ok({"company": _company_payload(company)}, 201)


@api_v1_ext_bp.route("/stocks/company/<int:company_id>/buy", methods=["POST"])
@_require_api_login
@rate_limit("api_stock_buy", limit=60, window_seconds=60)
def stock_buy(company_id: int):
    company = Company.get_by_id(company_id)
    if not company or not company.is_active:
        return _fail("Company not found", 404, "not_found")
    if company.owner_id == current_user.id:
        return _fail("You cannot buy your own company's shares", 400, "own_company")
    try:
        shares = int(_body().get("shares") or 0)
    except (TypeError, ValueError):
        shares = 0
    if shares <= 0:
        return _fail("Enter a valid number of shares", 400, "invalid_shares")
    price = float(company.current_price)
    total = round(shares * price, 2)
    if not math.isfinite(total) or total <= 0:
        return _fail("Invalid order total", 400, "invalid_total")
    try:
        with db.atomic() as data:
            owner_holding = next((h for h in data.get("share_holdings", [])
                                  if h.get("user_id") == company.owner_id
                                  and h.get("company_id") == company_id), None)
            if not owner_holding or int(owner_holding.get("shares", 0)) < shares:
                raise LedgerError("The owner does not have enough shares for sale")
            _stock_trade(data, current_user.id, company.owner_id, total,
                         f"Bought {shares} shares of {company.symbol} at {price:.4f} BRAD/share")
            owner_holding["shares"] = int(owner_holding.get("shares", 0)) - shares
            holdings = data.setdefault("share_holdings", [])
            buyer_holding = next((h for h in holdings if h.get("user_id") == current_user.id
                                  and h.get("company_id") == company_id), None)
            if buyer_holding is None:
                holdings.append({"id": _next_id(holdings), "user_id": current_user.id,
                                 "company_id": company_id, "shares": shares,
                                 "avg_buy_price": price})
            else:
                old = int(buyer_holding.get("shares", 0))
                buyer_holding["avg_buy_price"] = round(
                    (old * float(buyer_holding.get("avg_buy_price", 0) or 0) + shares * price)
                    / (old + shares), 6)
                buyer_holding["shares"] = old + shares
    except LedgerError as exc:
        return _fail(str(exc), 400, "trade_failed")
    company.record_price_history()
    audit("api_stock_bought", target=company_id, shares=shares, total=total)
    return _ok({"message": f"Bought {shares} shares", "shares": shares,
                "total": total, "balance": round(current_user.balance, 2)})


@api_v1_ext_bp.route("/stocks/company/<int:company_id>/sell", methods=["POST"])
@_require_api_login
@rate_limit("api_stock_sell", limit=60, window_seconds=60)
def stock_sell(company_id: int):
    company = Company.get_by_id(company_id)
    if not company:
        return _fail("Company not found", 404, "not_found")
    try:
        shares = int(_body().get("shares") or 0)
    except (TypeError, ValueError):
        shares = 0
    if shares <= 0:
        return _fail("Enter a valid number of shares", 400, "invalid_shares")
    price = float(company.current_price)
    total = round(shares * price, 2)
    try:
        with db.atomic() as data:
            holding = next((h for h in data.get("share_holdings", [])
                            if h.get("user_id") == current_user.id
                            and h.get("company_id") == company_id), None)
            if not holding or int(holding.get("shares", 0)) < shares:
                raise LedgerError("You do not have enough shares")
            _stock_trade(data, company.owner_id, current_user.id, total,
                         f"Sold {shares} shares of {company.symbol} at {price:.4f} BRAD/share")
            holding["shares"] = int(holding.get("shares", 0)) - shares
            owner_holding = next((h for h in data.get("share_holdings", [])
                                  if h.get("user_id") == company.owner_id
                                  and h.get("company_id") == company_id), None)
            if owner_holding is None:
                data.setdefault("share_holdings", []).append(
                    {"id": _next_id(data["share_holdings"]), "user_id": company.owner_id,
                     "company_id": company_id, "shares": shares, "avg_buy_price": 0.0})
            else:
                owner_holding["shares"] = int(owner_holding.get("shares", 0)) + shares
    except LedgerError as exc:
        return _fail(str(exc), 400, "trade_failed")
    company.record_price_history()
    audit("api_stock_sold", target=company_id, shares=shares, total=total)
    return _ok({"message": f"Sold {shares} shares", "shares": shares,
                "total": total, "balance": round(current_user.balance, 2)})


@api_v1_ext_bp.route("/stocks/company/<int:company_id>/list", methods=["POST"])
@_require_api_login
def stock_list_shares(company_id: int):
    company = Company.get_by_id(company_id)
    if not company:
        return _fail("Company not found", 404, "not_found")
    payload = _body()
    try:
        shares = int(payload.get("shares") or 0)
        price = float(payload.get("price_per_share") or 0)
    except (TypeError, ValueError):
        return _fail("Invalid values", 400, "invalid_values")
    if shares <= 0 or not math.isfinite(price) or price <= 0:
        return _fail("Shares and price must be positive", 400, "invalid_values")
    holding = ShareHolding.get_holding(current_user.id, company_id)
    if not holding or holding.shares < shares:
        return _fail("You do not have enough shares", 400, "insufficient_shares")
    if price < company.current_price * 0.5:
        return _fail("Price is below 50% of market price", 400, "price_too_low")
    order = SellOrder.create(current_user.id, company_id, shares, price)
    audit("api_stock_listed", target=company_id, shares=shares, price=price)
    return _ok({"order": {"id": order.id, "shares": order.shares,
                          "price_per_share": order.price_per_share}}, 201)


@api_v1_ext_bp.route("/stocks/orders/<int:order_id>/buy", methods=["POST"])
@_require_api_login
def stock_buy_order(order_id: int):
    order = SellOrder.get_by_id(order_id)
    if not order or not order.is_active:
        return _fail("Order not found", 404, "not_found")
    if order.seller_id == current_user.id:
        return _fail("You cannot buy your own order", 400, "own_order")
    company = Company.get_by_id(order.company_id)
    if not company:
        return _fail("Company not found", 404, "not_found")
    try:
        shares = int(_body().get("shares") or order.shares)
    except (TypeError, ValueError):
        shares = 0
    price = float(order.price_per_share)
    try:
        with db.atomic() as data:
            live = next((o for o in data.get("sell_orders", []) if o.get("id") == order_id), None)
            if not live or not live.get("is_active", True):
                raise LedgerError("Order is no longer available")
            shares = min(max(0, shares), int(live.get("shares", 0)))
            if shares <= 0:
                raise LedgerError("Invalid shares")
            total = round(shares * price, 2)
            seller_holding = next((h for h in data.get("share_holdings", [])
                                   if h.get("user_id") == order.seller_id
                                   and h.get("company_id") == order.company_id), None)
            if not seller_holding or int(seller_holding.get("shares", 0)) < shares:
                raise LedgerError("Seller no longer has enough shares")
            _stock_trade(data, current_user.id, order.seller_id, total,
                         f"Bought {shares} shares of {company.symbol} from a sell order")
            seller_holding["shares"] = int(seller_holding.get("shares", 0)) - shares
            holdings = data.setdefault("share_holdings", [])
            buyer_holding = next((h for h in holdings if h.get("user_id") == current_user.id
                                  and h.get("company_id") == order.company_id), None)
            if buyer_holding is None:
                holdings.append({"id": _next_id(holdings), "user_id": current_user.id,
                                 "company_id": order.company_id, "shares": shares,
                                 "avg_buy_price": price})
            else:
                old = int(buyer_holding.get("shares", 0))
                buyer_holding["avg_buy_price"] = round(
                    (old * float(buyer_holding.get("avg_buy_price", 0) or 0) + shares * price)
                    / (old + shares), 6)
                buyer_holding["shares"] = old + shares
            live["shares"] = int(live.get("shares", 0)) - shares
            if live["shares"] <= 0:
                live["is_active"] = False
    except LedgerError as exc:
        return _fail(str(exc), 400, "trade_failed")
    company.record_price_history()
    return _ok({"message": f"Bought {shares} shares", "shares": shares,
                "total": round(shares * price, 2), "balance": round(current_user.balance, 2)})


@api_v1_ext_bp.route("/stocks/orders/<int:order_id>/cancel", methods=["POST"])
@_require_api_login
def stock_cancel_order(order_id: int):
    order = SellOrder.get_by_id(order_id)
    if not order or order.seller_id != current_user.id:
        return _fail("Order not found", 404, "not_found")
    order.cancel()
    return _ok({"message": "Sell order cancelled"})


# ── Courses ────────────────────────────────────────────────────────────────

@api_v1_ext_bp.route("/courses", methods=["GET"])
@_require_api_login
def courses_list():
    return _ok([_course_payload(c) for c in Course.get_all()])


@api_v1_ext_bp.route("/courses/my", methods=["GET"])
@_require_api_login
def courses_my():
    created = [_course_payload(c) for c in Course.get_user_courses(current_user.id)]
    enrolled = []
    for enrollment in CourseEnrollment.get_user_enrollments(current_user.id):
        course = Course.get_by_id(enrollment.course_id)
        if course:
            enrolled.append({"enrollment_id": enrollment.id,
                             "paid": enrollment.paid,
                             "enrolled_at": enrollment.enrolled_at,
                             "course": _course_payload(course)})
    return _ok({"created": created, "enrolled": enrolled})


@api_v1_ext_bp.route("/courses/<int:course_id>", methods=["GET"])
@_require_api_login
def courses_detail(course_id: int):
    course = Course.get_by_id(course_id)
    if not course or not course.is_active or course.is_disabled:
        return _fail("Course not found", 404, "not_found")
    return _ok({"course": _course_payload(course)})


@api_v1_ext_bp.route("/courses", methods=["POST"])
@_require_api_login
@rate_limit("api_course_create", limit=10, window_seconds=3600)
def courses_create():
    payload = _body()
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    try:
        price = float(payload.get("price") or 0)
    except (TypeError, ValueError):
        return _fail("Invalid price", 400, "invalid_price")
    if not name or not description:
        return _fail("Name and description are required", 400, "invalid_course")
    if not math.isfinite(price) or price < 0:
        return _fail("Price must be non-negative", 400, "invalid_price")
    course = Course.create(name[:150], description[:4000], current_user.id, round(price, 2))
    audit("api_course_created", target=course.id)
    return _ok({"course": _course_payload(course)}, 201)


@api_v1_ext_bp.route("/courses/<int:course_id>/content", methods=["POST"])
@_require_api_login
def courses_add_content(course_id: int):
    course = Course.get_by_id(course_id)
    if not course or course.creator_id != current_user.id:
        return _fail("Course not found", 404, "not_found")
    payload = _body()
    content_type = str(payload.get("type") or "").strip().lower()
    title = str(payload.get("title") or "").strip()
    url = str(payload.get("url") or "").strip()
    if content_type not in {"video", "pdf", "image", "link", "html"}:
        return _fail("Choose a valid content type", 400, "invalid_type")
    if not title or not url:
        return _fail("Title and URL/content are required", 400, "invalid_content")
    if content_type in {"video", "link"} and not url.startswith(("http://", "https://")):
        url = "https://" + url
    item = CourseContent.create(course_id, content_type, title[:150], url[:2000])
    return _ok({"content": {"id": item.id, "type": item.content_type,
                            "title": item.title, "url": item.content_url}}, 201)


@api_v1_ext_bp.route("/courses/<int:course_id>/enroll", methods=["POST"])
@_require_api_login
def courses_enroll(course_id: int):
    course = Course.get_by_id(course_id)
    if not course or not course.is_active or course.is_disabled:
        return _fail("Course not found", 404, "not_found")
    if float(course.price or 0) > 0:
        return _fail("This is a paid course; use checkout", 400, "paid_course")
    if CourseEnrollment.check_enrollment(current_user.id, course_id):
        return _fail("You are already enrolled", 409, "already_enrolled")
    enrollment = CourseEnrollment.create(current_user.id, course_id, paid=False)
    return _ok({"enrollment_id": enrollment.id, "message": "Enrolled"})


@api_v1_ext_bp.route("/courses/<int:course_id>/checkout", methods=["POST"])
@_require_api_login
@rate_limit("api_course_checkout", limit=20, window_seconds=60)
def courses_checkout(course_id: int):
    course = Course.get_by_id(course_id)
    if not course or not course.is_active or course.is_disabled:
        return _fail("Course not found", 404, "not_found")
    if course.creator_id == current_user.id:
        return _fail("You cannot purchase your own course", 400, "own_course")
    if CourseEnrollment.check_enrollment(current_user.id, course_id):
        return _fail("You are already enrolled", 409, "already_enrolled")
    payload = _body()
    price = round(float(course.price or 0), 2)
    try:
        with db.atomic() as data:
            buyer = next((u for u in data.get("users", []) if u.get("id") == current_user.id), None)
            creator = next((u for u in data.get("users", []) if u.get("id") == course.creator_id), None)
            if not buyer or not creator or buyer.get("is_frozen"):
                raise LedgerError("Account unavailable")
            if price > 0:
                charge_source(
                    data, current_user.id, price, f"Course purchase: {course.name}",
                    str(payload.get("source_type") or "balance"),
                    str(payload.get("card_number") or ""),
                    str(payload.get("card_pin") or ""),
                    idempotency_key=f"course-api:{current_user.id}:{request.headers.get('Idempotency-Key') or secrets.token_hex(8)}",
                )
                creator["balance"] = round(float(creator.get("balance", 0)) + price, 2)
                _append_transaction(data, creator["id"], "credit", price,
                                    creator["balance"], f"Course sale: {course.name}")
            enrollments = data.setdefault("course_enrollments", [])
            if any(e.get("user_id") == current_user.id and e.get("course_id") == course_id
                   for e in enrollments):
                raise LedgerError("You are already enrolled")
            enrollments.append({"id": _next_id(enrollments), "user_id": current_user.id,
                                "course_id": course_id,
                                "enrolled_at": datetime.utcnow().isoformat(),
                                "paid": price > 0})
            current_user.balance = buyer["balance"]
    except (LedgerError, ValueError) as exc:
        return _fail(str(exc), 400, "checkout_failed")
    audit("api_course_purchased", target=course_id, price=price)
    return _ok({"message": "Course purchased", "course_id": course_id,
                "balance": round(current_user.balance, 2)})


# ── Movies ─────────────────────────────────────────────────────────────────

@api_v1_ext_bp.route("/movies", methods=["GET"])
@_require_api_login
def movies_list():
    return _ok([_movie_payload(m) for m in Movie.get_all()])


@api_v1_ext_bp.route("/movies/<int:movie_id>", methods=["GET"])
@_require_api_login
def movies_detail(movie_id: int):
    movie = Movie.get_by_id(movie_id)
    if not movie or not movie.is_active:
        return _fail("Movie not found", 404, "not_found")
    return _ok({"movie": _movie_payload(movie)})


@api_v1_ext_bp.route("/movies/showtimes/<int:showtime_id>", methods=["GET"])
@_require_api_login
def movie_showtime(showtime_id: int):
    showtime = Showtime.get_by_id(showtime_id)
    if not showtime or not showtime.is_active:
        return _fail("Showtime not found", 404, "not_found")
    movie = Movie.get_by_id(showtime.movie_id)
    return _ok({"showtime": _movie_payload(movie)["showtimes"][0] if movie else {},
                "movie": _movie_payload(movie) if movie else None,
                "seats": showtime.seats(),
                "accessories": [{"id": a.id, "name": a.name, "price": a.price,
                                 "category": a.category} for a in MovieAccessory.get_all()]})


@api_v1_ext_bp.route("/movies/showtimes/<int:showtime_id>/book", methods=["POST"])
@_require_api_login
@rate_limit("api_movie_booking", limit=20, window_seconds=60)
def movie_book(showtime_id: int):
    showtime = Showtime.get_by_id(showtime_id)
    if not showtime or not showtime.is_active:
        return _fail("Showtime not found", 404, "not_found")
    movie = Movie.get_by_id(showtime.movie_id)
    payload = _body()
    selected = payload.get("seats") or []
    if not isinstance(selected, list) or not selected:
        return _fail("Choose at least one seat", 400, "no_seats")
    selected = [str(s).strip().upper() for s in selected]
    if len(selected) > 10 or len(selected) != len(set(selected)):
        return _fail("Choose up to 10 unique seats", 400, "invalid_seats")
    accessories = payload.get("accessories") or []
    quantities = {}
    if isinstance(accessories, dict):
        quantities = {int(k): int(v) for k, v in accessories.items() if int(v) > 0}
    elif isinstance(accessories, list):
        for item in accessories:
            try:
                quantities[int(item.get("id"))] = min(20, int(item.get("quantity") or 0))
            except (TypeError, ValueError, AttributeError):
                pass
    selected_accessories = []
    accessory_total = 0.0
    for accessory in MovieAccessory.get_all():
        qty = quantities.get(accessory.id, 0)
        if qty > 0:
            line = round(accessory.price * qty, 2)
            accessory_total += line
            selected_accessories.append({"id": accessory.id, "name": accessory.name,
                                         "price": accessory.price, "quantity": qty,
                                         "total": line})
    seat_total = round(showtime.price * len(selected), 2)
    total = round(seat_total + accessory_total, 2)
    try:
        with db.atomic() as data:
            live = next((s for s in data.get("showtimes", []) if s.get("id") == showtime_id), None)
            if not live or not live.get("is_active", True):
                raise LedgerError("Showtime is no longer available")
            seat_rows = [s for s in data.get("movie_seats", [])
                         if s.get("showtime_id") == showtime_id
                         and s.get("seat_label") in selected]
            if len(seat_rows) != len(selected):
                raise LedgerError("One or more seats do not exist")
            if any(s.get("status") != "available" for s in seat_rows):
                raise LedgerError("One or more seats are already booked")
            charge_source(
                data, current_user.id, total,
                f"Movie booking: {movie.title} seats {', '.join(selected)}",
                str(payload.get("source_type") or "balance"),
                str(payload.get("card_number") or ""),
                str(payload.get("card_pin") or ""),
                idempotency_key=f"movie-api:{current_user.id}:{request.headers.get('Idempotency-Key') or secrets.token_hex(8)}",
            )
            bookings = data.setdefault("movie_bookings", [])
            booking_id = _next_id(bookings)
            booking = {"id": booking_id, "booking_code": MovieBooking.generate_code(),
                       "user_id": current_user.id, "showtime_id": showtime_id,
                       "seats": selected, "accessories": selected_accessories,
                       "subtotal": seat_total, "total": total,
                       "payment_method": str(payload.get("source_type") or "balance"),
                       "payment_reference": None,
                       "payment_source_type": str(payload.get("source_type") or "balance"),
                       "payment_source_id": str(payload.get("card_number") or "") or None,
                       "payment_target_kind": None, "payment_target_user_id": None,
                       "payment_target_card_type": None, "payment_target_card_number": None,
                       "status": "confirmed", "created_at": datetime.utcnow().isoformat(),
                       "qr_token": secrets.token_urlsafe(24), "cancelled_at": None,
                       "checked_in_at": None}
            bookings.append(booking)
            for seat in seat_rows:
                seat["status"] = "booked"
                seat["booking_id"] = booking_id
            current_user.balance = next(u["balance"] for u in data["users"]
                                        if u["id"] == current_user.id)
    except (LedgerError, ValueError) as exc:
        return _fail(str(exc), 400, "booking_failed")
    audit("api_movie_booking", target=booking_id, total=total)
    return _ok({"booking": _booking_payload(MovieBooking.get_by_id(booking_id)),
                "balance": round(current_user.balance, 2)}, 201)


@api_v1_ext_bp.route("/movies/bookings", methods=["GET"])
@_require_api_login
def movie_bookings():
    return _ok([_booking_payload(b) for b in MovieBooking.get_for_user(current_user.id)])


@api_v1_ext_bp.route("/movies/bookings/<int:booking_id>/cancel", methods=["POST"])
@_require_api_login
def movie_cancel(booking_id: int):
    booking = MovieBooking.get_by_id(booking_id)
    if not booking or (booking.user_id != current_user.id and not current_user.is_admin):
        return _fail("Booking not found", 404, "not_found")
    if booking.status == "cancelled":
        return _fail("Booking is already cancelled", 409, "already_cancelled")
    if booking.status != "confirmed" or booking.checked_in_at:
        return _fail("This ticket cannot be cancelled", 400, "not_cancellable")
    try:
        with db.atomic() as data:
            live = next((b for b in data.get("movie_bookings", []) if b.get("id") == booking_id), None)
            if not live or live.get("status") != "confirmed" or live.get("checked_in_at"):
                raise LedgerError("Booking is no longer active")
            live["status"] = "cancelled"
            live["cancelled_at"] = datetime.utcnow().isoformat()
            for seat in data.get("movie_seats", []):
                if seat.get("booking_id") == booking_id:
                    seat["status"] = "available"
                    seat["booking_id"] = None
            refund_payment(
                data, booking.user_id,
                getattr(booking, "payment_source_type", None) or booking.payment_method,
                booking.total, f"Movie booking refund: {booking.booking_code}",
                source_id=booking.payment_source_id,
                idempotency_key=f"movie-api-refund:{booking_id}")
    except LedgerError as exc:
        return _fail(str(exc), 400, "refund_failed")
    return _ok({"message": "Booking cancelled and refunded"})


# ── Developer payment API ──────────────────────────────────────────────────

@api_v1_ext_bp.route("/developer/payment-requests", methods=["POST"])
@_require_api_login
@rate_limit("api_payment_request", limit=60, window_seconds=60)
def developer_payment_request():
    payload = _body()
    token = str(payload.get("token") or "").strip()
    api_token = APIToken.get_by_token(token) if token else None
    if not api_token or not api_token.is_active or api_token.user_id != current_user.id:
        return _fail("Choose one of your active API keys", 400, "invalid_token")
    try:
        amount = _number(payload.get("amount"), "amount", 0.01, 1_000_000_000)
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_amount")
    from utils.security import safe_external_url
    from utils.webhooks import validate_webhook_url
    final_url = safe_external_url(str(payload.get("final_url") or "").strip())
    if not final_url:
        return _fail("final_url must be an absolute http(s) URL", 400, "invalid_redirect")
    callback_url = str(payload.get("callback_url") or api_token.callback_url or "").strip()[:500]
    if callback_url and not safe_external_url(callback_url):
        return _fail("callback_url must be an absolute http(s) URL", 400, "invalid_callback")
    webhook_url = str(payload.get("webhook_url") or api_token.webhook_url or "").strip()[:500]
    if webhook_url and not validate_webhook_url(webhook_url):
        return _fail("webhook_url must be a public http(s) URL", 400, "invalid_webhook")
    session_key = str(payload.get("session_key") or secrets.token_urlsafe(16))[:128]
    request_obj = PaymentRequest.create(
        current_user.id, amount, final_url, session_key=session_key,
        merchant_name=api_token.merchant_name or current_user.username,
        idempotency_key=str(payload.get("idempotency_key") or "")[:128],
        description=str(payload.get("description") or "")[:300],
        callback_url=callback_url, webhook_url=webhook_url)
    from utils.payment_links import build_upi_uri
    base = current_app.config["GET_BASE_URL"]().rstrip("/")
    upi_id = f"{current_user.id}@cfb"
    return _ok({"payment_request": {
        "id": request_obj.id, "txn": request_obj.txn_code, "amount": request_obj.amount,
        "status": request_obj.status, "session_key": request_obj.session_key,
        "payment_url": f"{base}/pay?q={request_obj.txn_code}",
        "guest_payment_url": f"{base}/pay/guest?q={request_obj.txn_code}",
        "upi_id": upi_id,
        "upi_uri": build_upi_uri(upi_id, request_obj.merchant_name or current_user.username,
                                 request_obj.amount, request_obj.description,
                                 request_obj.txn_code),
        "qr_payload": (f"CFB-PAY:{current_user.id}:{request_obj.amount:.2f}:"
                       f"{request_obj.description}"),
        "final_url": request_obj.final_url,
        "merchant_name": request_obj.merchant_name,
        "description": request_obj.description,
        "created_at": request_obj.created_at,
    }}, 201)


@api_v1_ext_bp.route("/developer/payment-requests/verify", methods=["GET"])
@_require_api_login
def developer_verify_payment():
    token = request.args.get("token", "").strip()
    txn = request.args.get("txn", "").strip()
    session_key = request.args.get("session_key", "").strip()
    api_token = APIToken.get_by_token(token) if token else None
    if not api_token or api_token.user_id != current_user.id:
        return _fail("Invalid API token", 401, "invalid_token")
    if txn:
        payment = PaymentRequest.get_by_txn(txn)
    elif session_key:
        payment = next((p for p in PaymentRequest.get_by_merchant(current_user.id)
                        if p.session_key == session_key), None)
    else:
        return _fail("Provide txn or session_key", 400, "missing_reference")
    if not payment or payment.merchant_user_id != current_user.id:
        return _fail("Payment request not found", 404, "not_found")
    return _ok({"txn": payment.txn_code, "status": payment.status,
                "amount": payment.amount, "paid_at": payment.paid_at,
                "final_url": payment.final_url})


@api_v1_ext_bp.route("/developer/payment-requests/<txn>/pay", methods=["POST"])
@_require_api_login
@rate_limit("api_payment_pay", limit=30, window_seconds=60)
def developer_pay_request(txn: str):
    payment = PaymentRequest.get_by_txn(txn)
    if not payment:
        return _fail("Payment request not found", 404, "not_found")
    if payment.status != "pending":
        return _fail("This payment request is no longer pending", 409, "not_pending")
    payload = _body()
    source = str(payload.get("source_type") or "balance").strip().lower()
    if source.endswith("_card"):
        source = source[:-5]
    method = "balance" if source in {"balance", "bank", "bank_account"} else f"{source}_card"
    if method not in {"balance", "debit_card", "prepaid_card", "credit_card"}:
        return _fail("Choose a valid payment source", 400, "invalid_source")
    from routes.payment_api import _notify_payment, _settle_payment
    ok, message = _settle_payment(
        payment_req=payment, payer_id=current_user.id, amount=payment.amount,
        payment_method=method, card_number=str(payload.get("card_number") or ""),
        card_type=source if source != "balance" else None,
        card_pin=str(payload.get("card_pin") or ""), form=None)
    if not ok:
        return _fail(message, 400, "payment_failed")
    _notify_payment(payment, "payment.paid", None)
    audit("api_merchant_payment", target=payment.id, amount=payment.amount)
    return _ok({"message": "Payment successful", "status": "paid",
                "txn": txn, "final_url": payment.final_url,
                "balance": round(current_user.balance, 2)})


@api_v1_ext_bp.route("/developer/docs", methods=["GET"])
@_require_api_login
def developer_docs():
    return _ok({"authentication": "Bearer API key in the token parameter or Authorization header.",
                "initiate": "POST /api/pay/initiate with token, requiredamount, session_key, final_url.",
                "verify": "GET /api/pay/verify?token=...&txn=... or session_key=...",
                "webhooks": "Merchant final_url receives the customer after settlement.",
                "statuses": ["pending", "paid"],
                "idempotency": "Reuse session_key or idempotency_key to get the same request."})


# ── Identity cards ─────────────────────────────────────────────────────────

def _identity_payload(card: IdentityCard, user: User) -> dict:
    data = card.as_dict()
    data.update({"username": user.username, "full_name": user.display_name,
                 "photo_url": _absolute("static/" + user.profile_photo) if user.profile_photo else None,
                 "verify_url": _absolute(f"identity/verify/{card.verification_token}"),
                 "pdf_url": _absolute("identity/card.pdf")})
    return data


@api_v1_ext_bp.route("/identity", methods=["GET"])
@_require_api_login
def identity_my_card():
    card, action = IdentityCard.ensure_for_user(current_user.id, current_user.id)
    return _ok({"card": _identity_payload(card, current_user), "action": action})


@api_v1_ext_bp.route("/identity/refresh", methods=["POST"])
@_require_api_login
def identity_refresh():
    card, action = IdentityCard.ensure_for_user(current_user.id, current_user.id,
                                                regenerate=True)
    audit("api_identity_refreshed", target=current_user.id)
    return _ok({"card": _identity_payload(card, current_user), "action": action})


@api_v1_ext_bp.route("/admin/identity", methods=["GET"])
@_require_api_admin
def admin_identity_list():
    users = User.get_all()
    cards = {c.user_id: c for c in [IdentityCard.get_for_user(u.id) for u in users] if c}
    rows = []
    for user in users:
        card = cards.get(user.id)
        rows.append({"user": _user_payload(user), "card": card.as_dict() if card else None})
    return _ok(rows)


@api_v1_ext_bp.route("/admin/identity/<int:user_id>/generate", methods=["POST"])
@_require_api_admin
def admin_identity_generate(user_id: int):
    user = User.get_by_id(user_id)
    if not user:
        return _fail("User not found", 404, "not_found")
    payload = _body()
    card, action = IdentityCard.ensure_for_user(
        user.id, current_user.id, regenerate=bool(payload.get("regenerate")),
        department=payload.get("department"), designation=payload.get("designation"))
    audit("api_identity_generated", target=user.id, result=action)
    return _ok({"card": _identity_payload(card, user), "action": action})


@api_v1_ext_bp.route("/admin/identity/<int:user_id>/status", methods=["POST"])
@_require_api_admin
def admin_identity_status(user_id: int):
    user = User.get_by_id(user_id)
    if not user:
        return _fail("User not found", 404, "not_found")
    try:
        card = IdentityCard.set_status(user.id, str(_body().get("status") or ""),
                                       current_user.id)
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_status")
    return _ok({"card": _identity_payload(card, user)})


# ── Card QR source and images ──────────────────────────────────────────────

@api_v1_ext_bp.route("/cards/resolve-source", methods=["POST"])
@_require_api_login
@rate_limit("api_card_source", limit=60, window_seconds=60)
def card_resolve_source():
    raw = str(_body().get("qr_data") or _body().get("token") or "").strip()
    if not raw.startswith("CFB-CARD:"):
        return _fail("Scan a CFB card QR", 400, "invalid_qr")
    card_type, card = find_card_by_token(raw.split(":", 1)[1])
    if card is None:
        return _fail("Card not found", 404, "not_found")
    if not card.is_active or getattr(card, "status", "active") != "active":
        return _fail("This card is not active", 400, "inactive_card")
    owner = User.get_by_id(card.user_id)
    return _ok({"card": {"type": card_type,
                         "card_number": "****" + str(card.card_number)[-4:],
                         "holder_name": getattr(card, "card_holder_name", None)
                         or (owner.username if owner else "Cardholder"),
                         "username": owner.username if owner else "Cardholder",
                         "is_own": bool(owner and owner.id == current_user.id),
                         "token": raw.split(":", 1)[1]}})


@api_v1_ext_bp.route("/cards/<card_type>/<card_number>/qr.png", methods=["GET"])
@_require_api_login
def card_qr_image(card_type: str, card_number: str):
    if card_type not in {"debit", "prepaid", "credit"}:
        return _fail("Unknown card type", 404, "not_found")
    _, card = find_card_by_number(card_number)
    if not card or card.user_id != current_user.id:
        return _fail("Card not found", 404, "not_found")
    from utils.qr_generator import card_qr_payload, generate_qr_data
    import base64
    payload = card_qr_payload(card.card_token)
    data_uri = generate_qr_data(payload, box_size=8, border=3)
    return _ok({"payload": payload, "image": data_uri})


# ── Admin extras ───────────────────────────────────────────────────────────

@api_v1_ext_bp.route("/admin/cards", methods=["GET"])
@_require_api_admin
def admin_cards_list():
    rows = []
    for kind, model in (("debit", DebitCard), ("prepaid", PrepaidCard), ("credit", CreditCard)):
        for card in model.get_all():
            rows.append({"type": kind, "id": card.id,
                         "card_number": "****" + str(card.card_number)[-4:],
                         "holder": getattr(card, "card_holder_name", None),
                         "user_id": card.user_id, "status": getattr(card, "status", "active"),
                         "is_active": bool(getattr(card, "is_active", False)),
                         "balance": getattr(card, "balance", None),
                         "credit_limit": getattr(card, "credit_limit", None)})
    return _ok(rows)


@api_v1_ext_bp.route("/admin/payroll", methods=["GET"])
@_require_api_admin
def admin_payroll():
    contracts = [EmploymentContract(**c) for c in db.find_all("employment_contracts")]
    payments = db.find_all("salary_payments")
    payments.sort(key=lambda p: p.get("timestamp", ""), reverse=True)
    return _ok({"contracts": [_contract_payload(c) for c in contracts],
                "payments": payments[:100]})


@api_v1_ext_bp.route("/admin/stocks", methods=["GET"])
@_require_api_admin
def admin_stocks():
    return _ok([_company_payload(c) for c in Company.get_all()])


@api_v1_ext_bp.route("/admin/movies", methods=["GET"])
@_require_api_admin
def admin_movies():
    return _ok({"movies": [_movie_payload(m) for m in Movie.get_all()],
                "bookings": [_booking_payload(b) for b in MovieBooking.get_all()[:100]]})


@api_v1_ext_bp.route("/admin/bulk/summary", methods=["GET"])
@_require_api_admin
def admin_bulk_summary():
    from utils import bulk_service
    return _ok({"stats": bulk_service.bulk_stats(),
                "recent": bulk_service.recent_batches(10)})


@api_v1_ext_bp.route("/admin/bulk/accounts", methods=["POST"])
@_require_api_admin
@rate_limit("api_bulk_accounts", limit=5, window_seconds=60)
def admin_bulk_accounts():
    from utils import bulk_service
    payload = _body()
    try:
        result = bulk_service.create_accounts(
            current_user.id, count=int(payload.get("count") or 0),
            prefix=str(payload.get("prefix") or "bulk"),
            email_domain=str(payload.get("email_domain") or "example.com"),
            account_type=str(payload.get("account_type") or "standard"),
            account_category=str(payload.get("account_category") or "retail"),
            opening_balance=float(payload.get("opening_balance") or 0))
    except (bulk_service.BulkError, TypeError, ValueError) as exc:
        return _fail(str(exc), 400, "bulk_failed")
    return _ok(result, 201)


@api_v1_ext_bp.route("/admin/bulk/cards", methods=["POST"])
@_require_api_admin
@rate_limit("api_bulk_cards", limit=5, window_seconds=60)
def admin_bulk_cards():
    from utils import bulk_service
    payload = _body()
    try:
        result = bulk_service.create_cards(
            current_user.id, target=str(payload.get("target") or "selected"),
            user_ids=payload.get("user_ids") or [],
            card_type=str(payload.get("card_type") or "debit"),
            allow_multiple=bool(payload.get("allow_multiple")),
            design=str(payload.get("design") or "classic"))
    except (bulk_service.BulkError, TypeError, ValueError) as exc:
        return _fail(str(exc), 400, "bulk_failed")
    return _ok(result, 201)


# ── Games ──────────────────────────────────────────────────────────────────

GAME_DEFS = [
    ("coin-flip", "Coin Flip", "Call heads or tails.", "bet"),
    ("dice-roll", "Dice Roll", "Guess the dice result.", "bet"),
    ("card-draw", "Card Draw", "Draw higher than the dealer.", "bet"),
    ("lucky-number", "Lucky Number", "Pick a number from 1 to 10.", "bet"),
    ("slot-machine", "Slot Machine", "Spin three reels.", "bet"),
    ("mystery-box", "Mystery Box", "Open a 100 BRAD box.", "fixed"),
    ("lightning-strike", "Lightning Strike", "Test your luck.", "bet"),
    ("spin-wheel", "Spin Wheel", "One free spin per day.", "daily"),
    ("fast-typer", "Fast Typer", "Type quickly and accurately.", "skill"),
    ("pattern-match", "Pattern Match", "Remember the pattern.", "skill"),
    ("color-match", "Color Match", "Match colors for points.", "skill"),
    ("reaction-time", "Reaction Time", "Test your reaction speed.", "skill"),
    ("word-scramble", "Word Scramble", "Unscramble words.", "skill"),
    ("number-memory", "Number Memory", "Remember long numbers.", "skill"),
    ("math-quiz", "Math Quiz", "Solve quick maths.", "skill"),
    ("trivia", "Financial Trivia", "Answer finance questions.", "trivia"),
    ("calculator", "Financial Calculator", "Plan a loan or savings goal.", "tool"),
    ("investment-simulator", "Investment Simulator", "Explore risk and return.", "tool"),
    ("budget-challenge", "Budget Challenge", "Build a monthly budget.", "tool"),
    ("bank-tycoon", "Bank Tycoon", "Run your own bank.", "state"),
    ("business-empire", "Business Empire", "Grow a business.", "state"),
]

SKILL_GAMES = {"fast-typer", "pattern-match", "color-match", "reaction-time",
               "word-scramble", "number-memory", "math-quiz"}
SKILL_DAILY_REWARD = 25.0


@api_v1_ext_bp.route("/games", methods=["GET"])
@_require_api_login
def games_list():
    return _ok([{"id": game_id, "name": name, "description": description,
                 "kind": kind} for game_id, name, description, kind in GAME_DEFS])


@api_v1_ext_bp.route("/games/profile", methods=["GET"])
@_require_api_login
def games_profile():
    stats = GameResult.stats(current_user.id)
    stats["balance"] = round(current_user.balance, 2)
    stats["daily_challenge"] = {
        "task": "Play three different games today",
        "reward": 25,
    }
    return _ok(stats)


@api_v1_ext_bp.route("/games/history", methods=["GET"])
@_require_api_login
def games_history():
    game_id = request.args.get("game_id")
    limit = request.args.get("limit", 50)
    try:
        limit = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        limit = 50
    return _ok([result.__dict__ for result in
                GameResult.get_user_results(current_user.id, limit=limit, game_id=game_id)])


@api_v1_ext_bp.route("/games/leaderboard", methods=["GET"])
@_require_api_login
def games_leaderboard():
    game_id = request.args.get("game_id")
    limit = request.args.get("limit", 25)
    try:
        limit = max(1, min(int(limit), 100))
    except (TypeError, ValueError):
        limit = 25
    return _ok(GameResult.leaderboard(game_id=game_id, limit=limit))


SCORE_LIMITS = {
    "fast-typer": (2500, 10), "pattern-match": (50, 3),
    "color-match": (500, 10), "reaction-time": (1, 2),
    "word-scramble": (50, 15), "number-memory": (30, 10),
    "math-quiz": (50, 10), "trivia": (5, 3),
}


@api_v1_ext_bp.route("/games/<game_id>/score", methods=["POST"])
@_require_api_login
@rate_limit("api_game_score", limit=30, window_seconds=60)
def game_score(game_id: str):
    if game_id not in SCORE_LIMITS:
        return _fail("Score submission is not available for this game", 400,
                     "unsupported_game")
    payload = _body()
    try:
        score = int(payload.get("score") or 0)
        duration = float(payload.get("duration") or 0)
    except (TypeError, ValueError):
        return _fail("score and duration must be numbers", 400, "invalid_score")
    max_score, min_duration = SCORE_LIMITS[game_id]
    if score < 0 or score > max_score:
        return _fail(f"score must be between 0 and {max_score}", 400, "invalid_score")
    if duration < min_duration or duration > 3600:
        return _fail("duration is outside the accepted range", 400, "invalid_duration")
    key = (request.headers.get("Idempotency-Key")
           or payload.get("submission_key") or "").strip()
    before = GameResult.get_user_results(current_user.id, limit=1, game_id=game_id)
    result = GameResult.create(current_user.id, game_id,
                               game_id.replace("-", " ").title(), score,
                               won=score > 0, reward=0,
                               duration=duration,
                               details={"client": "score-api"},
                               platform="android" if request.headers.get("X-Client") == "android" else "api",
                               submission_key=key)
    duplicate = bool(key and before and before[0].id == result.id)
    return _ok({"result": result.__dict__, "duplicate": duplicate,
                "profile": GameResult.stats(current_user.id)})


def _valid_bet(value) -> float:
    try:
        bet = float(value)
    except (TypeError, ValueError):
        return 0.0
    return bet if math.isfinite(bet) and 0 < bet <= 1_000_000 and bet <= current_user.balance else 0.0


def _bet_result(net: float, description: str, payload: dict) -> dict:
    if not current_user.update_balance(net, description):
        return _fail("Insufficient balance", 400, "insufficient_balance")
    payload.update({"balance": round(current_user.balance, 2), "net": round(net, 2)})
    try:
        game_id = getattr(g, "cfb_game_id", "game")
        GameResult.create(current_user.id, game_id, game_id.replace("-", " ").title(),
                          abs(net), won=bool(payload.get("won")),
                          reward=max(0.0, net), details=payload, platform="android")
    except Exception:
        current_app.logger.exception("Could not record API game result")
    return _ok(payload)


@api_v1_ext_bp.route("/games/<game_id>/play", methods=["POST"])
@_require_api_login
@rate_limit("api_game_play", limit=60, window_seconds=60)
def game_play(game_id: str):
    g.cfb_game_id = game_id
    payload = _body()
    if game_id == "coin-flip":
        bet = _valid_bet(payload.get("bet"))
        choice = str(payload.get("choice") or "").lower()
        if not bet or choice not in {"heads", "tails"}:
            return _fail("Invalid bet or choice", 400, "invalid_bet")
        result = random.choice(["heads", "tails"])
        won = choice == result
        return _bet_result(bet if won else -bet, f"Coin Flip {'win' if won else 'loss'} - {choice}",
                           {"won": won, "result": result,
                            "winnings": round(bet * 2, 2) if won else 0})
    if game_id == "dice-roll":
        bet = _valid_bet(payload.get("bet"))
        try:
            guess = int(payload.get("guess"))
        except (TypeError, ValueError):
            guess = 0
        if not bet or not 1 <= guess <= 6:
            return _fail("Invalid bet or guess", 400, "invalid_bet")
        roll = random.randint(1, 6)
        won = guess == roll
        return _bet_result(bet * 5 if won else -bet,
                           f"Dice Roll {'win' if won else 'loss'} - rolled {roll}",
                           {"won": won, "roll": roll,
                            "winnings": round(bet * 6, 2) if won else 0})
    if game_id == "card-draw":
        bet = _valid_bet(payload.get("bet"))
        if not bet:
            return _fail("Invalid bet", 400, "invalid_bet")
        player, dealer = random.randint(1, 13), random.randint(1, 13)
        if player > dealer:
            return _bet_result(bet, "Card Draw win",
                               {"won": True, "player_card": player, "dealer_card": dealer,
                                "winnings": round(bet * 2, 2)})
        if player == dealer:
            GameResult.create(current_user.id, game_id, "Card Draw", 0, won=False,
                              reward=0, details={"tie": True}, platform="android")
            return _ok({"won": None, "player_card": player, "dealer_card": dealer,
                        "balance": round(current_user.balance, 2), "net": 0})
        return _bet_result(-bet, "Card Draw loss",
                           {"won": False, "player_card": player, "dealer_card": dealer,
                            "winnings": 0})
    if game_id == "lucky-number":
        bet = _valid_bet(payload.get("bet"))
        try:
            guess = int(payload.get("guess"))
        except (TypeError, ValueError):
            guess = 0
        if not bet or not 1 <= guess <= 10:
            return _fail("Invalid bet or guess", 400, "invalid_bet")
        lucky = random.randint(1, 10)
        won = guess == lucky
        return _bet_result(bet * 9 if won else -bet, f"Lucky Number {'win' if won else 'loss'}",
                           {"won": won, "lucky": lucky,
                            "winnings": round(bet * 10, 2) if won else 0})
    if game_id == "slot-machine":
        bet = _valid_bet(payload.get("bet"))
        if not bet:
            return _fail("Invalid bet", 400, "invalid_bet")
        symbols = ["cherry", "lemon", "orange", "star", "diamond", "seven"]
        reels = [random.choice(symbols) for _ in range(3)]
        if reels[0] == reels[1] == reels[2]:
            multiplier = {"diamond": 50, "seven": 20, "star": 10}.get(reels[0], 5)
            return _bet_result(bet * (multiplier - 1), "Slot Machine JACKPOT",
                               {"won": True, "reels": reels,
                                "winnings": round(bet * multiplier, 2)})
        if reels[0] == reels[1] or reels[1] == reels[2]:
            return _bet_result(bet, "Slot Machine win",
                               {"won": True, "reels": reels, "winnings": round(bet * 2, 2)})
        return _bet_result(-bet, "Slot Machine loss",
                           {"won": False, "reels": reels, "winnings": 0})
    if game_id == "mystery-box":
        cost = 100.0
        if current_user.balance < cost:
            return _fail("Insufficient balance", 400, "insufficient_balance")
        prizes = [("Nothing", 0, 50), ("Small Prize", 50, 25),
                  ("Medium Prize", 100, 15), ("Large Prize", 200, 8),
                  ("Jackpot", 500, 2)]
        roll, cumulative, prize = random.randint(1, 100), 0, prizes[0]
        for candidate in prizes:
            cumulative += candidate[2]
            if roll <= cumulative:
                prize = candidate
                break
        return _bet_result(prize[1] - cost, f"Opened Mystery Box: {prize[0]}",
                           {"prize": prize[0], "amount": prize[1]})
    if game_id == "lightning-strike":
        bet = _valid_bet(payload.get("bet"))
        if not bet:
            return _fail("Invalid bet", 400, "invalid_bet")
        multiplier = random.choices([0, 0.5, 1, 1.5, 2, 3], weights=[40, 25, 20, 10, 4, 1])[0]
        return _bet_result(round(bet * multiplier - bet, 2), f"Lightning Strike x{multiplier}",
                           {"multiplier": multiplier, "winnings": round(bet * multiplier, 2)})
    return _fail("Use the skill, trivia, spin or state endpoint for this game",
                 400, "wrong_endpoint")


@api_v1_ext_bp.route("/games/spin-wheel/spin", methods=["POST"])
@_require_api_login
@rate_limit("api_game_spin", limit=10, window_seconds=60)
def game_spin():
    prizes = [("50 BRAD", 50, 30), ("100 BRAD", 100, 20), ("200 BRAD", 200, 15),
              ("500 BRAD", 500, 10), ("Better Luck!", 0, 25)]
    roll, cumulative, prize = random.randint(1, 100), 0, prizes[-1]
    for candidate in prizes:
        cumulative += candidate[2]
        if roll <= cumulative:
            prize = candidate
            break
    today = datetime.utcnow().date().isoformat()
    with db.atomic() as data:
        user = next((u for u in data.get("users", []) if u.get("id") == current_user.id), None)
        if not user:
            return _fail("Account not found", 404, "not_found")
        if user.get("is_frozen"):
            return _fail("Account is frozen", 403, "frozen")
        if user.get("last_spin") == today:
            return _fail("You can only spin once per day", 400, "already_spun")
        user["last_spin"] = today
        if prize[1] > 0:
            user["balance"] = round(float(user.get("balance", 0)) + prize[1], 2)
            current_user.balance = user["balance"]
            _append_transaction(data, current_user.id, "credit", prize[1],
                                user["balance"], f"Lucky spin reward: {prize[0]}")
    try:
        GameResult.create(current_user.id, "spin-wheel", "Spin Wheel", prize[1],
                          won=prize[1] > 0, reward=prize[1],
                          details={"prize": prize[0]}, platform="android")
    except Exception:
        current_app.logger.exception("Could not record spin result")
    return _ok({"prize": prize[0], "amount": prize[1],
                "balance": round(current_user.balance, 2)})


@api_v1_ext_bp.route("/games/<game_id>/complete", methods=["POST"])
@_require_api_login
@rate_limit("api_game_complete", limit=30, window_seconds=60)
def game_complete(game_id: str):
    if game_id not in SKILL_GAMES:
        return _fail("Unknown skill game", 404, "not_found")
    payload = _body()
    try:
        score = max(0, int(payload.get("score") or 0))
    except (TypeError, ValueError):
        score = 0
    if score <= 0:
        return _ok({"reward": 0, "balance": round(current_user.balance, 2),
                    "message": "No reward for a zero score"})
    max_score = SCORE_LIMITS.get(game_id, (0, 0))[0]
    if score > max_score:
        return _fail(f"score must be between 0 and {max_score}", 400, "invalid_score")
    today = datetime.utcnow().date().isoformat()
    aliases = {game_id, game_id.replace("-", "_")}
    with db.atomic() as data:
        claims = data.setdefault("game_reward_claims", [])
        already = any(c.get("user_id") == current_user.id
                      and c.get("game") in aliases
                      and c.get("date") == today for c in claims)
        if already:
            return _ok({"reward": 0, "balance": round(current_user.balance, 2),
                        "message": "Daily reward already claimed"})
        user = next((u for u in data.get("users", []) if u.get("id") == current_user.id), None)
        if not user or user.get("is_frozen"):
            return _fail("Account cannot receive rewards", 403, "frozen")
        claims.append({"id": _next_id(claims), "user_id": current_user.id,
                       "game": game_id, "date": today, "score": score,
                       "reward": SKILL_DAILY_REWARD,
                       "created_at": datetime.utcnow().isoformat()})
        user["balance"] = round(float(user.get("balance", 0)) + SKILL_DAILY_REWARD, 2)
        current_user.balance = user["balance"]
        _append_transaction(data, current_user.id, "credit", SKILL_DAILY_REWARD,
                            user["balance"], f"{game_id} daily participation reward")
    try:
        GameResult.create(current_user.id, game_id, game_id.replace("-", " ").title(),
                          score, won=score > 0, reward=SKILL_DAILY_REWARD,
                          details={"daily_limit": True}, platform="android")
    except Exception:
        current_app.logger.exception("Could not record skill result")
    return _ok({"reward": SKILL_DAILY_REWARD, "balance": round(current_user.balance, 2),
                "daily_limit": True})


TRIVIA_QUESTIONS = [
    {"question": "What is compound interest?", "options": ["Interest only on principal",
     "Interest on principal and accumulated interest", "A bank fee", "A tax"],
     "correct": 1, "explanation": "It grows on both principal and prior interest."},
    {"question": "What does diversification mean?", "options": ["Buy one stock",
     "Spread investments across assets", "Only save cash", "Borrow more"],
     "correct": 1, "explanation": "Spreading assets reduces risk."},
    {"question": "What is inflation?", "options": ["Prices fall", "Money disappears",
     "Prices rise and purchasing power falls", "Banks close"],
     "correct": 2, "explanation": "Inflation reduces what money can buy."},
    {"question": "What is net worth?", "options": ["Income minus expenses", "Assets minus liabilities",
     "Savings balance", "Salary"], "correct": 1,
     "explanation": "Net worth is assets minus liabilities."},
    {"question": "What is an emergency fund for?", "options": ["Holidays", "Unexpected expenses",
     "Stock tips", "Luxury goods"], "correct": 1,
     "explanation": "It covers unexpected costs without new debt."},
    {"question": "What is APR?", "options": ["Annual Payment Rate", "Annual Percentage Rate",
     "Average Price Ratio", "Asset Protection Rate"], "correct": 1,
     "explanation": "APR is the yearly cost of borrowing."},
    {"question": "What is a stock?", "options": ["A bond", "Ownership in a company",
     "A government loan", "A savings account"], "correct": 1,
     "explanation": "A stock is an ownership share."},
    {"question": "What is liquidity?", "options": ["Debt level", "How easily an asset becomes cash",
     "Investment return", "Bank balance"], "correct": 1,
     "explanation": "Liquid assets are easy to convert to cash."},
    {"question": "What is ROI?", "options": ["Rate of interest", "Return on investment",
     "Risk of inflation", "Retirement option"], "correct": 1,
     "explanation": "ROI measures investment profitability."},
    {"question": "What is a budget?", "options": ["A spending and saving plan", "A loan",
     "A tax", "An investment"], "correct": 0,
     "explanation": "A budget plans income and expenses."},
]


@api_v1_ext_bp.route("/games/trivia", methods=["GET"])
@_require_api_login
def game_trivia():
    from flask import session
    questions = random.sample(TRIVIA_QUESTIONS, 5)
    token = secrets.token_urlsafe(18)
    session["api_trivia_attempt"] = {"token": token, "questions": questions}
    return _ok({"token": token, "questions": [
        {"question": q["question"], "options": q["options"]} for q in questions]})


@api_v1_ext_bp.route("/games/trivia/award", methods=["POST"])
@_require_api_login
@rate_limit("api_trivia_award", limit=5, window_seconds=300)
def game_trivia_award():
    from flask import session
    attempt = session.pop("api_trivia_attempt", None)
    if not attempt or not isinstance(attempt.get("questions"), list):
        return _fail("No active trivia attempt", 400, "no_attempt")
    payload = _body()
    if str(payload.get("token") or "") != attempt.get("token"):
        return _fail("Invalid trivia token", 400, "invalid_token")
    answers = payload.get("answers")
    if not isinstance(answers, list) or len(answers) != len(attempt["questions"]):
        return _fail("Incomplete answers", 400, "incomplete_answers")
    score = sum(1 for answer, question in zip(answers, attempt["questions"])
                if isinstance(answer, int) and answer == question["correct"])
    earned = score * 50
    if earned and not current_user.update_balance(earned, f"Trivia reward - {score}/5 correct"):
        return _fail("Could not credit reward", 400, "credit_failed")
    try:
        GameResult.create(current_user.id, "trivia", "Financial Trivia", score,
                          won=score > 0, reward=earned, details={"total": 5},
                          platform="android")
    except Exception:
        current_app.logger.exception("Could not record trivia result")
    return _ok({"earned": earned, "score": score, "total": 5,
                "balance": round(current_user.balance, 2)})


@api_v1_ext_bp.route("/games/state/<game_type>", methods=["GET", "POST"])
@_require_api_login
def game_state(game_type: str):
    if game_type not in {"bank-tycoon", "business-empire"}:
        return _fail("Unknown game", 404, "not_found")
    if request.method == "GET":
        save = db.find_one("game_saves", {"user_id": current_user.id, "game_type": game_type})
        resets = db.find_all("game_resets", {"user_id": current_user.id, "game_type": game_type})
        return _ok({"state": save.get("data") if save else None,
                    "updated_at": save.get("updated_at") if save else None,
                    "reset_at": max([r.get("reset_at", "") for r in resets] + [""]) or None})
    payload = _body()
    state = payload.get("state")
    if not isinstance(state, dict):
        return _fail("State must be an object", 400, "invalid_state")
    if len(str(state)) > 200_000:
        return _fail("State is too large", 400, "state_too_large")
    now = datetime.utcnow().isoformat()
    existing = db.find_one("game_saves", {"user_id": current_user.id, "game_type": game_type})
    if existing:
        db.update_one("game_saves", {"id": existing["id"]}, {"data": state, "updated_at": now})
    else:
        db.insert("game_saves", {"user_id": current_user.id, "game_type": game_type,
                                 "data": state, "updated_at": now})
    return _ok({"updated_at": now})


# ── Employment and payroll ─────────────────────────────────────────────────

def _job_payload(job: CompanyJob) -> dict:
    company = Company.get_by_id(job.company_id)
    return {"id": job.id, "company_id": job.company_id,
            "company": company.name if company else "Company",
            "symbol": company.symbol if company else "",
            "title": job.title, "description": job.description,
            "positions": job.positions, "salary_min": job.salary_min,
            "salary_max": job.salary_max, "is_active": job.is_active,
            "created_at": job.created_at}


def _application_payload(application: JobApplication) -> dict:
    job = CompanyJob.get_by_id(application.job_id)
    company = Company.get_by_id(application.company_id)
    applicant = User.get_by_id(application.applicant_id)
    return {"id": application.id, "job_id": application.job_id,
            "company_id": application.company_id,
            "company": company.name if company else "Company",
            "job_title": job.title if job else "Position",
            "applicant_id": application.applicant_id,
            "applicant": applicant.username if applicant else "Applicant",
            "position": application.position, "skills": application.skills,
            "qualifications": application.qualifications,
            "experience": application.experience, "message": application.message,
            "status": application.status, "created_at": application.created_at,
            "admin_notes": application.admin_notes}


def _contract_payload(contract: EmploymentContract) -> dict:
    company = Company.get_by_id(contract.company_id)
    employee = User.get_by_id(contract.employee_id)
    return {"id": contract.id, "company_id": contract.company_id,
            "company": company.name if company else "Company",
            "employee_id": contract.employee_id,
            "employee": employee.username if employee else "Employee",
            "position": contract.position, "salary_amount": contract.salary_amount,
            "interval_days": contract.interval_days, "status": contract.status,
            "start_at": contract.start_at, "end_at": contract.end_at,
            "next_payment_at": contract.next_payment_at,
            "last_payment_at": contract.last_payment_at,
            "failure_count": contract.failure_count, "last_error": contract.last_error}


@api_v1_ext_bp.route("/employment/jobs", methods=["GET"])
@_require_api_login
def employment_jobs():
    jobs = []
    for company in Company.get_all():
        jobs.extend(CompanyJob.get_by_company(company.id))
    jobs.sort(key=lambda j: j.created_at, reverse=True)
    return _ok([_job_payload(j) for j in jobs])


@api_v1_ext_bp.route("/employment/jobs/<int:job_id>/apply", methods=["POST"])
@_require_api_login
@rate_limit("api_job_apply", limit=10, window_seconds=60)
def employment_apply(job_id: int):
    job = CompanyJob.get_by_id(job_id)
    if not job or not job.is_active:
        return _fail("Job is not accepting applications", 404, "not_found")
    company = Company.get_by_id(job.company_id)
    if not company:
        return _fail("Company not found", 404, "not_found")
    if company.owner_id == current_user.id:
        return _fail("You cannot apply to your own company", 400, "own_company")
    payload = _body()
    try:
        application = JobApplication.create(
            job_id, current_user.id, str(payload.get("position") or job.title),
            str(payload.get("skills") or ""), str(payload.get("qualifications") or ""),
            str(payload.get("experience") or ""), str(payload.get("message") or ""), None)
    except ValueError as exc:
        return _fail(str(exc), 400, "invalid_application")
    audit("api_job_application", target=application.id, company_id=company.id)
    return _ok({"application": _application_payload(application)}, 201)


@api_v1_ext_bp.route("/employment/applications", methods=["GET"])
@_require_api_login
def employment_my_applications():
    applications = JobApplication.get_for_user(current_user.id)
    applications.sort(key=lambda a: a.created_at, reverse=True)
    return _ok([_application_payload(a) for a in applications])


@api_v1_ext_bp.route("/employment", methods=["GET"])
@_require_api_login
def employment_my_contracts():
    contracts = EmploymentContract.get_for_employee(current_user.id)
    payments = [p for p in db.find_all("salary_payments", {"employee_id": current_user.id})]
    payments.sort(key=lambda p: p.get("timestamp", ""), reverse=True)
    return _ok({"contracts": [_contract_payload(c) for c in contracts],
                "payments": payments[:50]})


@api_v1_ext_bp.route("/employment/company/<int:company_id>", methods=["GET"])
@_require_api_login
def employment_company(company_id: int):
    company = Company.get_by_id(company_id)
    if not company:
        return _fail("Company not found", 404, "not_found")
    if company.owner_id != current_user.id and not current_user.is_admin:
        return _fail("Administrator or owner access required", 403, "forbidden")
    return _ok({"company": _company_payload(company),
                "jobs": [_job_payload(j) for j in CompanyJob.get_by_company(company_id, active_only=False)],
                "applications": [_application_payload(a) for a in JobApplication.get_for_company(company_id)],
                "contracts": [_contract_payload(c) for c in EmploymentContract.get_for_company(company_id)]})


@api_v1_ext_bp.route("/employment/company/<int:company_id>/jobs", methods=["POST"])
@_require_api_login
def employment_create_job(company_id: int):
    company = Company.get_by_id(company_id)
    if not company or (company.owner_id != current_user.id and not current_user.is_admin):
        return _fail("Company not found", 404, "not_found")
    payload = _body()
    try:
        job = CompanyJob.create(company_id, str(payload.get("title") or ""),
                                str(payload.get("description") or ""),
                                int(payload.get("positions") or 1),
                                float(payload.get("salary_min") or 0),
                                float(payload.get("salary_max") or 0))
    except (TypeError, ValueError) as exc:
        return _fail(str(exc), 400, "invalid_job")
    audit("api_job_created", target=company_id, job_id=job.id)
    return _ok({"job": _job_payload(job)}, 201)


@api_v1_ext_bp.route("/employment/applications/<int:application_id>/<action>", methods=["POST"])
@_require_api_login
def employment_application_action(application_id: int, action: str):
    application = JobApplication.get_by_id(application_id)
    if not application:
        return _fail("Application not found", 404, "not_found")
    company = Company.get_by_id(application.company_id)
    if not company or (company.owner_id != current_user.id and not current_user.is_admin):
        return _fail("Owner access required", 403, "forbidden")
    if action == "hire":
        payload = _body()
        try:
            contract = EmploymentContract.create(
                company.id, application.applicant_id, application.position,
                float(payload.get("salary_amount") or 0),
                int(payload.get("interval_days") or 7))
            application.set_status("accepted", "Hired")
        except (TypeError, ValueError) as exc:
            return _fail(str(exc), 400, "hire_failed")
        audit("api_employee_hired", target=application.applicant_id, contract_id=contract.id)
        return _ok({"contract": _contract_payload(contract)})
    status_map = {"review": "under_review", "shortlist": "shortlisted",
                  "accept": "accepted", "reject": "rejected"}
    status = status_map.get(action)
    if not status:
        return _fail("Unknown action", 404, "not_found")
    application.set_status(status, str(_body().get("notes") or ""))
    return _ok({"application": _application_payload(application)})


@api_v1_ext_bp.route("/employment/contracts/<int:contract_id>/<action>", methods=["POST"])
@_require_api_login
def employment_contract_action(contract_id: int, action: str):
    contract = EmploymentContract.get_by_id(contract_id)
    if not contract:
        return _fail("Contract not found", 404, "not_found")
    company = Company.get_by_id(contract.company_id)
    if not company or (company.owner_id != current_user.id and not current_user.is_admin):
        return _fail("Owner access required", 403, "forbidden")
    if action == "pause":
        contract.pause()
    elif action == "resume":
        contract.resume()
    elif action == "terminate":
        contract.terminate()
    else:
        return _fail("Unknown action", 404, "not_found")
    return _ok({"contract": _contract_payload(contract)})


@api_v1_ext_bp.route("/employment/payroll/process", methods=["POST"])
@_require_api_admin
def employment_process_payroll():
    return _ok(EmploymentContract.process_due())


# ── Cart and orders ────────────────────────────────────────────────────────

def _cart_payload(item: CartItem) -> dict:
    details = item.get_item_details()
    return {"id": item.id, "type": item.item_type, "item_id": item.item_id,
            "quantity": item.quantity, "voucher_amount": item.voucher_amount,
            "name": details.get("name"), "price": details.get("price"),
            "image_url": details.get("image_url"), "seller": details.get("seller"),
            "total": item.get_total_price()}


@api_v1_ext_bp.route("/cart", methods=["GET"])
@_require_api_login
def cart_list():
    items = [_cart_payload(i) for i in CartItem.get_user_cart(current_user.id)]
    subtotal = round(sum(i["total"] for i in items), 2)
    return _ok({"items": items, "subtotal": subtotal,
                "shopping_charge": round(subtotal * 0.18, 2),
                "total": round(subtotal * 1.18, 2)})


@api_v1_ext_bp.route("/cart/add", methods=["POST"])
@_require_api_login
def cart_add():
    payload = _body()
    try:
        product_id = int(payload.get("product_id"))
        quantity = max(1, int(payload.get("quantity") or 1))
    except (TypeError, ValueError):
        return _fail("Product and quantity are required", 400, "invalid_item")
    product = Product.get_by_id(product_id)
    if not product or not product.is_active:
        return _fail("Product not found", 404, "not_found")
    if product.seller_id == current_user.id:
        return _fail("Cannot add your own product", 400, "own_product")
    existing = CartItem.get_by_user_and_item(current_user.id, "product", product_id)
    new_quantity = quantity + (existing.quantity if existing else 0)
    if new_quantity > product.quantity:
        return _fail(f"Only {product.quantity} units available", 400, "insufficient_stock")
    if existing:
        existing.update_quantity(new_quantity)
    else:
        CartItem.create(current_user.id, "product", product_id, quantity)
    return _ok({"message": "Added to cart", "quantity": new_quantity})


@api_v1_ext_bp.route("/cart/items/<int:item_id>", methods=["PATCH", "DELETE"])
@_require_api_login
def cart_item(item_id: int):
    data = db._read_encrypted()
    raw = next((i for i in data.get("cart_items", [])
                if i.get("id") == item_id and i.get("user_id") == current_user.id), None)
    if not raw:
        return _fail("Cart item not found", 404, "not_found")
    item = CartItem(**raw)
    if request.method == "DELETE":
        item.remove()
        return _ok({"message": "Removed"})
    try:
        quantity = int(_body().get("quantity") or 0)
    except (TypeError, ValueError):
        quantity = 0
    if quantity <= 0:
        item.remove()
        return _ok({"message": "Removed"})
    if item.item_type == "product":
        product = Product.get_by_id(item.item_id)
        if not product or quantity > product.quantity:
            return _fail("Requested quantity is unavailable", 400, "insufficient_stock")
    item.update_quantity(quantity)
    return _ok({"message": "Cart updated", "quantity": quantity})


@api_v1_ext_bp.route("/cart/checkout", methods=["POST"])
@_require_api_login
@rate_limit("api_cart_checkout", limit=30, window_seconds=60)
def cart_checkout():
    payload = _body()
    cart_items = CartItem.get_user_cart(current_user.id)
    if not cart_items:
        return _fail("Cart is empty", 400, "empty_cart")
    subtotal = round(sum(i.get_total_price() for i in cart_items), 2)
    shopping_charge = round(subtotal * 0.18, 2)
    total = round(subtotal + shopping_charge, 2)
    try:
        with db.atomic() as data:
            buyer = next((u for u in data.get("users", []) if u.get("id") == current_user.id), None)
            if not buyer or buyer.get("is_frozen"):
                raise LedgerError("Account unavailable")
            charge_source(
                data, current_user.id, total,
                f"Cart checkout: {len(cart_items)} items (inc. 18% charges)",
                str(payload.get("source_type") or "balance"),
                str(payload.get("card_number") or ""),
                str(payload.get("card_pin") or ""),
                idempotency_key=f"cart-api:{current_user.id}:{request.headers.get('Idempotency-Key') or secrets.token_hex(8)}",
            )
            admins = [u for u in data.get("users", []) if u.get("is_admin")]
            for item in cart_items:
                if item.item_type == "product":
                    product = next((p for p in data.get("products", []) if p.get("id") == item.item_id), None)
                    if not product or not product.get("is_active", True) or int(product.get("quantity", 0)) < item.quantity:
                        raise LedgerError(f"Product {item.get_item_details().get('name')} is unavailable")
                    seller = next((u for u in data.get("users", []) if u.get("id") == product.get("seller_id")), None)
                    if not seller:
                        raise LedgerError("Seller not found")
                    seller["balance"] = round(float(seller.get("balance", 0)) + item.get_total_price(), 2)
                    _append_transaction(data, seller["id"], "credit", item.get_total_price(),
                                        seller["balance"], f"Sale: {product.get('name')}")
                    product["quantity"] = int(product.get("quantity", 0)) - item.quantity
                    orders = data.setdefault("orders", [])
                    orders.append({"id": _next_id(orders), "product_id": product["id"],
                                   "buyer_id": current_user.id, "seller_id": seller["id"],
                                   "amount": item.get_total_price(),
                                   "order_date": datetime.utcnow().isoformat(),
                                   "status": "completed", "quantity": item.quantity})
                elif item.item_type == "ticket":
                    ticket = Ticket.get_by_id(item.item_id)
                    if not ticket or not ticket.is_active:
                        raise LedgerError("Ticket is unavailable")
                    if admins and item.get_total_price() > 0:
                        share = round(item.get_total_price() / len(admins), 2)
                        for admin in admins:
                            admin["balance"] = round(float(admin.get("balance", 0)) + share, 2)
                            _append_transaction(data, admin["id"], "credit", share,
                                                admin["balance"], f"Ticket revenue: {ticket.name}")
                    user_tickets = data.setdefault("user_tickets", [])
                    for _ in range(item.quantity):
                        user_tickets.append({"id": _next_id(user_tickets),
                                             "user_id": current_user.id,
                                             "ticket_id": ticket.id,
                                             "ticket_code": UserTicket.generate_ticket_code(),
                                             "purchase_date": datetime.utcnow().isoformat(),
                                             "is_used": False, "attendee_name": "",
                                             "attendee_details": ""})
                elif item.item_type == "voucher":
                    vouchers = data.setdefault("vouchers", [])
                    for _ in range(item.quantity):
                        vouchers.append({"id": _next_id(vouchers),
                                         "code": Voucher.generate_voucher_code(),
                                         "amount": round(float(item.voucher_amount or 0), 2),
                                         "created_by": current_user.id,
                                         "created_at": datetime.utcnow().isoformat(),
                                         "expires_at": (datetime.utcnow() + timedelta(days=30)).isoformat(),
                                         "is_redeemed": False, "redeemed_by": None,
                                         "redeemed_at": None})
            if admins and shopping_charge > 0:
                share = round(shopping_charge / len(admins), 2)
                for admin in admins:
                    admin["balance"] = round(float(admin.get("balance", 0)) + share, 2)
                    _append_transaction(data, admin["id"], "credit", share,
                                        admin["balance"], "Shopping charges revenue")
            data["cart_items"] = [c for c in data.get("cart_items", [])
                                  if c.get("user_id") != current_user.id]
            current_user.balance = buyer["balance"]
    except (LedgerError, ValueError) as exc:
        return _fail(str(exc), 400, "checkout_failed")
    audit("api_cart_checkout", total=total)
    return _ok({"message": "Payment successful", "subtotal": subtotal,
                "shopping_charge": shopping_charge, "total": total,
                "balance": round(current_user.balance, 2)})


@api_v1_ext_bp.route("/orders", methods=["GET"])
@_require_api_login
def orders_list():
    orders = Order.get_user_orders(current_user.id)
    return _ok([{"id": o.id, "product_id": o.product_id, "amount": o.amount,
                 "quantity": o.quantity, "status": o.status,
                 "order_date": o.order_date} for o in orders])


@api_v1_ext_bp.route("/auth/photo", methods=["POST"])
@_require_api_login
@rate_limit("api_profile_photo", limit=10, window_seconds=60)
def auth_photo():
    from utils.security import UploadError, save_upload
    file = request.files.get("photo") or request.files.get("profile_photo")
    if not file or not file.filename:
        return _fail("Choose a photo to upload", 400, "no_file")
    try:
        path = save_upload(file, "profile_photos")
    except UploadError as exc:
        return _fail(str(exc), 400, "invalid_upload")
    success, message = current_user.update_profile(profile_photo=path)
    if not success:
        return _fail(message, 400, "profile_update_failed")
    audit("api_profile_photo", target=current_user.id)
    return _ok({"user": _user_payload(User.get_by_id(current_user.id), private=True)})
