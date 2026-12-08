# cfb

Chaddi Fun Bank, a Flask banking simulator for the Republic of Lania (currency: BRAD).

## Run

```bash
pip install -r System-1/requirements.txt
python run.py
```

The launcher starts the app from `System-1/` and binds to `0.0.0.0:12000` by default.
Other devices on the same Wi-Fi can use the LAN URL printed at startup, for example
`http://192.168.1.42:12000`. Allow TCP port 12000 through the host firewall if needed.
See [System-1/README.md](System-1/README.md) for configuration, LAN troubleshooting,
data, and test details.
