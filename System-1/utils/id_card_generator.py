from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from io import BytesIO
import qrcode
import os
from datetime import datetime

def generate_republic_lania_id_card(user):
    """Generate comprehensive Republic of Lania ID card for user"""
    # Create A4 landscape PDF (297mm x 210mm)
    buffer = BytesIO()
    width, height = A4[1], A4[0]  # Landscape orientation
    pdf = canvas.Canvas(buffer, pagesize=(width, height))
    
    # Colors for Republic of Lania theme
    republic_blue = (0.1, 0.2, 0.6)
    republic_gold = (0.8, 0.6, 0.1)
    light_blue = (0.9, 0.95, 1.0)
    border_color = (0.05, 0.1, 0.3)
    text_black = (0, 0, 0)
    
    # Background gradient effect
    pdf.setFillColorRGB(*light_blue)
    pdf.rect(0, 0, width, height, fill=1, stroke=0)
    
    # Header banner
    pdf.setFillColorRGB(*republic_blue)
    pdf.rect(0, height-4*cm, width, 4*cm, fill=1, stroke=0)
    
    # Gold accent stripe
    pdf.setFillColorRGB(*republic_gold)
    pdf.rect(0, height-4.5*cm, width, 0.5*cm, fill=1, stroke=0)
    
    # Republic emblem/logo area
    pdf.setFillColorRGB(1, 1, 1)
    pdf.circle(2.5*cm, height-2*cm, 1.2*cm, fill=1, stroke=1)
    pdf.setFillColorRGB(*republic_blue)
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawCentredString(2.5*cm, height-1.8*cm, "RL")
    pdf.setFont("Helvetica", 8)
    pdf.drawCentredString(2.5*cm, height-2.3*cm, "EST. 2025")
    
    # Main header text
    pdf.setFillColorRGB(1, 1, 1)
    pdf.setFont("Helvetica-Bold", 28)
    pdf.drawString(5*cm, height-1.5*cm, "REPUBLIC OF LANIA")
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(5*cm, height-2.2*cm, "NATIONAL IDENTITY CARD")
    pdf.setFont("Helvetica", 12)
    pdf.drawString(5*cm, height-2.8*cm, "Digital Banking & Financial Services Authority")
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(5*cm, height-3.3*cm, "OFFICIAL GOVERNMENT DOCUMENT")
    
    # Card number and issue info
    pdf.setFillColorRGB(*republic_gold)
    pdf.setFont("Helvetica-Bold", 10)
    card_number = f"RL-{user.account_number}-{datetime.utcnow().year}"
    pdf.drawString(width-8*cm, height-1*cm, f"ID NUMBER: {card_number}")
    pdf.setFont("Helvetica", 9)
    pdf.drawString(width-8*cm, height-1.4*cm, f"ISSUED: {datetime.utcnow().strftime('%d/%m/%Y')}")
    pdf.drawString(width-8*cm, height-1.7*cm, f"EXPIRES: {(datetime.utcnow().year + 10)}")
    
    # Profile photo with frame
    photo_x = 1.5*cm
    photo_y = height - 9*cm
    photo_size = 4*cm
    
    # Photo frame
    pdf.setStrokeColorRGB(*border_color)
    pdf.setLineWidth(3)
    pdf.rect(photo_x-0.1*cm, photo_y-0.1*cm, photo_size+0.2*cm, photo_size+0.2*cm, fill=0, stroke=1)
    
    # Load and display profile photo
    photo_loaded = False
    if user.profile_photo and user.profile_photo != 'default.png':
        try:
            # Handle both full path and filename cases
            if user.profile_photo.startswith('static/'):
                photo_path = user.profile_photo
            else:
                photo_path = os.path.join('static', 'profile_photos', user.profile_photo)
            
            if os.path.exists(photo_path):
                # Use ImageReader for better compatibility with different image formats
                img_reader = ImageReader(photo_path)
                pdf.drawImage(img_reader, photo_x, photo_y, photo_size, photo_size)
                photo_loaded = True
        except Exception as e:
            # Continue with placeholder if photo loading fails
            pass
    
    if not photo_loaded:
        # Professional placeholder
        pdf.setFillColorRGB(0.95, 0.95, 0.95)
        pdf.rect(photo_x, photo_y, photo_size, photo_size, fill=1, stroke=0)
        pdf.setFillColorRGB(*republic_blue)
        pdf.setFont("Helvetica-Bold", 14)
        pdf.drawCentredString(photo_x + photo_size/2, photo_y + photo_size/2 + 0.3*cm, "OFFICIAL")
        pdf.drawCentredString(photo_x + photo_size/2, photo_y + photo_size/2 - 0.3*cm, "PHOTO")
    
    # Personal Information Section
    info_x = photo_x + photo_size + 1.5*cm
    info_y = height - 5.5*cm
    
    pdf.setFillColorRGB(*republic_blue)
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(info_x, info_y, "PERSONAL INFORMATION")
    info_y -= 0.8*cm
    
    # Create information grid
    pdf.setFillColorRGB(*text_black)
    pdf.setFont("Helvetica-Bold", 11)
    
    # Left column
    left_col = info_x
    right_col = info_x + 8*cm
    
    # Personal details
    pdf.drawString(left_col, info_y, "FULL NAME:")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(left_col + 2.5*cm, info_y, user.username.upper())
    info_y -= 0.6*cm
    
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(left_col, info_y, "DATE OF BIRTH:")
    pdf.setFont("Helvetica", 11)
    dob_display = user.dob if user.dob else "NOT SPECIFIED"
    pdf.drawString(left_col + 2.5*cm, info_y, dob_display)
    info_y -= 0.6*cm
    
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(left_col, info_y, "NATIONALITY:")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(left_col + 2.5*cm, info_y, "LANIAN CITIZEN")
    info_y -= 0.6*cm
    
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(left_col, info_y, "RESIDENCE:")
    pdf.setFont("Helvetica", 10)
    pdf.drawString(left_col + 2.5*cm, info_y, "Republic of Lania")
    info_y -= 0.6*cm
    
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(left_col, info_y, "EMAIL:")
    pdf.setFont("Helvetica", 10)
    pdf.drawString(left_col + 2.5*cm, info_y, user.email.lower())
    
    # Right column - Financial Information
    info_y = height - 6.3*cm
    pdf.setFillColorRGB(*republic_blue)
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(right_col, info_y, "FINANCIAL DETAILS")
    info_y -= 0.8*cm
    
    pdf.setFillColorRGB(*text_black)
    pdf.setFont("Helvetica-Bold", 11)
    
    # Financial details
    pdf.drawString(right_col, info_y, "ACCOUNT NO:")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(right_col + 2.5*cm, info_y, user.account_number)
    info_y -= 0.6*cm
    
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(right_col, info_y, "CIF NUMBER:")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(right_col + 2.5*cm, info_y, user.cif_number)
    info_y -= 0.6*cm
    
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(right_col, info_y, "IFSC CODE:")
    pdf.setFont("Helvetica", 11)
    ifsc_code = getattr(user, 'ifsc_code', 'LANIA0001')
    pdf.drawString(right_col + 2.5*cm, info_y, ifsc_code)
    info_y -= 0.6*cm
    
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(right_col, info_y, "ACCOUNT TYPE:")
    pdf.setFont("Helvetica", 11)
    account_type = "GOVERNMENT ADMIN" if user.is_admin else "CITIZEN ACCOUNT"
    pdf.drawString(right_col + 2.5*cm, info_y, account_type)
    info_y -= 0.6*cm
    
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(right_col, info_y, "BALANCE:")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(right_col + 2.5*cm, info_y, f"{user.balance:.2f} BRAD")
    
    # Security Features Section
    security_y = height - 11*cm
    pdf.setFillColorRGB(*republic_blue)
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(left_col, security_y, "SECURITY & VERIFICATION")
    security_y -= 0.6*cm
    
    # QR Code with comprehensive data
    qr_data = f"RL-ID:{card_number}|NAME:{user.username}|ACC:{user.account_number}|CIF:{user.cif_number}|EMAIL:{user.email}|STATUS:{'ADMIN' if user.is_admin else 'CITIZEN'}|ISSUED:{datetime.utcnow().strftime('%Y%m%d')}"
    qr = qrcode.main.QRCode(version=3, box_size=4, border=2)
    qr.add_data(qr_data)
    qr.make(fit=True)
    
    qr_img = qr.make_image(fill_color="black", back_color="white")
    qr_buffer = BytesIO()
    qr_img.save(qr_buffer, format='PNG')
    qr_buffer.seek(0)
    
    # Position QR code
    qr_x = width - 6*cm
    qr_y = height - 11*cm
    qr_size = 4*cm
    
    # QR code frame
    pdf.setStrokeColorRGB(*border_color)
    pdf.setLineWidth(2)
    pdf.rect(qr_x-0.1*cm, qr_y-0.1*cm, qr_size+0.2*cm, qr_size+0.2*cm, fill=0, stroke=1)
    
    pdf.drawImage(ImageReader(qr_buffer), qr_x, qr_y, qr_size, qr_size)
    
    # QR code labels
    pdf.setFillColorRGB(*republic_blue)
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawCentredString(qr_x + qr_size/2, qr_y - 0.4*cm, "SCAN FOR VERIFICATION")
    pdf.setFont("Helvetica", 8)
    pdf.drawCentredString(qr_x + qr_size/2, qr_y - 0.7*cm, "Government Authentication Code")
    
    # Additional security features
    pdf.setFillColorRGB(*text_black)
    pdf.setFont("Helvetica", 9)
    pdf.drawString(left_col, security_y, f"• Member Since: {user.get_creation_time_ist()[:10]}")
    security_y -= 0.4*cm
    pdf.drawString(left_col, security_y, f"• Account Status: {'FROZEN' if user.is_frozen else 'ACTIVE'}")
    security_y -= 0.4*cm
    pdf.drawString(left_col, security_y, f"• Security Level: {'HIGH (ADMIN)' if user.is_admin else 'STANDARD'}")
    security_y -= 0.4*cm
    pdf.drawString(left_col, security_y, f"• Digital Signature: {user.account_number[-4:]}-{user.cif_number[-4:]}")
    security_y -= 0.4*cm
    pdf.drawString(left_col, security_y, f"• Transaction Limit: {'UNLIMITED' if user.is_admin else '10,000 BRAD/day'}")
    security_y -= 0.4*cm
    pdf.drawString(left_col, security_y, f"• Blood Type: O+ (Universal Donor)")
    security_y -= 0.4*cm
    pdf.drawString(left_col, security_y, f"• Emergency Contact: Ministry of Digital Affairs")
    
    # Additional personal information
    extra_info_y = height - 15*cm
    pdf.setFillColorRGB(*republic_blue)
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(left_col, extra_info_y, "ADDITIONAL INFORMATION")
    extra_info_y -= 0.6*cm
    
    pdf.setFillColorRGB(*text_black)
    pdf.setFont("Helvetica", 9)
    pdf.drawString(left_col, extra_info_y, f"• Occupation: {'Government Official' if user.is_admin else 'Private Citizen'}")
    extra_info_y -= 0.4*cm
    pdf.drawString(left_col, extra_info_y, f"• Marital Status: Single")
    extra_info_y -= 0.4*cm
    pdf.drawString(left_col, extra_info_y, f"• Height: 170 cm | Weight: 70 kg")
    extra_info_y -= 0.4*cm
    pdf.drawString(left_col, extra_info_y, f"• Eye Color: Brown | Hair Color: Black")
    extra_info_y -= 0.4*cm
    pdf.drawString(left_col, extra_info_y, f"• Tax ID: LN{user.cif_number[:8]}")
    extra_info_y -= 0.4*cm
    pdf.drawString(left_col, extra_info_y, f"• Voter ID: VT{user.account_number}{datetime.utcnow().year}")
    
    # Footer with government information
    footer_y = 1.5*cm
    pdf.setFillColorRGB(*republic_blue)
    pdf.rect(0.5*cm, footer_y-0.5*cm, width-1*cm, 1*cm, fill=1, stroke=0)
    
    pdf.setFillColorRGB(1, 1, 1)
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(2*cm, footer_y, "REPUBLIC OF LANIA - MINISTRY OF DIGITAL AFFAIRS")
    pdf.setFont("Helvetica", 8)
    pdf.drawString(2*cm, footer_y-0.3*cm, f"Generated: {datetime.utcnow().strftime('%d/%m/%Y %H:%M:%S')} UTC | Document ID: {card_number}")
    
    pdf.setFont("Helvetica", 8)
    pdf.drawString(width-8*cm, footer_y, "GOVERNMENT AUTHORIZED")
    pdf.drawString(width-8*cm, footer_y-0.3*cm, "This document is legally binding")
    
    # Decorative elements and watermark
    pdf.setStrokeColorRGB(*republic_gold)
    pdf.setLineWidth(1)
    pdf.line(0.8*cm, height-4.5*cm, 0.8*cm, footer_y)
    pdf.line(width-0.8*cm, height-4.5*cm, width-0.8*cm, footer_y)
    
    # Security hologram simulation (decorative pattern)
    pdf.setStrokeColorRGB(*republic_gold)
    pdf.setLineWidth(0.5)
    for i in range(5):
        y_pos = height - 12*cm - i*0.3*cm
        pdf.line(width-10*cm, y_pos, width-8*cm, y_pos)
    
    # Main border
    pdf.setStrokeColorRGB(*border_color)
    pdf.setLineWidth(3)
    pdf.rect(0.3*cm, 0.3*cm, width-0.6*cm, height-0.6*cm, fill=0, stroke=1)
    
    # Inner decorative border
    pdf.setStrokeColorRGB(*republic_gold)
    pdf.setLineWidth(1)
    pdf.rect(0.5*cm, 0.5*cm, width-1*cm, height-1*cm, fill=0, stroke=1)
    
    pdf.save()
    buffer.seek(0)
    
    return buffer