# Chaddi Fun Bank — Complete Feature Inventory

This file is the canonical list of application features. Every item below is implemented
by a route, model, template, or background service and is covered by the verification
strategy described at the end.

## 1. Application lifecycle and access

| ID | Feature | Implementation |
|----|---------|----------------|
| APP-1 | Single-command startup | `run.py` checks dependencies, initializes the app, prints local/LAN URLs, and serves the app. |
| APP-2 | Network access | Binds to `0.0.0.0` on port `12000` by default; `HOST` and `PORT` remain overridable. |
| APP-3 | Health check | `GET /health` reports database connectivity and user count. |
| APP-4 | Persistent sessions | Flask-Login session and remember-me cookies backed by a persistent secret key, so a browser stays logged in across app restarts. |
| APP-5 | Encrypted database | Fernet-encrypted JSON database with atomic transactions, file lock, backups, and recovery diagnostics. |
| APP-6 | Background workers | Salary processor and stock price recorder start with the app unless disabled for tests. |
| APP-7 | Error pages | Branded 403, 404, 413, and 500 pages. |
| APP-8 | Environment configuration | `.env.example` documents host, port, database, session, SMTP, proxy, and worker settings. |

## 2. Authentication and account management

| ID | Feature | Routes / models |
|----|---------|-----------------|
| AUTH-1 | Register a customer account | `GET/POST /auth/register` |
| AUTH-2 | Login with email and password | `GET/POST /auth/login`, remember-me cookie |
| AUTH-3 | Logout and clear persistent login | `GET/POST /auth/logout` |
| AUTH-4 | View and update profile, including profile photo | `GET/POST /auth/profile` |
| AUTH-5 | Change password | Profile form / password validation |
| AUTH-6 | Forgot-password request | `GET/POST /auth/forgot-password` |
| AUTH-7 | Password-reset token flow | `GET/POST /auth/reset-password/<token>` |
| AUTH-8 | Frozen-account blocking | Login, transfers, cards, and financial actions reject frozen users |
| AUTH-9 | CSRF protection | Token in forms and `X-CSRF-Token` for fetch calls |
| AUTH-10 | Login/register rate limiting | Per-IP limits with clear 429/flash responses |

## 3. Dashboard, notices, reports, and support

| ID | Feature | Routes |
|----|---------|--------|
| DASH-1 | Customer dashboard with balances and quick actions | `GET /dashboard` |
| DASH-2 | Bank notices inbox and mark-read | `GET /notices`, `POST /notices/mark_read/<id>` |
| DASH-3 | Customer support reports and replies | `GET/POST /reports/submit`, `GET /reports` |
| DASH-4 | AI support chat | `GET /support/`, `POST /support/ask` |
| DASH-5 | Social leaderboard | `GET /social/leaderboard` |
| DASH-6 | Customer-to-customer chat | `GET /chat/`, `GET /chat/<user_id>`, `POST /chat/<user_id>/send` |
| DASH-7 | Admin notice delivery | `GET/POST /admin/send_notice/<user_id>` |

## 4. Core banking

| ID | Feature | Routes / models |
|----|---------|-----------------|
| BANK-1 | Account balance and ledger | `User.update_balance`, transaction ledger |
| BANK-2 | Administrator deposit | `GET/POST /banking/admin/deposit/<user_id>`, `GET/POST /banking/deposit` |
| BANK-3 | Withdraw from bank account | `GET/POST /banking/withdraw` |
| BANK-4 | Transfer by username | `POST /banking/transfer_by_username` |
| BANK-5 | Transfer by account number | `POST /banking/transfer_by_account` |
| BANK-6 | Transfer by QR code | `POST /banking/transfer_by_qr`, `POST /banking/qr/resolve`, `POST /api/qr/resolve` |
| BANK-7 | Transfer receipt | `GET /banking/receipt/<transaction_id>` |
| BANK-8 | Passbook with date filtering and summary | `GET /banking/passbook` |
| BANK-9 | Downloadable passbook PDF | `GET /banking/download_passbook` |
| BANK-10 | Duplicate-transfer prevention | One-time form nonce, transaction ledger, atomic balance updates |
| BANK-11 | Insufficient-balance and frozen-account protection | Server-side checks inside `db.atomic()` |
| BANK-12 | Notification polling | `GET /banking/notifications/poll` |

## 5. Card management

| ID | Feature | Routes / models |
|----|---------|-----------------|
| CARD-1 | Customer card overview | `GET /cards` |
| CARD-2 | Request a debit, prepaid, or credit card | `GET/POST /cards/request`, `CardRequest` |
| CARD-3 | Multiple debit cards per user, each with its own daily/per-transaction limits | `DebitCard`, `GET/POST /cards/request` |
| CARD-4 | Prepaid card issuance with hashed PIN | `PrepaidCard.create` |
| CARD-5 | Credit card issuance with limit and interest rate | `CreditCard.create` |
| CARD-6 | Load a prepaid card from the bank account | `GET/POST /cards/load_balance` |
| CARD-7 | Withdraw prepaid-card funds back to the bank account | `GET/POST /cards/withdraw` |
| CARD-8 | Transfer between any active debit, prepaid, or credit cards with the sender card PIN | `GET/POST /cards/transfer` |
| CARD-9 | Pay a credit-card bill from the bank account | `GET/POST /cards/pay-credit` |
| CARD-10 | Card checkout for products, tickets, and vouchers | `POST /cards/checkout` |
| CARD-11 | Card validation API for debit, prepaid, and credit | `GET /api/cards/validate/<card_number>` |
| CARD-12 | Limited recipient lookup API | `GET /api/cards/lookup/<card_number>` |
| CARD-13 | Card PDF and QR code | `GET /cards/<type>/<number>/pdf`, `.../qr.png` |
| CARD-14 | Change card PIN | `GET/POST /cards/<type>/<number>/pin` |
| CARD-15 | Admin card dashboard and metrics | `GET /admin/cards` |
| CARD-16 | Admin approve/reject card requests | `POST /admin/cards/requests/<id>/approve`, `.../reject` |
| CARD-17 | Admin create debit/prepaid/credit cards | `GET/POST /admin/cards/{debit,prepaid,credit}/create` |
| CARD-18 | Admin edit cards, PIN, limit, and balance | `GET/POST /admin/cards/<type>/<number>/edit` |
| CARD-19 | Admin activate, suspend, deactivate, archive cards | `POST /admin/cards/<type>/<number>/{activate,suspend,deactivate,archive}` |
| CARD-20 | Cardholder lock and unlock their own cards | `POST /cards/<type>/<number>/{lock,unlock}` |
| CARD-21 | Owner sees card number and PIN on the dashboard and My Cards | `pin_display`, `templates/dashboard.html`, `templates/cards/my_cards.html` |
| CARD-22 | Any active card can pay or transfer anywhere with card number and PIN | `charge_card(..., allow_any_owner=True)`, `pay_from_form`, `POST /pay` |
| CARD-23 | Prepaid refund on archive | Archive route refunds remaining balance atomically |

## 6. Developer payment API

| ID | Feature | Routes / models |
|----|---------|-----------------|
| API-1 | Developer dashboard and API keys | `GET /developer`, `APIToken` |
| API-2 | Generate unlimited API keys | `POST /developer/generate-token` |
| API-3 | Revoke an API key | `POST /developer/revoke-token/<id>` |
| API-4 | Initiate a payment request | `GET/POST /api/pay/initiate` |
| API-5 | Idempotent initiation by session key or idempotency key | `PaymentRequest.create` |
| API-6 | Hosted customer payment page | `GET/POST /pay?q=<txn>` |
| API-7 | Pay with bank balance, debit card, prepaid card, or credit card | `_settle_payment` |
| API-8 | Redirect back to merchant `final_url` | Payment settlement redirect |
| API-9 | Server-side payment verification | `GET /api/pay/verify` |
| API-10 | Single-use payment requests | Atomic status transition from `pending` to `paid` |
| API-11 | Payment history in developer dashboard | `PaymentRequest.get_by_merchant` |
| API-12 | API input validation and safe redirect URLs | Amount, token, session key, and `final_url` checks |
| API-13 | Hashed keys with one-time secret display and regeneration | `APIToken.hash_token`, `POST /api/v1/developer/tokens/<id>/regenerate` |
| API-14 | Guest card checkout without a CFB account | `GET/POST /pay/guest` |
| API-15 | UPI ID/URI checkout and QR parsing | `GET/POST /upi`, `utils/payment_links.py`, `classify_payment_payload` |
| API-16 | Full and partial refunds with idempotency | `POST /api/pay/refund`, `refund_payment` |
| API-17 | HMAC-signed merchant webhooks and delivery audit | `utils/webhooks.py`, `X-CFB-Signature` |
| API-18 | Merchant overview, request logs and admin monitoring | `GET /api/v1/developer/overview`, `GET /admin/developer` |

## 6A. Universal QR payments

| ID | Feature | Routes / models |
|----|---------|-----------------|
| PAY-1 | Scan & Pay page for users, accounts, and card QR codes | `GET/POST /pay`, `payments.universal_pay` |
| PAY-2 | Pay from bank balance or debit/prepaid/credit card | `charge_card`, `_source_balance` |
| PAY-3 | Server-side payment nonce prevents replay | Session `payment_nonce` |
| PAY-4 | QR resolver API without exposing balances | `POST /api/pay/resolve` |

## 6B. Movies and ticketing

| ID | Feature | Routes / models |
|----|---------|-----------------|
| MOV-1 | Movie catalogue, detail, showtimes | `GET /movies`, `/movies/<id>` |
| MOV-2 | Seat selection, accessories, and card/balance payment | `GET/POST /movies/showtime/<id>` |
| MOV-3 | Atomic seat locking and duplicate-seat rejection | `db.atomic`, `MovieSeat` |
| MOV-4 | Printable QR ticket PDF | `GET /movies/bookings/<id>/pdf` |
| MOV-5 | Cancellation and refund before check-in | `POST /movies/bookings/<id>/cancel` |
| MOV-6 | Admin movie, showtime, and accessory management | `GET /admin/movies`, `POST /admin/movies/*` |
| MOV-7 | Admin QR ticket validation, single use | `GET/POST /admin/movies/validate` |

## 6C. Autopay and payroll

| ID | Feature | Routes / models |
|----|---------|-----------------|
| AUTO-1 | Recurring bank or card autopay schedules | `GET /autopay`, `POST /autopay/create`, `AutopaySchedule` |
| AUTO-2 | Pause, resume, and cancel schedules | `POST /autopay/<id>/{pause,resume,cancel}` |
| AUTO-3 | Idempotent due processing in the background | `AutopaySchedule.process_due`, `salary_processor.py` |
| AUTO-4 | Admin autopay console and manual processing | `GET /admin/autopay`, `POST /admin/autopay/process` |
| HR-1 | Company job postings and applications | `GET/POST /companies/<id>/jobs/create`, `JobApplication` |
| HR-2 | Hiring creates an employment contract | `POST /companies/<id>/applications/<id>/hire` |
| HR-3 | Owner can edit salary, interval, position, pause, resume, terminate | `POST /companies/<id>/employees/<contract>/update`, `.../<action>` |
| HR-4 | Automatic salary payments on 7/15/30-day intervals | `EmploymentContract.process_due` |
| HR-5 | Admin payroll dashboard and manual processing | `GET /admin/payroll`, `POST /admin/payroll/process` |

## 7. Shares and company stock market

| ID | Feature | Routes / models |
|----|---------|-----------------|
| STOCK-1 | Public stock market and price history | `GET /stocks`, `Company`, `StockPriceHistory` |
| STOCK-2 | Create a company and issue shares | `GET/POST /stocks/create` |
| STOCK-3 | Company detail, holders, and sell orders | `GET /stocks/company/<id>` |
| STOCK-4 | Buy shares directly from a company owner | `POST /stocks/company/<id>/buy` |
| STOCK-5 | Sell shares back to the company owner | `POST /stocks/company/<id>/sell` |
| STOCK-6 | List shares for sale | `POST /stocks/company/<id>/list`, `SellOrder` |
| STOCK-7 | Buy a listed sell order (partial fills supported) | `POST /stocks/order/<id>/buy` |
| STOCK-8 | Cancel a sell order | `POST /stocks/order/<id>/cancel` |
| STOCK-9 | Portfolio with cost basis and P/L | `GET /stocks/portfolio` |
| STOCK-10 | Owner company dashboard | `GET /stocks/my-company` |
| STOCK-11 | Admin stock overview | `GET /admin/stocks` |
| STOCK-12 | Atomic share and money settlement | All buy/sell routes use `db.atomic()` |

## 8. Marketplace and products

| ID | Feature | Routes / models |
|----|---------|-----------------|
| SHOP-1 | Browse active products | `GET /products` |
| SHOP-2 | Add and edit products with images | `GET/POST /products/add`, `GET/POST /products/edit/<id>` |
| SHOP-3 | Remove and restore products | `POST /products/remove/<id>`, admin restore |
| SHOP-4 | My products | `GET /products/my` |
| SHOP-5 | Shopping cart add/update/remove | `GET /cart`, `POST /cart/add/<id>`, `.../update`, `.../remove` |
| SHOP-6 | Checkout with bank balance or card | `GET/POST /cart/checkout`, `POST /cards/checkout` |
| SHOP-7 | Direct product purchase and confirmation | `POST /products/buy/<id>`, `GET/POST /products/buy/<id>/confirm` |
| SHOP-8 | Order history | `GET /orders` |
| SHOP-9 | Admin marketplace moderation | `GET /admin/marketplace`, remove/restore routes |

## 9. Event tickets

| ID | Feature | Routes / models |
|----|---------|-----------------|
| TICKET-1 | Browse tickets | `GET /tickets` |
| TICKET-2 | Buy a ticket or add it to the cart | `POST /tickets/buy/<id>`, `POST /tickets/add_to_cart/<id>` |
| TICKET-3 | Admin ticket list and creation | `GET /admin/tickets`, `GET/POST /admin/tickets/add` |
| TICKET-4 | Admin edit ticket | `GET/POST /admin/tickets/edit/<id>` |
| TICKET-5 | Validate and mark a ticket used | `GET/POST /admin/tickets/validate`, `POST /admin/tickets/mark-used/<code>` |

## 10. Vouchers

| ID | Feature | Routes / models |
|----|---------|-----------------|
| VOUCHER-1 | Create a voucher from bank balance | `GET/POST /vouchers/create` |
| VOUCHER-2 | My vouchers | `GET /vouchers/my` |
| VOUCHER-3 | Redeem a voucher | `GET/POST /vouchers/redeem` |
| VOUCHER-4 | Add a voucher to the cart | `POST /vouchers/add_to_cart` |
| VOUCHER-5 | Admin voucher list and creation | `GET /admin/vouchers`, `GET/POST /admin/vouchers/create` |

## 11. Loans

| ID | Feature | Routes / models |
|----|---------|-----------------|
| LOAN-1 | Loan product list | `GET /loans` |
| LOAN-2 | Apply for a loan | `GET/POST /loans/apply/<loan_type_id>` |
| LOAN-3 | Loan details and payment schedule | `GET /loans/details/<loan_id>` |
| LOAN-4 | Make a loan payment | `POST /loans/pay/<loan_id>` |
| LOAN-5 | Admin loan applications and decisions | `GET /admin/loans`, approve/reject routes |
| LOAN-6 | Admin loan types | `GET/POST /admin/loans/types` |
| LOAN-7 | Admin application detail | `GET /loans/admin/applications/<id>` |

## 12. Savings and budgeting tools

| ID | Feature | Routes / models |
|----|---------|-----------------|
| SAVE-1 | Monthly budget overview and creation | `GET /budget`, `GET/POST /budget/create` |
| SAVE-2 | Piggy banks and deposits | `GET /piggy-banks`, `GET/POST /piggy-banks/create`, `POST /piggy-banks/<id>/add` |
| SAVE-3 | Expense tracker tool | `GET /tools/expense-tracker` |
| SAVE-4 | Savings goal tool | `GET /tools/savings-goal` |
| SAVE-5 | Financial calculator | `GET /games/calculator` |
| SAVE-6 | Investment simulator | `GET /games/investment-simulator` |
| SAVE-7 | Budget challenge | `GET /games/budget-challenge` |

## 13. Courses

| ID | Feature | Routes / models |
|----|---------|-----------------|
| COURSE-1 | Browse courses | `GET /courses` |
| COURSE-2 | View a course and its content | `GET /courses/<id>` |
| COURSE-3 | Create and edit a course | `GET/POST /courses/create`, `GET/POST /courses/<id>/edit` |
| COURSE-4 | Add/delete course content | `GET/POST /courses/<id>/add-content`, `POST .../content/<id>/delete` |
| COURSE-5 | Enroll in or buy a course | `POST /courses/<id>/enroll`, `GET/POST /courses/<id>/checkout` |
| COURSE-6 | My courses | `GET /courses/my` |
| COURSE-7 | Delete or disable a course | `POST /courses/<id>/delete`, `POST /admin/courses/<id>/disable` |

## 14. Games and rewards

| ID | Feature | Routes |
|----|---------|--------|
| GAME-1 | Games dashboard | `GET /games` |
| GAME-2 | Coin flip | `GET /games/coin-flip`, `POST /games/coin-flip/play` |
| GAME-3 | Dice roll | `GET /games/dice-roll`, `POST /games/dice-roll/play` |
| GAME-4 | Card draw | `GET /games/card-draw`, `POST /games/card-draw/play` |
| GAME-5 | Lucky number | `GET /games/lucky-number`, `POST /games/lucky-number/play` |
| GAME-6 | Slot machine | `GET /games/slot-machine`, `POST /games/slot-machine/play` |
| GAME-7 | Mystery box | `GET /games/mystery-box`, `POST /games/mystery-box/play` |
| GAME-8 | Lightning strike | `GET /games/lightning-strike`, `POST /games/lightning-strike/play` |
| GAME-9 | Color match | `GET /games/color-match`, `POST /games/color-match/complete` |
| GAME-10 | Fast typer | `GET /games/fast-typer`, `POST /games/fast-typer/complete` |
| GAME-11 | Math quiz | `GET /games/math-quiz`, `POST /games/math-quiz/complete` |
| GAME-12 | Number memory | `GET /games/number-memory`, `POST /games/number-memory/complete` |
| GAME-13 | Pattern match | `GET /games/pattern-match`, `POST /games/pattern-match/complete` |
| GAME-14 | Reaction time | `GET /games/reaction-time`, `POST /games/reaction-time/complete` |
| GAME-15 | Word scramble | `GET /games/word-scramble`, `POST /games/word-scramble/complete` |
| GAME-16 | Spin wheel | `GET /games/spin-wheel`, `POST /games/spin-wheel/spin` |
| GAME-17 | Financial trivia | `GET /games/trivia`, `POST /games/trivia/award` |
| GAME-18 | Bank tycoon | `GET /games/bank-tycoon`, `POST /games/bank-tycoon/save` |
| GAME-19 | Business empire | `GET /games/business-empire`, `POST /games/business-empire/save` |
| GAME-20 | Claim BRAD and secret vault | `GET /games/claim-brad`, `GET/POST /games/hidden-dev` |
| GAME-21 | Game state persistence | `GET/POST /games/state/<game_type>` |
| GAME-22 | Admin game reset and modification | `GET /admin/games`, `GET /admin/games/user/<id>`, reset/modify routes |
| GAME-23 | Per-round result history, profile stats and leaderboard | `GameResult`, `GET /api/v1/games/history`, `/profile`, `/leaderboard` |
| GAME-24 | Server-capped score API and idempotent submissions | `POST /api/v1/games/<id>/score`, `SCORE_LIMITS` |

## 15. Administration

| ID | Feature | Routes |
|----|---------|--------|
| ADMIN-1 | Admin dashboard and statistics | `GET /admin` |
| ADMIN-2 | User search, edit, delete, freeze | `GET /admin/edit_user/<id>`, `POST /admin/update_user/<id>`, `POST /admin/delete_user/<id>`, `POST /admin/toggle_freeze/<id>` |
| ADMIN-3 | Password management | `POST /admin/change_password/<id>`, `GET /admin/view_password/<id>` |
| ADMIN-4 | Hidden-money ledger and transfer | `GET/POST /admin/hidden-money` |
| ADMIN-5 | Full system reset with confirmation | `POST /admin/reset_system` |
| ADMIN-6 | Audit log | `GET /admin/audit-log` |
| ADMIN-7 | Diagnostics | `GET /admin/diagnostics` |
| ADMIN-8 | Email test tools | `GET/POST /admin/test-email`, `POST /test-email-api` |
| ADMIN-9 | Admin deposits and withdrawals | `GET/POST /banking/admin/deposit/<id>`, `.../withdraw/<id>` |
| ADMIN-10 | Admin card, game, stock, marketplace, loan, salary, voucher, ticket, and report management | Routes listed in their sections |
| ADMIN-11 | ID-card PDF generation | `GET /admin/generate_id_card/<id>` |
| ADMIN-12 | RBL admin role grant/remove | `POST /admin/make_rbl_admin`, `POST /admin/remove_rbl_admin` |
| ADMIN-13 | Salary controls | `GET /admin/salary`, enable/disable/process routes, stats |

## 16. Non-functional requirements

| ID | Requirement |
|----|-------------|
| NFR-1 | All financial mutations are atomic and revalidate balances server-side. |
| NFR-2 | Card PINs and passwords are hashed; PINs also have a Fernet-encrypted owner-visible copy, never plaintext. |
| NFR-3 | Admin routes enforce `admin_required` on the server, not just in the UI. |
| NFR-4 | APIs return JSON errors (401/403/400/409/429) instead of HTML login redirects. |
| NFR-5 | Encrypted database, key, session secret, uploads, receipts, and backups are git-ignored. |
| NFR-6 | App restarts do not log users out while the persistent secret key and database remain. |
| NFR-7 | Every route is smoke-tested for 5xx errors and every financial flow has regression tests. |

## Verification

Run the automated suite:

```bash
cd System-1
python -m pytest -q
```

Run the application:

```bash
python run.py
```

Default address: `http://0.0.0.0:12000` (LAN URL printed on startup).

## Verification status

Last verified: 2026-12-10. The automated suite has 217 tests (216 passing, 1 skipped) and passes with
`cd System-1 && python -m pytest -q`.

| Area | Status | Evidence |
|------|--------|----------|
| One-command startup on `0.0.0.0:12000` | Verified | `python run.py` printed the local and LAN URLs; `/health` returned 200. |
| Login, persistent session, restart survival | Verified | Automated cookie/session test; real-server login after restart. |
| Banking transfer, withdrawal, deposit lock, QR, receipts | Verified | Automated atomicity, nonce, replay, and receipt tests. |
| Card request, approval, PIN hashing/display, load, withdraw, any-card transfer, credit repayment, lock/unlock, suspend/archive | Verified | Automated card tests plus real admin/user page smoke tests. |
| Card developer API | Verified | Bearer/API-key callers get 401 without a key, limited data with a key, and full data only for the owner/admin. |
| Cart card checkout | Verified | PIN is required and checked; wrong PIN leaves balances unchanged; correct PIN charges exactly once. |
| Loans | Verified | Application, approval, disbursement, repayment, outstanding balance, and status transitions tested. |
| Stocks, marketplace, tickets, vouchers, piggy banks, courses | Verified | Automated purchase/settlement tests and route smoke tests. |
| Games | Verified | Server-authoritative rewards, score caps, daily caps, `GameResult` history, profile stats and leaderboard tests. |
| Developer API | Verified | Hashed tokens, idempotent initiation, guest/UPI checkout, partial refunds, signed webhooks and admin monitoring tests. |
| Hidden money | Verified | Admin-only route, audit trail, and balance update tested. |
| Full database reset | Verified | Requires admin, password, and typed confirmation; keeps admins; reseeds loan types; backup written; app continues. |
| Passbook and PDF | Verified | Page renders realistic statement; PDF returns a valid `%PDF-` document. |
| Admin dashboard and management pages | Verified | Real-server GET smoke test returned 200 for every admin section. |

Known limitations: SMTP and OpenAI features log a warning and degrade gracefully
when `SMTP_*` or `OPENAI_API_KEY` are not configured. Course checkout currently
accepts account balance only; card checkout is supported for the cart, tickets,
vouchers, and the payment API.

## Native Android client (`android/`)

- Kotlin + Jetpack Compose app using the `/api/v1` JSON API, not a WebView.
- Session cookie + CSRF login, first-run server URL setup, DataStore persistence.
- Dashboard, transfers, QR scanner/payments, cards (debit/prepaid/credit), passbook
  and identity PDFs, notices, messages, marketplace and cart, stocks, courses,
  movies and seat booking, games/trivia, jobs and payroll, tickets, vouchers,
  loans, savings, autopay, merchant payment requests, profile photo upload and
  administrator tools.
- Feature parity matrix: `ANDROID_FEATURE_PARITY_AUDIT.md`.
- JVM unit tests in `app/src/test/`; debug APK built by
  `.github/workflows/ci.yml`.
