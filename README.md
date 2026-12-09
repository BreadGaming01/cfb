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
HOST=127.0.0.1 PORT=12000 python3 System-1/run.py
```

### Without virtual environment

```bash
cd /workspace/System-1
HOST=127.0.0.1 PORT=12000 python3 run.py
```

The app starts at `http://127.0.0.1:12000/`.

### Default admin credentials

- **Email**: `admin@bank.com`
- **Password**: `admin`

Login at `http://127.0.0.1:12000/auth/login`.

See [System-1/README.md](System-1/README.md) for configuration, data, and test details.