"""Single-card PDF entry point backed by the shared monochrome print engine."""

from __future__ import annotations

import logging

from utils.db import db

logger = logging.getLogger(__name__)


def _pin(card, include_pin: bool) -> str | None:
    if not include_pin:
        return None
    encrypted = getattr(card, "pin_print_enc", None)
    if not encrypted:
        return None
    try:
        return db.fernet.decrypt(str(encrypted).encode()).decode()
    except Exception:
        logger.exception("Could not decrypt the card PIN print copy")
        return None


def _status(card) -> str:
    return getattr(card, "status", None) or ("active" if getattr(card, "is_active", False) else "inactive")


def generate_card_pdf(card, card_type: str, destination: str,
                      include_pin: bool = False) -> str:
    """Render one card using the shared monochrome print engine."""
    from models import User
    from utils.bulk_card_pdf import generate_bulk_card_pdf

    owner = User.get_by_id(getattr(card, "user_id", None))
    data = {
        "id": getattr(card, "id", None),
        "user_id": getattr(card, "user_id", None),
        "card_type": card_type,
        "card_number": getattr(card, "card_number", ""),
        "card_holder_name": getattr(card, "card_holder_name", None),
        "full_name": owner.display_name if owner else None,
        "account_number": owner.account_number if owner else None,
        "expiry_date": getattr(card, "expiry_date", None),
        "status": _status(card),
        "card_reference": getattr(card, "card_reference", None),
        "card_token": getattr(card, "card_token", None),
        "design": getattr(card, "design", "classic"),
        "is_premium": getattr(card, "is_premium", False),
        "activation_status": getattr(card, "activation_status", "active"),
        "pin_set": getattr(card, "pin_set", True),
        "plain_pin": _pin(card, include_pin),
    }
    return generate_bulk_card_pdf([data], destination, layout="1",
                                  orientation="portrait", cutting_guides=False,
                                  include_pin=include_pin,
                                  title="Chaddi Fun Bank Virtual Card")
