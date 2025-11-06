"""
Detailed analysis of specific day - hourly breakdown and variable coverage.
"""

import os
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


def analyze_day(date_str: str):
    """Analyze specific day - hourly counts and variable breakdown."""
    engine = create_db_engine()
    
    with Session(engine) as session:
        # Hourly breakdown
        print(f"\n{'='*60}")
        print(f"Analysis for {date_str}")
        print(f"{'='*60}\n")
        
        print(f"Hourly observation counts:\n")
        print(f"{'Hour':<10} {'Count':>10}")
        print("-" * 25)
        
        hourly = session.execute(text("""
            SELECT 
                DATEPART(HOUR, ts) as hour,
                COUNT(*) as count
            FROM observation
            WHERE CAST(ts AS DATE) = :date
            GROUP BY DATEPART(HOUR, ts)
            ORDER BY DATEPART(HOUR, ts)
        """), {"date": date_str}).fetchall()
        
        for row in hourly:
            print(f"{row[0]:02d}:00      {row[1]:>10,}")
        
        # Variable breakdown
        print(f"\n\nVariable breakdown for {date_str}:\n")
        print(f"{'Variable':<25} {'Count':>10}")
        print("-" * 40)
        
        variables = session.execute(text("""
            SELECT 
                v.code,
                COUNT(*) as count
            FROM observation o
            JOIN variable v ON o.variable_id = v.variable_id
            WHERE CAST(o.ts AS DATE) = :date
            GROUP BY v.code
            ORDER BY COUNT(*) DESC
        """), {"date": date_str}).fetchall()
        
        for row in variables:
            print(f"{row[0]:<25} {row[1]:>10,}")
        
        print(f"\n{'='*60}\n")


if __name__ == "__main__":
    import sys
    
    # Analyze a "low" day and a "high" day for comparison
    print("COMPARING LOW vs HIGH DATA DAYS:")
    
    print("\n\n📊 LOW DATA DAY (Oct 15):")
    analyze_day("2025-10-15")
    
    print("\n\n📊 HIGH DATA DAY (Oct 30):")
    analyze_day("2025-10-30")
