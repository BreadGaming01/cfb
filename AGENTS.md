# Project Notes

## Running the app (no venv)
- `cd /workspace/System-1 && HOST=127.0.0.1 PORT=12000 python3 run.py`
- Flask is installed system-wide; `waitress` is NOT installed, so it falls back to Flask's dev server.
- Default admin login: `admin@bank.com` / `admin` (auto-created by `_ensure_admin()`).

## Database encryption pitfall
- `data/db.json` is Fernet-encrypted with the key in `data/.key`.
- If `db.json` ever gets git merge-conflict markers prepended/wrapped around the encrypted payload
  (`<<<<<<< LOCAL`, `=======`, `>>>>>>> REMOTE`), decryption fails with
  "cannot be decrypted with the configured key". Fix: extract the payload between the markers
  (from after `<<<<<<< LOCAL (Your changes)\n` up to `\n=======`) and write it back as `db.json`.
- No backups are kept in `data/backups/` (empty).
