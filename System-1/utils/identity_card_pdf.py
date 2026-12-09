"""Central PDF renderer for private application identity cards.

The printable card is intentionally monochrome: white paper, pure black ink and
bold type. It uses vector borders and shapes, embeds a grayscale portrait and a
high-error-correction QR code, and never includes a password, PIN, balance or
other secret. The same renderer serves individual and bulk PDFs.
"""

from __future__ import annotations

import io
import math
import os

import qrcode
from PIL import Image as PILImage
from PIL import ImageOps
from reportlab.graphics.barcode import code128
from reportlab.lib.colors import black, white
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

CARD_W = 60 * mm
CARD_H = 95 * mm
CARD_RATIO = CARD_W / CARD_H
LAYOUTS = {
    "portrait": {"1": (1, 1), "2": (1, 2), "4": (2, 2)},
    "landscape": {"1": (1, 1), "2": (2, 1), "4": (2, 2), "6": (3, 2), "8": (4, 2)},
}
FONT_BOLD = "Helvetica-Bold"
FONT_SERIF = "Times-Bold"
_FONTS_READY = False


def _register_fonts() -> None:
    global FONT_BOLD, FONT_SERIF, _FONTS_READY
    if _FONTS_READY:
        return
    _FONTS_READY = True
    base = "/usr/share/fonts/truetype/dejavu"
    candidates = [
        ("CFBIdentityBold", os.path.join(base, "DejaVuSans-Bold.ttf")),
        ("CFBIdentitySerifBold", os.path.join(base, "DejaVuSerif-Bold.ttf")),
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
    if len(registered) == 2:
        FONT_BOLD, FONT_SERIF = registered


def _safe(value, limit: int = 100) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit].strip() if text else ""


def _string_width(text: str, font: str, size: float) -> float:
    return pdfmetrics.stringWidth(str(text or ""), font, size)


def _fit_text(text, font: str, size: float, max_width: float,
              min_size: float = 2.4) -> tuple[str, float]:
    text = _safe(text)
    if not text:
        return "", size
    size = max(float(min_size), float(size))
    while size > min_size and _string_width(text, font, size) > max_width:
        size = max(min_size, size - 0.1)
    if _string_width(text, font, size) <= max_width:
        return text, size
    suffix = "..."
    trimmed = text
    while trimmed and _string_width(trimmed + suffix, font, size) > max_width:
        trimmed = trimmed[:-1].rstrip()
    return (trimmed + suffix) if trimmed else suffix, size


def _draw_fitted(c, text, x: float, y: float, font: str, size: float,
                 max_width: float | None = None, *, align: str = "left",
                 min_size: float = 2.4, uppercase: bool = False):
    text = _safe(text)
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


def _wrap_two_lines(text, font: str, max_width: float, max_size: float,
                    min_size: float = 4.0) -> tuple[list[str], float]:
    text = _safe(text).upper()
    if not text:
        return ["CARDHOLDER"], max_size
    if _string_width(text, font, max_size) <= max_width:
        return [text], max_size
    words = text.split()
    for step in range(18):
        size = max(min_size, max_size - step * 0.16)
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


def _photo_path(photo: str | None) -> str | None:
    if not photo:
        return None
    candidates = []
    if os.path.isabs(photo):
        candidates.append(photo)
    else:
        try:
            from flask import current_app, has_app_context
            if has_app_context():
                candidates.append(os.path.join(current_app.static_folder, photo))
        except Exception:
            pass
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        candidates.extend([
            os.path.join(root, "static", photo),
            os.path.join(root, photo),
        ])
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def _photo_reader(photo: str | None, width_px: int = 520, height_px: int = 660):
    path = _photo_path(photo)
    if not path:
        return None
    try:
        image = ImageOps.exif_transpose(PILImage.open(path)).convert("L")
        image = ImageOps.fit(image, (width_px, height_px),
                             method=PILImage.Resampling.LANCZOS,
                             centering=(0.5, 0.35))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=92, optimize=True)
        buffer.seek(0)
        return ImageReader(buffer)
    except (OSError, ValueError):
        return None


def _qr_reader(payload: str):
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_H,
                       box_size=12, border=4)
    qr.add_data(payload or "CFB-ID:PENDING")
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    return ImageReader(buffer)


def _draw_corner_ornaments(c, x, y, w, h, unit, design: str) -> None:
    if design == "minimal":
        return
    c.saveState()
    c.setStrokeColor(black)
    c.setLineWidth(0.9 * unit)
    inset = 4.0 * mm * unit
    length = 4.3 * mm * unit
    for cx, cy, dx, dy in (
        (x + inset, y + inset, 1, 1),
        (x + w - inset, y + inset, -1, 1),
        (x + inset, y + h - inset, 1, -1),
        (x + w - inset, y + h - inset, -1, -1),
    ):
        c.line(cx, cy, cx + dx * length, cy)
        c.line(cx, cy, cx, cy + dy * length)
        c.line(cx + dx * 1.5 * mm * unit, cy + dy * 1.5 * mm * unit,
               cx + dx * (length + 1.5 * mm * unit), cy + dy * 1.5 * mm * unit)
        c.line(cx + dx * 1.5 * mm * unit, cy + dy * 1.5 * mm * unit,
               cx + dx * 1.5 * mm * unit, cy + dy * (length + 1.5 * mm * unit))
        c.rect(cx - 0.55 * mm * unit, cy - 0.55 * mm * unit,
               1.1 * mm * unit, 1.1 * mm * unit, fill=0, stroke=1)
    c.restoreState()


def _draw_emblem(c, cx: float, cy: float, radius: float, unit: float) -> None:
    c.saveState()
    c.setStrokeColor(black)
    c.setFillColor(white)
    c.setLineWidth(1.15 * unit)
    c.circle(cx, cy, radius, fill=1, stroke=1)
    c.setLineWidth(0.6 * unit)
    c.circle(cx, cy, radius * 0.79, fill=0, stroke=1)
    c.setFillColor(black)
    c.setFont(FONT_SERIF, max(3.2, radius * 0.47))
    c.drawCentredString(cx, cy - radius * 0.18, "CFB")
    c.setLineWidth(0.55 * unit)
    c.line(cx - radius * 0.48, cy - radius * 0.48,
           cx + radius * 0.48, cy - radius * 0.48)
    # Small four-point star above the monogram.
    star_y = cy + radius * 0.43
    star = radius * 0.13
    c.line(cx - star, star_y, cx + star, star_y)
    c.line(cx, star_y - star, cx, star_y + star)
    c.restoreState()


def _draw_chip(c, x: float, y: float, w: float, h: float, unit: float) -> None:
    c.saveState()
    c.setStrokeColor(black)
    c.setFillColor(white)
    c.setLineWidth(0.8 * unit)
    c.roundRect(x, y, w, h, 1.2 * mm * unit, fill=1, stroke=1)
    c.setLineWidth(0.55 * unit)
    c.line(x + w * 0.34, y, x + w * 0.34, y + h)
    c.line(x + w * 0.66, y, x + w * 0.66, y + h)
    c.line(x, y + h * 0.34, x + w, y + h * 0.34)
    c.line(x, y + h * 0.66, x + w, y + h * 0.66)
    c.restoreState()


def _draw_fingerprint(c, x: float, y: float, w: float, h: float, unit: float) -> None:
    c.saveState()
    c.setStrokeColor(black)
    c.setLineWidth(0.65 * unit)
    cx = x + w / 2
    cy = y + h / 2
    for index in range(5):
        rx = w * (0.16 + index * 0.075)
        ry = h * (0.22 + index * 0.085)
        c.ellipse(cx - rx, cy - ry, cx + rx, cy + ry, fill=0, stroke=1)
    c.line(cx, cy - h * 0.34, cx, cy + h * 0.34)
    c.restoreState()


def _draw_photo(c, x: float, y: float, w: float, h: float, data: dict, unit: float) -> None:
    c.saveState()
    c.setStrokeColor(black)
    c.setFillColor(white)
    c.setLineWidth(1.25 * unit)
    c.rect(x, y, w, h, fill=1, stroke=1)
    c.setLineWidth(0.55 * unit)
    c.rect(x + 1.0 * mm * unit, y + 1.0 * mm * unit,
           w - 2.0 * mm * unit, h - 2.0 * mm * unit, fill=0, stroke=1)
    reader = _photo_reader(data.get("photo_path"))
    inner_x = x + 1.25 * mm * unit
    inner_y = y + 1.25 * mm * unit
    inner_w = w - 2.5 * mm * unit
    inner_h = h - 2.5 * mm * unit
    if reader is not None:
        c.drawImage(reader, inner_x, inner_y, inner_w, inner_h,
                    preserveAspectRatio=False, mask=None)
    else:
        c.setFillColor(white)
        c.rect(inner_x, inner_y, inner_w, inner_h, fill=1, stroke=0)
        c.setFillColor(black)
        initials = _safe(data.get("initials") or "CFB", 3).upper()
        c.setFont(FONT_BOLD, min(18.0 * unit, inner_h * 0.32))
        c.drawCentredString(x + w / 2, y + h * 0.56, initials)
        c.setFont(FONT_BOLD, max(2.6, 3.0 * unit))
        c.drawCentredString(x + w / 2, y + h * 0.32, "NO PHOTO")
    c.setLineWidth(1.1 * unit)
    bracket = 2.5 * mm * unit
    for bx, by, dx, dy in (
        (x, y, 1, 1), (x + w, y, -1, 1),
        (x, y + h, 1, -1), (x + w, y + h, -1, -1),
    ):
        c.line(bx, by, bx + dx * bracket, by)
        c.line(bx, by, bx, by + dy * bracket)
    c.restoreState()


def _draw_barcode(c, card_number: str, x: float, y: float, w: float, h: float, unit: float) -> None:
    c.saveState()
    try:
        barcode = code128.Code128(card_number or "CFB-ID-PENDING",
                                  barWidth=max(0.22, 0.33 * unit),
                                  barHeight=h, humanReadable=False)
        if barcode.width > w:
            barcode.barWidth = max(0.15, barcode.barWidth * (w / barcode.width))
        barcode.drawOn(c, x, y)
    except Exception:
        c.setFillColor(black)
        c.setFont(FONT_BOLD, max(2.4, 2.8 * unit))
        c.drawString(x, y + h * 0.35, _safe(card_number, 40))
    c.restoreState()


def _draw_card(c, x: float, y: float, w: float, h: float, data: dict,
               *, include_qr: bool = True, design: str = "institutional") -> None:
    unit = w / CARD_W
    hmm = h / (mm * unit)
    wmm = w / (mm * unit)

    def px(value: float) -> float:
        return x + value * mm * unit

    def py(value: float) -> float:
        return y + (hmm - value) * mm * unit

    c.saveState()
    c.setFillColor(white)
    c.setStrokeColor(black)
    c.rect(x, y, w, h, fill=1, stroke=0)
    c.setLineWidth(2.0 * unit)
    c.rect(px(2.0), py(hmm - 2.0), (wmm - 4.0) * mm * unit,
           (hmm - 4.0) * mm * unit, fill=0, stroke=1)
    c.setLineWidth(0.75 * unit)
    c.rect(px(3.25), py(hmm - 3.25), (wmm - 6.5) * mm * unit,
           (hmm - 6.5) * mm * unit, fill=0, stroke=1)
    _draw_corner_ornaments(c, x, y, w, h, unit, design)

    _draw_fitted(c, "PRIVATE IDENTITY CARD", px(wmm / 2), py(8.2), FONT_BOLD,
                 max(5.2, 8.0 * unit), (wmm - 13) * mm * unit, align="center",
                 uppercase=True, min_size=4.0)
    _draw_fitted(c, "CHADDI FUN BANK", px(wmm / 2), py(12.3), FONT_BOLD,
                 max(3.6, 5.2 * unit), (wmm - 16) * mm * unit, align="center",
                 uppercase=True, min_size=3.2)
    _draw_fitted(c, "REPUBLIC OF LANIA  |  PRIVATE APPLICATION CREDENTIAL",
                 px(wmm / 2), py(15.3), FONT_BOLD, max(2.2, 2.55 * unit),
                 (wmm - 12) * mm * unit, align="center", uppercase=True,
                 min_size=2.0)
    _draw_emblem(c, px(wmm / 2), py(23.5), 6.8 * mm * unit, unit)
    photo_x = px(4.5)
    photo_y = py(31.5 + 28.0)
    _draw_photo(c, photo_x, photo_y, 22.5 * mm * unit, 28.0 * mm * unit, data, unit)

    name_x = px(30.0)
    name_width = 25.5 * mm * unit
    _draw_fitted(c, "CARDHOLDER", name_x, py(31.5), FONT_BOLD,
                 max(2.2, 2.45 * unit), 20 * mm * unit, uppercase=True, min_size=2.0)
    lines, name_size = _wrap_two_lines(data.get("full_name"), FONT_BOLD,
                                       name_width, max(4.8, 6.5 * unit), min_size=3.8)
    if len(lines) == 1:
        _draw_fitted(c, lines[0], name_x, py(35.2), FONT_BOLD, name_size,
                     name_width, uppercase=True, min_size=3.8)
        row_top = 39.7
    else:
        _draw_fitted(c, lines[0], name_x, py(35.2), FONT_BOLD, name_size,
                     name_width, uppercase=True, min_size=3.8)
        _draw_fitted(c, lines[1], name_x, py(38.0), FONT_BOLD, name_size,
                     name_width, uppercase=True, min_size=3.8)
        row_top = 42.5

    department = _safe(data.get("department"), 40)
    rows = [
        ("ID NO", data.get("identity_number")),
        ("ACCOUNT", data.get("account_number")),
        ("DEPT" if department else "CATEGORY", department or data.get("category")),
        ("ROLE", data.get("designation")),
        ("ISSUED", data.get("issued_at")),
        ("EXPIRES", data.get("expires_at")),
        ("STATUS", data.get("status")),
    ]
    row_step = 3.35
    for index, (label, value) in enumerate(rows):
        top = row_top + index * row_step
        _draw_fitted(c, label, name_x, py(top), FONT_BOLD, max(2.05, 2.45 * unit),
                     9.5 * mm * unit, uppercase=True, min_size=1.9)
        _draw_fitted(c, value or "NOT SET", px(40.0), py(top), FONT_BOLD,
                     max(2.4, 3.0 * unit), 16.0 * mm * unit, uppercase=True,
                     min_size=2.0)

    c.setLineWidth(0.6 * unit)
    c.line(px(4.5), py(66.0), px(wmm - 4.5), py(66.0))
    _draw_fingerprint(c, px(4.8), py(71.6), 8.0 * mm * unit, 7.5 * mm * unit, unit)
    _draw_chip(c, px(15.2), py(70.2), 9.5 * mm * unit, 6.2 * mm * unit, unit)
    if include_qr:
        qr_size = 13.4 * mm * unit
        qr_x = px(42.0)
        qr_y = py(68.5 + 13.4)
        c.setFillColor(white)
        c.rect(qr_x - 0.9 * mm * unit, qr_y - 0.9 * mm * unit,
               qr_size + 1.8 * mm * unit, qr_size + 1.8 * mm * unit,
               fill=1, stroke=0)
        try:
            c.drawImage(_qr_reader(data.get("qr_payload")), qr_x, qr_y,
                        qr_size, qr_size, mask=None)
        except Exception:
            c.setStrokeColor(black)
            c.setLineWidth(0.7 * unit)
            c.rect(qr_x, qr_y, qr_size, qr_size, fill=0, stroke=1)
        _draw_fitted(c, "SCAN TO VERIFY", px(wmm - 7.0), py(83.1), FONT_BOLD,
                     max(2.0, 2.3 * unit), 14 * mm * unit, align="center",
                     uppercase=True, min_size=1.9)
    else:
        _draw_fitted(c, _safe(data.get("card_number"), 40), px(42.0), py(74.0),
                     FONT_BOLD, max(2.2, 2.8 * unit), 13 * mm * unit,
                     uppercase=True, min_size=2.0)

    signature_y = py(77.0)
    _draw_fitted(c, _safe(data.get("full_name"), 50), px(4.5), signature_y,
                 FONT_SERIF, max(3.4, 4.4 * unit), 23.5 * mm * unit,
                 uppercase=False, min_size=3.0)
    c.setLineWidth(0.7 * unit)
    c.line(px(4.5), py(78.5), px(28.0), py(78.5))
    _draw_fitted(c, "AUTHORIZED HOLDER", px(4.5), py(81.0), FONT_BOLD,
                 max(2.0, 2.25 * unit), 23.5 * mm * unit, uppercase=True,
                 min_size=1.9)

    _draw_barcode(c, _safe(data.get("card_number"), 50), px(4.5), py(88.6),
                  50.0 * mm * unit, 3.5 * mm * unit, unit)
    _draw_fitted(c, "CARD " + _safe(data.get("card_number"), 40), px(4.5), py(89.9),
                 FONT_BOLD, max(2.1, 2.45 * unit), 50 * mm * unit,
                 uppercase=True, min_size=2.0)
    _draw_fitted(c, "PRIVATE APPLICATION CREDENTIAL", px(wmm / 2), py(91.4),
                 FONT_BOLD, max(1.9, 2.15 * unit), (wmm - 12) * mm * unit,
                 align="center", uppercase=True, min_size=1.8)
    c.restoreState()


def _page_geometry(layout: str, orientation: str) -> tuple:
    layout = str(layout or "4")
    orientation = "landscape" if str(orientation).lower() == "landscape" else "portrait"
    if layout in {"6", "8"}:
        orientation = "landscape"
    if layout not in LAYOUTS[orientation]:
        layout = "4"
    cols, rows = LAYOUTS[orientation][layout]
    page_size = landscape(A4) if orientation == "landscape" else A4
    page_w, page_h = page_size
    margin = (6.0 if layout in {"6", "8"} else 9.0) * mm
    gutter = (4.0 if layout in {"6", "8"} else 6.0) * mm
    per_page = cols * rows
    return page_size, cols, rows, per_page, margin, gutter, orientation


def _draw_page_footer(c, page_w: float, page_index: int, pages: int,
                      margin: float, title: str) -> None:
    c.setFillColor(black)
    c.setStrokeColor(black)
    c.setLineWidth(0.55)
    c.line(margin, 6.4 * mm, page_w - margin, 6.4 * mm)
    c.setFont(FONT_BOLD, 4.7)
    c.drawString(margin, 4.2 * mm,
                 f"CHADDI FUN BANK  |  PRIVATE APPLICATION CREDENTIAL  |  {title.upper()}")
    c.drawRightString(page_w - margin, 4.2 * mm,
                      f"PAGE {page_index + 1} OF {pages}")


def generate_identity_card_pdf(cards: list[dict], destination: str, *,
                               layout: str = "4", orientation: str = "portrait",
                               design: str = "institutional",
                               cutting_guides: bool = True,
                               include_qr: bool = True, footer: bool = True,
                               title: str = "Private Identity Cards") -> str:
    """Render cards to an A4 PDF, preserving exactly one card per supplied user."""
    _register_fonts()
    if not cards:
        raise ValueError("At least one identity card is required")
    page_size, cols, rows, per_page, margin, gutter, orientation = _page_geometry(
        layout, orientation)
    page_w, page_h = page_size
    pages = math.ceil(len(cards) / per_page)
    c = canvas.Canvas(destination, pagesize=page_size)
    c.setTitle(title)
    c.setAuthor("Chaddi Fun Bank")
    c.setSubject("Private application identity cards")
    c.setCreator("Chaddi Fun Bank identity card engine")

    for page_index in range(pages):
        chunk = cards[page_index * per_page:(page_index + 1) * per_page]
        cell_w = (page_w - 2 * margin - (cols - 1) * gutter) / cols
        cell_h = (page_h - 2 * margin - (rows - 1) * gutter) / rows
        card_w = min(CARD_W, cell_w)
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
            _draw_card(c, x, y, card_w, card_h, item,
                       include_qr=include_qr, design=design)
            if cutting_guides:
                gap = 1.0 * mm * unit
                length = 2.4 * mm * unit
                c.setStrokeColor(black)
                c.setLineWidth(0.3)
                for cx in (x - gap, x + card_w + gap):
                    c.line(cx, y - gap, cx, y - gap - length)
                    c.line(cx, y + card_h + gap, cx, y + card_h + gap + length)
                for cy in (y - gap, y + card_h + gap):
                    c.line(x - gap, cy, x - gap - length, cy)
                    c.line(x + card_w + gap, cy, x + card_w + gap + length, cy)
        if footer:
            _draw_page_footer(c, page_w, page_index, pages, margin, title)
        c.showPage()
    c.save()
    return destination
