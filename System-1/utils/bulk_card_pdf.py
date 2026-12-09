"""Monochrome, print-ready debit-card PDF renderer.

The renderer draws cards as vectors at the ISO/IEC 7810 ID-1 proportions
(85.60 x 53.98 mm), so the same engine serves both single-card downloads and
bulk A4 sheets. All visible text is black on white. The QR payload is only a
non-sensitive card token; it never contains a PIN, password, balance or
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

CARD_W = 85.60 * mm
CARD_H = 53.98 * mm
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
    text = " ".join(str(value or "").split())
    return text[:limit].strip() if text else "N/A"


def _status_text(card: dict) -> str:
    if card.get("activation_status") == "pending" or card.get("pin_set") is False:
        return "PENDING ACTIVATION"
    return _safe(card.get("status", "ACTIVE"), 16).upper()


def _card_type(card: dict) -> str:
    value = str(card.get("card_type") or "debit").strip().upper()
    return {"DEBIT": "DEBIT", "CREDIT": "CREDIT", "PREPAID": "PREPAID"}.get(value, value[:8])


def _number(value) -> str:
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if not digits:
        return "0000 0000 0000 0000"
    if len(digits) == 15:
        groups = (4, 6, 5)
    elif len(digits) == 19:
        groups = (4, 4, 4, 4, 3)
    else:
        groups = (4,) * (len(digits) // 4 + (1 if len(digits) % 4 else 0))
    parts = []
    offset = 0
    for size in groups:
        if offset >= len(digits):
            break
        parts.append(digits[offset:offset + size])
        offset += size
    if offset < len(digits):
        parts.append(digits[offset:])
    return " ".join(parts) or "0000 0000 0000 0000"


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


def _string_width(text: str, font: str, size: float) -> float:
    return pdfmetrics.stringWidth(str(text or ""), font, size)


def _fit_text(text, font: str, size: float, max_width: float,
              min_size: float = 3.0) -> tuple[str, float]:
    """Shrink then ellipsize text so it can never leave its field."""
    text = " ".join(str(text or "").split())
    if not text:
        return "", size
    size = max(float(min_size), float(size))
    while size > min_size and _string_width(text, font, size) > max_width:
        size = max(min_size, size - 0.15)
    if _string_width(text, font, size) <= max_width:
        return text, size
    suffix = "..."
    trimmed = text
    while trimmed and _string_width(trimmed + suffix, font, size) > max_width:
        trimmed = trimmed[:-1].rstrip()
    return (trimmed + suffix) if trimmed else suffix, size


def _draw_fitted(c, text, x: float, y: float, font: str, size: float,
                 max_width: float | None = None, *, align: str = "left",
                 min_size: float = 3.0, uppercase: bool = False):
    text = " ".join(str(text or "").split())
    if uppercase:
        text = text.upper()
    if max_width:
        text, size = _fit_text(text, font, size, max_width, min_size)
    c.setFillColor(black)
    c.setFont(font, size)
    if align == "right":
        c.drawRightString(x, y, text)
    elif align == "center":
        c.drawCentredString(x, y, text)
    else:
        c.drawString(x, y, text)
    return text, size


def _wrap_name(text, font: str, max_width: float, max_size: float = 6.4,
               min_size: float = 4.6) -> tuple[list[str], float]:
    text = " ".join(str(text or "").split()).upper()
    if not text:
        return ["CARDHOLDER"], max_size
    if _string_width(text, font, max_size) <= max_width:
        return [text], max_size
    words = text.split()
    for step in range(20):
        size = max(min_size, max_size - step * 0.15)
        best = None
        for index in range(1, len(words)):
            first = " ".join(words[:index])
            second = " ".join(words[index:])
            width_first = _string_width(first, font, size)
            width_second = _string_width(second, font, size)
            if width_first <= max_width and width_second <= max_width:
                score = abs(width_first - width_second)
                if best is None or score < best[0]:
                    best = (score, [first, second], size)
        if best:
            return best[1], best[2]
        if size <= min_size:
            break
    midpoint = max(1, len(words) // 2)
    first, _ = _fit_text(" ".join(words[:midpoint]), font, min_size, max_width, min_size)
    second, _ = _fit_text(" ".join(words[midpoint:]), font, min_size, max_width, min_size)
    return [first, second], min_size


def _draw_chip(c, x: float, y: float, w: float, h: float, unit: float) -> None:
    c.saveState()
    c.setFillColor(white)
    c.setStrokeColor(black)
    c.setLineWidth(0.75 * unit)
    c.roundRect(x, y, w, h, 1.0 * mm * unit, fill=1, stroke=1)
    c.setLineWidth(0.40 * unit)
    c.roundRect(x + 0.65 * mm * unit, y + 0.65 * mm * unit,
                w - 1.3 * mm * unit, h - 1.3 * mm * unit,
                0.55 * mm * unit, fill=0, stroke=1)
    for fraction in (1 / 3, 2 / 3):
        c.line(x + 0.65 * mm * unit, y + h * fraction,
               x + w - 0.65 * mm * unit, y + h * fraction)
    c.line(x + w / 2, y + 0.65 * mm * unit, x + w / 2, y + h - 0.65 * mm * unit)
    c.line(x + w * 0.27, y + h / 3, x + w * 0.27, y + h * 2 / 3)
    c.line(x + w * 0.73, y + h / 3, x + w * 0.73, y + h * 2 / 3)
    c.restoreState()


def _draw_contactless(c, cx: float, cy: float, unit: float) -> None:
    c.saveState()
    c.setStrokeColor(black)
    c.setFillColor(white)
    c.setLineWidth(0.55 * unit)
    for radius in (1.55, 2.75, 3.95):
        r = radius * mm * unit
        c.arc(cx - r, cy - r, cx + r, cy + r, 300, 120)
    c.restoreState()


def _draw_network_mark(c, cx: float, cy: float, unit: float) -> None:
    c.saveState()
    c.setStrokeColor(black)
    c.setFillColor(white)
    c.setLineWidth(0.50 * unit)
    radius = 1.75 * mm * unit
    c.circle(cx, cy, radius, stroke=1, fill=0)
    c.circle(cx + radius * 1.15, cy, radius, stroke=1, fill=0)
    c.setFillColor(black)
    c.circle(cx + radius * 1.15, cy, radius * 0.35, stroke=0, fill=1)
    c.restoreState()


def _draw_geometric(c, px, py, wmm: float, hmm: float, unit: float,
                    premium: bool, design: str) -> None:
    """Quiet guilloche-like rules kept clear of every text field and the QR."""
    c.saveState()
    c.setStrokeColor(black)
    c.setFillColor(white)
    if design != "minimal":
        c.setLineWidth(0.30 * unit)
        for offset in (2.0, 2.8, 3.6):
            c.line(px(wmm - offset), py(14.2), px(wmm - offset), py(hmm - 15.0))
    if design == "heritage":
        cx, cy = wmm / 2, hmm - 13.4
        c.setFillColor(black)
        path = c.beginPath()
        path.moveTo(px(cx), py(cy + 0.7))
        path.lineTo(px(cx + 0.7), py(cy))
        path.lineTo(px(cx), py(cy - 0.7))
        path.lineTo(px(cx - 0.7), py(cy))
        path.close()
        c.drawPath(path, fill=1, stroke=0)
    c.restoreState()


def _draw_card(c, x: float, y: float, w: float, h: float, card: dict,
               *, include_pin: bool = False, pin: str | None = None) -> None:
    unit = w / CARD_W
    design = str(card.get("design") or "classic").lower()
    premium = bool(card.get("is_premium")) or design == "premium"
    hmm = h / (mm * unit)
    wmm = w / (mm * unit)

    def px(value: float) -> float:
        return x + value * mm * unit

    def py(value: float) -> float:
        return y + value * mm * unit

    def fs(value: float) -> float:
        return max(3.0, value * unit)

    c.saveState()
    c.setFillColor(white)
    c.setStrokeColor(black)
    c.rect(x, y, w, h, fill=1, stroke=0)
    c.setLineWidth((2.0 if premium else 1.35) * unit)
    c.roundRect(x, y, w, h, 3.2 * mm * unit, fill=0, stroke=1)
    c.setLineWidth(0.55 * unit)
    c.roundRect(px(1.25), py(1.25), w - 2.5 * mm * unit, h - 2.5 * mm * unit,
                2.45 * mm * unit, fill=0, stroke=1)
    _draw_geometric(c, px, py, wmm, hmm, unit, premium, design)

    # Brand block.
    c.setFillColor(black)
    c.setFont(FONT_SERIF, fs(13.2))
    c.drawString(px(5), py(hmm - 8.2), "CFB")
    _draw_fitted(c, "CHADDI FUN BANK", px(18.0), py(hmm - 7.5),
                 FONT_BOLD, fs(6.1), 29 * mm * unit, uppercase=True, min_size=4.4)
    _draw_fitted(c, "REPUBLIC OF LANIA  |  MEMBER BANK", px(18.0), py(hmm - 10.0),
                 FONT_BOLD, fs(3.2), 31 * mm * unit, uppercase=True, min_size=2.6)
    _draw_fitted(c, _card_type(card), px(wmm - 5), py(hmm - 7.5),
                 FONT_BOLD, fs(6.0), 13 * mm * unit, align="right",
                 uppercase=True, min_size=4.0)
    status = _status_text(card)
    if premium and status == "ACTIVE":
        status = "PREMIUM  |  ACTIVE"
    _draw_fitted(c, status, px(wmm - 5), py(hmm - 10.0),
                 FONT_BOLD, fs(3.25), 21 * mm * unit, align="right",
                 uppercase=True, min_size=2.6)

    _draw_network_mark(c, px(60.3), py(hmm - 7.2), unit)
    _draw_fitted(c, "PAY", px(64.8), py(hmm - 8.0), FONT_BOLD, fs(2.9),
                 7 * mm * unit, uppercase=True, min_size=2.3)

    c.setLineWidth(0.55 * unit)
    c.line(px(5), py(hmm - 13.4), px(wmm - 5), py(hmm - 13.4))

    _draw_chip(c, px(5), py(hmm - 20.8), 9.2 * mm * unit, 6.4 * mm * unit, unit)
    _draw_contactless(c, px(18.6), py(hmm - 17.6), unit)

    # Card number and its field label.
    number_width = 51.5 * mm * unit
    _draw_fitted(c, _number(card.get("card_number")), px(5), py(20.6),
                 FONT_MONO, fs(10.8), number_width, min_size=6.8)
    _draw_fitted(c, "CARD NUMBER", px(5), py(17.8), FONT_BOLD, fs(3.4),
                 28 * mm * unit, uppercase=True, min_size=2.6)

    # Cardholder name, wrapped to a maximum of two lines.
    holder = _safe(card.get("card_holder_name") or card.get("full_name") or "CARDHOLDER", 80)
    lines, name_size = _wrap_name(holder, FONT_BOLD, 36.0 * mm * unit,
                                  max_size=fs(6.4), min_size=fs(4.2))
    if len(lines) == 1:
        _draw_fitted(c, lines[0], px(5), py(12.5), FONT_BOLD, name_size,
                     36.0 * mm * unit, min_size=fs(4.2))
        label_y = 9.8
    else:
        _draw_fitted(c, lines[0], px(5), py(14.0), FONT_BOLD, name_size,
                     36.0 * mm * unit, min_size=fs(4.2))
        _draw_fitted(c, lines[1], px(5), py(11.2), FONT_BOLD, name_size,
                     36.0 * mm * unit, min_size=fs(4.2))
        label_y = 8.5
    _draw_fitted(c, "CARDHOLDER", px(5), py(label_y), FONT_BOLD, fs(3.4),
                 30 * mm * unit, uppercase=True, min_size=2.6)

    # Expiry block stays in its own column, clear of the holder field.
    _draw_fitted(c, _safe(card.get("expiry_date"), 8), px(45.0), py(12.5),
                 FONT_BOLD, fs(6.0), 13.0 * mm * unit, uppercase=True, min_size=4.2)
    _draw_fitted(c, "VALID THRU", px(45.0), py(9.8), FONT_BOLD, fs(3.4),
                 13.0 * mm * unit, uppercase=True, min_size=2.6)

    # Account, reference and PIN fields all have explicit clipping widths.
    account = _safe(card.get("account_number") or card.get("user_id"), 30)
    _draw_fitted(c, "A/C " + account, px(5), py(5.8), FONT_BOLD, fs(4.5),
                 36.0 * mm * unit, min_size=3.2)
    _draw_fitted(c, "ACCOUNT REFERENCE", px(5), py(3.4), FONT_BOLD, fs(3.3),
                 30 * mm * unit, uppercase=True, min_size=2.5)
    reference = _safe(card.get("card_reference"), 32)
    ref_y = 7.8 if include_pin else 5.8
    _draw_fitted(c, "REF " + reference, px(45.0), py(ref_y), FONT_BOLD, fs(3.7),
                 15.0 * mm * unit, min_size=2.8)
    if include_pin:
        _draw_fitted(c, "CARD PIN", px(45.0), py(5.3), FONT_BOLD, fs(3.4),
                     15.0 * mm * unit, uppercase=True, min_size=2.5)
        _draw_fitted(c, str(pin) if pin else "NOT AVAILABLE", px(45.0), py(3.3),
                     FONT_BOLD, fs(5.2 if pin else 3.4), 15.0 * mm * unit,
                     min_size=2.6)
    elif card.get("activation_status") == "pending" or card.get("pin_set") is False:
        _draw_fitted(c, "PIN: ACTIVATION REQUIRED", px(45.0), py(3.4),
                     FONT_BOLD, fs(3.2), 15.0 * mm * unit, min_size=2.5)
    else:
        _draw_fitted(c, "PIN: PRIVATE", px(45.0), py(3.4), FONT_BOLD, fs(3.3),
                     15.0 * mm * unit, min_size=2.6)

    # QR block: pure white quiet zone, high error correction and a hard border.
    qr_size = 18.8 * mm * unit
    qr_x = px(wmm - 24.4)
    qr_y = py(5.4)
    quiet = 1.25 * mm * unit
    c.setFillColor(white)
    c.rect(qr_x - quiet, qr_y - quiet, qr_size + 2 * quiet, qr_size + 2 * quiet,
           fill=1, stroke=0)
    c.setStrokeColor(black)
    c.setLineWidth(0.45 * unit)
    c.rect(qr_x - quiet, qr_y - quiet, qr_size + 2 * quiet, qr_size + 2 * quiet,
           fill=0, stroke=1)
    c.drawImage(_qr_reader(card_qr_payload(str(card.get("card_token")))), qr_x, qr_y,
                width=qr_size, height=qr_size, preserveAspectRatio=True, mask="auto")
    _draw_fitted(c, "SCAN TO VERIFY", px(wmm - 5), py(2.2),
                 FONT_BOLD, fs(3.2), 19.0 * mm * unit, align="right",
                 uppercase=True, min_size=2.3)

    c.restoreState()


def _draw_crop_marks(c, x: float, y: float, w: float, h: float, unit: float) -> None:
    c.saveState()
    c.setStrokeColor(black)
    c.setLineWidth(0.30)
    c.setDash(1.0, 1.4)
    gap = 1.15 * mm * unit
    length = 2.45 * mm * unit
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
                           footer: bool = True, card_scale: float = 1.0,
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
    gutter = 5 * mm
    per_page = cols * rows
    pages = math.ceil(len(cards) / per_page)

    c = canvas.Canvas(destination, pagesize=page_size)
    c.setTitle(title)
    c.setAuthor("Chaddi Fun Bank")
    c.setSubject("Printable bank cards")
    c.setCreator("Chaddi Fun Bank card print engine")
    for page_index in range(pages):
        chunk = cards[page_index * per_page:(page_index + 1) * per_page]
        cell_w = (page_w - 2 * margin - (cols - 1) * gutter) / cols
        cell_h = (page_h - 2 * margin - (rows - 1) * gutter) / rows
        card_w = min(CARD_W * max(1.0, card_scale), cell_w)
        card_h = card_w / CARD_RATIO
        if card_h > cell_h:
            card_h = cell_h
            card_w = card_h * CARD_RATIO
        block_w = cols * card_w + (cols - 1) * gutter
        block_h = rows * card_h + (rows - 1) * gutter
        origin_x = (page_w - block_w) / 2
        origin_y = (page_h - block_h) / 2
        unit = card_w / CARD_W
        for index, item in enumerate(chunk):
            row = index // cols
            col = index % cols
            x = origin_x + col * (card_w + gutter)
            y = origin_y + block_h - card_h - row * (card_h + gutter)
            data = _card_data(item)
            data["design"] = str(template or data.get("design") or "classic").lower()
            pin = data.get("plain_pin") or data.get("pin")
            _draw_card(c, x, y, card_w, card_h, data, include_pin=include_pin, pin=pin)
            if cutting_guides:
                _draw_crop_marks(c, x, y, card_w, card_h, unit)
        if footer:
            c.setFillColor(black)
            c.setStrokeColor(black)
            c.setLineWidth(0.4)
            c.line(margin, 7.4 * mm, page_w - margin, 7.4 * mm)
            c.setFont(FONT_BOLD, 4.8)
            guide_note = "CUT ALONG GUIDES" if cutting_guides else "PRINT READY"
            footer_note = f"CHADDI FUN BANK  |  CARD SHEET  |  {guide_note}"
            if include_pin:
                footer_note += "  |  CONFIDENTIAL - CONTAINS CARD PINS"
            c.drawString(margin, 5.1 * mm, footer_note)
            c.drawRightString(page_w - margin, 5.1 * mm,
                              f"PAGE {page_index + 1} OF {pages}")
        c.showPage()
    c.save()
    return destination
