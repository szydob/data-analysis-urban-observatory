"""
Update Variable table with theme and units metadata
"""

import os
import sys
from pathlib import Path
from sqlalchemy.orm import Session
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

sys.path.append(str(Path(__file__).parent))
from db_creation.db_creation import Variable

load_dotenv()


# Variable metadata: code -> (theme, units)
VARIABLE_METADATA = {
    # Air Quality
    "NO2": ("Air Quality", "µg/m³"),
    "PM10": ("Air Quality", "µg/m³"),
    "PM2.5": ("Air Quality", "µg/m³"),
    "PM1": ("Air Quality", "µg/m³"),
    "PM 4": ("Air Quality", "µg/m³"),
    "O3": ("Air Quality", "µg/m³"),
    "CO": ("Air Quality", "ppm"),
    "NO": ("Air Quality", "µg/m³"),
    "NOx": ("Air Quality", "µg/m³"),
    "Particle Count": ("Air Quality", "count"),
    
    # Weather
    "Temperature": ("Weather", "°C"),
    "Humidity": ("Weather", "%"),
    "Pressure": ("Weather", "hPa"),
    "Wind Speed": ("Weather", "m/s"),
    "Wind Direction": ("Weather", "degrees"),
    "Rain": ("Weather", "mm"),
    "Visibility": ("Weather", "m"),
    
    # Traffic
    "Journey Time": ("Traffic", "seconds"),
    "Plates In": ("Traffic", "count"),
    "Plates Out": ("Traffic", "count"),
    "Plates Matching": ("Traffic", "count"),
    
    # People
    "Walking": ("People", "count"),
    
    # Noise
    "Sound": ("Noise", "dB"),
    
    # Sensor Internal (not really needed but let's add them)
    "Battery": ("Sensor", "V"),
    "Internal Temperature": ("Sensor", "°C"),
    "Internal Humidity": ("Sensor", "%"),
    
    # Water (będziemy filtrować, ale dodajmy na wszelki wypadek)
    "Water Level": ("Water", "m"),
    "Relative Water Level": ("Water", "m"),
}


def create_db_engine():
    """Create SQLAlchemy engine for Azure SQL Database."""
    user = os.getenv("AZURE_SQL_USER")
    pw = os.getenv("AZURE_SQL_PASSWORD")
    host = os.getenv("AZURE_SQL_HOST")
    db = os.getenv("AZURE_SQL_DB")
    
    if not all([user, pw, host, db]):
        raise ValueError("Missing Azure SQL environment variables")
    
    driver = "ODBC+Driver+18+for+SQL+Server"
    connection_params = (
        f"?driver={driver}"
        f"&Encrypt=yes"
        f"&TrustServerCertificate=no"
        f"&Connection Timeout=60"
        f"&Login Timeout=60"
    )
    
    connection_str = f"mssql+pyodbc://{user}:{pw}@{host}:1433/{db}{connection_params}"
    
    engine = create_engine(connection_str, pool_pre_ping=True)
    
    print("Testing database connection...")
    with engine.connect() as conn:
        result = conn.execute(text("SELECT 1")).scalar()
        if result == 1:
            print("  ✓ Database connection successful!")
    
    return engine


def update_variable_metadata(engine):
    """Update Variable table with theme and units."""
    print("\nUpdating Variable table with metadata...")
    
    with Session(engine) as session:
        variables = session.query(Variable).all()
        
        print(f"Found {len(variables)} variables in database")
        
        updated = 0
        not_found = []
        
        for var in variables:
            if var.code in VARIABLE_METADATA:
                theme, units = VARIABLE_METADATA[var.code]
                
                # Update if empty or different
                if not var.theme or not var.units or var.theme != theme or var.units != units:
                    var.theme = theme
                    var.units = units
                    var.name = var.code  # Ensure name matches code
                    updated += 1
                    print(f"  ✓ Updated: {var.code:25} -> theme={theme:15} units={units}")
            else:
                not_found.append(var.code)
                print(f"  ⚠ No metadata for: {var.code}")
        
        if updated > 0:
            session.commit()
            print(f"\n✓ Updated {updated} variables")
        else:
            print("\n✓ No updates needed")
        
        if not_found:
            print(f"\n⚠ Variables without metadata: {not_found}")
            print("  (These will keep their existing theme/units)")


def main():
    print("=" * 80)
    print("UPDATE VARIABLE METADATA")
    print("=" * 80)
    
    try:
        engine = create_db_engine()
        update_variable_metadata(engine)
        
        print("\n" + "=" * 80)
        print("✓ Update complete!")
        print("=" * 80)
        return 0
        
    except Exception as e:
        print(f"\n✗ Update failed: {type(e).__name__}")
        print(f"Error: {str(e)}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit(main())
