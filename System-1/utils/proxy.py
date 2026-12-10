"""Trusted reverse-proxy handling.

ProxyFix must only process forwarding headers from a known local proxy. A direct
LAN client can otherwise spoof ``X-Forwarded-Proto``, ``X-Forwarded-Host`` and
``X-Forwarded-For``.
"""

from __future__ import annotations

import ipaddress
import logging
import os

from werkzeug.middleware.proxy_fix import ProxyFix

logger = logging.getLogger(__name__)

DEFAULT_TRUSTED_PROXY_IPS = "127.0.0.1,127.0.0.2,::1"


def trusted_proxy_networks(raw: str | None = None) -> tuple:
    """Parse a comma-separated list of proxy IPs/CIDRs into networks."""
    if raw is None:
        raw = os.environ.get("TRUSTED_PROXY_IPS", DEFAULT_TRUSTED_PROXY_IPS)
    networks = []
    for value in str(raw or "").split(","):
        value = value.strip()
        if not value:
            continue
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid TRUSTED_PROXY_IPS entry: %s", value)
    return tuple(networks)


class SelectiveProxyFix:
    """Apply Werkzeug ProxyFix only when the immediate peer is trusted."""

    def __init__(self, app, trusted_networks=None, hops: int = 1):
        self.app = app
        self.trusted_networks = tuple(trusted_networks or ())
        self.proxy = ProxyFix(app, x_for=hops, x_proto=hops, x_host=hops,
                              x_port=hops, x_prefix=hops)

    def _trusted(self, remote_addr: str | None) -> bool:
        if not remote_addr:
            return False
        try:
            address = ipaddress.ip_address(remote_addr)
        except ValueError:
            return False
        return any(address in network for network in self.trusted_networks)

    def __call__(self, environ, start_response):
        if self._trusted(environ.get("REMOTE_ADDR")):
            return self.proxy(environ, start_response)
        return self.app(environ, start_response)
