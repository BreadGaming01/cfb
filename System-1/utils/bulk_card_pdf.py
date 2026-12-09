"""Monochrome, print-ready debit-card PDF renderer.

Cards are drawn as vectors at real debit-card proportions. The QR payload is
only a non-sensitive card token; it never contains a PIN, password, balance or
payment authorisation. Bulk output never prints a PIN.
"""

from __future__ import annotations

import io
import math
import os

import qrcode
from reportlab.lib.colors import black, white
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from utils.qr_generator import card_qr_payload

CARD_W = 85.6 * mm
CARD_H = 54.0 * mm
CARD_RATIO = CARD_W / CARD_H
LAYOUTS = {
    "portrait": {"1": (1, 1), "2": (1, 2), "4": (2, 2), "8": (2, 4)},
    "landscape": {"1": (1, 1), "2": (2, 1), "4": (2, 2), "8": (4, 2)},
}
FONT_BOLD = "Helvetica-Bold"
FONT_MONO = "Courier-Bold"
FONT_SERIF = "Times-Bold"
_FONTS_READY = False


def _register_fonts() -> None:
    global FONT_BOLD, FONT_MONO, FONT_SERIF, _FONTS_READY
    if _FONTS_READY:
        return
    _FONTS_READY = True
    base = "/usr/share/fonts/truetype/dejavu"
    candidates = [
        ("CFBDejaVuBold", os.path.join(base, "DejaVuSans-Bold.ttf")),
        ("CFBDejaVuMonoBold", os.path.join(base, "DejaVuSansMono-Bold.ttf")),
        ("CFBDejaVuSerifBold", os.path.join(base, "DejaVuSerif-Bold.ttf")),
    ]
    registered = []
    for name, path in candidates:
        if not os.path.exists(path):
            continue
        try:
            pdfmetrics.registerFont(TTFont(name, path))
            registered.append(name)
        except Exception:
            continue
    if len(registered) == 3:
        FONT_BOLD, FONT_MONO, FONT_SERIF = registered


def _safe(value, limit=80) -> str:
    text = str(value or "").strip()
    return text[:limit] if text else "N/A"


def _status_text(card: dict) -> str:
    if card.get("activation_status") == "pending" or card.get("pin_set") is False:
        return "PENDING ACTIVATION"
    return _safe(card.get("status", "ACTIVE"), 16).upper()


def _number(value) -> str:
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return " ".join(digits[i:i + 4] for i in range(0, len(digits), 4)) or "0000 0000 0000 0000"


def _qr_reader(payload: str) -> ImageReader:
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_H,
                       box_size=10, border=4)
    qr.add_data(payload)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    return ImageReader(buffer)


def _card_data(card, card_type: str = "debit") -> dict:
    if isinstance(card, tuple):
        card = card[1]
    if isinstance(card, dict):
        data = dict(card)
    else:
        data = {
            "id": getattr(card, "id", None),
            "user_id": getattr(card, "user_id", None),
            "card_number": getattr(card, "card_number", ""),
            "card_holder_name": getattr(card, "card_holder_name", ""),
            "expiry_date": getattr(card, "expiry_date", ""),
            "status": getattr(card, "status", ""),
            "card_reference": getattr(card, "card_reference", ""),
            "card_token": getattr(card, "card_token", ""),
            "design": getattr(card, "design", "classic"),
            "is_premium": getattr(card, "is_premium", False),
            "activation_status": getattr(card, "activation_status", "active"),
            "pin_set": getattr(card, "pin_set", True),
        }
    data.setdefault("card_type", card_type)
    data.setdefault("status", "active")
    data.setdefault("design", "classic")
    data.setdefault("card_reference",
                    f"CFB-{str(data.get('card_type', 'debit'))[:1].upper()}-{int(data.get('id') or 0):06d}")
    if not data.get("card_token"):
        data["card_token"] = data["card_reference"]
    return data


def _draw_geometric(c, x, y, w, h, unit, premium: bool) -> None:
    c.setStrokeColor(black)
    c.setFillColor(white)
    c.setLineWidth(0.55 * unit)
    # Fine rules and rings are deliberately kept away from the QR area.
    c.line(x + 3 * mm * unit, y + h - 12.6 * mm * unit,
           x + w - 3 * mm * unit, y + h - 12.6 * mm * unit)
    c.circle(x + w - 11 * mm * unit, y + h - 8.0 * mm * unit,
             4.6 * mm * unit, stroke=1, fill=0)
    c.circle(x + w - 11 * mm * unit, y + h - 8.0 * mm * unit,
             2.5 * mm * unit, stroke=1, fill=0)
    c.line(x + w - 3 * mm * unit, y + 13.5 * mm * unit,
           x + w - 3 * mm * unit, y + h - 14 * mm * unit)
    if premium:
        c.setLineWidth(1.4 * unit)
        c.line(x + 3 * mm * unit, y + 3 * mm * unit,
               x + 11 * mm * unit, y + 3 * mm * unit)
        c.line(x + 3 * mm * unit, y + 3 * mm * unit,
               x + 3 * mm * unit, y + 8 * mm * unit)


def _draw_card(c, x: float, y: float, w: float, h: float, card: dict,
               *, include_pin: bool = False, pin: str | None = None) -> None:
    u = w / CARD_W
    premium = bool(card.get("is_premium"))
    design = str(card.get("design") or "classic").lower()

    def px(value: float) -> float:
        return x + value * u

    def py(value: float) -> float:
        return y + value * u

    def fs(value: float) -> float:
        return max(3.2, value * u)

    c.saveState()
    c.setFillColor(white)
    c.setStrokeColor(black)
    c.rect(x, y, w, h, fill=1, stroke=0)
    c.setLineWidth((1.8 if premium else 1.4) * u)
    c.roundRect(x, y, w, h, 3.2 * mm * u, fill=0, stroke=1)
    c.setLineWidth(0.55 * u)
    c.roundRect(px(1.25), py(1.25), w - 2.5 * mm * u, h - 2.5 * mm * u,
                2.5 * mm * u, fill=0, stroke=1)
    _draw_geometric(c, x, y, w, h, u, premium)

    # Brand block.
    c.setFillColor(black)
    c.setFont(FONT_BOLD, fs(13.5))
    c.drawString(px(5), py(h - 8.5 * mm), "CFB")
    c.setFont(FONT_BOLD, fs(6.3))
    c.drawString(px(16.5), py(h - 7.3 * mm), "CHADDI FUN BANK")
    c.setFont(FONT_BOLD, fs(3.7))
    c.drawString(px(16.5), py(h - 9.6 * mm), "REPUBLIC OF LANIA  |  MEMBER BANK")

    c.setFont(FONT_BOLD, fs(6.0))
    c.drawRightString(px(w - 5 * mm), py(h - 7.3 * mm),
                      "DEBIT" if card.get("card_type", "debit") == "debit"
                      else str(card.get("card_type", "CARD")).upper())
    c.setFont(FONT_BOLD, fs(3.5))
    c.drawRightString(px(w - 5 * mm), py(h - 9.6 * mm),
                      "PREMIUM" if premium else _status_text(card))

    # Chip and contactless marks.
    chip_x, chip_y = px(5), py(h - 21 * mm)
    c.setLineWidth(0.75 * u)
    c.rect(chip_x, chip_y, 8.5 * mm * u, 6.2 * mm * u, fill=0, stroke=1)
    c.line(chip_x, chip_y + 3.1 * mm * u, chip_x + 8.5 * mm * u, chip_y + 3.1 * mm * u)
    c.line(chip_x + 4.25 * mm * u, chip_y, chip_x + 4.25 * mm * u,
           chip_y + 6.2 * mm * u)
    for offset in (0, 1.8, 3.6):
        c.arc(chip_x + (11.5 + offset) * mm * u, chip_y - 1 * mm * u,
              chip_x + (15.5 + offset) * mm * u, chip_y + 7.2 * mm * u,
              270, 90)

    # Card number is the dominant printed element.
    c.setFont(FONT_MONO, fs(10.6))
    c.drawString(px(5), py(21.2 * mm), _number(card.get("card_number")))
    c.setFont(FONT_BOLD, fs(3.6))
    c.drawString(px(5), py(18.4 * mm), "CARD NUMBER")

    # Holder, expiry and account reference.
    holder = _safe(card.get("card_holder_name") or card.get("full_name") or "CARDHOLDER", 27)
    c.setFont(FONT_BOLD, fs(6.4))
    c.drawString(px(5), py(12.2 * mm), holder.upper())
    c.setFont(FONT_BOLD, fs(3.4))
    c.drawString(px(5), py(9.6 * mm), "CARDHOLDER")

    c.setFont(FONT_BOLD, fs(6.1))
    c.drawString(px(39), py(12.2 * mm), _safe(card.get("expiry_date"), 8))
    c.setFont(FONT_BOLD, fs(3.4))
    c.drawString(px(39), py(9.6 * mm), "VALID THRU")

    account = _safe(card.get("account_number") or card.get("user_id"), 22)
    c.setFont(FONT_BOLD, fs(4.8))
    c.drawString(px(5), py(5.8 * mm), "A/C " + account)
    c.setFont(FONT_BOLD, fs(3.4))
    c.drawString(px(5), py(3.4 * mm), "ACCOUNT REFERENCE")

    # QR block: pure white quiet zone, high error correction.
    qr_size = 19.2 * mm * u
    qr_x, qr_y = px(w - 25.0 * mm), py(4.2 * mm)
    c.setFillColor(white)
    c.rect(qr_x - 1.4 * mm * u, qr_y - 1.4 * mm * u,
           qr_size + 2.8 * mm * u, qr_size + 2.8 * mm * u, fill=1, stroke=0)
    c.setStrokeColor(black)
    c.setLineWidth(0.45 * u)
    c.rect(qr_x - 1.4 * mm * u, qr_y - 1.4 * mm * u,
           qr_size + 2.8 * mm * u, qr_size + 2.8 * mm * u, fill=0, stroke=1)
    c.drawImage(_qr_reader(card_qr_payload(str(card.get("card_token")))), qr_x, qr_y,
                width=qr_size, height=qr_size, preserveAspectRatio=True, mask="auto")
    c.setFillColor(black)
    c.setFont(FONT_BOLD, fs(3.1))
    c.drawRightString(px(w - 5 * mm), py(2.0 * mm), "SCAN TO VERIFY")

    reference = _safe(card.get("card_reference"), 28)
    c.setFont(FONT_BOLD, fs(3.8))
    c.drawString(px(39), py(5.8 * mm), "REF " + reference)

    if include_pin and pin:
        c.setFont(FONT_BOLD, fs(4.3))
        c.drawString(px(39), py(3.4 * mm), "PIN " + str(pin))
    elif card.get("activation_status") == "pending" or card.get("pin_set") is False:
        c.setFont(FONT_BOLD, fs(3.7))
        c.drawString(px(39), py(3.4 * mm), "PIN: ACTIVATION REQUIRED")
    else:
        c.setFont(FONT_BOLD, fs(3.5))
        c.drawString(px(39), py(3.4 * mm), "PIN: PRIVATE / NOT PRINTED")

    c.restoreState()


def _draw_crop_marks(c, x: float, y: float, w: float, h: float, unit: float) -> None:
    c.saveState()
    c.setStrokeColor(black)
    c.setLineWidth(0.35)
    c.setDash(1.5, 2.0)
    gap = 2.5 * mm * unit
    length = 3.5 * mm * unit
    for cx in (x - gap, x + w + gap):
        c.line(cx, y - gap, cx, y - gap - length)
        c.line(cx, y + h + gap, cx, y + h + gap + length)
    for cy in (y - gap, y + h + gap):
        c.line(x - gap, cy, x - gap - length, cy)
        c.line(x + w + gap, cy, x + w + gap + length, cy)
    c.restoreState()


def generate_bulk_card_pdf(cards: list, destination: str, *, layout: str = "4",
                           orientation: str = "portrait", template: str = "classic",
                           cutting_guides: bool = True, include_pin: bool = False,
                           title: str = "Chaddi Fun Bank Debit Cards") -> str:
    """Render cards to an A4 PDF. Every supplied card appears exactly once."""
    _register_fonts()
    if not cards:
        raise ValueError("At least one card is required")
    layout = str(layout or "4")
    orientation = "landscape" if str(orientation).lower() == "landscape" else "portrait"
    if layout not in LAYOUTS[orientation]:
        layout = "4"
    cols, rows = LAYOUTS[orientation][layout]
    page_size = landscape(A4) if orientation == "landscape" else A4
    page_w, page_h = page_size
    margin = 9 * mm
    gutter = 4.5 * mm
    per_page = cols * rows
    pages = math.ceil(len(cards) / per_page)

    c = canvas.Canvas(destination, pagesize=page_size)
    c.setTitle(title)
    c.setAuthor("Chaddi Fun Bank")
    c.setSubject("Printable debit cards")
    for page_index in range(pages):
        chunk = cards[page_index * per_page:(page_index + 1) * per_page]
        cell_w = (page_w - 2 * margin - (cols - 1) * gutter) / cols
        cell_h = (page_h - 2 * margin - (rows - 1) * gutter) / rows
        card_w = min(CARD_W, cell_w)
        card_h = card_w / CARD_RATIO
        if card_h > cell_h:
            card_h = cell_h
            card_w = card_h * CARD_RATIO
        unit = card_w / CARD_W
        for index, item in enumerate(chunk):
            row = index // cols
            col = index % cols
            cell_x = margin + col * (cell_w + gutter)
            cell_y = page_h - margin - (row + 1) * cell_h - row * gutter
            x = cell_x + (cell_w - card_w) / 2
            y = cell_y + (cell_h - card_h) / 2
            data = _card_data(item)
            pin = data.get("plain_pin") or data.get("pin")
            _draw_card(c, x, y, card_w, card_h, data, include_pin=include_pin, pin=pin)
            if cutting_guides:
                _draw_crop_marks(c, x, y, card_w, card_h, unit)
        c.setFillColor(black)
        c.setFont(FONT_BOLD, 5.2)
        c.drawString(margin, 5.2 * mm,
                     "CHADDI FUN BANK  |  BULK DEBIT CARD SHEET  |  " + layout +
                     " PER A4 PAGE")
        c.drawRightString(page_w - margin, 5.2 * mm,
                          f"PAGE {page_index + 1} OF {pages}")
        c.showPage()
    c.save()
    return destination
