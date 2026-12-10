# cfb

Chaddi Fun Bank, a Flask banking simulator for the Republic of Lania (currency: BRAD).
It includes bank accounts, transfers, passbooks, debit/prepaid/credit cards, loans,
savings, marketplace checkout, stock trading, movies and QR ticketing, autopay,
company recruitment and payroll, mini-games, and a full administrator console.

## Run

From the repository root:

```bash
pip install -r System-1/requirements.txt
python run.py
```

`run.py` is a one-command launcher for the application in `System-1/`. It binds
to `0.0.0.0:12000` and prints the local and LAN URLs. You can also start the app
directly from its directory with `python System-1/run.py`.

Set `HOST` or `PORT` to override the bind address or port.

### First administrator login

- **Email**: `admin@bank.com`
- **Username**: `admin`

On first start, set `ADMIN_PASSWORD` before launching, or let the app generate a
random password and write it to `System-1/data/ADMIN_CREDENTIALS.txt`. Delete that
file after signing in and changing the password.

Login at `http://127.0.0.1:12000/auth/login` (or the LAN URL printed at startup).

See [System-1/README.md](System-1/README.md) for configuration, data, and test details.

## Native Android app

`android/` contains a native Kotlin/Compose client that uses the versioned
`/api/v1` JSON API (no WebView). It supports login, dashboard, transfers, QR
payments, cards, passbook/identity PDFs, notices, messages, marketplace and cart,
stocks, courses, movies and seat booking, games and trivia, jobs/payroll, loans,
savings, autopay, developer payment requests, identity cards, profile photo
upload and the administrator console. The parity matrix is in
[ANDROID_FEATURE_PARITY_AUDIT.md](ANDROID_FEATURE_PARITY_AUDIT.md).

```bash
cd android
./gradlew :app:testDebugUnitTest
./gradlew :app:assembleDebug
```

The ARM64 APK is `android/app/build/outputs/apk/release/app-arm64-v8a-release.apk`
(about 9 MB). The universal APK is `app-universal-release.apk`; debug builds are
`app-*-debug.apk`. On first launch, enter the server URL printed by `run.py`, for example
`http://10.0.2.2:12000` from an emulator or `http://<LAN-IP>:12000` from a
physical device. See [android/README.md](android/README.md) for details.

The complete route and feature inventory, with verification status, is in
[features.md](features.md).
