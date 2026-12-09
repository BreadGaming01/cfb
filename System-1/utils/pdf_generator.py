"""Generate a clean, printable bank passbook PDF."""

from __future__ import annotations

import math
import os
from datetime import datetime
from io import BytesIO
from typing import Optional

import pytz
from flask import current_app, has_app_context
from PIL import Image as PILImage
from PIL import ImageDraw, ImageFont, ImageOps
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    HRFlowable,
    Image,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from xml.sax.saxutils import escape

from utils.passbook import period_label, summarize

NAVY = colors.HexColor("#102A43")
NAVY_RGB = (16, 42, 67, 255)
GOLD = colors.HexColor("#B8892E")
GOLD_RGB = (184, 137, 46, 255)
INK = colors.HexColor("#1F2933")
MUTED = colors.HexColor("#5F6B7A")
LINE = colors.HexColor("#D9E2EC")
SOFT = colors.HexColor("#F5F7FA")
GREEN = colors.HexColor("#1B7F5A")
RED = colors.HexColor("#B42318")
WHITE = colors.white

PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN_X = 15 * mm
MARGIN_TOP = 18 * mm
MARGIN_BOTTOM = 17 * mm
CONTENT_WIDTH = PAGE_WIDTH - (2 * MARGIN_X)


def _money(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "0.00"
    if not math.isfinite(number):
        return "0.00"
    return f"{number:,.2f}"


def _safe(value) -> str:
    return escape(str(value or "")).replace("\n", "<br/>")


def _ist_date(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return "—"
    try:
        if raw.endswith(" IST"):
            parsed = datetime.strptime(raw, "%Y-%m-%d %I:%M:%S %p IST")
        elif len(raw) >= 19:
            parsed = datetime.fromisoformat(raw[:19])
            if parsed.tzinfo is None:
                parsed = pytz.UTC.localize(parsed)
            parsed = parsed.astimezone(pytz.timezone("Asia/Kolkata"))
        else:
            parsed = datetime.strptime(raw[:10], "%Y-%m-%d")
        return parsed.strftime("%d %b %Y")
    except (TypeError, ValueError):
        return raw[:10] or "—"


def _ist_time(value: str) -> str:
    raw = (value or "").strip()
    if raw.endswith(" IST"):
        try:
            return datetime.strptime(raw, "%Y-%m-%d %I:%M:%S %p IST").strftime("%I:%M %p")
        except ValueError:
            pass
    if len(raw) >= 16:
        try:
            parsed = datetime.fromisoformat(raw[:19])
            if parsed.tzinfo is None:
                parsed = pytz.UTC.localize(parsed)
            return parsed.astimezone(pytz.timezone("Asia/Kolkata")).strftime("%I:%M %p")
        except ValueError:
            pass
    return ""


def _profile_photo_path(photo: Optional[str]) -> Optional[str]:
    if not photo:
        return None
    candidates = []
    if os.path.isabs(photo):
        candidates.append(photo)
    else:
        if has_app_context():
            candidates.append(os.path.join(current_app.static_folder, photo))
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        candidates.append(os.path.join(project_root, "static", photo))
        candidates.append(os.path.join(project_root, photo))
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def _initials(user) -> str:
    words = [word for word in str(getattr(user, "username", "CFB")).replace("_", " ").split() if word]
    return "".join(word[0] for word in words[:2]).upper() or "CFB"


def _avatar_reader(user):
    """Return a circular PNG avatar, using the profile photo when available."""
    size = 360
    photo_path = _profile_photo_path(getattr(user, "profile_photo", None))
    image = None
    if photo_path:
        try:
            image = PILImage.open(photo_path).convert("RGBA")
            image = ImageOps.fit(image, (size, size), method=PILImage.Resampling.LANCZOS)
        except (OSError, ValueError):
            image = None

    canvas = PILImage.new("RGBA", (size, size), (255, 255, 255, 0))
    if image is None:
        canvas.paste(PILImage.new("RGBA", (size, size), NAVY_RGB), (0, 0))
        draw = ImageDraw.Draw(canvas)
        font = None
        for font_path in (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ):
            if os.path.exists(font_path):
                font = ImageFont.truetype(font_path, 118)
                break
        if font is None:
            font = ImageFont.load_default()
        initials = _initials(user)
        box = draw.textbbox((0, 0), initials, font=font)
        x = (size - (box[2] - box[0])) / 2
        y = (size - (box[3] - box[1])) / 2 - box[1]
        draw.text((x, y), initials, font=font, fill=(255, 255, 255, 255))
    else:
        mask = PILImage.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((2, 2, size - 2, size - 2), fill=255)
        canvas.paste(image, (0, 0), mask)

    draw = ImageDraw.Draw(canvas)
    draw.ellipse((2, 2, size - 2, size - 2), outline=GOLD_RGB, width=7)

    buffer = BytesIO()
    canvas.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


class BankMark(Flowable):
    """Small circular bank emblem drawn with simple geometry."""

    def __init__(self, size=17 * mm):
        super().__init__()
        self.size = size
        self.width = size
        self.height = size

    def draw(self):
        c = self.canv
        s = self.size
        c.saveState()
        c.setFillColor(NAVY)
        c.setStrokeColor(NAVY)
        c.circle(s / 2, s / 2, s / 2 - 0.4, fill=1, stroke=0)
        c.setStrokeColor(GOLD)
        c.setLineWidth(1.1)
        c.circle(s / 2, s / 2, s / 2 - 2.2, fill=0, stroke=1)

        c.setFillColor(WHITE)
        roof = c.beginPath()
        roof.moveTo(s * 0.22, s * 0.62)
        roof.lineTo(s * 0.50, s * 0.83)
        roof.lineTo(s * 0.78, s * 0.62)
        roof.close()
        c.drawPath(roof, fill=1, stroke=0)

        for x in (s * 0.31, s * 0.46, s * 0.61):
            c.rect(x, s * 0.31, s * 0.08, s * 0.27, fill=1, stroke=0)
        c.rect(s * 0.24, s * 0.25, s * 0.52, s * 0.05, fill=1, stroke=0)
        c.restoreState()


def _styles():
    return {
        "bank": ParagraphStyle(
            "PassbookBank", fontName="Helvetica-Bold", fontSize=19, leading=21,
            textColor=NAVY, spaceAfter=1,
        ),
        "tagline": ParagraphStyle(
            "PassbookTagline", fontName="Helvetica", fontSize=7.5, leading=9,
            textColor=MUTED,
        ),
        "passbook": ParagraphStyle(
            "PassbookTitle", fontName="Helvetica-Bold", fontSize=13, leading=15,
            textColor=NAVY, alignment=TA_RIGHT,
        ),
        "passbook_sub": ParagraphStyle(
            "PassbookTitleSub", fontName="Helvetica", fontSize=7, leading=9,
            textColor=MUTED, alignment=TA_RIGHT,
        ),
        "label": ParagraphStyle(
            "PassbookLabel", fontName="Helvetica-Bold", fontSize=6.2, leading=7.5,
            textColor=MUTED,
        ),
        "value": ParagraphStyle(
            "PassbookValue", fontName="Helvetica", fontSize=8.4, leading=10.5,
            textColor=INK,
        ),
        "value_bold": ParagraphStyle(
            "PassbookValueBold", fontName="Helvetica-Bold", fontSize=8.8, leading=10.5,
            textColor=INK,
        ),
        "photo_caption": ParagraphStyle(
            "PassbookPhotoCaption", fontName="Helvetica-Bold", fontSize=5.8, leading=7,
            textColor=MUTED, alignment=TA_CENTER,
        ),
        "summary_label": ParagraphStyle(
            "PassbookSummaryLabel", fontName="Helvetica-Bold", fontSize=6.2, leading=7.5,
            textColor=MUTED,
        ),
        "summary_value": ParagraphStyle(
            "PassbookSummaryValue", fontName="Helvetica-Bold", fontSize=10.5, leading=12,
            textColor=NAVY,
        ),
        "section": ParagraphStyle(
            "PassbookSection", fontName="Helvetica-Bold", fontSize=8, leading=10,
            textColor=NAVY,
        ),
        "table_head": ParagraphStyle(
            "PassbookTableHead", fontName="Helvetica-Bold", fontSize=6.3, leading=7.5,
            textColor=WHITE,
        ),
        "table_head_right": ParagraphStyle(
            "PassbookTableHeadRight", fontName="Helvetica-Bold", fontSize=6.3, leading=7.5,
            textColor=WHITE, alignment=TA_RIGHT,
        ),
        "date": ParagraphStyle(
            "PassbookDate", fontName="Helvetica", fontSize=7.2, leading=8.8,
            textColor=INK,
        ),
        "time": ParagraphStyle(
            "PassbookTime", fontName="Helvetica", fontSize=6, leading=7.2,
            textColor=MUTED,
        ),
        "desc": ParagraphStyle(
            "PassbookDesc", fontName="Helvetica", fontSize=7.6, leading=9.4,
            textColor=INK, splitLongWords=1,
        ),
        "ref": ParagraphStyle(
            "PassbookRef", fontName="Helvetica", fontSize=6.8, leading=8.2,
            textColor=MUTED,
        ),
        "amount": ParagraphStyle(
            "PassbookAmount", fontName="Helvetica", fontSize=7.5, leading=9,
            textColor=INK, alignment=TA_RIGHT,
        ),
        "amount_credit": ParagraphStyle(
            "PassbookAmountCredit", fontName="Helvetica", fontSize=7.5, leading=9,
            textColor=GREEN, alignment=TA_RIGHT,
        ),
        "amount_debit": ParagraphStyle(
            "PassbookAmountDebit", fontName="Helvetica", fontSize=7.5, leading=9,
            textColor=RED, alignment=TA_RIGHT,
        ),
        "empty": ParagraphStyle(
            "PassbookEmpty", fontName="Helvetica-Oblique", fontSize=8, leading=11,
            textColor=MUTED, alignment=TA_CENTER,
        ),
        "note": ParagraphStyle(
            "PassbookNote", fontName="Helvetica", fontSize=6.5, leading=8.5,
            textColor=MUTED,
        ),
        "note_right": ParagraphStyle(
            "PassbookNoteRight", fontName="Helvetica", fontSize=6.5, leading=8.5,
            textColor=MUTED, alignment=TA_RIGHT,
        ),
    }


def _draw_page(canvas, doc, account_number: str):
    canvas.saveState()
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.5)
    canvas.rect(10 * mm, 10 * mm, PAGE_WIDTH - 20 * mm, PAGE_HEIGHT - 20 * mm, fill=0, stroke=1)

    canvas.setStrokeColor(GOLD)
    canvas.setLineWidth(1.3)
    canvas.line(MARGIN_X, PAGE_HEIGHT - 13 * mm, PAGE_WIDTH - MARGIN_X, PAGE_HEIGHT - 13 * mm)

    if doc.page > 1:
        canvas.setFont("Helvetica-Bold", 7)
        canvas.setFillColor(NAVY)
        canvas.drawString(MARGIN_X, PAGE_HEIGHT - 11 * mm, "CHADDI FUN BANK  •  PASSBOOK")
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(
            PAGE_WIDTH - MARGIN_X, PAGE_HEIGHT - 11 * mm, f"Account {account_number}"
        )

    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.4)
    canvas.line(MARGIN_X, 14 * mm, PAGE_WIDTH - MARGIN_X, 14 * mm)
    canvas.setFont("Helvetica", 6.4)
    canvas.setFillColor(MUTED)
    canvas.drawString(MARGIN_X, 9.7 * mm, "Computer-generated statement • No signature required")
    canvas.drawCentredString(PAGE_WIDTH / 2, 9.7 * mm, f"Page {doc.page}")
    canvas.drawRightString(PAGE_WIDTH - MARGIN_X, 9.7 * mm, "Chaddi Fun Bank")
    canvas.restoreState()


def generate_passbook_pdf(user, transactions, output_path, statement_period: str | None = None):
    """Write a clean A4 passbook PDF for ``user`` and ``transactions``."""
    summary = summarize(transactions, getattr(user, "balance", 0))
    ordered = summary["transactions"]
    styles = _styles()
    generated_at = datetime.now(pytz.timezone("Asia/Kolkata"))
    period = statement_period or period_label(ordered)

    doc = BaseDocTemplate(
        output_path,
        pagesize=A4,
        leftMargin=MARGIN_X,
        rightMargin=MARGIN_X,
        topMargin=MARGIN_TOP,
        bottomMargin=MARGIN_BOTTOM,
        title=f"Passbook - {user.account_number}",
        author="Chaddi Fun Bank",
        subject="Statement of Account",
    )
    frame = Frame(
        MARGIN_X,
        MARGIN_BOTTOM,
        CONTENT_WIDTH,
        PAGE_HEIGHT - MARGIN_TOP - MARGIN_BOTTOM,
        id="passbook",
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
    )
    doc.addPageTemplates(
        [
            PageTemplate(
                id="passbook",
                frames=[frame],
                onPage=lambda canvas, document: _draw_page(canvas, document, user.account_number),
            )
        ]
    )

    story = []

    bank_width = CONTENT_WIDTH - (20 * mm)
    bank_block = Table(
        [
            [
                Paragraph("CHADDI FUN BANK", styles["bank"]),
                Paragraph("PASSBOOK", styles["passbook"]),
            ],
            [
                Paragraph("Republic of Lania  •  Personal Banking", styles["tagline"]),
                Paragraph("Statement of Account", styles["passbook_sub"]),
            ],
        ],
        colWidths=[bank_width * 0.68, bank_width * 0.32],
    )
    bank_block.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    header = Table(
        [[BankMark(), bank_block]],
        colWidths=[20 * mm, CONTENT_WIDTH - (20 * mm)],
    )
    header.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (0, 0), 0),
                ("LEFTPADDING", (1, 0), (1, 0), 3 * mm),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(header)
    story.append(Spacer(1, 4 * mm))
    story.append(HRFlowable(width="100%", thickness=0.8, color=GOLD, spaceBefore=0, spaceAfter=5 * mm))

    avatar = Image(_avatar_reader(user), width=29 * mm, height=29 * mm)
    photo_block = Table(
        [[avatar], [Paragraph("CUSTOMER PHOTO", styles["photo_caption"])]],
        colWidths=[31 * mm],
    )
    photo_block.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (0, 0), 0),
                ("BOTTOMPADDING", (0, 0), (0, 0), 1.5 * mm),
            ]
        )
    )

    member_since = _ist_date(getattr(user, "created_at", "") or "")
    details = Table(
        [
            [
                Paragraph("ACCOUNT HOLDER", styles["label"]),
                Paragraph(_safe(user.username), styles["value_bold"]),
                Paragraph("ACCOUNT NUMBER", styles["label"]),
                Paragraph(_safe(user.account_number), styles["value_bold"]),
            ],
            [
                Paragraph("CUSTOMER ID (CIF)", styles["label"]),
                Paragraph(_safe(user.cif_number), styles["value"]),
                Paragraph("IFSC", styles["label"]),
                Paragraph(_safe(user.ifsc_code), styles["value"]),
            ],
            [
                Paragraph("EMAIL", styles["label"]),
                Paragraph(_safe(user.email), styles["value"]),
                Paragraph("BRANCH", styles["label"]),
                Paragraph("Central Branch", styles["value"]),
            ],
            [
                Paragraph("MEMBER SINCE", styles["label"]),
                Paragraph(member_since, styles["value"]),
                Paragraph("STATEMENT PERIOD", styles["label"]),
                Paragraph(_safe(period), styles["value"]),
            ],
        ],
        colWidths=[25 * mm, 49 * mm, 29 * mm, 45 * mm],
    )
    details.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), SOFT),
                ("BACKGROUND", (2, 0), (2, -1), SOFT),
                ("BOX", (0, 0), (-1, -1), 0.5, LINE),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, LINE),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2 * mm),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2 * mm),
                ("TOPPADDING", (0, 0), (-1, -1), 1.8 * mm),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8 * mm),
            ]
        )
    )
    profile = Table([[photo_block, details]], colWidths=[35 * mm, CONTENT_WIDTH - 35 * mm])
    profile.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (0, 0), 0),
                ("LEFTPADDING", (1, 0), (1, 0), 3 * mm),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(profile)
    story.append(Spacer(1, 5 * mm))

    summary_table = Table(
        [
            [
                Paragraph("OPENING BALANCE", styles["summary_label"]),
                Paragraph("TOTAL CREDITS", styles["summary_label"]),
                Paragraph("TOTAL DEBITS", styles["summary_label"]),
                Paragraph("CLOSING BALANCE", styles["summary_label"]),
            ],
            [
                Paragraph(f"{_money(summary['opening'])} <font size=6>BRAD</font>", styles["summary_value"]),
                Paragraph(
                    f"<font color='#1B7F5A'>{_money(summary['credits'])}</font> <font size=6>BRAD</font>",
                    styles["summary_value"],
                ),
                Paragraph(
                    f"<font color='#B42318'>{_money(summary['debits'])}</font> <font size=6>BRAD</font>",
                    styles["summary_value"],
                ),
                Paragraph(f"{_money(summary['closing'])} <font size=6>BRAD</font>", styles["summary_value"]),
            ],
        ],
        colWidths=[CONTENT_WIDTH / 4] * 4,
    )
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SOFT),
                ("BOX", (0, 0), (-1, -1), 0.5, LINE),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, LINE),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2.5 * mm),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2.5 * mm),
                ("TOPPADDING", (0, 0), (-1, 0), 2 * mm),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 2 * mm),
            ]
        )
    )
    story.append(summary_table)
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("TRANSACTION DETAILS", styles["section"]))
    story.append(Spacer(1, 2 * mm))

    has_transactions = bool(ordered)
    table_data = [
        [
            Paragraph("DATE", styles["table_head"]),
            Paragraph("PARTICULARS", styles["table_head"]),
            Paragraph("REF.", styles["table_head"]),
            Paragraph("DEBIT", styles["table_head_right"]),
            Paragraph("CREDIT", styles["table_head_right"]),
            Paragraph("BALANCE", styles["table_head_right"]),
        ]
    ]
    for transaction in ordered:
        is_credit = transaction.get("type") == "credit"
        amount = _money(transaction.get("amount", 0))
        date_text = _ist_date(transaction.get("timestamp_ist") or transaction.get("timestamp", ""))
        time_text = _ist_time(transaction.get("timestamp_ist") or transaction.get("timestamp", ""))
        date_cell = [Paragraph(date_text, styles["date"])]
        if time_text:
            date_cell.append(Paragraph(time_text, styles["time"]))
        table_data.append(
            [
                date_cell,
                Paragraph(_safe(transaction.get("description", "Transaction")), styles["desc"]),
                Paragraph(f"#{transaction.get('id', '—')}", styles["ref"]),
                Paragraph("—" if is_credit else amount, styles["amount_debit"] if not is_credit else styles["amount"]),
                Paragraph(amount if is_credit else "—", styles["amount_credit"] if is_credit else styles["amount"]),
                Paragraph(_money(transaction.get("balance", 0)), styles["amount"]),
            ]
        )

    if not has_transactions:
        table_data.append(
            [
                Paragraph("No transactions recorded for this period.", styles["empty"]),
                "",
                "",
                "",
                "",
                "",
            ]
        )

    transaction_table = Table(
        table_data,
        colWidths=[23 * mm, 69 * mm, 16 * mm, 23 * mm, 23 * mm, 26 * mm],
        repeatRows=1,
        splitByRow=1,
    )
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("BOX", (0, 0), (-1, -1), 0.5, LINE),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2 * mm),
        ("TOPPADDING", (0, 0), (-1, -1), 2 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2 * mm),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, SOFT]),
    ]
    if not has_transactions:
        table_style.append(("SPAN", (0, 1), (-1, 1)))
        table_style.append(("ALIGN", (0, 1), (-1, 1), "CENTER"))
    transaction_table.setStyle(TableStyle(table_style))
    story.append(transaction_table)
    story.append(Spacer(1, 6 * mm))

    signature = Table(
        [
            [
                Paragraph(
                    f"Generated on {generated_at.strftime('%d %b %Y at %I:%M %p')} IST",
                    styles["note"],
                ),
                Paragraph("Authorised Signatory", styles["note_right"]),
            ],
            [
                Paragraph("This passbook is a record of transactions held in the bank's ledger.", styles["note"]),
                Paragraph("For Chaddi Fun Bank", styles["note_right"]),
            ],
        ],
        colWidths=[CONTENT_WIDTH * 0.65, CONTENT_WIDTH * 0.35],
    )
    signature.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (1, 0), (1, 0), 0.6, INK),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5 * mm),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(signature)

    doc.build(story)
    return True
