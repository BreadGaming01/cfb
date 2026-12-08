from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch, cm, mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, PageBreak, Flowable
from reportlab.pdfgen import canvas
from reportlab.graphics.shapes import Drawing, Rect, Line, Circle, String, Wedge, PolyLine
from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.charts.linecharts import HorizontalLineChart
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.lib.colors import HexColor, Color
from PIL import Image as PILImage
from io import BytesIO
import os
import uuid
import qrcode
import random
import math
from datetime import datetime, timedelta
import logging

logger = logging.getLogger(__name__)

class FuturisticBackground(Flowable):
    """Create a flowable for a futuristic background with random tech elements"""
    
    def __init__(self, width, height):
        Flowable.__init__(self)
        # Make the background significantly smaller than the page to avoid overflow errors
        # Ensure we leave enough margin for all page templates (first and later pages)
        self.width = min(width - 50, 780)  # Constrain maximum width
        self.height = min(height - 50, 535) # Constrain maximum height
        
    def draw(self):
        # Main background rectangle
        self.canv.setFillColor(HexColor('#0A1028'))
        self.canv.rect(0, 0, self.width, self.height, fill=1)
        
        # Add some grid lines with smaller spacing
        self.canv.setStrokeColor(HexColor('#1d2a5a'))
        self.canv.setLineWidth(0.3)
        
        # Horizontal grid lines
        for y in range(0, int(self.height), 15):
            self.canv.line(0, y, self.width, y)
            
        # Vertical grid lines
        for x in range(0, int(self.width), 15):
            self.canv.line(x, 0, x, self.height)
        
        # Add diagonal grid lines for more futuristic look
        self.canv.setStrokeColor(HexColor('#2a3a6a'))
        self.canv.setLineWidth(0.2)
        
        # Diagonal grid lines (top-left to bottom-right)
        for i in range(-int(self.height), int(self.width), 60):
            self.canv.line(max(0, i), 0, min(i + self.height, self.width), min(self.height, self.height + i))
        
        # Diagonal grid lines (top-right to bottom-left)
        for i in range(0, int(self.width + self.height), 60):
            self.canv.line(min(i, self.width), 0, max(0, i - self.height), min(i, self.height))
        
        # Add some random "tech" elements
        for _ in range(30):  # Increased number of elements
            x = random.randint(0, int(self.width))
            y = random.randint(0, int(self.height))
            size = random.randint(5, 18)  # Larger max size
            opacity = random.uniform(0.2, 0.7)  # Higher max opacity
            
            shape_type = random.choice(['circle', 'square', 'hex', 'triangle', 'data'])
            
            if shape_type == 'circle':
                # Create a semi-transparent color (using Color instead of HexColor with alpha)
                r, g, b = colors.HexColor('#4a90e2').rgb()
                self.canv.setFillColor(Color(r, g, b, opacity))
                self.canv.circle(x, y, size, fill=1)
            elif shape_type == 'square':
                r, g, b = colors.HexColor('#50c878').rgb()
                self.canv.setFillColor(Color(r, g, b, opacity))
                self.canv.rect(x-size/2, y-size/2, size, size, fill=1)
            elif shape_type == 'triangle':
                r, g, b = colors.HexColor('#ff6f00').rgb()
                self.canv.setFillColor(Color(r, g, b, opacity))
                points = []
                for i in range(3):
                    angle = i * 2*math.pi / 3 + math.pi/6
                    px = x + size * math.cos(angle)
                    py = y + size * math.sin(angle)
                    points.append((px, py))
                
                # Draw triangle using polygon method instead of path
                self.canv.setFillColor(Color(r, g, b, opacity))
                p = self.canv.beginPath()
                p.moveTo(points[0][0], points[0][1])
                p.lineTo(points[1][0], points[1][1])
                p.lineTo(points[2][0], points[2][1])
                p.close()
                self.canv.drawPath(p, stroke=0, fill=1)
            elif shape_type == 'hex':
                r, g, b = colors.HexColor('#d64161').rgb()
                self.canv.setFillColor(Color(r, g, b, opacity))
                points = []
                for i in range(6):
                    angle = i * math.pi / 3
                    px = x + size * math.cos(angle)
                    py = y + size * math.sin(angle)
                    points.append((px, py))
                
                # Draw a hex using polygon path method
                p = self.canv.beginPath()
                p.moveTo(points[0][0], points[0][1])
                for px, py in points[1:]:
                    p.lineTo(px, py)
                p.close()
                self.canv.drawPath(p, stroke=0, fill=1)
            else:  # data clusters
                r, g, b = colors.HexColor('#ffffff').rgb()
                self.canv.setFillColor(Color(r, g, b, opacity))
                for i in range(random.randint(3, 8)):
                    offset_x = random.randint(-10, 10)
                    offset_y = random.randint(-10, 10)
                    self.canv.setFont("Courier", random.randint(6, 10))
                    digit = random.choice(['0', '1', '▣', '▢', '▤', '▥', '▦', '▧', '▨', '▩'])
                    self.canv.drawString(x + offset_x, y + offset_y, digit)
                
        # Add some random data streams (binary lines)
        for _ in range(8):  # More data streams
            x = random.randint(50, int(self.width)-150)
            y = random.randint(50, int(self.height)-50)
            
            # Choose a random data type
            data_type = random.choice(['binary', 'hex', 'symbols'])
            
            # Create semi-transparent color
            color_choice = random.choice(['#ffffff', '#4a90e2', '#50c878', '#ffab40'])
            r, g, b = colors.HexColor(color_choice).rgb()
            self.canv.setFillColor(Color(r, g, b, 0.5 + random.random()*0.3))
            
            self.canv.setFont("Courier", 8)
            if data_type == 'binary':
                for i in range(15):  # Longer data streams
                    digit = random.choice(['0', '1'])
                    self.canv.drawString(x + i*8, y, digit)
            elif data_type == 'hex':
                for i in range(8): 
                    digit = random.choice(['0','1','2','3','4','5','6','7','8','9','A','B','C','D','E','F'])
                    self.canv.drawString(x + i*9, y, digit)
            else:  # symbols
                for i in range(10):
                    symbol = random.choice(['⟁', '⟂', '⟃', '⟄', '⟇', '⟈', '⟉', '⟊', '⟐', '⟑'])
                    self.canv.drawString(x + i*9, y, symbol)

class HolographicHeader(Flowable):
    """Create a flowable for a holographic header display"""
    
    def __init__(self, title, width):
        Flowable.__init__(self)
        self.title = title
        self.width = width
        self.height = 60
        
    def draw(self):
        # Base rectangle
        self.canv.setFillColor(HexColor('#0e1845'))
        self.canv.roundRect(0, 0, self.width, self.height, 8, fill=1)
        
        # Add diagonal holographic pattern
        self.canv.setStrokeColor(HexColor('#4a90e2'))
        self.canv.setLineWidth(0.3)
        for i in range(0, int(self.width), 5):
            self.canv.line(i, 0, i+30, self.height)
        
        # Highlight line
        self.canv.setStrokeColor(HexColor('#4a90e2'))
        self.canv.setLineWidth(2)
        self.canv.line(10, 10, self.width-10, 10)
        
        # Title
        self.canv.setFont("Helvetica-Bold", 24)
        self.canv.setFillColor(HexColor('#ffffff'))
        self.canv.drawCentredString(self.width/2, self.height/2, self.title)
        
        # Add glowing effect with circles
        r1, g1, b1 = colors.HexColor('#4a90e2').rgb()
        self.canv.setFillColor(Color(r1, g1, b1, 0.3))
        self.canv.circle(self.width-20, self.height-20, 15, fill=1)
        
        r2, g2, b2 = colors.HexColor('#50c878').rgb()
        self.canv.setFillColor(Color(r2, g2, b2, 0.3))
        self.canv.circle(20, 20, 15, fill=1)

class BankStamp(Flowable):
    """Create a futuristic bank stamp with holographic elements"""
    
    def __init__(self, width=120, height=120, text="VERIFIED"):
        Flowable.__init__(self)
        self.width = width
        self.height = height
        self.text = text
        self.stamp_id = uuid.uuid4().hex[:8].upper()
        
    def draw(self):
        # Create a circular stamp
        center_x = self.width / 2
        center_y = self.height / 2
        outer_radius = min(center_x, center_y) - 5
        inner_radius = outer_radius * 0.85
        
        # Draw a semi-transparent circular background
        r, g, b = colors.HexColor('#101530').rgb()
        self.canv.setFillColor(Color(r, g, b, 0.6))
        self.canv.circle(center_x, center_y, outer_radius, fill=1)
        
        # Draw the outer circle
        self.canv.setStrokeColor(HexColor('#4a90e2'))
        self.canv.setFillColor(HexColor('#4a90e2'))
        self.canv.setLineWidth(2)
        self.canv.circle(center_x, center_y, outer_radius, stroke=1)
        
        # Draw inner decorative circle
        r, g, b = colors.HexColor('#50c878').rgb()
        self.canv.setStrokeColor(Color(r, g, b, 0.7))
        self.canv.setFillColor(Color(r, g, b, 0.1))
        self.canv.setLineWidth(1)
        self.canv.circle(center_x, center_y, inner_radius, stroke=1, fill=1)
        
        # Add text around the outer circle
        self.canv.saveState()
        
        # Top text - "CHADDI FUN BANK"
        self.canv.setFont("Helvetica-Bold", 10)
        self.canv.setFillColor(HexColor('#ffffff'))
        self.canv.drawCentredString(center_x, center_y + outer_radius - 12, "CHADDI FUN BANK")
        
        # Bottom text - "SECURE TRANSACTION"
        self.canv.drawCentredString(center_x, center_y - outer_radius + 12, "SECURE TRANSACTION")
        
        # Left text - date
        date_text = datetime.now().strftime("%Y-%m-%d")
        self.canv.drawString(center_x - outer_radius + 15, center_y, date_text)
        
        # Right text - unique ID
        self.canv.drawRightString(center_x + outer_radius - 15, center_y, self.stamp_id)
        
        # Center text - VERIFIED
        self.canv.setFont("Helvetica-Bold", 16)
        self.canv.setFillColor(HexColor('#50c878'))
        self.canv.drawCentredString(center_x, center_y, self.text)
        
        # Add small bank logo symbols in the center (simplified)
        self.canv.setLineWidth(1.5)
        self.canv.setStrokeColor(HexColor('#ffffff'))
        
        # Small decorative elements in the center
        for i in range(6):
            angle = i * math.pi / 3
            inner_x = center_x + inner_radius * 0.5 * math.cos(angle)
            inner_y = center_y + inner_radius * 0.5 * math.sin(angle)
            outer_x = center_x + inner_radius * 0.7 * math.cos(angle)
            outer_y = center_y + inner_radius * 0.7 * math.sin(angle)
            self.canv.line(inner_x, inner_y, outer_x, outer_y)
        
        # Add holographic effect (concentric circles with varying opacity)
        for i in range(3):
            radius_scale = 0.3 + (0.2 * i)
            r, g, b = colors.HexColor('#4a90e2').rgb()
            self.canv.setStrokeColor(Color(r, g, b, 0.3 - (0.1 * i)))
            self.canv.setLineWidth(0.5)
            self.canv.circle(center_x, center_y, inner_radius * radius_scale, stroke=1, fill=0)
        
        self.canv.restoreState()

class TransactionBarcode(Flowable):
    """Create a mock barcode/technical marker for each transaction"""
    
    def __init__(self, transaction_id, width=100, height=15):
        Flowable.__init__(self)
        self.transaction_id = transaction_id
        self.width = width
        self.height = height
        
    def draw(self):
        # Generate a deterministic pattern based on transaction ID
        seed = sum(ord(c) for c in str(self.transaction_id))
        random.seed(seed)
        
        # Background
        self.canv.setFillColor(HexColor('#f0f0f0'))
        self.canv.rect(0, 0, self.width, self.height, fill=1)
        
        # Draw "barcode" lines
        self.canv.setFillColor(HexColor('#000000'))
        for i in range(20):
            if random.random() > 0.3:  # 70% chance to draw a line
                x = i * (self.width / 20)
                w = random.randint(1, 3)
                h = random.randint(int(self.height * 0.6), int(self.height))
                self.canv.rect(x, 0, w, h, fill=1)
                
        # Add transaction ID text
        self.canv.setFont("Courier", 6)
        self.canv.setFillColor(HexColor('#555555'))
        short_id = str(self.transaction_id)[:8]
        self.canv.drawRightString(self.width-2, 5, short_id)

def generate_qr_code(data, size=80):
    """Generate a QR code image for the given data"""
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(data)
    qr.make(fit=True)
    
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    
    return buffer

def calculate_category_totals(transactions):
    """Calculate totals by category for charts"""
    # Income and expense categories
    income_categories = {}
    expense_categories = {}
    
    # Transaction amounts by date for timeline
    timeline_data = {}
    
    # Process transactions
    for trans in transactions:
        # Skip transactions without amount or category
        if 'amount' not in trans or 'category' not in trans:
            continue
            
        amount = trans.get('amount', 0)
        category = trans.get('category', 'Other').title()
        date = datetime.fromisoformat(trans['timestamp']).strftime('%Y-%m-%d')
        
        # Add to category totals
        if amount > 0:
            if category in income_categories:
                income_categories[category] += amount
            else:
                income_categories[category] = amount
        else:
            if category in expense_categories:
                expense_categories[category] += abs(amount)
            else:
                expense_categories[category] = abs(amount)
                
        # Add to timeline data
        if date in timeline_data:
            timeline_data[date] += amount
        else:
            timeline_data[date] = amount
    
    # Sort timeline data by date
    sorted_timeline = sorted(timeline_data.items(), key=lambda x: x[0])
    dates = [item[0] for item in sorted_timeline]
    amounts = [item[1] for item in sorted_timeline]
    
    return {
        'income': income_categories,
        'expense': expense_categories,
        'timeline_dates': dates,
        'timeline_amounts': amounts
    }

def create_category_pie_chart(categories, title, width=250, height=150):
    """Create a pie chart for the given categories"""
    drawing = Drawing(width, height)
    
    # Create the pie chart
    pie = Pie()
    pie.x = 125
    pie.y = 65
    pie.width = 100
    pie.height = 100
    pie.data = list(categories.values())
    pie.labels = list(categories.keys())
    
    # Set colors
    pie.slices.strokeWidth = 0.5
    
    # Assign different colors to each slice
    color_set = [
        HexColor('#4a90e2'), HexColor('#50c878'), HexColor('#d64161'),
        HexColor('#ffab40'), HexColor('#4a148c'), HexColor('#004d40'),
        HexColor('#ff6f00'), HexColor('#1a237e'), HexColor('#bf360c'),
    ]
    
    for i, _ in enumerate(categories):
        pie.slices[i].fillColor = color_set[i % len(color_set)]
    
    drawing.add(pie)
    
    # Add title
    drawing.add(String(width/2, height-20, title, 
                      fontSize=12, fillColor=colors.white,
                      textAnchor='middle'))
    
    return drawing

def create_transaction_timeline(dates, amounts, width=400, height=200):
    """Create a timeline chart of transactions"""
    drawing = Drawing(width, height)
    
    # Create the chart
    chart = HorizontalLineChart()
    chart.x = 50
    chart.y = 50
    chart.width = width - 100
    chart.height = height - 80
    
    # Add data
    chart.data = [amounts]
    
    # X-axis labels
    chart.categoryAxis.categoryNames = dates
    chart.categoryAxis.labels.boxAnchor = 'ne'
    chart.categoryAxis.labels.angle = 30
    chart.categoryAxis.labels.fontName = 'Helvetica'
    chart.categoryAxis.labels.fontSize = 8
    
    # Style
    chart.lineLabels.fontName = 'Helvetica'
    chart.lineLabels.fontSize = 8
    chart.lines[0].strokeColor = HexColor('#4a90e2')
    chart.lines[0].strokeWidth = 2
    
    drawing.add(chart)
    
    # Add title
    drawing.add(String(width/2, height-20, "Transaction Timeline", 
                      fontSize=12, fillColor=colors.white,
                      textAnchor='middle'))
    
    return drawing

def generate_transaction_detail_block(transaction, index):
    """Create a detailed visualization for a transaction"""
    # Create a drawing canvas
    width, height = 500, 100
    drawing = Drawing(width, height)
    
    # Background for the transaction block
    if transaction.get('amount', 0) > 0:
        bg_color = HexColor('#022c0d')  # Dark green for income
        accent_color = HexColor('#50c878')
    else:
        bg_color = HexColor('#2c0202')  # Dark red for expense
        accent_color = HexColor('#d64161')
    
    # Main background rectangle
    rect = Rect(0, 0, width, height, fillColor=bg_color)
    drawing.add(rect)
    
    # Add accent border on left
    border = Rect(0, 0, 10, height, fillColor=accent_color)
    drawing.add(border)
    
    # Add transaction details
    date = datetime.fromisoformat(transaction['timestamp']).strftime('%Y-%m-%d %H:%M')
    category = transaction.get('category', 'Other').title()
    amount = transaction.get('amount', 0)
    description = transaction.get('description', 'No description')
    balance = transaction.get('balance', 0)
    
    # Transaction index number
    drawing.add(String(20, height-20, f"#{index}", fontSize=12, 
                       fillColor=colors.white))
    
    # Date & time
    drawing.add(String(80, height-20, date, fontSize=10, 
                       fillColor=colors.lightgrey))
    
    # Category with icon placeholder
    category_text = f"Category: {category}"
    drawing.add(String(20, height-40, category_text, fontSize=11, 
                      fillColor=colors.white))
    
    # Description
    desc_text = f"Description: {description}"
    drawing.add(String(20, height-60, desc_text, fontSize=10, 
                      fillColor=colors.lightgrey))
    
    # Amount (positive green, negative red)
    amount_text = f"Amount: {amount:.2f} BRAD"
    amount_color = colors.forestgreen if amount > 0 else colors.firebrick
    drawing.add(String(20, height-80, amount_text, fontSize=12, 
                      fillColor=amount_color))
    
    # Balance
    balance_text = f"Balance: {balance:.2f} BRAD"
    drawing.add(String(250, height-80, balance_text, fontSize=10, 
                      fillColor=colors.lightgrey))
    
    # Add decorative elements - circles on corners
    circle_size = 4
    for x, y in [(width-circle_size, height-circle_size), 
                 (width-circle_size, circle_size)]:
        drawing.add(Circle(x, y, circle_size, fillColor=accent_color))
    
    # Add a fake holographic security element
    security_text = f"SEC-{index:04d}-{abs(hash(description) % (10**6)):06d}"
    r, g, b = colors.HexColor('#4a90e2').rgb()
    drawing.add(String(width-120, height-20, security_text, fontSize=8, 
                      fillColor=Color(r, g, b, 0.7)))
    
    return drawing

def generate_passbook_pdf(user, transactions, output_path):
    """Generate a futuristic PDF passbook for the user with all transactions"""
    try:
        # Use landscape mode for more space
        doc = SimpleDocTemplate(
            output_path,
            pagesize=landscape(A4),
            rightMargin=20,
            leftMargin=20,
            topMargin=20,
            bottomMargin=20
        )
        
        # Get page dimensions
        page_width, page_height = landscape(A4)
        
        # Prepare the story (content) for the PDF
        story = []
        styles = getSampleStyleSheet()
        
        # Add futuristic background to every page
        background = FuturisticBackground(page_width, page_height)
        story.append(background)
        
        # Add holographic header
        header = HolographicHeader(f"CHADDI FUN BANK - QUANTUM SECURE PASSBOOK", page_width-40)
        story.append(header)
        story.append(Spacer(1, 20))
        
        # Create a futuristic user profile section
        profile_data = [
            # Row 1 - Bank Info
            [
                Paragraph(f'<font color="white" size="14"><b>OFFICIAL DOCUMENT</b></font>', styles["Normal"]),
                Paragraph(f'<font color="white" size="14"><b>CHADDI FUN BANK</b></font>', styles["Normal"]),
                Paragraph(f'<font color="#4a90e2" size="12"><b>Generation Date:</b> {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</font>', styles["Normal"])
            ],
            
            # Row 2 - Customer Info
            [
                Paragraph(f'<font color="white" size="12"><b>Customer Name:</b> {user.username}</font>', styles["Normal"]),
                Paragraph(f'<font color="white" size="12"><b>Account #:</b> {user.account_number}</font>', styles["Normal"]),
                Paragraph(f'<font color="white" size="12"><b>CIF #:</b> {user.cif_number}</font>', styles["Normal"])
            ],
            
            # Row 3 - Additional Info
            [
                Paragraph(f'<font color="white" size="10"><b>Email:</b> {user.email}</font>', styles["Normal"]),
                Paragraph(f'<font color="white" size="10"><b>IFSC:</b> {user.ifsc_code}</font>', styles["Normal"]),
                Paragraph(f'<font color="#50c878" size="14"><b>Balance:</b> {user.balance:.2f} BRAD</font>', styles["Normal"])
            ]
        ]
        
        # Create a table with styled rows
        profile_table = Table(profile_data, colWidths=[page_width/3 - 20] * 3)
        profile_table.setStyle(TableStyle([
            # Styling for all cells
            ('BACKGROUND', (0, 0), (-1, -1), HexColor('#1d2951')),
            ('BOX', (0, 0), (-1, -1), 1, colors.white),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, HexColor('#4a90e2')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('PADDING', (0, 0), (-1, -1), 10),
            
            # Special styling for first row
            ('BACKGROUND', (0, 0), (-1, 0), HexColor('#0e1845')),
            ('SPAN', (0, 0), (0, 0)),  # Make "OFFICIAL DOCUMENT" cell stand out
        ]))
        
        story.append(profile_table)
        story.append(Spacer(1, 20))
        
        # Try to generate user QR code for their account details
        qr_data = f"ACCOUNT:{user.account_number}\nNAME:{user.username}\nBALANCE:{user.balance:.2f}"
        try:
            qr_buffer = generate_qr_code(qr_data)
            qr_img = Image(qr_buffer, width=1.5*inch, height=1.5*inch)
            
            # Add user profile photo if available, otherwise use QR code
            if user.profile_photo and os.path.exists(user.profile_photo):
                try:
                    # Create a table with profile photo and QR Code side by side
                    profile_img = Image(user.profile_photo, width=1.5*inch, height=1.5*inch)
                    
                    user_images = [
                        [profile_img, qr_img],
                        [Paragraph(f'<font color="white" size="8"><b>IDENTITY VERIFIED</b></font>', styles["Normal"]),
                         Paragraph(f'<font color="white" size="8"><b>ACCOUNT QR CODE</b></font>', styles["Normal"])]
                    ]
                    
                    image_table = Table(user_images, colWidths=[1.7*inch, 1.7*inch])
                    image_table.setStyle(TableStyle([
                        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                        ('BACKGROUND', (0, 1), (-1, 1), HexColor('#1d2951')),
                        ('BOX', (0, 0), (-1, -1), 1, colors.white),
                    ]))
                    
                    # Create a more complex table with stamp, profile photo, and QR code
                    bank_stamp = BankStamp(width=120, height=120, text="VERIFIED")
                    
                    # Create a 2x2 table with stamp, profile photo, and QR code
                    user_images = [
                        [profile_img, qr_img],
                        [bank_stamp, Paragraph(f'<font color="#50c878" size="10"><b>QUANTUM VERIFIED ACCOUNT</b></font><br/><font color="white" size="8">Authentication Hash: {uuid.uuid4().hex[:16].upper()}</font>', styles["Normal"])]
                    ]
                    
                    image_table = Table(user_images, colWidths=[1.7*inch, 1.7*inch], rowHeights=[1.7*inch, 1.7*inch])
                    image_table.setStyle(TableStyle([
                        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                        ('BACKGROUND', (1, 1), (1, 1), HexColor('#1d2951')),
                        ('BOX', (0, 0), (-1, -1), 1, colors.white),
                    ]))
                    
                    story.append(image_table)
                except Exception as e:
                    logger.error(f"Error adding profile photo: {e}")
                    # If profile photo fails, create a simpler layout with QR and stamp
                    stamp_table = Table([[qr_img], [BankStamp(width=120, height=120)]], 
                                        colWidths=[1.7*inch], rowHeights=[1.7*inch, 1.7*inch])
                    stamp_table.setStyle(TableStyle([
                        ('ALIGN', (0, 0), (0, 1), 'CENTER'),
                        ('VALIGN', (0, 0), (0, 1), 'MIDDLE'),
                    ]))
                    story.append(stamp_table)
            else:
                # Create a side-by-side layout with QR code and bank stamp
                stamp_table = Table([[qr_img, BankStamp(width=120, height=120)]], 
                                    colWidths=[1.7*inch, 1.7*inch])
                stamp_table.setStyle(TableStyle([
                    ('ALIGN', (0, 0), (1, 0), 'CENTER'),
                    ('VALIGN', (0, 0), (1, 0), 'MIDDLE'),
                ]))
                story.append(stamp_table)
        except Exception as e:
            logger.error(f"Error generating QR code: {e}")
            # Even if QR fails, add the stamp
            story.append(BankStamp(width=150, height=150, text="OFFICIAL"))
        
        story.append(Spacer(1, 10))
        
        # Add holographic security message
        security_text = f"""
        <para align=center>
        <font color="#4a90e2" size="8">
        HOLOGRAPHIC SECURITY VERIFICATION • QUANTUM ENCRYPTED • DOCUMENT ID: {uuid.uuid4().hex[:16].upper()}
        </font>
        </para>
        """
        story.append(Paragraph(security_text, styles["Normal"]))
        story.append(Spacer(1, 30))
        
        # TRANSACTION ANALYSIS SECTION
        
        # Calculate transaction statistics
        analysis_data = calculate_category_totals(transactions)
        
        # Add charts heading
        story.append(HolographicHeader("FINANCIAL ANALYTICS", page_width-40))
        story.append(Spacer(1, 20))
        
        # Create income and expense pie charts if we have categories
        charts = []
        
        if analysis_data['income']:
            income_chart = create_category_pie_chart(
                analysis_data['income'], 
                "Income Categories"
            )
            charts.append(income_chart)
        
        if analysis_data['expense']:
            expense_chart = create_category_pie_chart(
                analysis_data['expense'], 
                "Expense Categories"
            )
            charts.append(expense_chart)
        
        # Add timeline chart if we have enough data points
        if len(analysis_data['timeline_dates']) > 1:
            timeline = create_transaction_timeline(
                analysis_data['timeline_dates'],
                analysis_data['timeline_amounts']
            )
            charts.append(timeline)
        
        # Create a table to hold the charts
        if charts:
            # Format charts in a table with maximum 2 charts per row
            chart_rows = []
            row = []
            
            for i, chart in enumerate(charts):
                row.append(chart)
                if len(row) == 2 or i == len(charts) - 1:
                    # Pad row if needed
                    while len(row) < 2:
                        row.append(Paragraph("", styles["Normal"]))
                    chart_rows.append(row)
                    row = []
            
            # Create the chart table
            chart_table = Table(chart_rows, colWidths=[page_width/2 - 30] * 2)
            # Create semi-transparent color for the background
            r, g, b = colors.HexColor('#1d2951').rgb()
            semi_transparent_color = Color(r, g, b, 0.7)
            
            chart_table.setStyle(TableStyle([
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('BACKGROUND', (0, 0), (-1, -1), semi_transparent_color),
                ('BOX', (0, 0), (-1, -1), 1, colors.white),
                ('PADDING', (0, 0), (-1, -1), 10),
            ]))
            
            story.append(chart_table)
            story.append(Spacer(1, 20))
        
        # Start a new page for detailed transactions
        story.append(PageBreak())
        # Create a new background instance for this page to avoid size issues
        new_background = FuturisticBackground(page_width, page_height)
        story.append(new_background)  # Add background to the new page
        
        # Add detailed transaction headings
        story.append(HolographicHeader("QUANTUM-SECURED TRANSACTION RECORD", page_width-40))
        story.append(Spacer(1, 10))
        
        # Add transaction warning
        warning_text = f"""
        <para align=center>
        <font color="#ffab40" size="10">
        ⚠️ TAMPERING WITH THIS DOCUMENT IS A CRIMINAL OFFENSE • BLOCKCHAIN VERIFIED • NEURAL CRYPTOGRAPHY PROTECTED
        </font>
        </para>
        """
        story.append(Paragraph(warning_text, styles["Normal"]))
        story.append(Spacer(1, 20))
        
        # Add detailed individual transaction blocks with futuristic styling
        for i, trans in enumerate(transactions[:30], 1):  # Limit to 30 most recent transactions
            transaction_block = generate_transaction_detail_block(trans, i)
            story.append(transaction_block)
            story.append(Spacer(1, 10))
            
            # Add a barcode-like element after each transaction
            barcode = TransactionBarcode(trans.get('id', i))
            story.append(barcode)
            story.append(Spacer(1, 20))
            
            # Add page break after every 4 transactions except the last page
            if i % 4 == 0 and i < len(transactions[:30]):
                story.append(PageBreak())
                # Create a new background instance for this page to avoid size issues
                next_background = FuturisticBackground(page_width, page_height)
                story.append(next_background)  # Add background to the new page
                story.append(HolographicHeader("TRANSACTION RECORD (CONTINUED)", page_width-40))
                story.append(Spacer(1, 20))
        
        # Add final security footer on the last page
        footer_text = f"""
        <para align=center>
        <font color="#4a90e2" size="8">
        THIS DOCUMENT CONTAINS ADVANCED SECURITY FEATURES • VALID ONLY WITH DIGITAL VERIFICATION
        <br/><br/>
        CHADDI FUN BANK • UNIVERSAL BANKING LICENSE UBL-{random.randint(1000,9999)}-{random.randint(1000,9999)}
        <br/><br/>
        DOCUMENT END • CERTIFIED {datetime.now().strftime("%Y-%m-%d %H:%M:%S")} • HMAC: {uuid.uuid4().hex.upper()}
        </font>
        </para>
        """
        story.append(Spacer(1, 20))
        story.append(Paragraph(footer_text, styles["Normal"]))
        
        # Build the PDF with all the content
        doc.build(story)
        logger.info(f"Successfully generated futuristic PDF passbook for user {user.username}")
        return True
    except Exception as e:
        logger.error(f"Error generating futuristic PDF passbook: {e}")
        raise