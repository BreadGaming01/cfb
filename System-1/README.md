# Chaddi Fun Bank

A Flask banking simulator for the Republic of Lania (currency: BRAD). It includes
accounts, transfers, a passbook, cards, loans, savings, a marketplace, stock trading,
mini-games and an administrator console.

## Requirements

- Python 3.11 or newer
- The packages in `requirements.txt`

## One-command startup

```bash
pip install -r requirements.txt
python run.py
```

The server listens on port `12000` by default and prints the local URL and
health-check URL at startup. It binds to `0.0.0.0` for direct LAN use, or to
`127.0.0.1` when `TRUST_PROXY=1` is set for a same-host reverse proxy. Override
with environment variables:

```bash
HOST=0.0.0.0 PORT=12001 python run.py
```

`python main.py` is an equivalent entry point.

## LAN access from another device on the same Wi-Fi

For plain HTTP on a trusted LAN, `run.py` binds to `0.0.0.0` by default, so other
devices on the same network can reach it. At startup it prints the LAN URL, for
example:

```text
LAN access (same Wi-Fi/network):
  http://192.168.1.42:12000
```

Open that URL on a phone or another computer connected to the same Wi-Fi.

If the page does not load:

1. Keep `HOST=0.0.0.0`. Binding to `127.0.0.1` only allows this machine.
2. Allow TCP port `12000` through the host firewall. On Windows, allow Python on
   private networks, or create an inbound rule for TCP 12000. On Linux:
   `sudo ufw allow 12000/tcp`.
3. Keep `SESSION_COOKIE_SECURE=0` while testing over plain HTTP on the LAN.
4. If port 12000 is already in use, choose another port:
   `PORT=12001 python run.py`.
5. Some Wi-Fi networks use client isolation. If devices cannot reach each other,
   disable isolation on the router or use a hotspot.

## HTTPS behind Caddy (LAN-only)

The Flask application does **not** manage TLS certificates. Caddy terminates TLS
and forwards plain HTTP to Flask. The application is compatible with the proxy when
it receives the standard `X-Forwarded-Proto`, `X-Forwarded-Host` and
`X-Forwarded-For` headers.

Recommended same-host layout:

```text
client -> https://192.168.1.40:443 -> Caddy -> http://127.0.0.1:12000 -> Flask
```

Set these variables in the service environment (or in `System-1/.env`, which
`run.py` loads automatically without overriding real environment variables):

```bash
HOST=127.0.0.1
PORT=12000
TRUST_PROXY=1
TRUSTED_PROXY_IPS=127.0.0.1,127.0.0.2,::1
TRUSTED_PROXY_HOPS=1
WAITRESS_TRUSTED_PROXY=127.0.0.1
HTTPS_ONLY=1
SESSION_COOKIE_SECURE=1
SESSION_COOKIE_SAMESITE=Lax
PUBLIC_BASE_URL=https://192.168.1.40
```

Start it with the normal single command:

```bash
python run.py
```

The proxy must preserve the original host and scheme. Caddy's `reverse_proxy`
does this by default. If Caddy uses the existing `192.168.1.40:7000` forwarder,
the forwarder must pass those headers through unchanged and the proxy peer must be
listed in `TRUSTED_PROXY_IPS`; use `TRUSTED_PROXY_HOPS=2` when both Caddy and the
forwarder append forwarding headers.

`PUBLIC_BASE_URL` must be the exact browser-visible HTTPS origin, without a trailing
slash. It is used for QR verification links and password-reset links, so scanning a
card or opening an email link never sends a user to `http://127.0.0.1`.

The app has no Flask-SocketIO dependency and no Socket.IO/WSS endpoint. Its live
notification and chat behaviour uses same-origin HTTP polling and page refresh.
That traffic automatically uses HTTPS through the proxy. Do not configure a
WebSocket upgrade path for this application.

For access from outside the LAN, use a properly secured public reverse proxy and set
`PUBLIC_BASE_URL` to the public HTTPS URL. Do not expose the Flask port directly.

## Developer and merchant payments

Every signed-in user can open **Developer** from the sidebar. The page creates
hashed API keys, shows request and payment statistics, configures signed webhooks
and links to the hosted checkout dashboard.

- API keys are stored as SHA-256 hashes. The plaintext key and its webhook signing
  secret are shown once at creation or regeneration.
- `POST /api/pay/initiate` creates a server-side payment request. It accepts
  `token`, `requiredamount`, `session_key`, `final_url`, and optional
  `idempotency_key`, `description`, `callback_url`, `webhook_url`, `expires_in`
  and `metadata`.
- `GET /api/pay/verify` (or `/api/pay/status`) verifies by `session_key`, `txn` or
  `ref`. `POST /api/pay/cancel` cancels a pending request and
  `POST /api/pay/refund` refunds a paid request, fully or partially.
- A payment request returns `payment_url`, `guest_payment_url`, `upi_id`, `upi_uri`
  and a `CFB-PAY:` QR payload. Guests can pay with a card number and PIN without an
  account, and UPI links such as
  `upi://pay?pa=USER_ID@cfb&pn=Merchant&am=100&tn=Order` are accepted by the QR
  scanner on the web and Android clients.
- Webhooks are POSTed as JSON with `X-CFB-Event`, `X-CFB-Timestamp` and an
  HMAC-SHA256 `X-CFB-Signature` header. Events are `payment.paid`,
  `payment.cancelled` and `payment.refunded`.
- All money movement is atomic and idempotent. A payment request can only be paid
  once, refunds cannot exceed the paid amount, and paying yourself is allowed but
  cannot create money.

The native Android client in `../android` uses the same API for developer keys,
payment requests, cancel/refund, UPI QR scanning, game history and leaderboards.

## Bulk management and debit/credit card printing

Administrators can open **Bulk Management** from the admin sidebar or the admin
dashboard. The module supports:

- Generating 10, 50, 100, 500, 1,000 or up to 5,000 accounts per batch, with unique
  usernames, account numbers, CIF numbers and temporary passwords.
- CSV/XLSX account imports and CSV exports.
- Bulk activate, deactivate, freeze, unfreeze, delete, change type/category,
  permissions, balance adjustments, notices, credential resets and transaction reports.
- Bulk debit-card, credit-card or combined generation for all users, selected users,
  users without a card type, or newly created accounts. Administrator accounts can
  be included explicitly, so one batch can cover normal users and admins.
- Credit-card batches set the credit limit and interest rate per batch and start
  pending activation; the cardholder activates the card by setting a private PIN.
- Bulk card activation, deactivation, suspension, unlock, archive, replacement, PIN
  reset, CSV export and PDF preview for both debit and credit cards.
- One-click **Print debit/credit cards for all users** with 1, 2, 4 or 8 cards per A4
  page, portrait or landscape, cutting guides, monochrome premium designs and
  high-error-correction QR codes. The default is **8 cards per page** (2 x 4 portrait
  or 4 x 2 landscape).
- An explicit, admin-only **Include card PINs in PDF** option. When selected, each
  card prints a bold, clearly labelled **CARD PIN** section. PIN-inclusive PDFs are
  generated only for authenticated administrators, are marked confidential, use
  no-store responses and are recorded in the audit log. PINs are excluded by default.
- A one-time, access-controlled credential report for temporary passwords and initial
  card PINs. It is deleted after the CSV download and is not included in card PDFs
  unless an administrator explicitly selects the PIN-printing option.

Bulk writes are processed in bounded chunks and rolled back on failure. Card and
account numbers are checked for uniqueness before insertion. All bulk routes require
an authenticated administrator and CSRF validation.

## Sessions and port forwarding

Logins are persistent by design:

- Session and remember-me cookies last 365 days by default (SESSION_LIFETIME_DAYS) and refresh on every request.
- The cookies use app-specific names (`cfb_session`, `cfb_remember`) so they do not
  collide with another Flask app on the same host but a different port.
- The signing secret is stored under `data/`, so sessions survive application restarts.
- Logging out explicitly expires both cookies.

Use one address consistently. Cookies are scoped to a hostname, so a session created
at `http://localhost:12000` is not sent to `http://192.168.1.42:12000`, and vice versa.
Opening the app through a port forwarder with a different hostname is effectively a
different browser origin.

If an HTTPS reverse proxy or port forwarder is used:

```bash
SESSION_COOKIE_SECURE=1
# Only needed when the app is embedded cross-site in an iframe:
# SESSION_COOKIE_SAMESITE=None
```

Do not set `SESSION_COOKIE_SECURE=1` when testing over plain HTTP, because the browser
will then refuse to store the login cookie.

## Camera and QR scanning

The transfer page supports two camera paths:

- **Live scanner** — uses `getUserMedia`. Browsers only allow this on HTTPS or
  `localhost`.
- **Take Photo / Upload QR** — opens the phone's native camera or file picker and
  decodes the photo locally with the bundled `static/vendor/jsQR.min.js`. This works
  over plain HTTP on a LAN.

If you need live video scanning from another device, serve the app over HTTPS with a
reverse proxy (or a self-signed certificate) and open the HTTPS URL on that device.

## Cards

Users can request debit, prepaid, or credit cards from **Cards → Request a Card**.
Prepaid requests may include an initial balance funded from the bank account; credit
requests include the desired limit. Debit cards draw directly from the owner's bank
account. An administrator approves or rejects each request in **Admin → Cards**.

The card system supports:

- Cardholders choose a 4-digit PIN when requesting a card; administrators choose the
  PIN when issuing one directly. The PIN is stored as a Werkzeug hash and also
  encrypted so its owner can see it on the dashboard and **My Cards**. Legacy requests
  that predate PIN selection receive a one-time PIN at approval.
- Debit-card payments linked directly to the bank account, with per-card daily and
  per-transaction limits. Users may hold several debit cards with different limits.
- Cards can be locked and unlocked by their owner from **My Cards**; locked cards
  cannot spend, transfer, or receive card-to-card payments.
- Load, withdraw and card-to-card transfer for prepaid cards. Transfers can also run
  between debit and credit cards, not only prepaid cards.
- Credit-card spending with available-credit and outstanding-balance tracking.
- Credit-card bill payments from the bank account at **Cards -> Pay Credit Card**.
- Server-side card status checks (`active`, `inactive`, `suspended`, `locked`,
  `archived`).
- Admin creation, limit/balance adjustment, activation, suspension, archiving and
  replacement of archived cards with a new PIN.
- Refunding a prepaid card balance to the owner's bank account when it is archived.
- Printable card PDFs and QR codes for every card type.
- A recent card-activity table on the user's cards page.

Card payments made through the merchant payment API, the universal Scan & Pay page,
marketplace checkout, and movie booking are PIN-protected and settle atomically with
the recipient credit. Debit-card limits are enforced on the server.

Any active CFB card can be used anywhere in the system by entering its card number
and PIN, including by someone other than the card owner. This is intentional shared-card
behaviour: the PIN is the authorisation factor. A cardholder who does not want this can
lock the card, and administrators can still suspend or archive it. Card numbers and PINs
are shown only to the signed-in card owner, never in public pages or API lookups.

## Identity cards

Every user has a private application identity card, separate from debit, prepaid and
credit cards. The card is generated from the current account profile and contains the
cardholder's name, CIF/identity number, account number, role and category, plus an
optional photo. It never contains a password, PIN, session token, balance or
transaction history.

- Users open **My Identity Card** from the sidebar or dashboard and can preview the
  card, download a 60 x 95 mm CR80-style PDF, print it, refresh it from their current
  profile, or open the QR verification page.
- Administrators manage every card from **Admin -> Identity Cards**: search and filter
  the registry, generate or regenerate a card, update issue/expiry dates, department,
  designation and notes, and change the lifecycle status (active, inactive, suspended,
  revoked).
- **Bulk Identity Card Generator** renders selected users, active accounts, inactive
  accounts, users awaiting a card, or all filtered users. It supports 1, 2, 4, 6 or 8
  cards per A4 page, portrait or landscape, cutting guides and verification QR codes.
  A preview is shown before generation. Existing cards are reused; missing cards are
  created once. A failure produces no partial PDF.
- Each card has a random verification token. The public verification page shows only
  the cardholder name, card number, organization, credential type, dates, role and
  status. It never exposes the account number, CIF, balance or transactions.
- Set `PUBLIC_BASE_URL` to the exact address users will scan when the app is behind a
  reverse proxy or port forwarder. Without it, the QR uses the request host.
- Identity cards, their history and bulk jobs are included in the encrypted database
  backup and are cleared by **Admin -> Reset System** together with the rest of the
  application data. Administrators are preserved by the reset.

All card generation, status changes and bulk downloads require an authenticated
administrator. User and administrator mutations require CSRF validation. Card PDFs are
served with `Cache-Control: no-store` and are written to a temporary file that is
deleted after the response.

## Payments, movies, autopay, and payroll

- **Scan & Pay** (`/pay`) accepts a user QR, account number, or any card QR. It can pay
  from the bank account or a debit, prepaid, or credit card. Replaying a submitted form
  nonce cannot move money twice.
- **Movies** (`/movies`) provides a catalogue, showtimes, seat selection, snacks and
  accessories, printable QR tickets, and administrator ticket validation. Used tickets
  cannot be cancelled or refunded.
- **Autopay** (`/autopay`) schedules recurring bank transfers or card payments. Due
  schedules are processed idempotently by the background salary processor or the admin
  console.
- **Companies** support job postings, applications, hiring, employee contracts, salary
  changes, and automatic payroll on 7-, 15-, or 30-day intervals. Payroll is atomic and
  cannot pay the same due period twice.
- **Universal admin passbook** (`/admin/passbook`) filters every account's transactions
  and exports the result as a PDF.

## Passbook

The passbook page is a print-friendly statement of account with the customer photo,
account details, opening/closing balances, total credits and debits, and separate
debit/credit columns. It supports:

- Optional `From` and `To` date filters.
- A generated A4 PDF via **Download PDF**.
- Browser printing via **Print Passbook**.

The PDF uses a clean passbook layout rather than the old dark "quantum" design. Long
statements continue across pages with the table header and page footer repeated.

## First login

On first start the application creates an administrator. If `ADMIN_PASSWORD` is not
set, a random password is written to `data/ADMIN_CREDENTIALS.txt` (mode 0600). Change
the password after logging in and delete that file.

Default administrator email: `admin@bank.com` (override with `ADMIN_EMAIL`).

## Configuration

See `.env.example` for all supported variables. The important ones are:

| Variable | Purpose |
| --- | --- |
| `HOST` / `PORT` | Bind address and port (`127.0.0.1` is the default when `TRUST_PROXY=1`) |
| `SESSION_SECRET` | Flask session signing key; generated and stored under `data/` when unset |
| `DB_ENCRYPTION_KEY` | Fernet key for the encrypted JSON database; generated under `data/` when unset |
| `ADMIN_EMAIL` / `ADMIN_USERNAME` / `ADMIN_PASSWORD` | Initial administrator account |
| `CSRF_ENABLED` | Set to `0` only for automated tests |
| `PUBLIC_BASE_URL` | Exact HTTPS origin used in QR codes and password-reset links |
| `TRUST_PROXY` | Set to `1` only behind a trusted reverse proxy |
| `TRUSTED_PROXY_IPS` | Comma-separated proxy IPs/CIDRs allowed to set forwarding headers |
| `TRUSTED_PROXY_HOPS` | Number of trusted proxy hops (default `1`) |
| `WAITRESS_TRUSTED_PROXY` | Immediate proxy peer waitress may accept forwarding headers from (default `127.0.0.1`) |
| `HTTPS_ONLY` | Redirect non-HTTPS requests to HTTPS; `/health` is excluded |
| `SESSION_COOKIE_SECURE` | Set to `1` for HTTPS; defaults to `1` when `TRUST_PROXY=1` |
| `SMTP_HOST` / `SMTP_PORT` | Optional SMTP server; email is disabled when unset |
| `SMTP_USERNAME` / `SMTP_PASSWORD` / `SMTP_FROM` | Optional SMTP credentials and sender |
| `SMTP_USE_TLS` / `SMTP_USE_SSL` | SMTP transport security (defaults: TLS on, SSL off) |

### Email

Email delivery is optional. Configure `SMTP_HOST` and the related variables to send
welcome, password-reset, voucher, loan and receipt messages. If SMTP is not configured,
the application logs the skipped delivery and the admin **Test Email** page reports a
failure instead of pretending the message was sent.

## Data and backups

The database is a single Fernet-encrypted JSON document at `data/db.json`. The key is
stored at `data/.key` (or `DB_KEY_FILE`). Keep both files together; a database cannot
be decrypted without its matching key. `data/` is excluded from version control.

The administrator console can create a backup before a full reset. Backups are written
to `data/backups/`.

If the database cannot be decrypted at startup, the application preserves the
unreadable file in `data/backups/`, restores the newest readable backup when one
exists, and otherwise starts with an empty database. This keeps startup working while
never silently deleting the unreadable file.

## Tests

```bash
python -m pytest -q
```

The suite uses a temporary database and never touches production data.

## Security notes

- Passwords and card PINs are hashed with Werkzeug; a separate Fernet-encrypted copy of
  each PIN lets its owner see it while keeping it out of plaintext storage.
- All state-changing requests require a CSRF token (injected automatically into forms
  and same-origin `fetch` calls).
- Financial operations are executed inside `db.atomic()` transactions.
- Administrative routes are protected on the server, not only in the UI.
- Admin diagnostics at **Admin → Diagnostics** show database health, record counts,
  recent failures and backups without exposing secrets.
