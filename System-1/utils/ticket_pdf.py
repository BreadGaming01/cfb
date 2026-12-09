"""Printable movie ticket PDF with a scannable booking QR."""

from __future__ import annotations

import os
import tempfile

import qrcode
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def generate_movie_ticket_pdf(booking, movie, showtime, destination: str) -> str:
    page_w, page_h = A4
    x, y = 15 * mm, page_h - 15 * mm - 80 * mm
    width, height = 180 * mm, 80 * mm
    c = canvas.Canvas(destination, pagesize=A4)
    c.setTitle(f"Chaddi Fun Bank Movie Ticket {booking.booking_code}")
    c.setFillColorRGB(1, 1, 1)
    c.rect(0, 0, page_w, page_h, fill=1, stroke=0)
    c.setFillColorRGB(0, 0, 0)
    c.setStrokeColorRGB(0, 0, 0)
    c.setLineWidth(2.2)
    c.roundRect(x, y, width, height, 4 * mm, fill=0, stroke=1)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(x + 8 * mm, y + height - 14 * mm, movie.title[:48].upper())
    c.setFont("Helvetica-Bold", 10)
    c.drawString(x + 8 * mm, y + height - 22 * mm, "CHADDI FUN BANK · REPUBLIC OF LANIA")
    c.setFont("Helvetica", 9)
    c.drawString(x + 8 * mm, y + height - 32 * mm,
                 f"Screen: {showtime.screen}    Showtime: {showtime.starts_at[:16].replace('T', ' ')}")
    c.setFont("Helvetica-Bold", 12)
    c.drawString(x + 8 * mm, y + height - 44 * mm, f"SEATS: {', '.join(booking.seats)}")
    c.setFont("Helvetica-Bold", 10)
    c.drawString(x + 8 * mm, y + height - 54 * mm, f"BOOKING: {booking.booking_code}")
    c.setFont("Helvetica", 9)
    c.drawString(x + 8 * mm, y + height - 63 * mm,
                 f"Paid: {booking.total:.2f} BRAD via {booking.payment_method.replace('_', ' ').title()}")
    c.setFont("Helvetica-Bold", 8)
    c.drawString(x + 8 * mm, y + 8 * mm, "PRESENT THIS QR AT THE ENTRANCE · ONE USE PER TICKET")
    if booking.qr_token:
        qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                           box_size=8, border=2)
        qr.add_data(f"CFB-MOVIE:{booking.qr_token}")
        qr.make(fit=True)
        image = qr.make_image(fill_color="black", back_color="white")
        fd, qr_path = tempfile.mkstemp(prefix="cfb-movie-qr-", suffix=".png")
        os.close(fd)
        try:
            image.save(qr_path)
            c.drawImage(ImageReader(qr_path), x + width - 48 * mm, y + 10 * mm,
                        width=36 * mm, height=36 * mm, preserveAspectRatio=True, mask="auto")
        finally:
            try:
                os.unlink(qr_path)
            except OSError:
                pass
    c.showPage()
    c.save()
    return destination
