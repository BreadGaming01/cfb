#!/usr/bin/env python3
"""
Automatic Salary Processor
Runs every 12 hours to process salary payments for eligible users
"""

import time
import threading
import logging
from datetime import datetime
from models import User

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class SalaryProcessor:
    def __init__(self):
        self.running = False
        self.thread = None
        
    def start(self):
        """Start the salary processor in a background thread"""
        if self.running:
            logger.warning("Salary processor is already running")
            return
            
        self.running = True
        self.thread = threading.Thread(target=self._run_processor, daemon=True)
        self.thread.start()
        logger.info("Salary processor started successfully")
        
    def stop(self):
        """Stop the salary processor"""
        self.running = False
        if self.thread:
            self.thread.join()
        logger.info("Salary processor stopped")
        
    def _run_processor(self):
        """Main processor loop"""
        logger.info("Starting salary processor loop")
        
        while self.running:
            try:
                # Process salary payments
                results = User.process_all_salary_payments()
                
                if results['processed'] > 0 or results['failed'] > 0 or results['insufficient_funds'] > 0:
                    logger.info(f"Salary processing completed: "
                              f"Processed: {results['processed']}, "
                              f"Failed: {results['failed']}, "
                              f"Insufficient funds: {results['insufficient_funds']}")
                    
                    # Log details
                    for detail in results['details']:
                        logger.info(f"  - {detail}")
                else:
                    logger.debug("No salary payments were due")
                
                # Wait for 12 hours (43200 seconds) or until stopped
                # For testing, you can change this to a smaller value like 60 seconds
                wait_time = 43200  # 12 hours
                start_wait = time.time()
                
                while self.running and (time.time() - start_wait) < wait_time:
                    time.sleep(60)  # Check every minute if we should stop
                    
            except Exception as e:
                logger.error(f"Error in salary processor: {e}")
                # Wait 5 minutes before retrying on error
                time.sleep(300)

# Global processor instance
salary_processor = SalaryProcessor()

def start_salary_processor():
    """Start the global salary processor"""
    salary_processor.start()

def stop_salary_processor():
    """Stop the global salary processor"""
    salary_processor.stop()

def process_salaries_now():
    """Manually trigger salary processing (for testing)"""
    try:
        results = User.process_all_salary_payments()
        logger.info(f"Manual salary processing: {results}")
        return results
    except Exception as e:
        logger.error(f"Manual salary processing failed: {e}")
        return {"error": str(e)}

if __name__ == "__main__":
    # For testing - run the processor with shorter intervals
    logger.info("Starting salary processor in test mode (60 second intervals)")
    
    # Modify for testing
    class TestSalaryProcessor(SalaryProcessor):
        def _run_processor(self):
            logger.info("Starting test salary processor loop (60 second intervals)")
            
            while self.running:
                try:
                    results = User.process_all_salary_payments()
                    
                    if results['processed'] > 0 or results['failed'] > 0 or results['insufficient_funds'] > 0:
                        logger.info(f"Test salary processing: {results}")
                    else:
                        logger.debug("No salary payments due in test mode")
                    
                    # Wait 60 seconds for testing
                    start_wait = time.time()
                    while self.running and (time.time() - start_wait) < 60:
                        time.sleep(5)
                        
                except Exception as e:
                    logger.error(f"Error in test salary processor: {e}")
                    time.sleep(30)
    
    test_processor = TestSalaryProcessor()
    
    try:
        test_processor.start()
        
        # Keep running until interrupted
        while True:
            time.sleep(1)
            
    except KeyboardInterrupt:
        logger.info("Received interrupt signal, stopping...")
        test_processor.stop()
        logger.info("Test salary processor stopped")