# CFB Android

Native Android client for Chaddi Fun Bank. It talks to the Flask server through
the versioned `/api/v1` JSON API; it is not a WebView wrapper.

## Features

- Cookie-session login, CSRF bootstrap, registration, temporary-password flow.
- Dashboard with balance, money-in/out totals, recent activity and admin summary.
- Bank transfers by username or account number.
- QR scanning (CameraX + ML Kit) and QR payments from balance, debit, prepaid or
  credit cards.
- Debit, prepaid and credit card management: lock/unlock, PIN change, prepaid
  load/withdraw, credit-card bill payment, card PDF statements.
- Passbook PDF download and sharing through `FileProvider`.
- Notices, private messages, marketplace, tickets, vouchers, loans, piggy banks,
  autopay, developer API keys and merchant payments.
- Administrator console: overview, user search, deposits, withdrawals,
  freeze/unfreeze, notices, delete user, hidden-money credit and the protected
  full database reset (confirmation + administrator password).
- Dark, native Compose UI with Material 3.

## Build

Requirements: JDK 17 and Android SDK 35.

```bash
cd android
./gradlew :app:testDebugUnitTest
./gradlew :app:assembleRelease
```

The ARM64 release APK is written to
`app/build/outputs/apk/release/app-arm64-v8a-release.apk` (about 9 MB). The
universal APK is `app-universal-release.apk`; debug APKs are under
`app/build/outputs/apk/debug/`.

## Install

Download the APK artifact from GitHub Actions, unzip it, and install the
`app-arm64-v8a-release.apk` on a normal 64-bit Android phone. If the phone is
older 32-bit ARM hardware, use `app-armeabi-v7a-release.apk`; if unsure, use
`app-universal-release.apk`.

Before installing, uninstall any previous **Chaddi Fun Bank** app with the same
package name. Android refuses an update signed by a different key, and debug
APKs from different CI runs have different debug keys.

The release APK is signed with the local debug key so it can be installed for
testing; it is not a Play Store production signing key.

## Server address

On first launch the app asks for the Flask server URL, for example:

- Emulator: `http://10.0.2.2:12000`
- Physical device on the same LAN: `http://<computer-lan-ip>:12000`

The server must bind to `0.0.0.0` (the repository launcher does). The app stores
the URL in DataStore and can change it later under **More → Settings**. Cleartext
HTTP is enabled only for local/LAN development; use HTTPS for anything public.

### Connection troubleshooting

- Do not enter `0.0.0.0` or `localhost`: those are server bind addresses, not
  addresses the phone can reach. The app now explains this instead of showing a
  generic failure.
- Emulator: use `http://10.0.2.2:12000` (the host machine).
- Phone: use the LAN URL printed by `python run.py`, for example
  `http://192.168.1.50:12000`; both devices must be on the same Wi-Fi.
- If the URL includes `/api/v1` or `/api/v1/health`, the app strips that suffix
  automatically; the base URL is the server root.
- Allow TCP port `12000` through the computer firewall.
- If using a public tunnel/reverse proxy, use its HTTPS URL without adding port
  `12000` unless that port is actually published.

## API contract

The client uses `System-1/routes/api_v1.py`:

- `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`
- `GET /api/v1/health`, `GET /api/v1/dashboard`, `GET /api/v1/accounts`
- `GET /api/v1/transactions`, `GET /api/v1/passbook`, `GET /api/v1/passbook/pdf`
- `POST /api/v1/transfers`, `POST /api/v1/payments/resolve-qr`, `POST /api/v1/payments/qr`
- `GET /api/v1/cards`, `GET /api/v1/cards/id/{id}?type=debit|prepaid|credit`, card actions and PDFs
- notices, messages, products, tickets, vouchers, loans, piggy banks, autopay
- developer tokens/payments
- `/api/v1/admin/*` (administrator only)

All money-changing endpoints validate the session, CSRF token, input amounts,
ownership and available balance on the server. The Android client never computes
or invents balances or rewards.

## Security notes

- Session cookies are persisted with `http://`/`https://` compatibility; the
  server sets `HttpOnly`, `SameSite=Lax`, and `Secure` when HTTPS is configured.
- CSRF tokens are fetched from `/api/v1/auth/csrf` (or the login/me response) and sent in `X-CSRF-Token` for
  every mutating request.
- The app does not store passwords. Card PINs are never persisted.
- Administrator screens are convenience only; every admin API is authorized on
  the server.
- Do not commit `local.properties`, keystores, or `app/build/`.

## CI

`.github/workflows/ci.yml` builds the debug APK and runs the JVM unit tests on
every push. A release build requires your own signing keystore; keep it outside
the repository.
