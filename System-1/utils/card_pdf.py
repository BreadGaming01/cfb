"""Printable, high-contrast virtual bank card PDFs."""

from __future__ import annotations

import os
import tempfile

import qrcode
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from utils.qr_generator import card_qr_payload


def _mask(number: str) -> str:
    number = str(number)
    return "**** **** **** " + number[-4:]


def _safe(value, limit=40) -> str:
    return str(value or "N/A").upper()[:limit]


def generate_card_pdf(card, card_type: str, destination: str) -> str:
    """Draw a compact card in the top-left corner of an A4 page.

    The design deliberately uses only black, white, and thick strokes so it
    remains legible on a low-toner laser printer. PINs and CVVs are never drawn.
    """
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

    c.setFont("Helvetica-Bold", 12)
    c.drawString(x + 6 * mm, y + card_h - 9 * mm, "CHADDI FUN BANK")
    c.setFont("Helvetica-Bold", 6.2)
    c.drawString(x + 6 * mm, y + card_h - 13 * mm, "REPUBLIC OF LANIA  |  VIRTUAL " + card_type.upper() + " CARD")

    # Chip and contactless marks, all high contrast.
    c.setLineWidth(1.2)
    c.rect(x + 6 * mm, y + card_h - 23 * mm, 10 * mm, 7 * mm, fill=0, stroke=1)
    c.line(x + 6 * mm, y + card_h - 19.5 * mm, x + 16 * mm, y + card_h - 19.5 * mm)
    c.line(x + 11 * mm, y + card_h - 23 * mm, x + 11 * mm, y + card_h - 16 * mm)

    c.setFont("Helvetica-Bold", 9.2)
    c.drawString(x + 6 * mm, y + 22 * mm, _mask(card.card_number))
    c.setFont("Helvetica-Bold", 5.4)
    c.drawString(x + 6 * mm, y + 18.5 * mm, "CARD NUMBER")

    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(x + 6 * mm, y + 11 * mm, _safe(getattr(card, "card_holder_name", None) or "CARDHOLDER", 28))
    c.setFont("Helvetica-Bold", 5.2)
    c.drawString(x + 6 * mm, y + 7.7 * mm, "CARDHOLDER")

    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(x + 48 * mm, y + 11 * mm, str(getattr(card, "expiry_date", "N/A")))
    c.setFont("Helvetica-Bold", 5.2)
    c.drawString(x + 48 * mm, y + 7.7 * mm, "EXPIRES")

    c.setFont("Helvetica-Bold", 6.0)
    c.drawString(x + 6 * mm, y + 3.2 * mm, f"CARD ID: CFB-{card_type[:3].upper()}-{int(card.id):06d}")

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
            qr_size = 21 * mm
            c.drawImage(ImageReader(qr_path), x + card_w - 25 * mm, y + 5 * mm,
                        width=qr_size, height=qr_size, preserveAspectRatio=True, mask="auto")
        finally:
            try:
                os.unlink(qr_path)
            except OSError:
                pass

    c.setFont("Helvetica-Bold", 5.2)
    c.drawRightString(x + card_w - 3 * mm, y + 2 * mm, "SCAN TO PAY  |  PIN NEVER PRINTED")
    c.showPage()
    c.save()
    return destination
