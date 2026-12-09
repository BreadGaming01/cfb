# cfb

Chaddi Fun Bank, a Flask banking simulator for the Republic of Lania (currency: BRAD).

## Run

```bash
pip install -r System-1/requirements.txt
```

### With virtual environment (recommended)

```bash
cd /workspace
python3 -m venv venv
. venv/bin/activate
pip install -r System-1/requirements.txt
python3 System-1/run.py
```

### Without virtual environment

```bash
cd /workspace/System-1
python3 run.py
```

The app binds to `0.0.0.0:5000` by default and prints the local and LAN URLs at
startup. Set `HOST` or `PORT` to override them.

### First administrator login

- **Email**: `admin@bank.com`
- **Username**: `admin`

On first start, set `ADMIN_PASSWORD` before launching, or let the app generate a
random password and write it to `System-1/data/ADMIN_CREDENTIALS.txt`. Delete that
file after signing in and changing the password.

Login at `http://127.0.0.1:5000/auth/login` (or the LAN URL printed at startup).

See [System-1/README.md](System-1/README.md) for configuration, data, and test details.
