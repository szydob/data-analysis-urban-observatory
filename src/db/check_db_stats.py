"""
Quick check of database contents
"""
import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

user = os.getenv("AZURE_SQL_USER")
pw = os.getenv("AZURE_SQL_PASSWORD")
host = os.getenv("AZURE_SQL_HOST")
db = os.getenv("AZURE_SQL_DB")

driver = "ODBC+Driver+18+for+SQL+Server"
connection_params = f"?driver={driver}&Encrypt=yes&TrustServerCertificate=no"
connection_str = f"mssql+pyodbc://{user}:{pw}@{host}:1433/{db}{connection_params}"

engine = create_engine(connection_str, pool_pre_ping=True)

with engine.connect() as conn:
    # Total observations
    result = conn.execute(text("SELECT COUNT(*) FROM [dbo].[observation]")).scalar()
    print(f"Total observations: {result:,}")
    
    # Date range
    result = conn.execute(text("""
        SELECT 
            MIN(ts) as min_date,
            MAX(ts) as max_date,
            DATEDIFF(day, MIN(ts), MAX(ts)) as days_span
        FROM [dbo].[observation]
    """)).fetchone()
    print(f"Date range: {result[0]} to {result[1]} ({result[2]} days)")
    
    # Observations per variable
    result = conn.execute(text("""
        SELECT v.code, COUNT(*) as cnt
        FROM [dbo].[observation] o
        JOIN [dbo].[variable] v ON o.variable_id = v.variable_id
        GROUP BY v.code
        ORDER BY cnt DESC
    """)).fetchall()
    print(f"\nObservations per variable:")
    for row in result:
        print(f"  {row[0]:20} {row[1]:,}")
    
    # Total sensors
    result = conn.execute(text("SELECT COUNT(*) FROM [dbo].[sensor]")).scalar()
    print(f"\nTotal sensors: {result:,}")
    
    # Total variables
    result = conn.execute(text("SELECT COUNT(*) FROM [dbo].[variable]")).scalar()
    print(f"Total variables: {result:,}")

print("\nDone!")
