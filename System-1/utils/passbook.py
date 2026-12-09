"""Helpers for filtering and summarising passbook transactions."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Iterable, Optional


def _number(value) -> float:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def parse_date(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return None
    try:
        return datetime.strptime(raw.strip(), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def transaction_date(transaction: dict) -> Optional[date]:
    raw = transaction.get("timestamp_ist") or transaction.get("timestamp") or ""
    try:
        return datetime.strptime(str(raw)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def filter_transactions(
    transactions: Iterable[dict],
    start: Optional[date] = None,
    end: Optional[date] = None,
) -> list[dict]:
    filtered = []
    for transaction in transactions:
        day = transaction_date(transaction)
        if day is None:
            continue
        if start and day < start:
            continue
        if end and day > end:
            continue
        filtered.append(transaction)
    return filtered


def summarize(transactions: Iterable[dict], current_balance: float) -> dict:
    ordered = sorted(
        transactions,
        key=lambda item: item.get("timestamp", "") or item.get("timestamp_ist", ""),
    )
    if not ordered:
        balance = round(_number(current_balance), 2)
        return {
            "transactions": [],
            "opening": balance,
            "closing": balance,
            "credits": 0.0,
            "debits": 0.0,
        }

    first = ordered[0]
    first_amount = _number(first.get("amount", 0))
    signed = first_amount if first.get("type") == "credit" else -first_amount
    opening = round(_number(first.get("balance", 0)) - signed, 2)
    closing = round(_number(ordered[-1].get("balance", 0)), 2)
    credits = round(
        sum(_number(t.get("amount", 0)) for t in ordered if t.get("type") == "credit"),
        2,
    )
    debits = round(
        sum(_number(t.get("amount", 0)) for t in ordered if t.get("type") != "credit"),
        2,
    )
    return {
        "transactions": ordered,
        "opening": opening,
        "closing": closing,
        "credits": credits,
        "debits": debits,
    }


def period_label(
    transactions: Iterable[dict],
    start: Optional[date] = None,
    end: Optional[date] = None,
) -> str:
    ordered = list(transactions)
    if start and end:
        return f"{start.strftime('%d %b %Y')} to {end.strftime('%d %b %Y')}"
    if start:
        return f"From {start.strftime('%d %b %Y')}"
    if end:
        return f"Up to {end.strftime('%d %b %Y')}"
    if not ordered:
        return "No transactions recorded"
    first = str(ordered[0].get("timestamp_ist") or ordered[0].get("timestamp", ""))[:10]
    last = str(ordered[-1].get("timestamp_ist") or ordered[-1].get("timestamp", ""))[:10]
    try:
        first = datetime.strptime(first, "%Y-%m-%d").strftime("%d %b %Y")
        last = datetime.strptime(last, "%Y-%m-%d").strftime("%d %b %Y")
    except ValueError:
        pass
    return first if first == last else f"{first} to {last}"
