# Chaddi Fun Bank - Virtual Banking System

## Overview

Chaddi Fun Bank is a comprehensive virtual banking platform built with Flask that simulates a complete financial ecosystem. The system allows users to manage accounts, perform transactions, trade stocks, purchase products, apply for loans, and interact with various financial instruments. It features both user and administrative interfaces, with encrypted data storage and email notifications for key activities.

The application uses a custom encrypted JSON database for data persistence and includes features like prepaid/credit cards, stock trading, loan management, ticket purchasing, voucher redemption, and AI-powered customer support.

## User Preferences

Preferred communication style: Simple, everyday language.

## System Architecture

### Frontend Architecture
- **Template Engine**: Jinja2 templates with Bootstrap 5 for responsive UI
- **Styling**: Custom space-themed CSS with futuristic design elements
- **JavaScript Libraries**: 
  - Canvas Confetti for animations
  - jsQR for QR code scanning
  - Chart.js (implied) for financial visualizations
- **Design Pattern**: Base template inheritance for consistent layout across all pages

### Backend Architecture
- **Framework**: Flask with Blueprint-based modular routing
- **Authentication**: Flask-Login for session management and user authentication
- **Password Security**: Werkzeug password hashing (PBKDF2)
- **Blueprints**:
  - `auth_bp`: User authentication (login, register, profile)
  - `admin_bp`: Administrative functions and dashboard
  - `banking_bp`: Core banking operations (deposit, withdraw, transfer, passbook)
  - `savings_bp`: Piggy banks and budgets
  - `stocks_bp`: Stock trading and portfolio management
  - `products_bp`: Marketplace for buying/selling products
  - `tickets_bp`: Event ticket purchasing
  - `vouchers_bp`: Voucher creation and redemption
  - `loans_bp`: Loan applications and management
  - `cards_bp`: Prepaid and credit card management
  - `salary_bp`: Automated salary processing
  - `chat_bp`: User-to-user messaging
  - `support_bp`: AI-powered customer support
  - `reports_bp`: User report submission and admin handling
  - `notices_bp`: System notifications
  - `gamification_bp`: User engagement features
  - `courses_bp`: Online course creation, enrollment, and learning platform
  - `payment_api_bp`: Merchant payment gateway API (token management, payment initiation, verification)

### Data Storage
- **Database**: Custom `SecureJSONDB` class
- **Encryption**: Fernet symmetric encryption (cryptography library)
- **Key Derivation**: PBKDF2HMAC with SHA256
- **Storage Location**: `data/db.json` (encrypted)
- **Collections**: Users, transactions, stocks, products, tickets, vouchers, loans, cards, messages, reports, notices, etc.

### Authentication & Authorization
- **User Authentication**: Email/password-based login
- **Session Management**: Flask session with secret key
- **Role-Based Access**: Admin flag on user model for privileged operations
- **Decorators**: `@login_required` and `@admin_required` for route protection
- **Account Security**: Account freezing capability, password reset tokens
- **Password Reset**: Secure token-based reset with 1-hour expiry and single-use enforcement

## Recent Changes (December 2025)

### Courses Learning Platform
- **New Models**:
  - `Course`: Course creation with free/paid options, creator tracking, thumbnail images
  - `CourseContent`: Multimedia support (YouTube videos, PDF documents, images)
  - `CourseEnrollment`: Track student enrollments with paid/free status
- **Features**:
  - Anyone can create courses with optional pricing in BRAD currency
  - Free courses: Direct enrollment
  - Paid courses: Purchase via BRAD balance with automatic deduction
  - Multimedia content support:
    - YouTube videos (embedded with allowfullscreen)
    - PDF documents (downloadable and displayable in browser)
    - Images (with full responsive sizing)
  - Student dashboard showing enrolled and created courses
  - Creator tools to manage course content and view enrollments
  - Email notifications for enrollments and purchases
  - Passbook integration for all purchase transactions
  - Shopping cart integration for paid courses
- **Navigation**: Added "Courses" and "My Learning" menu items to user navigation
- **Templates**:
  - `list.html`: Browse all available courses
  - `create.html`: Create new courses
  - `view.html`: View course details and access materials
  - `add_content.html`: Upload multimedia content
  - `my_courses.html`: Manage created and enrolled courses

## Previous Changes (November 2025)

### Password Reset Feature
- Added forgot password functionality with secure email-based reset
- PasswordResetToken model with cryptographically strong tokens (secrets.token_urlsafe)
- Tokens expire after 1 hour and can only be used once
- Email notifications sent for password reset requests and successful changes
- Templates: forgot_password.html, reset_password.html

### Bug Fixes
- Fixed send_transaction_email function call in models.py (incorrect parameter names)
- Fixed form input validation in auth routes to properly handle None values from forms
- Fixed password reset URL generation to work across environments (Replit, local, Pydroid 3)
  - Added ProxyFix middleware for reverse proxy header handling
  - Added get_base_url() helper that checks PUBLIC_BASE_URL, REPLIT_DEV_DOMAIN, or request.url_root

### Running on Different Platforms
- **Replit**: URLs automatically use REPLIT_DEV_DOMAIN
- **Local Development**: URLs use request.url_root (typically http://127.0.0.1:5000)
- **Pydroid 3**: Set PUBLIC_BASE_URL environment variable to your device's IP address (e.g., http://192.168.1.100:5000)

### External Dependencies

#### Email Service
- **Provider**: Gmail SMTP (smtp.gmail.com:587)
- **Configuration**: Stored in `data/email_config.json`
- **Credentials**: Gmail app password authentication
- **Features**:
  - Transaction notifications
  - Welcome emails
  - Password reset emails
  - Stock trade confirmations
  - Ticket purchase confirmations
  - Product order notifications
  - Loan status updates
  - Report reply notifications
- **Retry Logic**: Exponential backoff with 3 max retries

#### AI Integration
- **Provider**: OpenAI GPT models
- **API Key**: Environment variable `OPENAI_API_KEY`
- **Usage**: Customer support chatbot (`utils/ai_support.py`)
- **Fallback**: Keyword-based static responses when API unavailable
- **Error Handling**: Graceful degradation with retry logic

#### PDF Generation
- **Library**: ReportLab
- **Use Cases**:
  - Account passbooks with transaction history
  - National ID cards (Republic of Lania)
  - Stock trading reports
  - Financial statements
- **Features**: Futuristic theming, QR codes, charts, custom backgrounds

#### QR Code Generation
- **Library**: qrcode + PIL
- **Applications**:
  - Payment QR codes for transfers
  - ID card verification
  - Ticket verification codes
- **Format**: Base64-encoded PNG for HTML embedding

#### Time Management
- **Timezone**: UTC to IST (Asia/Kolkata) conversion
- **Library**: pytz
- **Usage**: Display all timestamps in Indian Standard Time

#### Background Processing
- **Stock Price Updater**: `price_updater.py` - Updates stock prices every 30 seconds with ±5% random variation
- **Salary Processor**: `salary_processor.py` - Automated salary payments every 12 hours for eligible users
- **Threading**: Daemon threads for non-blocking background tasks

### Key Design Decisions

1. **Encrypted JSON Database**: Chosen over traditional SQL for simplicity and portability, with Fernet encryption providing security for sensitive financial data
2. **Blueprint Architecture**: Modular routing structure allows independent development and maintenance of features
3. **Virtual Currency (BRAD)**: Custom currency system avoids real money handling and regulatory complexity
4. **Email-Based Notifications**: Enhances user engagement and provides transaction audit trail
5. **AI Support Integration**: Optional OpenAI integration with keyword-based fallback ensures support functionality regardless of API availability
6. **Background Workers**: Separate processes for stock price updates and salary processing maintain real-time feel without blocking main application
7. **QR Code Payments**: Modern payment method improving user experience for transfers
8. **Gamification Elements**: User levels, daily challenges, and achievements increase engagement
9. **Multi-Card System**: Both prepaid and credit cards provide flexibility in payment methods
10. **Loan Management**: Day-based and month-based loan terms with automatic interest calculation