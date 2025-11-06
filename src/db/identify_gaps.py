"""
Identify days that need backfilling (< 500k observations).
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


def identify_gaps():
    """Identify days needing backfill."""
    engine = create_db_engine()
    
    with Session(engine) as session:
        daily_counts = session.execute(text("""
            SELECT 
                CAST(ts AS DATE) as date,
                COUNT(*) as count
            FROM observation
            GROUP BY CAST(ts AS DATE)
            ORDER BY CAST(ts AS DATE)
        """)).fetchall()
        
        if not daily_counts:
            print("No data in database yet.")
            return
        
        # Find the maximum daily count as reference for "complete" day
        max_count = max(count for _, count in daily_counts)
        # Use 70% of max as threshold for "incomplete" day
        THRESHOLD = int(max_count * 0.70)
        
        print(f"Daily count analysis:")
        print(f"  Max daily count: {max_count:,} (reference for complete day)")
        print(f"  Threshold for incomplete: < {THRESHOLD:,} ({70}% of max)")
        print(f"\nDays needing backfill:\n")
        print(f"{'Date':<12} {'Current':>12} {'Missing':>12} {'% Complete':>12}")
        print("-" * 52)
        
        needs_backfill = []
        
        for date, count in daily_counts:
            if count < THRESHOLD:
                missing = max_count - count
                pct = (count / max_count) * 100
                print(f"{date} {count:>12,} {missing:>12,} {pct:>11.1f}%")
                needs_backfill.append((date, count))
        
        print("\n" + "="*52)
        print(f"Total days needing backfill: {len(needs_backfill)} / {len(daily_counts)}")
        
        if needs_backfill:
            first_gap = needs_backfill[0][0]
            last_gap = needs_backfill[-1][0]
            days_span = (last_gap - first_gap).days + 1
            
            print(f"\nDate range to backfill: {first_gap} to {last_gap} ({days_span} days)")
            
            total_missing = sum(max_count - count for _, count in needs_backfill)
            print(f"Estimated missing observations: ~{total_missing:,}")


if __name__ == "__main__":
    identify_gaps()
