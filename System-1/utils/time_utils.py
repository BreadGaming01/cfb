from datetime import datetime
import pytz

def utc_to_ist(utc_dt_str: str) -> str:
    """Convert UTC datetime string to IST datetime string"""
    try:
        # Parse the UTC string to datetime
        utc_dt = datetime.fromisoformat(utc_dt_str)
        
        # If datetime is naive, assume it's UTC
        if utc_dt.tzinfo is None:
            utc_dt = pytz.UTC.localize(utc_dt)
            
        # Convert to IST
        ist_tz = pytz.timezone('Asia/Kolkata')
        ist_dt = utc_dt.astimezone(ist_tz)
        
        # Format for display
        return ist_dt.strftime('%Y-%m-%d %I:%M:%S %p IST')
    except Exception:
        return utc_dt_str  # Return original string if conversion fails
