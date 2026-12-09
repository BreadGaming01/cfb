"""Background recorder for company share-price history."""

from __future__ import annotations

import logging
import math
import os
import threading
import time

from utils.db import db

logger = logging.getLogger(__name__)

_recorder_started = False
_recorder_lock = threading.Lock()


def record_price_snapshots(stop_event: threading.Event | None = None, interval: int = 60) -> None:
    stop_event = stop_event or threading.Event()
    while not stop_event.is_set():
        try:
            data = db._read_encrypted()
            companies = [c for c in data.get("companies", []) if c.get("is_active", True)]
            if companies:
                from models import Company, StockPriceHistory

                for company_data in companies:
                    try:
                        company = Company(**company_data)
                        price = company.current_price
                        if math.isfinite(price) and price >= 0:
                            StockPriceHistory.create(company.id, price)
                    except Exception as exc:
                        logger.error("Error recording price for company %s: %s", company_data.get("id"), exc)
        except Exception as exc:
            logger.error("Error in price snapshot loop: %s", exc)
        stop_event.wait(max(10, interval))


def start_price_recorder() -> bool:
    """Start the recorder once per process. Returns True if started."""
    global _recorder_started
    with _recorder_lock:
        if _recorder_started:
            return False
        interval = int(os.environ.get("PRICE_RECORD_INTERVAL", "60"))
        thread = threading.Thread(
            target=record_price_snapshots,
            kwargs={"interval": interval},
            name="price-recorder",
            daemon=True,
        )
        thread.start()
        _recorder_started = True
        logger.info("Stock price recorder started (interval=%ss)", interval)
        return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    start_price_recorder()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("Price recorder stopped")
