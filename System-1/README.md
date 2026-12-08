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

The server binds to `0.0.0.0` on port `12000` by default and prints the local URL and
health-check URL at startup. Override with environment variables:

```bash
HOST=0.0.0.0 PORT=12001 python run.py
```

`python main.py` is an equivalent entry point.

## LAN access from another device on the same Wi-Fi

`run.py` binds to `0.0.0.0` by default, so other devices on the same network can
reach it. At startup it prints the LAN URL, for example:

```text
LAN access (same Wi-Fi/network):
  http://192.168.1.42:12000
```

Open that URL on a phone or another computer connected to the same Wi-Fi.

If the page does not load:

1. Keep `HOST=0.0.0.0` (the default). Binding to `127.0.0.1` only allows this machine.
2. Allow TCP port `12000` through the host firewall. On Windows, allow Python on
   private networks, or create an inbound rule for TCP 12000. On Linux:
   `sudo ufw allow 12000/tcp`.
3. Keep `SESSION_COOKIE_SECURE=0` while testing over plain HTTP on the LAN.
4. If port 12000 is already in use, choose another port:
   `PORT=12001 python run.py`.
5. Some Wi-Fi networks use client isolation. If devices cannot reach each other,
   disable isolation on the router or use a hotspot.

For access from outside the LAN, put the app behind a reverse proxy with HTTPS and
set `PUBLIC_BASE_URL` to the public URL.

## First login

On first start the application creates an administrator. If `ADMIN_PASSWORD` is not
set, a random password is written to `data/ADMIN_CREDENTIALS.txt` (mode 0600). Change
the password after logging in and delete that file.

Default administrator email: `admin@bank.com` (override with `ADMIN_EMAIL`).

## Configuration

See `.env.example` for all supported variables. The important ones are:

| Variable | Purpose |
| --- | --- |
| `HOST` / `PORT` | Bind address and port |
| `SESSION_SECRET` | Flask session signing key; generated and stored under `data/` when unset |
| `DB_ENCRYPTION_KEY` | Fernet key for the encrypted JSON database; generated under `data/` when unset |
| `ADMIN_EMAIL` / `ADMIN_USERNAME` / `ADMIN_PASSWORD` | Initial administrator account |
| `CSRF_ENABLED` | Set to `0` only for automated tests |
| `PUBLIC_BASE_URL` | Absolute base URL used in QR codes and password-reset links |

## Data and backups

The database is a single Fernet-encrypted JSON document at `data/db.json`. The key is
stored at `data/.key` (or `DB_KEY_FILE`). Keep both files together; a database cannot
be decrypted without its matching key. `data/` is excluded from version control.

The administrator console can create a backup before a full reset. Backups are written
to `data/backups/`.

## Tests

```bash
python -m pytest -q
```

The suite uses a temporary database and never touches production data.

## Security notes

- Passwords and card PINs are hashed with Werkzeug.
- All state-changing requests require a CSRF token (injected automatically into forms
  and same-origin `fetch` calls).
- Financial operations are executed inside `db.atomic()` transactions.
- Administrative routes are protected on the server, not only in the UI.
