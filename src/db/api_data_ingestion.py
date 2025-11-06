"""
Urban Observatory Data Ingestion Pipeline
Fetches sensor data (API or mock) and loads it into Azure SQL Database
"""

import os
from datetime import datetime
import argparse
from typing import Dict, Set, Tuple, List
from pathlib import Path

import pandas as pd
import yaml
import requests
from tqdm import tqdm
from sqlalchemy.orm import Session
from sqlalchemy import create_engine, text
from dotenv import load_dotenv
import uo_pyfetch

from db_creation.db_creation import Sensor, Variable, Location, Observation, SensorVariable, SensorLocation
from mock_data_gen import generate_mock_sensor_data

# Load environment variables from .env file
load_dotenv()


# ============================================================================
# CONFIGURATION LOADING
# ============================================================================

def load_config(config_path: str = None) -> dict:
    """
    Load configuration from YAML file.
    
    Args:
        config_path: Path to config file. If None, uses default location.
        
    Returns:
        Configuration dictionary
    """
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


def get_variables_list(config: dict) -> List[str]:
    """Extract flat list of all variables from config. Returns empty list if variables is empty dict."""
    variables = []
    vars_config = config.get('variables', {})
    if vars_config and isinstance(vars_config, dict):
        for category, vars_list in vars_config.items():
            if isinstance(vars_list, list):
                variables.extend(vars_list)
    return variables


# ============================================================================
# DATA FETCHING
# ============================================================================

def fetch_and_ingest_streaming(config: dict, engine):
    """
    Fetch sensor data from API page by page and ingest directly into database.
    Streaming approach - more efficient for large datasets.
    
    Args:
        config: Configuration dictionary
        engine: SQLAlchemy engine
    """
    api_config = config['api']
    variables = get_variables_list(config)
    
    base_url = "https://api.v2.urbanobservatory.ac.uk/sensors/data/json"
    
    # Build query parameters
    params = {
        'limit': api_config.get('page_size', 10000),
        'offset': 0
    }
    
    # Add time range for backfilling specific periods
    if 'last_n_hours' in api_config and api_config['last_n_hours']:
        params['last_n_hours'] = api_config['last_n_hours']
    elif 'last_n_days' in api_config and api_config['last_n_days']:
        params['last_n_days'] = api_config['last_n_days']
    
    # NOTE: Do NOT pass 'variables' parameter to API - it causes 500 errors
    # Instead, fetch all variables and filter in code after receiving data
    
    # Add bounding box if enabled
    if api_config.get('use_bbox', False):
        bbox = api_config['bbox']
        params['bbox_p1_x'] = bbox['min_longitude']
        params['bbox_p1_y'] = bbox['min_latitude']
        params['bbox_p2_x'] = bbox['max_longitude']
        params['bbox_p2_y'] = bbox['max_latitude']
    
    total_fetched = 0
    total_ingested = 0
    page_num = 0
    max_total = api_config.get('max_total_records')
    
    print(f"Fetching and ingesting data from Urban Observatory API (streaming mode)...")
    print(f"  - Variables: {len(variables) if variables else 'ALL'}")
    time_info = f"last_{params.get('last_n_hours', params.get('last_n_days', 'N/A'))}"
    time_unit = 'hours' if 'last_n_hours' in params else 'days'
    print(f"  - Time range: {time_info} {time_unit}")
    print(f"  - Using bbox: {api_config.get('use_bbox', False)}")
    print(f"  - Max records: {'Unlimited' if max_total is None or max_total == -1 else max_total}")
    print()
    
    # Early stop detection: stop if multiple pages in a row have mostly duplicates
    high_duplicate_pages = 0
    DUPLICATE_THRESHOLD = 0.80  # 80% duplicates
    MAX_HIGH_DUP_PAGES = 3  # Stop after 3 pages with high duplicates
    
    while True:
        try:
            page_num += 1
            print(f"Page {page_num}: Fetching (offset: {params['offset']})...", end=" ", flush=True)
            
            response = requests.get(
                base_url,
                params=params,
                timeout=api_config.get('timeout_seconds', 60)
            )
            response.raise_for_status()
            
            data = response.json()
            readings = data.get('Readings', [])
            sensors = data.get('Sensors', {})
            pagination = data.get('Pagination', {})
            
            if not readings:
                print("No more data")
                break
            
            total_fetched += len(readings)
            print(f"got {len(readings)} records. Converting...", end=" ", flush=True)
            
            # Convert page to DataFrame
            rows = []
            for reading in readings:
                sensor_name = reading.get('Sensor_Name', '')
                sensor_info = sensors.get(sensor_name, {})
                
                rows.append({
                    'Sensor_Name': sensor_name,
                    'Raw_ID': sensor_info.get('Raw_ID', sensor_name),
                    'Variable': reading.get('Variable', ''),
                    'Value': reading.get('Value'),
                    'Timestamp': reading.get('Timestamp'),
                    'Flagged': reading.get('Flagged', False),
                    'Longitude': sensor_info.get('Sensor_Centroid_Longitude'),
                    'Latitude': sensor_info.get('Sensor_Centroid_Latitude'),
                    'Ground_Elevation': sensor_info.get('Ground_Height_Above_Sea_Level'),
                    'Sensor_Height_Above_Ground': sensor_info.get('Sensor_Height_Above_Ground'),
                    'Broker_Name': sensor_info.get('Broker_Name'),
                    'Location_WKT': sensor_info.get('Location_WKT')
                })
            
            page_df = pd.DataFrame(rows)
            
            # DEBUG: Check timestamp range to verify we're getting different data
            if not page_df.empty and 'Timestamp' in page_df.columns:
                ts_min = page_df['Timestamp'].min()
                ts_max = page_df['Timestamp'].max()
                print(f"time range: {ts_min} to {ts_max}. ", end="", flush=True)
            
            # Filter by variables if specified (done in-code, not via API)
            if variables:
                original_count = len(page_df)
                page_df = page_df[page_df['Variable'].isin(variables)]
                filtered_count = len(page_df)
                if filtered_count < original_count:
                    print(f"filtered {original_count} → {filtered_count}. ", end="", flush=True)
            
            print(f"Ingesting...", end=" ", flush=True)
            
            # Ingest this page directly
            page_filtered_count = len(page_df)
            ingested_count = ingest_sensor_data_batch(engine, page_df, config)
            total_ingested += ingested_count
            
            # Calculate duplicate ratio for this page
            if page_filtered_count > 0:
                duplicate_ratio = 1.0 - (ingested_count / page_filtered_count)
                print(f"✓ (new: {ingested_count}, dup: {page_filtered_count - ingested_count}, {total_ingested}/{total_fetched} total)")
                
                # Track high duplicate pages for early stopping
                if duplicate_ratio > DUPLICATE_THRESHOLD:
                    high_duplicate_pages += 1
                    if high_duplicate_pages >= MAX_HIGH_DUP_PAGES:
                        print(f"\n⚠️  Stopping early: {high_duplicate_pages} consecutive pages with >{DUPLICATE_THRESHOLD*100:.0f}% duplicates")
                        print(f"   (Most data already in database)")
                        break
                else:
                    high_duplicate_pages = 0  # Reset counter
            else:
                print(f"✓ ({total_ingested}/{total_fetched} total)")
            
            # Free memory
            del rows
            del page_df
            del readings
            del sensors
            
            # Check if we've reached the max limit
            if max_total and max_total != -1 and total_fetched >= max_total:
                print(f"\nReached max_total_records limit: {max_total}")
                break
            
            # Check if there's more data
            has_more = pagination.get('Next', False)
            if not has_more:
                print(f"\nNo more pages available")
                break
            
            # Update offset for next page
            params['offset'] += params['limit']
            
        except requests.exceptions.RequestException as e:
            print(f"\n  API request failed: {type(e).__name__}: {str(e)}")
            
            max_retries = api_config.get('max_retries', 3)
            retry_delay = api_config.get('retry_delay_seconds', 5)
            
            if page_num <= max_retries:
                print(f"  Retrying in {retry_delay} seconds...")
                import time
                time.sleep(retry_delay)
                continue
            else:
                print(f"  Max retries exceeded")
                raise
    
    print(f"\n✓ Streaming fetch and ingest complete!")
    print(f"  Total fetched: {total_fetched:,}")
    print(f"  Total ingested: {total_ingested:,}")
    
    return total_ingested


def fetch_sensor_data_from_api(config: dict) -> pd.DataFrame:
    """
    Fetch sensor data directly from Urban Observatory API using requests.
    Returns all data as one DataFrame (non-streaming, for compatibility).
    
    Args:
        config: Configuration dictionary
        
    Returns:
        DataFrame with sensor observations
    """
    api_config = config['api']
    variables = get_variables_list(config)
    
    base_url = "https://api.v2.urbanobservatory.ac.uk/sensors/data/json"
    
    params = {
        'limit': api_config.get('page_size', 10000),
        'offset': 0
    }
    
    # NOTE: Do NOT use time filters with offset pagination - causes same data every page
    # if 'last_n_hours' in api_config and api_config['last_n_hours']:
    #     params['last_n_hours'] = api_config['last_n_hours']
    # elif 'last_n_days' in api_config and api_config['last_n_days']:
    #     params['last_n_days'] = api_config['last_n_days']
    
    # NOTE: Do NOT pass 'variables' parameter to API - it causes 500 errors
    # Instead, fetch all variables and filter in code after receiving data
    
    if api_config.get('use_bbox', False):
        bbox = api_config['bbox']
        params['bbox_p1_x'] = bbox['min_longitude']
        params['bbox_p1_y'] = bbox['min_latitude']
        params['bbox_p2_x'] = bbox['max_longitude']
        params['bbox_p2_y'] = bbox['max_latitude']
    
    all_readings = []
    sensor_metadata = {}
    total_fetched = 0
    page_num = 0
    max_total = api_config.get('max_total_records')
    
    print(f"Fetching data from Urban Observatory API...")
    print(f"  - Variables: {len(variables) if variables else 'ALL'}")
    time_info = f"last_{params.get('last_n_hours', params.get('last_n_days', 'N/A'))}"
    time_unit = 'hours' if 'last_n_hours' in params else 'days'
    print(f"  - Time range: {time_info} {time_unit}")
    print(f"  - Using bbox: {api_config.get('use_bbox', False)}")
    
    while True:
        try:
            page_num += 1
            print(f"  Fetching page {page_num} (offset: {params['offset']})...")
            
            response = requests.get(
                base_url,
                params=params,
                timeout=api_config.get('timeout_seconds', 60)
            )
            response.raise_for_status()
            
            data = response.json()
            readings = data.get('Readings', [])
            sensors = data.get('Sensors', {})
            pagination = data.get('Pagination', {})
            
            if not readings:
                print(f"  No more data available")
                break
            
            all_readings.extend(readings)
            sensor_metadata.update(sensors)
            total_fetched += len(readings)
            
            print(f"  - Fetched {len(readings)} readings (total: {total_fetched})")
            
            if max_total and max_total != -1 and total_fetched >= max_total:
                break
            
            has_more = pagination.get('Next', False)
            if not has_more:
                break
            
            params['offset'] += params['limit']
            
        except requests.exceptions.RequestException as e:
            print(f"\n  API request failed: {type(e).__name__}: {str(e)}")
            raise
    
    if not all_readings:
        return pd.DataFrame()
    
    # Convert to DataFrame
    rows = []
    for reading in all_readings:
        sensor_name = reading.get('Sensor_Name', '')
        sensor_info = sensor_metadata.get(sensor_name, {})
        
        rows.append({
            'Sensor_Name': sensor_name,
            'Raw_ID': sensor_info.get('Raw_ID', sensor_name),
            'Variable': reading.get('Variable', ''),
            'Value': reading.get('Value'),
            'Timestamp': reading.get('Timestamp'),
            'Flagged': reading.get('Flagged', False),
            'Longitude': sensor_info.get('Sensor_Centroid_Longitude'),
            'Latitude': sensor_info.get('Sensor_Centroid_Latitude'),
            'Ground_Elevation': sensor_info.get('Ground_Height_Above_Sea_Level'),
        })
    
    df = pd.DataFrame(rows)
    
    # Filter by variables if specified (done in-code, not via API)
    if variables:
        original_count = len(df)
        df = df[df['Variable'].isin(variables)]
        print(f"  Filtered {original_count} → {len(df)} records by variables")
    
    return df


def fetch_sensor_data(config: dict) -> pd.DataFrame:
    """
    Fetch sensor data from API or generate mock data.
    Tries uo_pyfetch first (if installed), then falls back to direct requests API.
    
    Args:
        config: Configuration dictionary
        
    Returns:
        DataFrame with sensor observations
    """
    use_mock = config['data_source']['use_mock']
    api_config = config.get('api', {})
    
    if not use_mock:
        # Try uo_pyfetch first (preferred method)
        try:
            print("Using uo_pyfetch library to fetch data...")
            
            variables = get_variables_list(config)
            
            # uo_pyfetch parameters
            # NOTE: Do NOT pass 'variables' - it causes 500 errors with many variables
            # Instead, fetch all and filter afterwards
            kwargs = {
                'limit': -1  # unlimited by default
            }
            
            # NOTE: Do NOT use time filters for full historical fetch
            # Time filters with pagination return same time window on every page
            # if api_config.get('last_n_hours'):
            #     kwargs['last_n_hours'] = api_config['last_n_hours']
            # elif api_config.get('last_n_days'):
            #     kwargs['last_n_days'] = api_config['last_n_days']
            
            # Add bounding box if enabled
            if api_config.get('use_bbox', False):
                bbox = api_config['bbox']
                kwargs['bbox'] = [
                    bbox['min_longitude'],
                    bbox['min_latitude'],
                    bbox['max_longitude'],
                    bbox['max_latitude']
                ]
            
            print(f"  - Variables: {len(variables) if variables else 'ALL'}")
            print(f"  - Time range: {kwargs.get('last_n_hours', kwargs.get('last_n_days', 'N/A'))} {'hours' if 'last_n_hours' in kwargs else 'days'}")
            print(f"  - Using bbox: {api_config.get('use_bbox', False)}")
            
            df = uo_pyfetch.get_sensor_data(**kwargs)
            
            if isinstance(df, pd.DataFrame) and not df.empty:
                original_count = len(df)
                
                # Filter by variables if specified (done in-code, not via API)
                if variables:
                    df = df[df['Variable'].isin(variables)]
                    print(f"uo_pyfetch success: {len(df)} records fetched (filtered from {original_count})")
                else:
                    print(f"uo_pyfetch success: {len(df)} records fetched")
                
                # Save intermediate CSV if configured
                if config.get('data_source', {}).get('save_intermediate_csv', False):
                    intermediate_dir = Path(__file__).parent / 'intermediate_data'
                    intermediate_dir.mkdir(exist_ok=True)
                    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                    csv_path = intermediate_dir / f'sensor_data_{timestamp}.csv'
                    df.to_csv(csv_path, index=False)
                    print(f"Intermediate CSV saved: {csv_path}")
                
                return df
            else:
                print("uo_pyfetch returned no data")
                raise ValueError("No data from uo_pyfetch")
                
        except ImportError:
            print("uo_pyfetch not installed, falling back to direct API...")
            print("Install with: pip install https://api.v2.urbanobservatory.ac.uk/lib/uo-pyfetch.tar.gz")
        except Exception as e:
            print(f"uo_pyfetch failed: {type(e).__name__}: {str(e)}")
            print("Falling back to direct API...")
        
        # Fallback to direct requests API
        try:
            print("Attempting to fetch from Urban Observatory API (direct requests)...")
            return fetch_sensor_data_from_api(config)
            
        except Exception as e:
            print(f"\nDirect API also failed: {type(e).__name__}")
            print(f"Error: {str(e)}")
            
            if config['data_source']['api_fallback_to_mock']:
                print("\nFalling back to mock data...")
                use_mock = True
            else:
                raise
    
    if use_mock:
        print("Generating mock data...")
        mock_config = config['mock']
        variables = get_variables_list(config)
        
        sensor_data_df = generate_mock_sensor_data(
            n_sensors=mock_config['n_sensors'],
            last_n_hours=mock_config['last_n_hours'],
            freq_minutes=mock_config['freq_minutes'],
            variables=variables
        )
        print(f"Mock data ready: {len(sensor_data_df)} records")
        return sensor_data_df


# ============================================================================
# DATABASE CONNECTION
# ============================================================================

def create_db_engine(config: dict):
    """
    Create SQLAlchemy engine for Azure SQL Database.
    
    Args:
        config: Configuration dictionary
        
    Returns:
        SQLAlchemy engine
    """
    user = os.getenv("AZURE_SQL_USER")
    pw = os.getenv("AZURE_SQL_PASSWORD")
    host = os.getenv("AZURE_SQL_HOST")
    db = os.getenv("AZURE_SQL_DB")
    
    print("Checking environment variables...")
    print(f"  - AZURE_SQL_USER: {'SET' if user else 'NOT SET'}")
    print(f"  - AZURE_SQL_PASSWORD: {'SET' if pw else 'NOT SET'}")
    print(f"  - AZURE_SQL_HOST: {'SET' if host else 'NOT SET'}")
    print(f"  - AZURE_SQL_DB: {'SET' if db else 'NOT SET'}")
    
    if not all([user, pw, host, db]):
        print("\nERROR: Missing Azure SQL environment variables!")
        print("Please create .env file with:")
        print("  AZURE_SQL_USER=your_username")
        print("  AZURE_SQL_PASSWORD=your_password")
        print("  AZURE_SQL_HOST=data-analysis-urban-observatory-2025.database.windows.net")
        print("  AZURE_SQL_DB=data-analysis-urban-observatory-2025-db")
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
    print("Connection parameters:")
    print(f"  - Driver: ODBC Driver 18 for SQL Server")
    print(f"  - Pool size: {db_config.get('connection_pool_size', 5)}")
    print(f"  - Pool timeout: {db_config.get('connection_pool_timeout', 30)}s")
    print(f"  - Login timeout: 60s")
    
    try:
        engine = create_engine(
            connection_str,
            echo=db_config.get('echo_sql', False),
            pool_size=db_config.get('connection_pool_size', 5),
            pool_timeout=db_config.get('connection_pool_timeout', 30),
            pool_pre_ping=True,
            connect_args={
                "timeout": 60,
                "connect_timeout": 60
            }
        )
        
        print("Testing database connection...")
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1")).scalar()
            if result == 1:
                print("Database connection successful!")
        
        return engine
        
    except Exception as e:
        print(f"\nFailed to connect to database: {type(e).__name__}")
        print(f"Error: {str(e)}")
        print("\nPossible issues:")
        print("  1. Check firewall rules in Azure Portal")
        print("  2. Verify credentials are correct")
        print("  3. Ensure database is running")
        print("  4. Check network connectivity")
        raise


# ============================================================================
# DATA INGESTION
# ============================================================================

def load_database_cache(session: Session) -> Tuple[Dict, Dict, Dict, Set, Set, Set]:
    """
    Load existing database state into memory for faster lookups.
    
    Returns:
        Tuple of (sensors, variables, locations, sensor_variable, sensor_location, observations)
    """
    print("Loading existing data from database...")
    
    db_sensors = {s.sensor_id: s for s in session.query(Sensor).all()}
    db_variables = {v.code: v for v in session.query(Variable).all()}
    db_locations = {}
    db_sensor_variable = set()
    db_sensor_location = set()
    db_observations = set()
    
    print("  - Caching sensors and variables...")
    
    print("  - Caching sensor-location relationships...")
    for sl in session.query(SensorLocation).all():
        db_sensor_location.add((sl.sensor_id, sl.location_id))
    
    print("  - Caching sensor-variable relationships...")
    for sv in session.query(SensorVariable).all():
        db_sensor_variable.add((sv.sensor_id, sv.variable_id))
    
    print("  - Caching locations...")
    for loc in session.query(Location).all():
        key = (float(loc.longitude), float(loc.latitude), float(loc.ground_elevation_m or 0))
        db_locations[key] = loc.location_id
    
    print("  - Caching existing observations (this may take a moment)...")
    for obs in tqdm(session.query(Observation).all(), desc="Loading observations", unit=" obs"):
        db_observations.add((obs.sensor_id, obs.variable_id, obs.ts))
    
    print(f"\nCache loaded: {len(db_sensors)} sensors, {len(db_variables)} variables, "
          f"{len(db_observations)} observations")
    
    return (db_sensors, db_variables, db_locations, 
            db_sensor_variable, db_sensor_location, db_observations)


def ingest_sensor_data_batch(engine, sensor_data_df: pd.DataFrame, config: dict) -> int:
    """
    Ingest a batch of sensor data into database (for streaming mode).
    Returns number of observations ingested.
    """
    if sensor_data_df.empty:
        return 0
    
    with Session(engine) as session:
        # Load existing IDs (light caching for batch)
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
        
        # Get recent observations to check for duplicates
        min_ts = sensor_data_df['Timestamp'].min()
        existing_obs = session.query(
            Observation.sensor_id, 
            Observation.variable_id, 
            Observation.ts
        ).filter(Observation.ts >= min_ts).all()
        
        db_observations = {(o.sensor_id, o.variable_id, o.ts) for o in existing_obs}
        
        new_observations = []
        
        for _, row in sensor_data_df.iterrows():
            # Handle Raw_ID
            raw_id = row["Raw_ID"]
            try:
                sid = int(raw_id)
            except (ValueError, TypeError):
                sid = hash(str(raw_id)) % (2**31)
            
            sname = str(row["Sensor_Name"]).strip() or f"sensor_{sid}"
            
            # Handle location
            try:
                lon = float(row["Longitude"])
                lat = float(row["Latitude"])
                elev = float(row.get("Ground_Elevation", 0))
            except (ValueError, TypeError):
                continue
            
            if pd.isna(lon) or pd.isna(lat):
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
            variable_code = str(row["Variable"]).strip()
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
            ts = pd.to_datetime(row["Timestamp"])
            value = float(row["Value"]) if pd.notna(row["Value"]) else None
            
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
        
        # Bulk insert new observations
        if new_observations:
            session.bulk_insert_mappings(Observation, new_observations)
        
        session.commit()
        return len(new_observations)


def ingest_sensor_data(engine, sensor_data_df: pd.DataFrame, config: dict):
    """
    Ingest sensor data into database with proper relationship mapping.
    
    Args:
        engine: SQLAlchemy engine
        sensor_data_df: DataFrame with sensor observations
        config: Configuration dictionary
    """
    with Session(engine) as session:
        (db_sensors, db_variables, db_locations, 
         db_sensor_variable, db_sensor_location, db_observations) = load_database_cache(session)
        
        var_code_to_id = {v.code: v.variable_id for v in db_variables.values()}
        
        observations_to_add = []
        observations_to_update = []
        
        print(f"\nProcessing {len(sensor_data_df):,} records...")
        
        with tqdm(total=len(sensor_data_df), desc="Processing records", unit=" rec") as pbar:
            for idx, row in sensor_data_df.iterrows():
                # Handle Raw_ID - can be int or string
                raw_id = row["Raw_ID"]
                try:
                    sid = int(raw_id)
                except (ValueError, TypeError):
                    # If Raw_ID is string, use hash to generate consistent integer
                    sid = hash(str(raw_id)) % (2**31)  # Keep it within 32-bit int range
                sname = str(row["Sensor_Name"]).strip() or f"sensor_{sid}"
                variable_code = str(row["Variable"]).strip()
                variable_name = str(row.get("Variable_Name", variable_code))
                variable_units = str(row.get("Variable_Units", ""))
                variable_theme = str(row.get("Variable_Theme", ""))
                
                # Handle location coordinates - skip if missing
                try:
                    lon = float(row["Longitude"])
                    lat = float(row["Latitude"])
                    elev = float(row.get("Ground_Elevation", 0))
                except (ValueError, TypeError):
                    # Skip records without valid coordinates
                    pbar.update(1)
                    continue
                
                # Skip if NaN
                if pd.isna(lon) or pd.isna(lat):
                    pbar.update(1)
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
                
                if sid not in db_sensors:
                    sens = Sensor(sensor_id=sid, name=sname)
                    session.add(sens)
                    session.flush()
                    db_sensors[sid] = sens
                else:
                    if db_sensors[sid].name != sname:
                        db_sensors[sid].name = sname
                        session.add(db_sensors[sid])
                
                if (sid, loc_id) not in db_sensor_location:
                    session.add(SensorLocation(sensor_id=sid, location_id=loc_id))
                    db_sensor_location.add((sid, loc_id))
                
                if variable_code not in db_variables:
                    var_obj = Variable(
                        code=variable_code,
                        name=variable_name,
                        units=variable_units,
                        theme=variable_theme
                    )
                    session.add(var_obj)
                    session.flush()
                    db_variables[variable_code] = var_obj
                    variable_id = var_obj.variable_id
                    var_code_to_id[variable_code] = variable_id
                else:
                    variable_id = db_variables[variable_code].variable_id
                
                if (sid, variable_id) not in db_sensor_variable:
                    session.add(SensorVariable(sensor_id=sid, variable_id=variable_id))
                    db_sensor_variable.add((sid, variable_id))
                
                ts = pd.to_datetime(row["Timestamp"])
                value = float(row["Value"]) if pd.notna(row["Value"]) else None
                flagged = False
                
                obs_key = (sid, variable_id, ts)
                if obs_key in db_observations:
                    observations_to_update.append({
                        "sensor_id": sid,
                        "variable_id": variable_id,
                        "ts": ts,
                        "value": value,
                        "flagged": flagged
                    })
                else:
                    observations_to_add.append({
                        "sensor_id": sid,
                        "variable_id": variable_id,
                        "ts": ts,
                        "value": value,
                        "flagged": flagged
                    })
                    db_observations.add(obs_key)
                
                pbar.update(1)
                pbar.set_postfix({
                    'new': len(observations_to_add),
                    'update': len(observations_to_update)
                })
        
        print(f"\nProcessing complete: {len(sensor_data_df):,} records")
        
        if observations_to_add:
            print(f"Inserting {len(observations_to_add):,} new observations...")
            batch_size = 1000
            for i in tqdm(range(0, len(observations_to_add), batch_size), 
                         desc="Bulk insert", unit=" batch"):
                batch = observations_to_add[i:i+batch_size]
                session.bulk_insert_mappings(Observation, batch)
        
        if observations_to_update:
            print(f"Updating {len(observations_to_update):,} existing observations...")
            batch_size = 1000
            for i in tqdm(range(0, len(observations_to_update), batch_size),
                         desc="Bulk update", unit=" batch"):
                batch = observations_to_update[i:i+batch_size]
                session.bulk_update_mappings(Observation, batch)
        
        print("Committing changes to database...")
        session.commit()
        
        print(f"\nDatabase updated successfully!")
        print(f"New observations: {len(observations_to_add):,}")
        print(f"Updated observations: {len(observations_to_update):,}")
        print(f"Total sensors: {len(db_sensors)}")
        print(f"Total variables: {len(db_variables)}")
        print(f"Total locations: {len(db_locations)}")


# ============================================================================
# MAIN EXECUTION
# ============================================================================

def main(config_path: str = None):
    """Main execution pipeline."""
    print("=" * 80)
    print("URBAN OBSERVATORY DATA INGESTION PIPELINE (STREAMING MODE)")
    print("=" * 80)
    
    timestamp_format = "%Y-%m-%d %H:%M:%S"
    print(f"Started at: {datetime.now().strftime(timestamp_format)}")
    
    try:
        config = load_config(config_path)
        timestamp_format = config['logging']['timestamp_format']
        
        engine = create_db_engine(config)
        
        # Use streaming mode for efficient large-scale ingestion
        fetch_and_ingest_streaming(config, engine)
        
        print(f"\nPipeline completed at: {datetime.now().strftime(timestamp_format)}")
        return 0
        
    except Exception as e:
        print(f"\nPipeline failed: {type(e).__name__}")
        print(f"Error: {str(e)}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":    
    parser = argparse.ArgumentParser(
        description="Urban Observatory Data Ingestion Pipeline"
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to configuration YAML file (default: db_config.yaml)"
    )
    
    args = parser.parse_args()
    exit(main(config_path=args.config))