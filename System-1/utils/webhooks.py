"""Signed merchant webhook delivery with SSRF protection and audit records."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import threading
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import urlparse

from flask import current_app

from utils.db import db
from utils.security import safe_external_url

logger = logging.getLogger(__name__)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects so a public URL cannot bounce delivery to an internal host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code,
                                     'Webhook redirects are not allowed', headers, fp)


def _private_host(hostname: str) -> bool:
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(hostname, None)}
    except socket.gaierror:
        return False
    for raw in addresses:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if not ip.is_global or ip.is_multicast or ip.is_unspecified:
            return True
    return False


def _validate_webhook_url(url: str, allow_private: bool) -> str | None:
    cleaned = safe_external_url((url or '').strip())
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if not allow_private and parsed.hostname and _private_host(parsed.hostname):
        return None
    return cleaned


def validate_webhook_url(url: str) -> str | None:
    return _validate_webhook_url(
        url, bool(current_app.config.get('ALLOW_PRIVATE_WEBHOOKS')))


def _record(delivery: dict) -> None:
    with db.atomic() as data:
        rows = data.setdefault('webhook_deliveries', [])
        delivery['id'] = max([r.get('id', 0) for r in rows] + [0]) + 1
        rows.append(delivery)
        del rows[:-1000]


def _send(url: str, payload: dict, secret: str, event: str,
          owner_id: int | None = None, allow_private: bool = False) -> None:
    validated = _validate_webhook_url(url, allow_private)
    if not validated:
        _record({'url': url, 'event': event, 'payload': payload,
                 'owner_id': owner_id,
                 'created_at': datetime.utcnow().isoformat(), 'status': 'failed',
                 'status_code': None, 'error': 'Webhook URL is not public'})
        return
    url = validated
    body = json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf-8')
    headers = {
        'Content-Type': 'application/json',
        'User-Agent': 'CFB-Webhook/1.0',
        'X-CFB-Event': event,
        'X-CFB-Timestamp': str(int(datetime.utcnow().timestamp())),
    }
    if secret:
        headers['X-CFB-Signature'] = 'sha256=' + hmac.new(
            secret.encode('utf-8'), body, hashlib.sha256).hexdigest()
    record = {'url': url, 'event': event, 'payload': payload,
              'owner_id': owner_id,
              'created_at': datetime.utcnow().isoformat(), 'status': 'pending',
              'status_code': None, 'error': None}
    try:
        request = urllib.request.Request(url, data=body, headers=headers, method='POST')
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(request, timeout=8) as response:
            record['status'] = 'delivered' if 200 <= response.status < 300 else 'failed'
            record['status_code'] = response.status
    except urllib.error.HTTPError as exc:
        record['status'] = 'failed'
        record['status_code'] = exc.code
        record['error'] = str(exc)[:500]
    except Exception as exc:
        record['status'] = 'failed'
        record['error'] = str(exc)[:500]
        logger.warning('Webhook delivery failed for %s: %s', url, exc)
    _record(record)


def deliver_async(url: str, payload: dict, secret: str = '',
                  event: str = 'payment.paid', owner_id: int | None = None) -> bool:
    """Queue a signed delivery. Returns False when the URL is unsafe/invalid."""
    validated = validate_webhook_url(url)
    if not validated:
        return False
    allow_private = bool(current_app.config.get('ALLOW_PRIVATE_WEBHOOKS'))
    thread = threading.Thread(target=_send,
                              args=(validated, payload, secret, event, owner_id,
                                    allow_private), daemon=True)
    thread.start()
    return True


def recent_deliveries(limit: int = 50, owner_id: int | None = None) -> list:
    rows = db.find_all('webhook_deliveries')
    if owner_id is not None:
        rows = [row for row in rows if row.get('owner_id') == owner_id]
    rows.sort(key=lambda r: r.get('created_at', ''), reverse=True)
    return rows[:max(1, min(int(limit), 200))]
