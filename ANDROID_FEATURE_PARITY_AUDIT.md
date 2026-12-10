# Android Feature Parity Audit

Reference implementation: `System-1/` (Flask web app) and `features.md`.
Android client: `android/` (Kotlin, Jetpack Compose, `/api/v1`).

Status legend: **Done** = native screen + real backend API; **Partial** = some flow
exists but not every web workflow; **Missing** = no Android equivalent;
**N/A** = feature is not present in the web backend, so there is nothing to port.

## 1. Access, authentication and account

| ID | Web feature | Web location | Android location | API | Status |
|----|-------------|--------------|------------------|-----|--------|
| APP-1/2 | Startup and LAN access | `run.py` | Server setup screen | `/api/v1/health` | Done |
| APP-3 | Health | `/health` | `ServerSetupScreen` | `/api/v1/health` | Done |
| APP-4 | Persistent session | Flask-Login | `PersistentCookieJar` | cookie session | Done |
| AUTH-1 | Register | `routes/auth.py` | `RegisterScreen` | `/api/v1/auth/register` | Done |
| AUTH-2 | Login | `routes/auth.py` | `LoginScreen` | `/api/v1/auth/login` | Done |
| AUTH-3 | Logout | `routes/auth.py` | `MoreScreen` | `/api/v1/auth/logout` | Done |
| AUTH-4 | Profile + photo | `/auth/profile` | `ProfileScreen` | `/api/v1/auth/profile`, `/api/v1/auth/photo` | Done: text fields and photo picker upload |
| AUTH-5 | Change password | `/auth/profile` | `ProfileScreen` | `/api/v1/auth/change-password` | Done |
| AUTH-6/7 | Forgot/reset password | `/auth/forgot-password` | `LoginScreen`/`RegisterScreen` | `/api/v1/auth/forgot-password`, `/auth/reset-password` | Partial: reset token screen still missing |
| AUTH-8 | Frozen accounts | all financial routes | server-enforced | `/api/v1/*` | Done |
| AUTH-9/10 | CSRF, rate limits | forms/API | `ApiClient` | CSRF header | Done |
| DASH-1 | Dashboard | `/dashboard` | `DashboardScreen` | `/api/v1/dashboard` | Done |
| DASH-2 | Notices | `/notices` | `NoticesScreen` | `/api/v1/notices` | Done |
| DASH-3 | Support reports | `/reports` | none | `/api/v1/reports` | Missing |
| DASH-4 | AI support chat | `/support/` | none | none | Missing (web AI only) |
| DASH-5 | Leaderboard | `/social/leaderboard` | none | `/api/v1/leaderboard` | Missing screen |
| DASH-6 | Customer chat | `/chat/` | `ConversationsScreen`/`ChatScreen` | `/api/v1/messages/*` | Partial: no live refresh/read receipts |
| DASH-7 | Admin notice | `/admin/send_notice` | `AdminScreen` | `/api/v1/admin/users/{id}/notice` | Done |

## 2. Banking and payments

| ID | Web feature | Android location | API | Status |
|----|-------------|------------------|-----|--------|
| BANK-1/8/9 | Balance, passbook, PDF | `AccountsScreen`/`ActivityScreen` | `/dashboard`, `/passbook`, `/passbook/pdf` | Done |
| BANK-2/3 | Deposit/withdraw | Admin deposit/withdraw only | `/admin/users/{id}/deposit|withdraw` | Partial: customer self-service deposit/withdraw not in web |
| BANK-4/5 | Transfers username/account | `PaymentsScreen` | `/api/v1/transfers` | Done |
| BANK-6 | QR transfer | `PaymentsScreen`/`QrScannerScreen` | `/transfers/resolve-qr`, `/transfers` | Done |
| BANK-7 | Receipt | none | `/transfers/receipt/{id}` | Missing |
| BANK-10/11 | Atomicity/frozen checks | server | ledger | Done |
| BANK-12 | Notification polling | none | `/api/v1/notifications/poll` | Missing |
| PAY-1/2/3/4 | Universal QR pay, balance/card source | `PaymentsScreen`, `QrScannerScreen` | `/payments/resolve-qr`, `/payments/qr`, `/cards/resolve-source` | Done: CFB, card and UPI QR payloads resolve through the same flow |
| CARD-1..23 | Card management | `CardsScreens`/`CardDetailScreen` | `/cards/*` | Partial: request/approve admin, card QR PNG, replacement missing |
| API-1..18 | Developer payment API | `DeveloperScreen`, `PaymentApiScreen` | `/developer/tokens`, `/developer/overview`, `/developer/payments`, `/developer/payment-requests/*`, `/api/pay/refund` | Done: hashed keys, overview, webhooks, create/verify/pay/cancel/refund, guest and UPI links |
| MOV-1..7 | Movies/ticketing | `MoviesScreen` | `/api/v1/movies/*` | Done: showtimes, seat map, snacks, booking and cancellation |
| AUTO-1..4 | Autopay | `CatalogScreen("autopay")` | `/autopay` | Partial: create schedule/admin console missing |

## 3. Cards, identity and documents

| ID | Feature | Status |
|----|---------|--------|
| CARD-21 | Owner card number/PIN display | Partial: detail screen displays what API returns |
| CARD-22/23 | Any-card payment/refund | Partial: card transfer exists; archive refund is admin-only |
| ADMIN-11 | ID card PDF generation | Done: `IdentityScreen` and `/identity/card.pdf` |
| PDFs | Passbook/card/identity PDFs | Done for passbook, card and identity; movie/ticket/payroll PDFs remain web-only |

## 4. Stocks, marketplace, tickets, vouchers, loans, savings, courses

| ID | Web feature | Android | API | Status |
|----|-------------|---------|-----|--------|
| STOCK-1..12 | Full stock market | `StocksScreen` | `/api/v1/stocks/*` | Done: market, portfolio, company creation, buy/sell/list/order cancel |
| SHOP-1..9 | Marketplace | `CatalogScreen("products")`, `CartScreen` | `/products`, `/cart/*`, `/orders` | Partial: cart/checkout/orders added; seller product management still web-only |
| TICKET-1..5 | Tickets | `CatalogScreen("tickets")` | `/tickets`, buy | Partial: ticket PDF/validation missing |
| VOUCHER-1..5 | Vouchers | `CatalogScreen("vouchers")` | `/vouchers/*` | Partial: admin creation/list missing |
| LOAN-1..7 | Loans | `CatalogScreen("loans")` | `/loans/*` | Partial: details/schedule and admin types missing |
| SAVE-1..7 | Savings/tools | `CatalogScreen("savings")` | piggy banks | Partial: budget, expense tracker, goal tools missing |
| COURSE-1..7 | Courses | `CoursesScreen` | `/api/v1/courses/*` | Done: list, create, free enroll, paid checkout, content links |

## 5. Employment, payroll, games

| ID | Feature | Status |
|----|---------|--------|
| HR-1..5 | Jobs, applications, contracts, payroll | Done: `EmploymentScreen` and `/api/v1/employment/*`; admin payroll processing available |
| GAME-1..24 | Games | Done for server-authoritative betting games, daily spin, trivia, skill rewards, per-round history, profile stats, leaderboards and capped score submission; stateful Tycoon/Empire remain partial |
| MOV-1..7 | Movies | Done: showtimes, seat map, snacks, booking and cancellation |
| ADMIN-1..13 | Admin console | Partial: existing console plus `AdminPlatformScreen` cards, identity, bulk accounts, payroll and stocks; reports, diagnostics and email remain web-only |
| DASH-4 | AI support | Missing (requires OPENAI_API_KEY; not a native backend endpoint) |

## 6. Requested generic capabilities not present in the web backend

These cannot be honestly implemented against this backend without inventing a new
product, so they are marked **N/A**:

- WebRTC voice/video calls and call signaling.
- Beneficiary management.
- Group messaging, typing indicators, presence (web chat is a simple message store).
- Push notifications (no FCM/APNs backend; Android uses in-app/polling).
- Physical card replacement and card stock management beyond the existing admin routes.

## 7. Implementation update (this release)

Implemented and verified:

- `/api/v1` endpoints for stocks, courses, movies, games, employment, cart/orders,
  merchant payment requests, card QR source resolution, identity cards, profile
  photo upload, admin cards, admin identity and bulk accounts.
- Android DTOs, `PlatformApi`, repository methods and native screens for stock
  market, courses, movies, games, jobs/payroll, cart, identity, payment API and
  admin operations.
- Server-authoritative bets, daily spin, trivia scoring and daily skill rewards.
- Profile photo picker and multipart upload.
- Backend tests in `System-1/tests/test_api_ext.py` covering financial atomicity,
  duplicate prevention, authorization, merchant payments, admin operations,
  bulk account creation and profile photo upload.
- Debug and release APK builds.

Still partial or web-only:

- Password reset token entry screen in Android.
- Live chat refresh/read receipts and push notifications.
- Seller product management, loan schedules, budget/expense tools, movie/ticket/
  payroll PDFs.
- Stateful Bank Tycoon/Business Empire full gameplay; server state save/load is
  available.
- Reports, diagnostics and email admin modules.
