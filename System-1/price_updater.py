import time
import logging
from utils.db import db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def record_price_snapshots():
    """Record current price for all companies based on owner balance"""
    while True:
        try:
            data = db._read_encrypted()
            companies = [c for c in data.get('companies', []) if c.get('is_active', True)]

            if companies:
                from models import Company, StockPriceHistory
                for c_data in companies:
                    try:
                        company = Company(**c_data)
                        price = company.current_price
                        if price >= 0:
                            StockPriceHistory.create(company.id, price)
                            logger.debug(f"Recorded price for {company.symbol}: {price:.4f} BRAD")
                    except Exception as e:
                        logger.error(f"Error recording price for company {c_data.get('id')}: {e}")

            time.sleep(60)

        except Exception as e:
            logger.error(f"Error in price snapshot loop: {e}")
            time.sleep(10)


if __name__ == "__main__":
    logger.info("Starting stock price history recorder...")
    try:
        record_price_snapshots()
    except KeyboardInterrupt:
        logger.info("Price recorder stopped")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
