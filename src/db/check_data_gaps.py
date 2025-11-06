"""
Check for gaps in observation data - shows daily counts to identify missing periods.
"""

import os
from datetime import datetime, timedelta
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from dotenv import load_dotenv

load_dotenv()


def create_db_engine():
    """Create database engine with credentials from environment."""
    user = os.getenv("AZURE_SQL_USER")
    pw = os.getenv("AZURE_SQL_PASSWORD")
    host = os.getenv("AZURE_SQL_HOST")
    db = os.getenv("AZURE_SQL_DB")
    
    if not all([user, pw, host, db]):
        raise ValueError("Missing Azure SQL environment variables")
    
    driver = "ODBC+Driver+18+for+SQL+Server"
    connection_string = (
        f"mssql+pyodbc://{user}:{pw}@{host}/{db}"
        f"?driver={driver}"
        f"&Encrypt=yes"
        f"&TrustServerCertificate=no"
        f"&Connection Timeout=30"
    )
    
    return create_engine(connection_string, pool_pre_ping=True)


def check_data_gaps():
    """Check for gaps in data by showing daily observation counts."""
    engine = create_db_engine()
    
    with Session(engine) as session:
        # Get date range
        result = session.execute(text("""
            SELECT 
                MIN(ts) as min_date,
                MAX(ts) as max_date
            FROM observation
        """)).fetchone()
        
        min_date = result[0]
        max_date = result[1]
        
        print(f"Data range: {min_date} to {max_date}")
        print(f"\nDaily observation counts:\n")
        print(f"{'Date':<12} {'Count':>10} {'Status':<20}")
        print("-" * 45)
        
        # Get daily counts
        daily_counts = session.execute(text("""
            SELECT 
                CAST(ts AS DATE) as date,
                COUNT(*) as count
            FROM observation
            GROUP BY CAST(ts AS DATE)
            ORDER BY CAST(ts AS DATE)
        """)).fetchall()
        
        # Convert to dict for easy lookup
        counts_dict = {row[0]: row[1] for row in daily_counts}
        
        # Check each day in range
        current_date = min_date.date()
        max_date_only = max_date.date()
        
        total_days = 0
        days_with_data = 0
        days_with_gaps = 0
        
        while current_date <= max_date_only:
            count = counts_dict.get(current_date, 0)
            total_days += 1
            
            if count == 0:
                status = "❌ NO DATA"
                days_with_gaps += 1
            elif count < 10000:
                status = "⚠️  LOW (<10k)"
                days_with_data += 1
                days_with_gaps += 1
            else:
                status = "✓ OK"
                days_with_data += 1
            
            print(f"{current_date} {count:>10,} {status}")
            current_date += timedelta(days=1)
        
        print("-" * 45)
        print(f"\nSummary:")
        print(f"  Total days in range: {total_days}")
        print(f"  Days with data: {days_with_data}")
        print(f"  Days with no/low data: {days_with_gaps}")
        print(f"  Coverage: {(days_with_data/total_days)*100:.1f}%")


if __name__ == "__main__":
    check_data_gaps()
