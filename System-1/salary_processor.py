#!/usr/bin/env python3
"""Background processor for company salaries and recurring autopay."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

from models import AutopaySchedule, EmploymentContract, User

logger = logging.getLogger(__name__)


class SalaryProcessor:
    def __init__(self):
        self.running = False
        self.thread = None
        self._last_legacy_run = 0.0

    def start(self):
        if self.running:
            logger.warning("Salary processor is already running")
            return
        self.running = True
        self.thread = threading.Thread(target=self._run_processor, daemon=True,
                                       name="cfb-payroll")
        self.thread.start()
        logger.info("Salary and autopay processor started")

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=5)
        logger.info("Salary processor stopped")

    def _run_processor(self):
        while self.running:
            try:
                contract_results = EmploymentContract.process_due()
                if contract_results["paid"] or contract_results["failed"]:
                    logger.info("Company payroll: %s paid, %s failed, %s insufficient",
                                contract_results["paid"], contract_results["failed"],
                                contract_results["insufficient"])
                autopay_results = AutopaySchedule.process_due()
                if autopay_results["paid"] or autopay_results["failed"]:
                    logger.info("Autopay: %s paid, %s failed",
                                autopay_results["paid"], autopay_results["failed"])
                # Legacy admin salary rules still run, but only every 12 hours.
                now = time.monotonic()
                if now - self._last_legacy_run >= 43200:
                    legacy = User.process_all_salary_payments()
                    self._last_legacy_run = now
                    if legacy.get("processed") or legacy.get("failed"):
                        logger.info("Legacy salary processing: %s", legacy)
            except Exception:
                logger.exception("Payroll processor iteration failed")
            for _ in range(6):
                if not self.running:
                    break
                time.sleep(10)


salary_processor = SalaryProcessor()


def start_salary_processor():
    salary_processor.start()


def stop_salary_processor():
    salary_processor.stop()


def process_salaries_now():
    try:
        contracts = EmploymentContract.process_due()
        autopay = AutopaySchedule.process_due()
        return {"contracts": contracts, "autopay": autopay,
                "legacy": User.process_all_salary_payments()}
    except Exception as exc:
        logger.exception("Manual payroll processing failed")
        return {"error": str(exc)}


if __name__ == "__main__":
    salary_processor.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        salary_processor.stop()
