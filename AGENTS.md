# Project Notes

## Running the app
- One command from the repository root: `python run.py`
- The complete feature inventory lives in `features.md`; update it when adding or removing a feature.
- The launcher changes into `System-1/`, binds to `0.0.0.0:12000`, and prints the
  local and LAN URLs.
- Override with `HOST`, `PORT`, `FLASK_DEBUG`, and other variables documented in
  `System-1/.env.example`.
- Dependencies: `pip install -r System-1/requirements.txt`
- Tests: `cd System-1 && python -m pytest -q`

## Android app
- Native Kotlin/Compose client in `android/`; it uses the `/api/v1` JSON API,
  not a WebView.
- Build/test: `cd android && ./gradlew :app:testDebugUnitTest :app:assembleDebug`
  (JDK 17 + Android SDK 35).
- Server URL is configured on first launch and under More → Settings. Emulator
  uses `http://10.0.2.2:12000`; devices use the LAN IP printed by `run.py`.
- `android/local.properties`, keystores and `android/app/build/` must stay out
  of git.
- Feature parity matrix: `ANDROID_FEATURE_PARITY_AUDIT.md`. New web features should
  add a matching `/api/v1` endpoint and native screen, or be recorded as partial.
- The extended API lives in `System-1/routes/api_v1_ext.py`; its tests are in
  `System-1/tests/test_api_ext.py`.

## Database
- `data/db.json` is Fernet-encrypted with the key in `data/.key`.
- The whole `data/` directory is git-ignored. Never commit the encrypted database,
  key, session secret, backups, or `ADMIN_CREDENTIALS.txt`.
- If an encrypted payload becomes unreadable, restore a file from `data/backups/`
  or remove the database to let the app create a fresh one. A fresh database
  bootstraps the administrator account.
- Do not keep two app processes writing the same data directory.
