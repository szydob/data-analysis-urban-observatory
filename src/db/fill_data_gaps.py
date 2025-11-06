"""
Fill data gaps identified by check_data_consistency.py.

This script reads the gaps report and fetches only missing time ranges
from the Urban Observatory API to fill holes in the database, without
re-downloading existing observations.
"""

import yaml
import os
import pandas as pd
import requests
from datetime import datetime, timedelta
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from pathlib import Path
import logging
import time
from typing import List, Dict, Tuple
from dotenv import load_dotenv

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def load_config():
    """Load database configuration from YAML file."""
    config_path = Path(__file__).parent / "db_config.yaml"
    with open(config_path, 'r') as f:
        config = yaml.safe_load(f)
    return config


def create_db_engine_with_retry(max_retries=3, initial_delay=15):
    """
    Create SQLAlchemy engine for database connection with retry logic.
    Handles Azure SQL Serverless cold start scenarios.
    """
    user = os.getenv("AZURE_SQL_USER")
    pw = os.getenv("AZURE_SQL_PASSWORD")
    host = os.getenv("AZURE_SQL_HOST")
    db = os.getenv("AZURE_SQL_DB")
    
    if not all([user, pw, host, db]):
        raise ValueError("Missing Azure SQL environment variables (AZURE_SQL_USER, AZURE_SQL_PASSWORD, AZURE_SQL_HOST, AZURE_SQL_DB)")
    
    driver = "ODBC+Driver+18+for+SQL+Server"
    connection_params = (
        f"?driver={driver}"
        f"&Encrypt=yes"
        f"&TrustServerCertificate=no"
        f"&Connection Timeout=120"
        f"&Login Timeout=120"
    )
    
    connection_str = f"mssql+pyodbc://{user}:{pw}@{host}:1433/{db}{connection_params}"
    engine = create_engine(connection_str, pool_pre_ping=True, echo=False)
    
    # Test connection with retry
    delay = initial_delay
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(f"Testing database connection (attempt {attempt}/{max_retries})...")
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info("✓ Database connection successful!")
            return engine
        except OperationalError as e:
            if "Login timeout" in str(e) or "HYT00" in str(e):
                if attempt < max_retries:
                    logger.warning(f"⚠️  Connection timeout - database may be waking up from pause")
                    logger.warning(f"   Retrying in {delay} seconds...")
                    time.sleep(delay)
                    delay *= 2  # Exponential backoff
                else:
                    logger.error(f"❌ Failed to connect after {max_retries} attempts")
                    raise
            else:
                # Different error, don't retry
                raise


def load_latest_gaps_report():
    """Load the most recent gaps report CSV file."""
    reports_dir = Path(__file__).parent / "consistency_reports"
    
    if not reports_dir.exists():
        raise FileNotFoundError(f"No consistency reports found in {reports_dir}")
    
    # Find most recent gaps file
    gap_files = list(reports_dir.glob("data_gaps_*.csv"))
    if not gap_files:
        raise FileNotFoundError("No data gaps reports found. Run check_data_consistency.py first.")
    
    latest_file = max(gap_files, key=lambda p: p.stat().st_mtime)
    logger.info(f"Loading gaps report: {latest_file}")
    
    gaps_df = pd.read_csv(latest_file)
    gaps_df['gap_start'] = pd.to_datetime(gaps_df['gap_start'])
    gaps_df['gap_end'] = pd.to_datetime(gaps_df['gap_end'])
    
    return gaps_df


def get_sensor_info(engine, sensor_id):
    """Get sensor details from database."""
    query = text("""
        SELECT sensor_id, name, latitude, longitude
        FROM sensor
        WHERE sensor_id = :sensor_id
    """)
    
    with engine.connect() as conn:
        result = conn.execute(query, {"sensor_id": sensor_id})
        row = result.fetchone()
        if row:
            return {
                'sensor_id': row[0],
                'name': row[1],
                'latitude': row[2],
                'longitude': row[3]
            }
    return None


def get_variable_info(engine, variable_id):
    """Get variable details from database."""
    query = text("""
        SELECT variable_id, name, code, units, theme
        FROM variable
        WHERE variable_id = :variable_id
    """)
    
    with engine.connect() as conn:
        result = conn.execute(query, {"variable_id": variable_id})
        row = result.fetchone()
        if row:
            return {
                'variable_id': row[0],
                'name': row[1],
                'code': row[2],
                'units': row[3],
                'theme': row[4]
            }
    return None


def fetch_api_data_for_gap(sensor_name: str, variable_name: str, 
                           start_time: datetime, end_time: datetime, config: dict) -> List[Dict]:
    """
    Fetch observations from API for a specific time gap.
    
    Returns list of observation dictionaries ready for database insertion.
    """
    api_config = config.get('api', {})
    base_url = "https://newcastle.urbanobservatory.ac.uk/api/v2.0a/sensors/data/json/"
    
    # Add buffer to time range to ensure we don't miss data
    buffer_minutes = 15
    start_time_buffered = start_time - timedelta(minutes=buffer_minutes)
    end_time_buffered = end_time + timedelta(minutes=buffer_minutes)
    
    # Format timestamps for API (ISO 8601)
    start_time_str = start_time_buffered.strftime("%Y-%m-%dT%H:%M:%S")
    end_time_str = end_time_buffered.strftime("%Y-%m-%dT%H:%M:%S")
    
    params = {
        "sensor_name": sensor_name,
        "variable": variable_name,
        "start_time": start_time_str,
        "end_time": end_time_str,
        "page_size": api_config.get('page_size', 10000)
    }
    
    # Note: brokered_by is not used as it's not stored in our database schema
    
    logger.info(f"Fetching {variable_name} from {sensor_name} ({start_time_str} to {end_time_str})...")
    
    all_observations = []
    page = 1
    timeout = api_config.get('timeout_seconds', 60)
    
    while True:
        try:
            response = requests.get(base_url, params={**params, "page": page}, timeout=timeout)
            response.raise_for_status()
            
            data = response.json()
            
            if 'data' not in data or not data['data']:
                break
            
            page_observations = data['data']
            all_observations.extend(page_observations)
            
            logger.info(f"  Page {page}: {len(page_observations)} observations")
            
            # Check if there are more pages
            if len(page_observations) < params['page_size']:
                break
            
            page += 1
            time.sleep(0.5)  # Be nice to the API
            
        except requests.exceptions.RequestException as e:
            logger.error(f"API request failed: {e}")
            break
    
    logger.info(f"Total fetched: {len(all_observations)} observations")
    return all_observations


def insert_gap_observations(engine, observations: List[Dict], sensor_id: int, variable_id: int) -> Tuple[int, int]:
    """
    Insert observations into database, skipping duplicates.
    
    Returns tuple of (inserted_count, skipped_count).
    """
    if not observations:
        return 0, 0
    
    inserted = 0
    skipped = 0
    
    with Session(engine) as session:
        for obs in observations:
            try:
                # Parse timestamp
                ts = datetime.fromisoformat(obs['time'].replace('Z', '+00:00'))
                value = float(obs['value'])
                
                # Try to insert, skip if duplicate
                insert_query = text("""
                    INSERT INTO observation (sensor_id, variable_id, ts, value)
                    SELECT :sensor_id, :variable_id, :ts, :value
                    WHERE NOT EXISTS (
                        SELECT 1 FROM observation 
                        WHERE sensor_id = :sensor_id 
                            AND variable_id = :variable_id 
                            AND ts = :ts
                    )
                """)
                
                result = session.execute(insert_query, {
                    "sensor_id": sensor_id,
                    "variable_id": variable_id,
                    "ts": ts,
                    "value": value
                })
                
                if result.rowcount > 0:
                    inserted += 1
                else:
                    skipped += 1
                    
            except Exception as e:
                logger.warning(f"Failed to insert observation: {e}")
                skipped += 1
                continue
        
        session.commit()
    
    return inserted, skipped


def fill_gaps(config, gaps_df: pd.DataFrame, limit: int = None, min_gap_hours: float = 0):
    """
    Fill data gaps by fetching from API.
    
    Args:
        config: Configuration dictionary
        gaps_df: DataFrame with gap information
        limit: Maximum number of gaps to fill (None = all)
        min_gap_hours: Only fill gaps larger than this (in hours)
    """
    engine = create_db_engine_with_retry(max_retries=3, initial_delay=15)
    
    # Filter by minimum gap size
    if min_gap_hours > 0:
        gaps_df = gaps_df[gaps_df['gap_minutes'] >= min_gap_hours * 60]
        logger.info(f"Filtering to gaps >= {min_gap_hours} hours: {len(gaps_df)} gaps remain")
    
    # Limit number of gaps if specified
    if limit:
        gaps_df = gaps_df.head(limit)
        logger.info(f"Limited to first {limit} gaps")
    
    total_gaps = len(gaps_df)
    total_inserted = 0
    total_skipped = 0
    
    logger.info(f"Starting to fill {total_gaps} gaps...")
    
    for idx, gap in gaps_df.iterrows():
        gap_num = idx + 1
        logger.info(f"\n{'='*80}")
        logger.info(f"Gap {gap_num}/{total_gaps}: {gap['sensor_name']} - {gap['variable_name']}")
        logger.info(f"  Time range: {gap['gap_start']} to {gap['gap_end']}")
        logger.info(f"  Duration: {gap['gap_minutes']/60:.1f} hours")
        logger.info(f"{'='*80}")
        
        try:
            # Fetch data from API
            observations = fetch_api_data_for_gap(
                sensor_name=gap['sensor_name'],
                variable_name=gap['variable_name'],
                start_time=gap['gap_start'],
                end_time=gap['gap_end'],
                config=config
            )
            
            if observations:
                # Insert into database
                inserted, skipped = insert_gap_observations(
                    engine=engine,
                    observations=observations,
                    sensor_id=gap['sensor_id'],
                    variable_id=gap['variable_id']
                )
                
                total_inserted += inserted
                total_skipped += skipped
                
                logger.info(f"  Result: {inserted} inserted, {skipped} skipped (duplicates)")
            else:
                logger.warning("  No data available from API for this gap")
            
        except Exception as e:
            logger.error(f"  Error filling gap: {e}", exc_info=True)
            continue
    
    # Final summary
    print("\n" + "="*80)
    print("GAP FILLING SUMMARY")
    print("="*80)
    print(f"Gaps processed: {total_gaps}")
    print(f"Total observations inserted: {total_inserted}")
    print(f"Total duplicates skipped: {total_skipped}")
    print("="*80 + "\n")
    
    if total_inserted > 0:
        logger.info("Gap filling completed successfully!")
        logger.info("Run check_data_consistency.py again to verify")
    else:
        logger.warning("No new data was inserted. Check if gaps still exist in API data.")


def main():
    """Main execution function."""
    # Load environment variables from .env file
    env_path = Path(__file__).parent.parent.parent / ".env"
    if env_path.exists():
        load_dotenv(env_path)
        logger.info(f"Loaded environment variables from {env_path}")
    else:
        logger.warning(f"No .env file found at {env_path}")
    
    try:
        # Load configuration
        config = load_config()
        
        # Load gaps report
        gaps_df = load_latest_gaps_report()
        
        print("\n" + "="*80)
        print(f"Found {len(gaps_df)} gaps to fill")
        print(f"Total gap time: {gaps_df['gap_minutes'].sum() / 60:.1f} hours")
        print("="*80 + "\n")
        
        # Ask for confirmation
        response = input("Do you want to proceed with gap filling? [y/N]: ")
        if response.lower() != 'y':
            logger.info("Gap filling cancelled by user")
            return
        
        # Optional: Ask for filters
        print("\nOptions:")
        print("1. Fill all gaps")
        print("2. Fill only gaps larger than X hours")
        print("3. Fill only first N gaps")
        choice = input("Choose option [1/2/3]: ").strip()
        
        min_gap_hours = 0
        limit = None
        
        if choice == '2':
            min_gap_hours = float(input("Minimum gap size (hours): "))
        elif choice == '3':
            limit = int(input("Number of gaps to fill: "))
        
        # Fill gaps
        fill_gaps(config, gaps_df, limit=limit, min_gap_hours=min_gap_hours)
        
    except Exception as e:
        logger.error(f"Error during gap filling: {e}", exc_info=True)
        raise


if __name__ == "__main__":
    main()
