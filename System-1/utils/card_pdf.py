"""Printable, high-contrast virtual bank card PDFs.

The PDF contains the card number, status, balances, expiry, and the card QR.
The PIN is included only when the caller has completed the separate
confirmation flow; it is decrypted from the encrypted print copy at render time.
"""

from __future__ import annotations

import logging
import os
import tempfile

import qrcode
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from utils.db import db
from utils.qr_generator import card_qr_payload

logger = logging.getLogger(__name__)


def _format_number(number: str) -> str:
    number = "".join(ch for ch in str(number) if ch.isdigit())
    return " ".join(number[i:i + 4] for i in range(0, len(number), 4)) or "N/A"


def _safe(value, limit=40) -> str:
    return str(value or "N/A").upper()[:limit]


def _money(value) -> str:
    try:
        return f"{float(value):,.2f} BRAD"
    except (TypeError, ValueError):
        return "N/A"


def _status(card) -> str:
    return _safe(getattr(card, "status", None) or ("active" if getattr(card, "is_active", False) else "inactive"), 16)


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


def _balances(card, card_type: str) -> tuple[str, str]:
    if card_type == "credit":
        return ("AVAILABLE CREDIT", _money(getattr(card, "available_credit", 0)))
    if card_type == "prepaid":
        return ("BALANCE", _money(getattr(card, "balance", 0)))
    return ("BANK BALANCE", _money(getattr(card, "balance", 0)))


def generate_card_pdf(card, card_type: str, destination: str,
                      include_pin: bool = False) -> str:
    """Draw a complete card in the top-left corner of an A4 page."""
    page_w, page_h = A4
    card_w, card_h = 85.6 * mm, 54.0 * mm
    x, y = 12 * mm, page_h - 12 * mm - card_h

    c = canvas.Canvas(destination, pagesize=A4)
    c.setTitle("Chaddi Fun Bank Virtual Card")
    c.setFillColorRGB(1, 1, 1)
    c.rect(0, 0, page_w, page_h, fill=1, stroke=0)
    c.setFillColorRGB(0, 0, 0)
    c.setStrokeColorRGB(0, 0, 0)
    c.setLineWidth(2.6)
    c.roundRect(x, y, card_w, card_h, 4 * mm, fill=0, stroke=1)
    c.setLineWidth(1.4)
    c.roundRect(x + 2 * mm, y + 2 * mm, card_w - 4 * mm, card_h - 4 * mm, 3 * mm, fill=0, stroke=1)

    c.setFont("Helvetica-Bold", 11)
    c.drawString(x + 5 * mm, y + card_h - 8 * mm, "CHADDI FUN BANK")
    c.setFont("Helvetica-Bold", 5.4)
    c.drawString(x + 5 * mm, y + card_h - 12 * mm,
                 "REPUBLIC OF LANIA  |  VIRTUAL " + card_type.upper() + " CARD")

    # Chip
    c.setLineWidth(1.1)
    c.rect(x + 5 * mm, y + card_h - 21 * mm, 9 * mm, 6 * mm, fill=0, stroke=1)
    c.line(x + 5 * mm, y + card_h - 18 * mm, x + 14 * mm, y + card_h - 18 * mm)
    c.line(x + 9.5 * mm, y + card_h - 21 * mm, x + 9.5 * mm, y + card_h - 15 * mm)

    # Status badge
    c.setFont("Helvetica-Bold", 5.4)
    c.drawRightString(x + 54 * mm, y + card_h - 9 * mm, "STATUS: " + _status(card))

    c.setFont("Helvetica-Bold", 9.6)
    c.drawString(x + 5 * mm, y + 23 * mm, _format_number(getattr(card, "card_number", "")))
    c.setFont("Helvetica-Bold", 4.8)
    c.drawString(x + 5 * mm, y + 19.8 * mm, "CARD NUMBER")

    c.setFont("Helvetica-Bold", 6.4)
    c.drawString(x + 5 * mm, y + 13.4 * mm,
                 _safe(getattr(card, "card_holder_name", None) or "CARDHOLDER", 26))
    c.setFont("Helvetica-Bold", 4.6)
    c.drawString(x + 5 * mm, y + 10.6 * mm, "CARDHOLDER")

    c.setFont("Helvetica-Bold", 6.4)
    c.drawString(x + 36 * mm, y + 13.4 * mm, str(getattr(card, "expiry_date", "N/A")))
    c.setFont("Helvetica-Bold", 4.6)
    c.drawString(x + 36 * mm, y + 10.6 * mm, "VALID THRU")

    c.setFont("Helvetica-Bold", 6.4)
    c.drawString(x + 52 * mm, y + 13.4 * mm, f"CFB-{card_type[:3].upper()}-{int(card.id):06d}")
    c.setFont("Helvetica-Bold", 4.6)
    c.drawString(x + 52 * mm, y + 10.6 * mm, "CARD ID")

    label, value = _balances(card, card_type)
    c.setFont("Helvetica-Bold", 6.4)
    c.drawString(x + 5 * mm, y + 6.2 * mm, value)
    c.setFont("Helvetica-Bold", 4.6)
    c.drawString(x + 5 * mm, y + 3.4 * mm, label)

    if card_type == "credit":
        c.setFont("Helvetica-Bold", 5.0)
        c.drawString(x + 36 * mm, y + 6.2 * mm, "LIMIT " + _money(getattr(card, "credit_limit", 0)))
        c.drawString(x + 36 * mm, y + 3.4 * mm, "OWED " + _money(getattr(card, "outstanding_balance", 0)))
    else:
        c.setFont("Helvetica-Bold", 5.0)
        c.drawString(x + 36 * mm, y + 6.2 * mm, "ACCOUNT " + str(getattr(card, "user_id", "N/A")))
        c.drawString(x + 36 * mm, y + 3.4 * mm, "CARD " + _status(card))

    pin = _pin(card, include_pin)
    if include_pin:
        c.setFont("Helvetica-Bold", 5.4)
        c.drawString(x + 5 * mm, y + 1.1 * mm,
                     "PIN: " + (pin or "NOT AVAILABLE (RESET PIN)"))
    else:
        c.setFont("Helvetica-Bold", 4.8)
        c.drawString(x + 5 * mm, y + 1.1 * mm, "PIN NEVER PRINTED WITHOUT CONFIRMATION")

    token = getattr(card, "card_token", None)
    if token:
        qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                           box_size=8, border=2)
        qr.add_data(card_qr_payload(token))
        qr.make(fit=True)
        image = qr.make_image(fill_color="black", back_color="white")
        fd, qr_path = tempfile.mkstemp(prefix="cfb-card-qr-", suffix=".png")
        os.close(fd)
        try:
            image.save(qr_path)
            qr_size = 19 * mm
            c.drawImage(ImageReader(qr_path), x + card_w - 23 * mm, y + 3 * mm,
                        width=qr_size, height=qr_size, preserveAspectRatio=True, mask="auto")
        finally:
            try:
                os.unlink(qr_path)
            except OSError:
                pass
        c.setFont("Helvetica-Bold", 4.2)
        c.drawRightString(x + card_w - 3 * mm, y + 1.1 * mm, "SCAN TO PAY")

    c.showPage()
    c.save()
    return destination
