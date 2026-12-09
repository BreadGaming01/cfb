import math
from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from models import (Company, CompanyJob, EmploymentContract, JobApplication,
                    ShareHolding, SellOrder, StockPriceHistory, User,
                    _append_transaction, _next_id)
from utils.db import db
from utils.security import admin_required

stocks_bp = Blueprint('stocks', __name__)


def _clear_old_stocks():
    try:
        data = db._read_encrypted()
        changed = False
        if data.get('stocks'):
            data['stocks'] = []
            changed = True
        if data.get('user_stocks'):
            data['user_stocks'] = []
            changed = True
        if changed:
            db._write_encrypted(data)
    except Exception:
        pass


_clear_old_stocks()


@stocks_bp.route('/stocks')
def market():
    companies = Company.get_all()
    company_data = []
    for company in companies:
        price = company.current_price
        history = StockPriceHistory.get_recent(company.id, 20)
        prices = [h.price for h in history]
        owner = company.get_owner()
        if len(prices) >= 2 and prices[0] > 0:
            change_pct = (prices[-1] - prices[0]) / prices[0] * 100
        else:
            change_pct = 0.0
        company_data.append({
            'company': company,
            'price': price,
            'owner': owner,
            'owner_shares': company.get_owner_shares(),
            'public_float': company.get_public_float(),
            'change_pct': change_pct,
            'sparkline': prices,
        })

    portfolio_value = 0.0
    if current_user.is_authenticated:
        holdings = ShareHolding.get_user_holdings(current_user.id)
        for h in holdings:
            comp = Company.get_by_id(h.company_id)
            if comp:
                portfolio_value += h.shares * comp.current_price

    return render_template('stocks/market.html',
                           company_data=company_data,
                           portfolio_value=portfolio_value)


@stocks_bp.route('/stocks/create', methods=['GET', 'POST'])
@login_required
def create_company():
    existing = Company.get_by_owner(current_user.id)
    if existing:
        flash('You already own a company.', 'warning')
        return redirect(url_for('stocks.my_company'))

    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        symbol = request.form.get('symbol', '').strip().upper()
        description = request.form.get('description', '').strip()
        try:
            total_shares = int(request.form.get('total_shares', 0))
        except ValueError:
            total_shares = 0

        errors = []
        if len(name) < 3:
            errors.append('Company name must be at least 3 characters.')
        if not (2 <= len(symbol) <= 5):
            errors.append('Symbol must be 2–5 characters.')
        if not symbol.isalpha():
            errors.append('Symbol must contain only letters.')
        if Company.get_by_symbol(symbol):
            errors.append(f'Symbol {symbol} is already taken.')
        if total_shares < 100:
            errors.append('You must issue at least 100 shares.')
        if total_shares > 10_000_000:
            errors.append('Maximum 10,000,000 shares.')
        if current_user.balance <= 0:
            errors.append('You need a positive BRAD balance (it sets your initial share price).')

        if errors:
            for e in errors:
                flash(e, 'error')
        else:
            company = Company.create(name, symbol, description, current_user.id, total_shares)
            flash(f'{company.name} ({company.symbol}) launched! Initial price: {company.current_price:.4f} BRAD/share', 'success')
            return redirect(url_for('stocks.my_company'))

    return render_template('stocks/create_company.html',
                           balance=current_user.balance)


@stocks_bp.route('/stocks/company/<int:company_id>')
def company_detail(company_id):
    company = Company.get_by_id(company_id)
    if not company or not company.is_active:
        flash('Company not found.', 'error')
        return redirect(url_for('stocks.market'))

    owner = company.get_owner()
    price_history = StockPriceHistory.get_recent(company_id, 60)
    chart_labels = [h.timestamp[11:16] for h in price_history]
    chart_prices = [h.price for h in price_history]

    sell_orders = SellOrder.get_company_orders(company_id)
    sell_orders.sort(key=lambda o: o.price_per_share)
    order_data = []
    for order in sell_orders:
        seller = User.get_by_id(order.seller_id)
        order_data.append({'order': order, 'seller': seller})

    user_holding = None
    if current_user.is_authenticated:
        user_holding = ShareHolding.get_holding(current_user.id, company_id)

    all_holdings = company.get_all_holders()
    holder_data = []
    for h in all_holdings:
        u = User.get_by_id(h.user_id)
        if u:
            pct = h.shares / company.total_shares * 100
            holder_data.append({'user': u, 'shares': h.shares, 'pct': pct,
                                 'is_owner': h.user_id == company.owner_id})
    holder_data.sort(key=lambda x: x['shares'], reverse=True)

    current_price = company.current_price

    if len(chart_prices) >= 2 and chart_prices[0] > 0:
        price_change_pct = (chart_prices[-1] - chart_prices[0]) / chart_prices[0] * 100
    else:
        price_change_pct = 0.0

    jobs = CompanyJob.get_by_company(company_id)
    contracts = EmploymentContract.get_for_company(company_id)
    is_owner = current_user.is_authenticated and (company.owner_id == current_user.id
                                                  or current_user.is_admin)
    applications = JobApplication.get_for_company(company_id) if is_owner else []
    company_ledger = [t for t in db.find_all('company_transactions', {'company_id': company_id})]
    company_ledger.sort(key=lambda t: t.get('timestamp', ''), reverse=True)
    payroll_total = round(sum(c.salary_amount for c in contracts if c.status == 'active'), 2)
    employee_users = {u.id: u for u in User.get_all()}

    return render_template('stocks/company.html',
                           company=company,
                           owner=owner,
                           chart_labels=chart_labels,
                           chart_prices=chart_prices,
                           order_data=order_data,
                           user_holding=user_holding,
                           holder_data=holder_data,
                           current_price=current_price,
                           price_change_pct=price_change_pct,
                           jobs=jobs, contracts=contracts, applications=applications,
                           is_owner=is_owner, company_ledger=company_ledger[:30],
                           payroll_total=payroll_total, employee_users=employee_users)


@stocks_bp.route('/companies/<int:company_id>')
def company_profile_alias(company_id):
    return company_detail(company_id)


@stocks_bp.route('/stocks/company/<int:company_id>/buy', methods=['POST'])
@login_required
def buy_shares(company_id):
    company = Company.get_by_id(company_id)
    if not company or not company.is_active:
        flash('Company not found.', 'error')
        return redirect(url_for('stocks.market'))
    if company.owner_id == current_user.id:
        flash("You can't buy your own company's shares from yourself.", 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))
    try:
        shares = int(request.form.get('shares', 0))
    except (TypeError, ValueError):
        shares = 0
    if shares <= 0:
        flash('Enter a valid number of shares.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))

    price = float(company.current_price)
    if not math.isfinite(price) or price <= 0:
        flash('This company has no valid market price right now.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))
    total_cost = round(shares * price, 2)
    if not math.isfinite(total_cost) or total_cost <= 0:
        flash('Invalid order total.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))
    with db.atomic() as data:
        users = data.get('users', [])
        buyer = next((u for u in users if u.get('id') == current_user.id), None)
        owner = next((u for u in users if u.get('id') == company.owner_id), None)
        if buyer is None or owner is None or buyer.get('is_frozen') or owner.get('is_frozen'):
            flash('One of the accounts is unavailable.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=company_id))
        buyer_balance = float(buyer.get('balance', 0))
        owner_balance = float(owner.get('balance', 0))
        if not math.isfinite(buyer_balance) or not math.isfinite(owner_balance):
            flash('Account balance is invalid.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=company_id))
        if buyer_balance < total_cost:
            flash(f'Insufficient balance. Need {total_cost:.2f} BRAD.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=company_id))
        holdings = data.setdefault('share_holdings', [])
        owner_holding = next((h for h in holdings if h.get('user_id') == owner['id'] and h.get('company_id') == company_id), None)
        if owner_holding is None or int(owner_holding.get('shares', 0)) < shares:
            available = int(owner_holding.get('shares', 0)) if owner_holding else 0
            flash(f'Owner only has {available} shares available for sale.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=company_id))

        buyer['balance'] = round(buyer_balance - total_cost, 2)
        owner['balance'] = round(owner_balance + total_cost, 2)
        _append_transaction(data, buyer['id'], 'debit', total_cost, buyer['balance'],
                            f'Bought {shares} shares of {company.symbol} at {price:.4f} BRAD/share')
        _append_transaction(data, owner['id'], 'credit', total_cost, owner['balance'],
                            f'Sold {shares} shares of {company.symbol} to {buyer.get("username")}')

        owner_holding['shares'] = int(owner_holding.get('shares', 0)) - shares
        buyer_holding = next((h for h in holdings if h.get('user_id') == buyer['id'] and h.get('company_id') == company_id), None)
        if buyer_holding is None:
            holdings.append({'id': _next_id(holdings), 'user_id': buyer['id'],
                             'company_id': company_id, 'shares': shares,
                             'avg_buy_price': price})
        else:
            old_shares = int(buyer_holding.get('shares', 0))
            old_cost = old_shares * float(buyer_holding.get('avg_buy_price', 0))
            new_shares = old_shares + shares
            buyer_holding['avg_buy_price'] = round((old_cost + shares * price) / new_shares, 6)
            buyer_holding['shares'] = new_shares
        current_user.balance = buyer['balance']

    company.record_price_history()
    flash(f'Bought {shares} shares of {company.symbol} for {total_cost:.2f} BRAD!', 'success')
    return redirect(url_for('stocks.company_detail', company_id=company_id))


@stocks_bp.route('/stocks/company/<int:company_id>/sell', methods=['POST'])
@login_required
def sell_shares(company_id):
    company = Company.get_by_id(company_id)
    if not company:
        flash('Company not found.', 'error')
        return redirect(url_for('stocks.market'))
    if company.owner_id == current_user.id:
        flash("You're the owner — manage shares from My Company.", 'info')
        return redirect(url_for('stocks.my_company'))
    try:
        shares = int(request.form.get('shares', 0))
    except (TypeError, ValueError):
        shares = 0
    if shares <= 0:
        flash('Invalid number of shares.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))

    price = float(company.current_price)
    if not math.isfinite(price) or price <= 0:
        flash('This company has no valid market price right now.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))
    total_value = round(shares * price, 2)
    if not math.isfinite(total_value) or total_value <= 0:
        flash('Invalid order total.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))
    with db.atomic() as data:
        users = data.get('users', [])
        seller = next((u for u in users if u.get('id') == current_user.id), None)
        owner = next((u for u in users if u.get('id') == company.owner_id), None)
        if seller is None or owner is None or seller.get('is_frozen') or owner.get('is_frozen'):
            flash('One of the accounts is unavailable.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=company_id))
        owner_balance = float(owner.get('balance', 0))
        seller_balance = float(seller.get('balance', 0))
        if not math.isfinite(owner_balance) or not math.isfinite(seller_balance):
            flash('Account balance is invalid.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=company_id))
        if owner_balance < total_value:
            flash("The company owner doesn't have enough balance to buy back shares right now.", 'warning')
            return redirect(url_for('stocks.company_detail', company_id=company_id))
        holdings = data.setdefault('share_holdings', [])
        holding = next((h for h in holdings if h.get('user_id') == seller['id'] and h.get('company_id') == company_id), None)
        if holding is None or int(holding.get('shares', 0)) < shares:
            flash("You don't have enough shares.", 'error')
            return redirect(url_for('stocks.company_detail', company_id=company_id))

        owner['balance'] = round(owner_balance - total_value, 2)
        seller['balance'] = round(seller_balance + total_value, 2)
        _append_transaction(data, owner['id'], 'debit', total_value, owner['balance'],
                            f'Bought back {shares} shares of {company.symbol} from {seller.get("username")}')
        _append_transaction(data, seller['id'], 'credit', total_value, seller['balance'],
                            f'Sold {shares} shares of {company.symbol} at {price:.4f} BRAD/share')

        holding['shares'] = int(holding.get('shares', 0)) - shares
        owner_holding = next((h for h in holdings if h.get('user_id') == owner['id'] and h.get('company_id') == company_id), None)
        if owner_holding is None:
            holdings.append({'id': _next_id(holdings), 'user_id': owner['id'],
                             'company_id': company_id, 'shares': shares,
                             'avg_buy_price': 0.0})
        else:
            owner_holding['shares'] = int(owner_holding.get('shares', 0)) + shares
        current_user.balance = seller['balance']

    company.record_price_history()
    flash(f'Sold {shares} shares of {company.symbol} for {total_value:.2f} BRAD!', 'success')
    return redirect(url_for('stocks.company_detail', company_id=company_id))


@stocks_bp.route('/stocks/company/<int:company_id>/list', methods=['POST'])
@login_required
def list_for_sale(company_id):
    company = Company.get_by_id(company_id)
    if not company:
        flash('Company not found.', 'error')
        return redirect(url_for('stocks.market'))

    try:
        shares = int(request.form.get('shares', 0))
        price_per_share = float(request.form.get('price_per_share', 0))
    except ValueError:
        flash('Invalid values.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))

    if shares <= 0:
        flash('Enter a valid number of shares.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))
    if not math.isfinite(price_per_share) or price_per_share <= 0:
        flash('Enter a valid positive asking price.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))

    holding = ShareHolding.get_holding(current_user.id, company_id)
    if not holding or holding.shares < shares:
        flash("You don't have enough shares.", 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))

    market_price = company.current_price
    if price_per_share < market_price * 0.5:
        flash(f'Price too low. Minimum is 50% of market price ({market_price * 0.5:.4f} BRAD).', 'error')
        return redirect(url_for('stocks.company_detail', company_id=company_id))

    SellOrder.create(current_user.id, company_id, shares, price_per_share)
    flash(f'Listed {shares} shares of {company.symbol} for {price_per_share:.4f} BRAD/share.', 'success')
    return redirect(url_for('stocks.company_detail', company_id=company_id))


@stocks_bp.route('/stocks/order/<int:order_id>/buy', methods=['POST'])
@login_required
def buy_sell_order(order_id):
    order = SellOrder.get_by_id(order_id)
    if not order or not order.is_active:
        flash('Order not found or no longer active.', 'error')
        return redirect(url_for('stocks.market'))

    if order.seller_id == current_user.id:
        flash("You can't buy your own sell order.", 'error')
        return redirect(url_for('stocks.company_detail', company_id=order.company_id))

    company = Company.get_by_id(order.company_id)
    if not company:
        flash('Company not found.', 'error')
        return redirect(url_for('stocks.market'))

    try:
        requested_shares = int(request.form.get('shares', order.shares))
        price = float(order.price_per_share)
    except (TypeError, ValueError):
        flash('Invalid order values.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=order.company_id))

    if not math.isfinite(price) or price <= 0:
        flash('This sell order has an invalid price.', 'error')
        return redirect(url_for('stocks.company_detail', company_id=order.company_id))

    with db.atomic() as data:
        live_order = next((item for item in data.get('sell_orders', []) if item.get('id') == order_id), None)
        if live_order is None or not live_order.get('is_active', True):
            flash('Order is no longer available.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=order.company_id))
        shares = min(max(0, requested_shares), int(live_order.get('shares', 0)))
        if shares <= 0:
            flash('Invalid shares.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=order.company_id))

        total_cost = round(shares * price, 2)
        if not math.isfinite(total_cost) or total_cost <= 0:
            flash('Invalid order total.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=order.company_id))

        users = data.get('users', [])
        buyer = next((item for item in users if item.get('id') == current_user.id), None)
        seller = next((item for item in users if item.get('id') == live_order.get('seller_id')), None)
        if buyer is None or seller is None or buyer.get('is_frozen') or seller.get('is_frozen'):
            flash('One of the accounts is unavailable.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=order.company_id))
        buyer_balance = float(buyer.get('balance', 0))
        seller_balance = float(seller.get('balance', 0))
        if not math.isfinite(buyer_balance) or not math.isfinite(seller_balance):
            flash('Account balance is invalid.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=order.company_id))
        if buyer_balance < total_cost:
            flash(f'Insufficient balance. Need {total_cost:.2f} BRAD.', 'error')
            return redirect(url_for('stocks.company_detail', company_id=order.company_id))

        holdings = data.setdefault('share_holdings', [])
        seller_holding = next((item for item in holdings
                               if item.get('user_id') == seller['id'] and item.get('company_id') == order.company_id), None)
        if seller_holding is None or int(seller_holding.get('shares', 0)) < shares:
            flash("The seller no longer has enough shares.", 'error')
            return redirect(url_for('stocks.company_detail', company_id=order.company_id))

        buyer['balance'] = round(buyer_balance - total_cost, 2)
        seller['balance'] = round(seller_balance + total_cost, 2)
        _append_transaction(data, buyer['id'], 'debit', total_cost, buyer['balance'],
                            f'Bought {shares} shares of {company.symbol} from {seller.get("username")}')
        _append_transaction(data, seller['id'], 'credit', total_cost, seller['balance'],
                            f'Sold {shares} shares of {company.symbol} to {buyer.get("username")}')

        seller_holding['shares'] = int(seller_holding.get('shares', 0)) - shares
        buyer_holding = next((item for item in holdings
                              if item.get('user_id') == buyer['id'] and item.get('company_id') == order.company_id), None)
        if buyer_holding is None:
            holdings.append({'id': _next_id(holdings), 'user_id': buyer['id'],
                             'company_id': order.company_id, 'shares': shares,
                             'avg_buy_price': price})
        else:
            old_shares = int(buyer_holding.get('shares', 0))
            old_cost = old_shares * float(buyer_holding.get('avg_buy_price', 0) or 0)
            new_shares = old_shares + shares
            buyer_holding['avg_buy_price'] = round((old_cost + shares * price) / new_shares, 6)
            buyer_holding['shares'] = new_shares

        remaining = int(live_order.get('shares', 0)) - shares
        live_order['shares'] = max(0, remaining)
        if remaining <= 0:
            live_order['is_active'] = False
        current_user.balance = buyer['balance']

    company.record_price_history()
    flash(f'Bought {shares} shares of {company.symbol} for {total_cost:.2f} BRAD!', 'success')
    return redirect(url_for('stocks.company_detail', company_id=order.company_id))


@stocks_bp.route('/stocks/order/<int:order_id>/cancel', methods=['POST'])
@login_required
def cancel_order(order_id):
    order = SellOrder.get_by_id(order_id)
    if not order or order.seller_id != current_user.id:
        flash('Order not found.', 'error')
        return redirect(url_for('stocks.portfolio'))
    order.cancel()
    flash('Sell order cancelled.', 'success')
    return redirect(url_for('stocks.portfolio'))


@stocks_bp.route('/stocks/portfolio')
@login_required
def portfolio():
    holdings = ShareHolding.get_user_holdings(current_user.id)
    portfolio_data = []
    total_value = 0.0
    total_invested = 0.0

    for h in holdings:
        company = Company.get_by_id(h.company_id)
        if company and company.is_active:
            cp = company.current_price
            val = h.shares * cp
            invested = h.shares * h.avg_buy_price
            pnl = val - invested
            pnl_pct = (pnl / invested * 100) if invested > 0 else 0.0
            portfolio_data.append({
                'company': company,
                'holding': h,
                'current_price': cp,
                'current_value': val,
                'invested': invested,
                'pnl': pnl,
                'pnl_pct': pnl_pct,
                'is_owner': company.owner_id == current_user.id,
            })
            total_value += val
            total_invested += invested

    my_orders = SellOrder.get_user_orders(current_user.id)
    order_data = []
    for o in my_orders:
        comp = Company.get_by_id(o.company_id)
        order_data.append({'order': o, 'company': comp})

    return render_template('stocks/portfolio.html',
                           portfolio_data=portfolio_data,
                           total_value=total_value,
                           total_invested=total_invested,
                           total_pnl=total_value - total_invested,
                           my_orders=order_data)


@stocks_bp.route('/stocks/my-company')
@login_required
def my_company():
    company = Company.get_by_owner(current_user.id)
    if not company:
        return redirect(url_for('stocks.create_company'))

    price_history = StockPriceHistory.get_recent(company.id, 60)
    chart_labels = [h.timestamp[11:16] for h in price_history]
    chart_prices = [h.price for h in price_history]

    all_holdings = company.get_all_holders()
    holder_data = []
    for h in all_holdings:
        u = User.get_by_id(h.user_id)
        if u:
            pct = h.shares / company.total_shares * 100
            holder_data.append({'user': u, 'shares': h.shares, 'pct': pct,
                                 'is_owner': h.user_id == company.owner_id})
    holder_data.sort(key=lambda x: x['shares'], reverse=True)

    my_orders = SellOrder.get_user_orders(current_user.id)
    company_orders = [o for o in my_orders if o.company_id == company.id]

    owner_holding = ShareHolding.get_holding(current_user.id, company.id)
    current_price = company.current_price

    if len(chart_prices) >= 2 and chart_prices[0] > 0:
        price_change_pct = (chart_prices[-1] - chart_prices[0]) / chart_prices[0] * 100
    else:
        price_change_pct = 0.0

    return render_template('stocks/my_company.html',
                           company=company,
                           chart_labels=chart_labels,
                           chart_prices=chart_prices,
                           holder_data=holder_data,
                           owner_holding=owner_holding,
                           my_orders=company_orders,
                           current_price=current_price,
                           price_change_pct=price_change_pct)


# Keep admin route stubs for nav compatibility
@stocks_bp.route('/admin/stocks')
@login_required
@admin_required
def admin_stocks():
    companies = Company.get_all()
    return render_template('stocks/market.html',
                           company_data=[{'company': c, 'price': c.current_price,
                                          'owner': c.get_owner(), 'owner_shares': c.get_owner_shares(),
                                          'public_float': c.get_public_float(), 'change_pct': 0,
                                          'sparkline': []} for c in companies],
                           portfolio_value=0)
