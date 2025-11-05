"""
Urban Observatory CSV Bulk Ingestion
Reads CSV files from a folder, combines them, and loads into database
Same ingestion logic as api_data_ingestion.py for consistency
"""

import os
import sys
import yaml
import pandas as pd
import traceback
from datetime import datetime
from pathlib import Path
from tqdm import tqdm
from sqlalchemy.orm import Session
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

# Add parent directory to path for imports
sys.path.append(str(Path(__file__).parent))

from db_creation.db_creation import Sensor, Variable, Location, Observation, SensorVariable, SensorLocation

# Load environment variables
load_dotenv()


# ============================================================================
# CONFIGURATION
# ============================================================================

def load_config(config_path: str = None) -> dict:
    """Load configuration from YAML file."""
    if config_path is None:
        script_dir = Path(__file__)
        config_path = script_dir.parent / "db_config.yaml"
    
    config_path = Path(config_path)
    
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")
    
    with open(config_path, 'r') as f:
        config = yaml.safe_load(f)
    
    print(f"Configuration loaded from: {config_path}")
    return config


# ============================================================================
# CSV LOADING
# ============================================================================

def load_csv_files(csv_dir: Path, pattern: str = "*.csv") -> pd.DataFrame:
    """
    Load and combine all CSV files from a directory.
    
    Args:
        csv_dir: Directory containing CSV files
        pattern: File pattern to match (default: *.csv)
        
    Returns:
        Combined DataFrame
    """
    csv_files = list(csv_dir.glob(pattern))
    
    if not csv_files:
        raise FileNotFoundError(f"No CSV files found in {csv_dir} matching pattern '{pattern}'")
    
    print(f"\nFound {len(csv_files)} CSV file(s) in {csv_dir}:")
    for f in csv_files:
        size_mb = f.stat().st_size / 1024 / 1024
        print(f"  - {f.name} ({size_mb:.2f} MB)")
    
    print("\nLoading and combining CSV files...")
    dfs = []
    total_rows = 0
    
    for csv_file in tqdm(csv_files, desc="Loading CSVs", unit=" file"):
        try:
            df = pd.read_csv(csv_file)
            dfs.append(df)
            total_rows += len(df)
            print(f"  ✓ {csv_file.name}: {len(df):,} rows")
        except Exception as e:
            print(f"  ✗ Failed to load {csv_file.name}: {e}")
            continue
    
    if not dfs:
        raise ValueError("No CSV files could be loaded successfully")
    
    print(f"\nCombining {len(dfs)} DataFrames...")
    combined_df = pd.concat(dfs, ignore_index=True, sort=False)
    
    print(f"  ✓ Combined DataFrame: {len(combined_df):,} total rows")
    
    # Remove duplicates based on key columns
    before_dedup = len(combined_df)
    if all(col in combined_df.columns for col in ['Sensor_Name', 'Variable', 'Timestamp']):
        combined_df = combined_df.drop_duplicates(subset=['Sensor_Name', 'Variable', 'Timestamp'], keep='first')
        after_dedup = len(combined_df)
        if before_dedup != after_dedup:
            print(f"  ℹ Removed {before_dedup - after_dedup:,} duplicate rows")
    
    return combined_df


# ============================================================================
# DATABASE CONNECTION
# ============================================================================

def create_db_engine(config: dict):
    """Create SQLAlchemy engine for Azure SQL Database."""
    user = os.getenv("AZURE_SQL_USER")
    pw = os.getenv("AZURE_SQL_PASSWORD")
    host = os.getenv("AZURE_SQL_HOST")
    db = os.getenv("AZURE_SQL_DB")
    
    if not all([user, pw, host, db]):
        print("\nERROR: Missing Azure SQL environment variables!")
        print("Required: AZURE_SQL_USER, AZURE_SQL_PASSWORD, AZURE_SQL_HOST, AZURE_SQL_DB")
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
    
    db_config = config['database']
    
    print(f"\nConnecting to Azure SQL: {host}/{db}")
    
    engine = create_engine(
        connection_str,
        echo=db_config.get('echo_sql', False),
        pool_size=db_config.get('connection_pool_size', 5),
        pool_timeout=db_config.get('connection_pool_timeout', 30),
        pool_pre_ping=True
    )
    
    print("Testing database connection...")
    with engine.connect() as conn:
        result = conn.execute(text("SELECT 1")).scalar()
        if result == 1:
            print("  ✓ Database connection successful!")
    
    return engine


# ============================================================================
# DATA INGESTION (Same logic as api_data_ingestion.py)
# ============================================================================

def ingest_csv_chunk(engine, chunk_df: pd.DataFrame, chunk_num: int) -> int:
    """
    Ingest a chunk of CSV data into database.
    Same logic as api_data_ingestion.py for consistency.
    
    Returns:
        Number of observations ingested
    """
    if chunk_df.empty:
        return 0
    
    with Session(engine) as session:
        # Load existing IDs (light caching per chunk)
        db_sensors = {s.sensor_id for s in session.query(Sensor.sensor_id).all()}
        db_variables = {v.code: v.variable_id for v in session.query(Variable).all()}
        db_locations = {}
        
        for loc in session.query(Location).all():
            key = (float(loc.longitude), float(loc.latitude), float(loc.ground_elevation_m or 0))
            db_locations[key] = loc.location_id
        
        db_sensor_location = {(sl.sensor_id, sl.location_id) 
                             for sl in session.query(SensorLocation).all()}
        db_sensor_variable = {(sv.sensor_id, sv.variable_id) 
                             for sv in session.query(SensorVariable).all()}
        
        # Get observations for this specific time range only (optimization)
        min_ts = chunk_df['Timestamp'].min()
        max_ts = chunk_df['Timestamp'].max()
        
        existing_obs = session.query(
            Observation.sensor_id, 
            Observation.variable_id, 
            Observation.ts
        ).filter(
            Observation.ts >= min_ts,
            Observation.ts <= max_ts
        ).all()
        
        db_observations = {(o.sensor_id, o.variable_id, o.ts) for o in existing_obs}
        
        new_observations = []
        skipped = 0
        duplicates = 0
        
        for _, row in chunk_df.iterrows():
            # Handle Raw_ID (can be string or int)
            raw_id = row.get("Raw_ID", row.get("Sensor_Name"))
            try:
                sid = int(raw_id)
            except (ValueError, TypeError):
                sid = hash(str(raw_id)) % (2**31)
            
            sname = str(row.get("Sensor_Name", f"sensor_{sid}")).strip()
            
            # Handle location - skip if missing
            try:
                lon = float(row.get("Longitude", row.get("Sensor_Centroid_Longitude", 0)))
                lat = float(row.get("Latitude", row.get("Sensor_Centroid_Latitude", 0)))
                elev = float(row.get("Ground_Elevation", row.get("Ground_Height_Above_Sea_Level", 0)))
            except (ValueError, TypeError):
                skipped += 1
                continue
            
            if pd.isna(lon) or pd.isna(lat):
                skipped += 1
                continue
            
            if pd.isna(elev):
                elev = 0.0
            
            loc_key = (lon, lat, elev)
            if loc_key not in db_locations:
                loc_obj = Location(longitude=lon, latitude=lat, ground_elevation_m=elev)
                session.add(loc_obj)
                session.flush()
                db_locations[loc_key] = loc_obj.location_id
            loc_id = db_locations[loc_key]
            
            # Add sensor if new
            if sid not in db_sensors:
                session.add(Sensor(sensor_id=sid, name=sname))
                session.flush()
                db_sensors.add(sid)
            
            # Add sensor-location link
            if (sid, loc_id) not in db_sensor_location:
                session.add(SensorLocation(sensor_id=sid, location_id=loc_id))
                db_sensor_location.add((sid, loc_id))
            
            # Handle variable
            variable_code = str(row.get("Variable", "Unknown")).strip()
            if variable_code not in db_variables:
                var_obj = Variable(
                    code=variable_code,
                    name=variable_code,
                    units='',
                    theme=''
                )
                session.add(var_obj)
                session.flush()
                db_variables[variable_code] = var_obj.variable_id
            variable_id = db_variables[variable_code]
            
            # Add sensor-variable link
            if (sid, variable_id) not in db_sensor_variable:
                session.add(SensorVariable(sensor_id=sid, variable_id=variable_id))
                db_sensor_variable.add((sid, variable_id))
            
            # Add observation if new
            ts = pd.to_datetime(row.get("Timestamp", row.get("DateTime")))
            value = float(row.get("Value")) if pd.notna(row.get("Value")) else None
            
            obs_key = (sid, variable_id, ts)
            if obs_key not in db_observations:
                new_observations.append({
                    "sensor_id": sid,
                    "variable_id": variable_id,
                    "ts": ts,
                    "value": value,
                    "flagged": False
                })
                db_observations.add(obs_key)
            else:
                duplicates += 1
        
        # Bulk insert new observations
        if new_observations:
            session.bulk_insert_mappings(Observation, new_observations)
        
        session.commit()
        
        # Show diagnostics
        if skipped > 0 or duplicates > 0:
            details = []
            if skipped > 0:
                details.append(f"skipped {skipped} missing coords")
            if duplicates > 0:
                details.append(f"{duplicates} duplicates")
            print(f" ({', '.join(details)})", end="")
        
        return len(new_observations)


def ingest_dataframe_streaming(engine, df: pd.DataFrame, chunk_size: int = 50000) -> int:
    """
    Ingest DataFrame into database in chunks (streaming mode).
    
    Args:
        engine: SQLAlchemy engine
        df: Combined DataFrame
        chunk_size: Number of rows per chunk
        
    Returns:
        Total number of observations ingested
    """
    print(f"\nIngesting {len(df):,} rows into database (streaming mode)")
    print(f"  - Processing in chunks of {chunk_size:,} rows")
    
    total_ingested = 0
    num_chunks = (len(df) - 1) // chunk_size + 1
    
    for chunk_num in range(num_chunks):
        start_idx = chunk_num * chunk_size
        end_idx = min((chunk_num + 1) * chunk_size, len(df))
        chunk_df = df.iloc[start_idx:end_idx]
        
        print(f"  Chunk {chunk_num + 1}/{num_chunks}: Processing rows {start_idx:,}-{end_idx:,}...", end=" ", flush=True)
        
        ingested = ingest_csv_chunk(engine, chunk_df, chunk_num + 1)
        total_ingested += ingested
        
        print(f"✓ Ingested {ingested:,} new observations (total: {total_ingested:,})")
        
        # Free memory
        del chunk_df
    
    print(f"\n  ✓ Ingestion complete!")
    print(f"    Total ingested: {total_ingested:,} observations")
    
    return total_ingested


# ============================================================================
# MAIN EXECUTION
# ============================================================================

def main(csv_dir: str = None, chunk_size: int = 50000):
    """Main execution pipeline."""
    print("=" * 80)
    print("URBAN OBSERVATORY CSV BULK INGESTION")
    print("=" * 80)
    print(f"Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    try:
        config = load_config()
        
        # Determine CSV directory
        if csv_dir is None:
            csv_dir = Path(__file__).parent / 'intermediate_data'
        else:
            csv_dir = Path(csv_dir)
        
        if not csv_dir.exists():
            print(f"\nERROR: Directory not found: {csv_dir}")
            print("Please specify a valid directory containing CSV files.")
            return 1
        
        print(f"\nCSV directory: {csv_dir}")
        
        # Get CSV files
        csv_files = list(csv_dir.glob("*.csv"))
        
        if not csv_files:
            raise FileNotFoundError(f"No CSV files found in {csv_dir}")
        
        print(f"\nFound {len(csv_files)} CSV file(s)")
        for f in csv_files:
            size_mb = f.stat().st_size / 1024 / 1024
            print(f"  - {f.name} ({size_mb:.2f} MB)")
        
        # Connect to database once
        engine = create_db_engine(config)
        
        # Process each CSV file separately (streaming per file)
        total_ingested = 0
        
        print(f"\nProcessing CSV files one by one (streaming mode)...")
        
        for file_num, csv_file in enumerate(csv_files, 1):
            print(f"\n{'='*80}")
            print(f"File {file_num}/{len(csv_files)}: {csv_file.name}")
            print(f"{'='*80}")
            
            try:
                # Read CSV in chunks and process immediately
                file_ingested = 0
                chunk_num = 0
                
                for chunk_df in pd.read_csv(csv_file, chunksize=chunk_size):
                    chunk_num += 1
                    print(f"  Chunk {chunk_num}: {len(chunk_df):,} rows...", end=" ", flush=True)
                    
                    ingested = ingest_csv_chunk(engine, chunk_df, chunk_num)
                    file_ingested += ingested
                    total_ingested += ingested
                    
                    print(f"✓ Ingested {ingested:,} (file total: {file_ingested:,})")
                    
                    del chunk_df
                
                print(f"  ✓ {csv_file.name} complete: {file_ingested:,} observations ingested")
                
            except Exception as e:
                print(f"  ✗ Failed to process {csv_file.name}: {e}")
                traceback.print_exc()
                continue
        
        print(f"\n{'=' * 80}")
        print(f"Pipeline completed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Total observations ingested: {total_ingested:,}")
        print(f"{'=' * 80}")
        
        return 0
        
    except Exception as e:
        print(f"\n{'=' * 80}")
        print(f"Pipeline failed: {type(e).__name__}")
        print(f"Error: {str(e)}")
        print(f"{'=' * 80}")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Urban Observatory CSV Bulk Ingestion - Load CSV files into database"
    )
    parser.add_argument(
        "--csv-dir",
        type=str,
        default=None,
        help="Directory containing CSV files (default: intermediate_data/)"
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=50000,
        help="Number of rows to process per chunk (default: 50000)"
    )
    
    args = parser.parse_args()
    
    exit(main(csv_dir=args.csv_dir, chunk_size=args.chunk_size))
