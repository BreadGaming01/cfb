# cfb

Chaddi Fun Bank, a Flask banking simulator for the Republic of Lania (currency: BRAD).

## Run

```bash
pip install -r System-1/requirements.txt
python run.py
```

The launcher starts the app from `System-1/` and binds to `0.0.0.0:5000` by default.
Other devices on the same Wi-Fi can use the LAN URL printed at startup, for example
`http://192.168.1.42:5000`. Allow TCP port 5000 through the host firewall if needed.
Logins are persistent, and the transfer page includes a phone-camera QR fallback that
works over plain HTTP. See [System-1/README.md](System-1/README.md) for configuration,
LAN and port-forwarding troubleshooting, camera behavior, data, and test details.
