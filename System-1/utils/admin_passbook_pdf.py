"""Administrator universal passbook PDF."""

from __future__ import annotations

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)


def generate_admin_passbook_pdf(entries, users, destination: str, title: str = "Universal Passbook") -> str:
    doc = SimpleDocTemplate(destination, pagesize=landscape(A4),
                            leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm,
                            title=title)
    styles = getSampleStyleSheet()
    story = [Paragraph("CHADDI FUN BANK", styles["Title"]),
             Paragraph(title, styles["Heading2"]),
             Paragraph("Republic of Lania · BRAD ledger · server-generated", styles["Normal"]),
             Spacer(1, 6 * mm)]
    rows = [["Date", "User", "Reference", "Type", "Method", "Amount", "Balance", "Description"]]
    for entry in entries:
        user = users.get(entry.get("user_id"))
        rows.append([
            str(entry.get("timestamp", ""))[:16].replace("T", " "),
            user.username if user else str(entry.get("user_id", "")),
            str(entry.get("reference") or entry.get("transaction_id") or entry.get("id", "")),
            str(entry.get("type", "")).title(),
            str(entry.get("payment_method", "bank_account")).replace("_", " ").title(),
            f"{float(entry.get('amount', 0)):,.2f}",
            f"{float(entry.get('closing_balance', entry.get('balance', 0))):,.2f}",
            str(entry.get("description", ""))[:70],
        ])
    if len(rows) == 1:
        rows.append(["-", "-", "-", "-", "-", "0.00", "0.00", "No transactions for this filter"])
    table = Table(rows, repeatRows=1, colWidths=[28*mm, 30*mm, 42*mm, 18*mm, 26*mm, 24*mm, 24*mm, 80*mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.black),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f2f2")]),
    ]))
    story.append(table)
    doc.build(story)
    return destination
