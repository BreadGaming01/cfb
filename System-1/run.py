#!/usr/bin/env python3
"""Single-command entry point for Chaddi Fun Bank.

Usage:
    python run.py

Environment variables:
    HOST (default 0.0.0.0), PORT (default 12000), FLASK_DEBUG (0/1),
    DEV_SERVER (1 to use Flask's development server instead of waitress).
"""

from __future__ import annotations

import importlib.util
import logging
import os
import socket
import sys

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("run")


def _load_dotenv(path: str) -> None:
    """Load KEY=VALUE pairs from .env without overriding the real environment."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def _lan_addresses() -> list[str]:
    """Return non-loopback IPv4 addresses other devices on the LAN can use."""
    addresses: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addresses.add(info[4][0])
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            addresses.add(probe.getsockname()[0])
    except OSError:
        pass
    return sorted(
        address for address in addresses
        if not address.startswith("127.") and not address.startswith("169.254.")
    )


REQUIRED_MODULES = {
    "flask": "Flask",
    "flask_login": "Flask-Login",
    "cryptography": "cryptography",
    "reportlab": "reportlab",
    "PIL": "Pillow",
    "pytz": "pytz",
    "qrcode": "qrcode",
    "tenacity": "tenacity",
    "waitress": "waitress",
    "openpyxl": "openpyxl",
}


def _check_dependencies() -> list[str]:
    missing = []
    for module, package in REQUIRED_MODULES.items():
        if importlib.util.find_spec(module) is None:
            missing.append(package)
    return missing


def main() -> int:
    _load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
    if sys.version_info < (3, 9):
        print("Python 3.9 or newer is required.", file=sys.stderr)
        return 1

    missing = _check_dependencies()
    if missing:
        print(
            "Missing required dependencies: " + ", ".join(missing) +
            "\nInstall them with: python -m pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 1

    trust_proxy = os.environ.get("TRUST_PROXY", "0").strip().lower() in {"1", "true", "yes", "on"}
    default_host = "127.0.0.1" if trust_proxy else "0.0.0.0"
    host = os.environ.get("HOST", default_host).strip() or default_host
    try:
        port = int(os.environ.get("PORT", "12000"))
    except ValueError:
        print("PORT must be an integer", file=sys.stderr)
        return 1
    if not 1 <= port <= 65535:
        print("PORT must be between 1 and 65535", file=sys.stderr)
        return 1
    try:
        web_threads = max(1, int(os.environ.get("WEB_THREADS", "8")))
    except ValueError:
        print("WEB_THREADS must be an integer", file=sys.stderr)
        return 1
    try:
        proxy_hops = max(1, min(int(os.environ.get("TRUSTED_PROXY_HOPS", "1")), 10))
    except ValueError:
        proxy_hops = 1

    try:
        from app import create_app
        from utils.db import DatabaseError

        app = create_app()
    except DatabaseError as exc:
        print(f"\nDatabase error: {exc}\n", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - startup diagnostics
        logger.exception("Failed to initialise the application")
        print(f"\nStartup failed: {exc}\n", file=sys.stderr)
        return 1

    display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    lan_urls = []
    if host in {"0.0.0.0", "::"}:
        lan_urls = [f"http://{address}:{port}" for address in _lan_addresses()]
    print("=" * 68)
    print("  Chaddi Fun Bank")
    public_base_url = (os.environ.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    print(f"  Listening on http://{display_host}:{port} (bound to {host})")
    print(f"  Health check: http://{display_host}:{port}/health")
    if public_base_url:
        print(f"  Public URL: {public_base_url}")
    if trust_proxy:
        print("  Reverse-proxy headers: trusted only from "
              f"{os.environ.get('TRUSTED_PROXY_IPS', '127.0.0.1,127.0.0.2,::1')}")
    if lan_urls:
        print("  LAN access (same Wi-Fi/network):")
        for url in lan_urls:
            print(f"    {url}")
    elif host not in {"0.0.0.0", "::"}:
        print(f"  LAN access requires HOST=0.0.0.0 (currently bound to {host}).")
    print(f"  If another device cannot connect, allow TCP port {port} through the firewall.")
    print("  Press Ctrl+C to stop")
    print("=" * 68, flush=True)

    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    use_dev_server = debug or os.environ.get("DEV_SERVER", "0") == "1"

    try:
        if not use_dev_server:
            try:
                from waitress import serve
                waitress_options = {
                    "host": host,
                    "port": port,
                    "threads": web_threads,
                }
                if trust_proxy:
                    # Waitress clears X-Forwarded-* by default. Tell it which
                    # immediate peer is trusted and which headers it may use.
                    waitress_options.update(
                        trusted_proxy=(os.environ.get("WAITRESS_TRUSTED_PROXY", "127.0.0.1").strip()
                                       or "127.0.0.1"),
                        trusted_proxy_count=proxy_hops,
                        trusted_proxy_headers={
                            "x-forwarded-for",
                            "x-forwarded-host",
                            "x-forwarded-proto",
                            "x-forwarded-port",
                        },
                        clear_untrusted_proxy_headers=True,
                    )
                serve(app, **waitress_options)
                return 0
            except ImportError:
                logger.warning("waitress is not installed; falling back to Flask's server")

        app.run(host=host, port=port, debug=debug, threaded=True, use_reloader=False)
        return 0
    except OSError as exc:
        if getattr(exc, "errno", None) in (48, 98):
            print(
                f"\nPort {port} is already in use. Stop the other process or run "
                f"PORT={port + 1} python run.py\n",
                file=sys.stderr,
            )
            return 1
        raise


if __name__ == "__main__":
    raise SystemExit(main())
