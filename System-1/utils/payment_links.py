"""Payment link, QR, and UPI URI recognition for web and Android clients."""

from __future__ import annotations

from urllib.parse import parse_qs, urlencode, urlparse

from models import User


CFB_SCHEMES = {"cfb", "chaddifunbank"}
UPI_SCHEMES = {"upi"}


def _amount(value) -> float | None:
    try:
        amount = round(float(value), 2)
    except (TypeError, ValueError):
        return None
    return amount if 0 < amount <= 1_000_000_000 else None


def parse_upi_uri(raw: str) -> dict | None:
    value = (raw or "").strip()
    if not value.lower().startswith("upi://"):
        return None
    parsed = urlparse(value)
    query = parse_qs(parsed.query)
    pa = (query.get("pa") or [""])[0].strip()
    if not pa:
        return None
    return {
        "kind": "upi",
        "upi_id": pa,
        "payee_name": (query.get("pn") or [""])[0].strip(),
        "amount": _amount((query.get("am") or ["0"])[0]),
        "currency": (query.get("cu") or ["INR"])[0].upper(),
        "note": (query.get("tn") or [""])[0].strip()[:200],
        "txn_ref": (query.get("tr") or [""])[0].strip()[:120],
        "raw": value,
    }


def resolve_cfb_upi_id(upi_id: str) -> User | None:
    value = (upi_id or "").strip()
    if "@" not in value:
        return None
    local, _, domain = value.partition("@")
    if domain.lower() not in {"cfb", "cfb.bank", "chaddifunbank"}:
        return None
    local = local.strip()
    if local.lower().startswith("cfb-") and local[4:].isdigit():
        return User.get_by_id(int(local[4:]))
    if local.isdigit():
        return User.get_by_id(int(local))
    return User.get_by_username(local)


def classify_payment_payload(raw: str) -> dict:
    """Return a safe, explicit classification instead of guessing.

    Unsupported QR content is reported as ``unsupported`` so neither client
    opens a payment screen for a random URL or barcode.
    """
    value = (raw or "").strip()
    if not value:
        return {"kind": "unsupported", "reason": "Empty QR payload"}
    upper = value.upper()
    if upper.startswith("CFB-PAY:"):
        parts = value.split(":", 3)
        try:
            user_id = int(parts[1])
        except (IndexError, ValueError):
            return {"kind": "unsupported", "reason": "Invalid CFB payment QR"}
        return {"kind": "cfb_payment", "user_id": user_id,
                "amount": _amount(parts[2]) if len(parts) > 2 else None,
                "description": parts[3] if len(parts) > 3 else "", "raw": value}
    if upper.startswith("CFB-CARD:"):
        return {"kind": "cfb_card", "token": value.split(":", 1)[1].strip(),
                "raw": value}
    if upper.startswith("CFB-ACCOUNT:"):
        return {"kind": "cfb_account", "account": value.split(":", 1)[1].strip(),
                "raw": value}
    upi = parse_upi_uri(value)
    if upi:
        user = resolve_cfb_upi_id(upi["upi_id"])
        upi["cfb_user_id"] = user.id if user else None
        upi["supported"] = user is not None
        upi["reason"] = None if user else "This UPI ID is not a CFB merchant"
        return upi
    parsed = urlparse(value)
    if parsed.scheme.lower() in CFB_SCHEMES:
        query = parse_qs(parsed.query)
        txn = (query.get("q") or query.get("txn") or [""])[0].strip()
        path = parsed.path.strip("/")
        if txn or path.startswith("pay"):
            return {"kind": "cfb_payment", "txn": txn, "raw": value}
        return {"kind": "unsupported", "reason": "Unknown CFB link"}
    if parsed.scheme.lower() in {"http", "https"}:
        query = parse_qs(parsed.query)
        txn = (query.get("q") or [""])[0].strip()
        if parsed.path.rstrip("/").endswith("/pay") and txn:
            return {"kind": "cfb_payment", "txn": txn, "raw": value}
        upi_q = (query.get("upi") or query.get("pa") or [""])[0].strip()
        if parsed.path.rstrip("/").endswith("/upi") or upi_q:
            return {"kind": "cfb_upi_link", "upi_id": upi_q,
                    "amount": _amount((query.get("am") or query.get("amount") or ["0"])[0]),
                    "note": (query.get("tn") or query.get("note") or [""])[0],
                    "raw": value}
        return {"kind": "unsupported", "reason": "This web link is not a CFB payment link"}
    return {"kind": "unsupported", "reason": "Unsupported QR format"}


def build_upi_uri(upi_id: str, payee_name: str, amount: float | None = None,
                  note: str = "", txn_ref: str = "") -> str:
    params = {"pa": upi_id, "pn": payee_name or "CFB Merchant", "cu": "INR"}
    if amount and amount > 0:
        params["am"] = f"{float(amount):.2f}"
    if note:
        params["tn"] = note[:200]
    if txn_ref:
        params["tr"] = txn_ref[:120]
    return "upi://pay?" + urlencode(params)
