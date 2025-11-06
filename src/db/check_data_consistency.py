"""
Check data consistency and identify gaps in observations.

This script analyzes the database for missing observations by:
1. Checking expected vs actual observation counts for each sensor-variable pair
2. Identifying unnatural gaps in timestamps (longer than expected frequency)
3. Generating a report of data gaps for targeted backfilling

Configuration is read from db_config.yaml (consistency_check section).
"""

import yaml
import os
import time
from datetime import datetime, timedelta
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from pathlib import Path
import pandas as pd
import logging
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


def get_active_sensor_variables(engine, days_back):
    """Get list of sensor-variable combinations that have recent data."""
    query = text("""
        SELECT DISTINCT 
            s.sensor_id,
            s.name as sensor_name,
            v.variable_id,
            v.name as variable_name,
            v.code as variable_code,
            COUNT(o.observation_id) as observation_count,
            MIN(o.ts) as first_ts,
            MAX(o.ts) as last_ts
        FROM observation o
        JOIN sensor s ON o.sensor_id = s.sensor_id
        JOIN variable v ON o.variable_id = v.variable_id
        WHERE o.ts >= DATEADD(day, :days_back, GETUTCDATE())
        GROUP BY s.sensor_id, s.name, v.variable_id, v.name, v.code
        HAVING COUNT(o.observation_id) > 0
        ORDER BY s.sensor_id, v.variable_id
    """)
    
    with engine.connect() as conn:
        result = conn.execute(query, {"days_back": -days_back})
        return pd.DataFrame(result.fetchall(), columns=result.keys())


def find_timestamp_gaps(engine, sensor_id, variable_id, days_back, max_gap_minutes=120):
    """
    Find gaps in timestamps for a specific sensor-variable combination.
    
    A gap is defined as a time difference between consecutive observations
    that exceeds max_gap_minutes.
    """
    query = text("""
        WITH ordered_observations AS (
            SELECT 
                ts,
                LAG(ts) OVER (ORDER BY ts) as prev_ts
            FROM observation
            WHERE sensor_id = :sensor_id 
                AND variable_id = :variable_id
                AND ts >= DATEADD(day, :days_back, GETUTCDATE())
        )
        SELECT 
            prev_ts as gap_start,
            ts as gap_end,
            DATEDIFF(minute, prev_ts, ts) as gap_minutes
        FROM ordered_observations
        WHERE prev_ts IS NOT NULL
            AND DATEDIFF(minute, prev_ts, ts) > :max_gap_minutes
        ORDER BY prev_ts
    """)
    
    with engine.connect() as conn:
        result = conn.execute(query, {
            "sensor_id": sensor_id,
            "variable_id": variable_id,
            "days_back": -days_back,
            "max_gap_minutes": max_gap_minutes
        })
        return pd.DataFrame(result.fetchall(), columns=result.keys())


def check_expected_frequency(engine, sensor_id, variable_id, days_back):
    """
    Calculate actual observation frequency and compare with expected.
    
    Returns statistics about observation frequency.
    """
    query = text("""
        WITH time_diffs AS (
            SELECT 
                DATEDIFF(minute, 
                    LAG(ts) OVER (ORDER BY ts), 
                    ts
                ) as minutes_between
            FROM observation
            WHERE sensor_id = :sensor_id 
                AND variable_id = :variable_id
                AND ts >= DATEADD(day, :days_back, GETUTCDATE())
        )
        SELECT 
            AVG(minutes_between) as avg_minutes,
            MIN(minutes_between) as min_minutes,
            MAX(minutes_between) as max_minutes,
            STDEV(minutes_between) as stddev_minutes,
            COUNT(*) as sample_count
        FROM time_diffs
        WHERE minutes_between IS NOT NULL
    """)
    
    with engine.connect() as conn:
        result = conn.execute(query, {
            "sensor_id": sensor_id,
            "variable_id": variable_id,
            "days_back": -days_back
        })
        row = result.fetchone()
        if row and row[0] is not None:
            return {
                'avg_minutes': float(row[0]),
                'min_minutes': int(row[1]),
                'max_minutes': int(row[2]),
                'stddev_minutes': float(row[3]) if row[3] else 0,
                'sample_count': int(row[4])
            }
        return None


def generate_consistency_report(config):
    """Generate full consistency report for configured time period."""
    logger.info("Starting data consistency check...")
    
    # Get configuration
    consistency_config = config.get('consistency_check', {})
    days_back = consistency_config.get('days_back', 7)
    max_gap_minutes = consistency_config.get('max_gap_minutes', 120)
    min_observations = consistency_config.get('min_observations', 10)
    
    logger.info(f"Checking last {days_back} days for gaps > {max_gap_minutes} minutes")
    
    # Create database connection with retry
    engine = create_db_engine_with_retry(max_retries=3, initial_delay=15)
    
    # Get active sensor-variable combinations
    logger.info("Fetching active sensor-variable combinations...")
    active_combos = get_active_sensor_variables(engine, days_back)
    logger.info(f"Found {len(active_combos)} active sensor-variable combinations")
    
    # Filter by minimum observations
    active_combos = active_combos[active_combos['observation_count'] >= min_observations]
    logger.info(f"After filtering: {len(active_combos)} combinations with >= {min_observations} observations")
    
    # Analyze each combination
    all_gaps = []
    frequency_stats = []
    
    for idx, row in active_combos.iterrows():
        sensor_id = row['sensor_id']
        variable_id = row['variable_id']
        sensor_name = row['sensor_name']
        variable_name = row['variable_name']
        
        logger.info(f"Analyzing {sensor_name} - {variable_name} (sensor={sensor_id}, var={variable_id})...")
        
        # Check frequency
        freq_stats = check_expected_frequency(engine, sensor_id, variable_id, days_back)
        if freq_stats:
            frequency_stats.append({
                'sensor_id': sensor_id,
                'sensor_name': sensor_name,
                'variable_id': variable_id,
                'variable_name': variable_name,
                'variable_code': row['variable_code'],
                'total_observations': row['observation_count'],
                **freq_stats
            })
        
        # Find gaps
        gaps = find_timestamp_gaps(engine, sensor_id, variable_id, days_back, max_gap_minutes)
        if len(gaps) > 0:
            gaps['sensor_id'] = sensor_id
            gaps['sensor_name'] = sensor_name
            gaps['variable_id'] = variable_id
            gaps['variable_name'] = variable_name
            gaps['variable_code'] = row['variable_code']
            all_gaps.append(gaps)
            logger.warning(f"  Found {len(gaps)} gaps!")
    
    # Combine results
    if all_gaps:
        gaps_df = pd.concat(all_gaps, ignore_index=True)
        gaps_df = gaps_df.sort_values(['gap_minutes', 'sensor_id', 'variable_id'], ascending=[False, True, True])
    else:
        gaps_df = pd.DataFrame()
    
    freq_df = pd.DataFrame(frequency_stats)
    
    # Save reports
    output_dir = Path(__file__).parent / "consistency_reports"
    output_dir.mkdir(exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    if not gaps_df.empty:
        gaps_file = output_dir / f"data_gaps_{timestamp}.csv"
        gaps_df.to_csv(gaps_file, index=False)
        logger.info(f"Gaps report saved to: {gaps_file}")
        logger.info(f"Total gaps found: {len(gaps_df)}")
        logger.info(f"Total gap time: {gaps_df['gap_minutes'].sum() / 60:.1f} hours")
    else:
        logger.info("No gaps found!")
    
    if not freq_df.empty:
        freq_file = output_dir / f"frequency_stats_{timestamp}.csv"
        freq_df.to_csv(freq_file, index=False)
        logger.info(f"Frequency statistics saved to: {freq_file}")
    
    # Print summary
    print("\n" + "="*80)
    print("DATA CONSISTENCY SUMMARY")
    print("="*80)
    print(f"Analysis period: Last {days_back} days")
    print(f"Active combinations analyzed: {len(active_combos)}")
    print(f"Gaps found (> {max_gap_minutes} min): {len(gaps_df)}")
    
    if not gaps_df.empty:
        print(f"\nLargest gaps:")
        top_gaps = gaps_df.nlargest(5, 'gap_minutes')[['sensor_name', 'variable_name', 'gap_start', 'gap_end', 'gap_minutes']]
        for _, gap in top_gaps.iterrows():
            print(f"  {gap['sensor_name']} - {gap['variable_name']}: "
                  f"{gap['gap_minutes']/60:.1f}h ({gap['gap_start']} to {gap['gap_end']})")
    
    if not freq_df.empty:
        print(f"\nObservation frequency summary:")
        print(f"  Average frequency: {freq_df['avg_minutes'].mean():.1f} minutes")
        print(f"  Most frequent: {freq_df['avg_minutes'].min():.1f} minutes")
        print(f"  Least frequent: {freq_df['avg_minutes'].max():.1f} minutes")
    
    print("="*80 + "\n")
    
    return gaps_df, freq_df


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
        config = load_config()
        gaps_df, freq_df = generate_consistency_report(config)
        
        if not gaps_df.empty:
            logger.info("Run fill_data_gaps.py to backfill identified gaps")
        else:
            logger.info("Data is consistent - no gaps to fill!")
            
    except Exception as e:
        logger.error(f"Error during consistency check: {e}", exc_info=True)
        raise


if __name__ == "__main__":
    main()
