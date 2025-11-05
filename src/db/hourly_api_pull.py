"""
Incremental Urban Observatory Data Ingestion
Fetches last 15 minutes of data and adds to database
Designed to run as a cron job or GitHub Actions workflow
"""

import os
import time
import traceback
from datetime import datetime
from pathlib import Path
import uo_pyfetch

import pandas as pd
import yaml
import requests
from sqlalchemy.orm import Session
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from dotenv import load_dotenv

from db_creation.db_creation import Sensor, Variable, Location, Observation, SensorVariable, SensorLocation

load_dotenv()


def load_config(config_path: str = None) -> dict:
    """Load configuration from YAML file."""
    if config_path is None:
        script_dir = Path(__file__)
        config_path = script_dir.parent / "db_config.yaml"
    
    with open(config_path, 'r') as f:
        return yaml.safe_load(f)


def create_db_engine_with_retry(max_retries=3, initial_delay=10):
    """
    Create database engine with retry logic for connection timeouts.
    Handles Azure SQL Serverless cold start scenarios.
    """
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
        f"&Connection Timeout=120"
        f"&Login Timeout=120"
    )
    
    connection_str = f"mssql+pyodbc://{user}:{pw}@{host}:1433/{db}{connection_params}"
    engine = create_engine(connection_str, pool_pre_ping=True)
    
    # Test connection with retry
    delay = initial_delay
    for attempt in range(1, max_retries + 1):
        try:
            print(f"Testing database connection (attempt {attempt}/{max_retries})...")
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            print("✓ Database connection successful!")
            return engine
        except OperationalError as e:
            if "Login timeout" in str(e) or "HYT00" in str(e):
                if attempt < max_retries:
                    print(f"⚠️  Connection timeout - database may be waking up from pause")
                    print(f"   Retrying in {delay} seconds...")
                    time.sleep(delay)
                    delay *= 2  # Exponential backoff
                else:
                    print(f"❌ Failed to connect after {max_retries} attempts")
                    raise
            else:
                # Different error, don't retry
                raise
    
    return engine


def fetch_recent_data(config: dict) -> pd.DataFrame:
    """Fetch last hour of data from Urban Observatory API (using uo_pyfetch if available)."""
    api_config = config['api']
    variables = []
    vars_config = config.get('variables', {})
    if vars_config and isinstance(vars_config, dict):
        for category, vars_list in vars_config.items():
            if isinstance(vars_list, list):
                variables.extend(vars_list)

    print(f"Fetching last hour for {len(variables) if variables else 'ALL'} variables...")
    
    # Try uo_pyfetch first
    try:
        print("Using uo_pyfetch library...")
        
        # Don't filter by variables in API - causes 500 error with many vars
        # We'll filter in code instead
        kwargs = {
            'last_n_hours': 2,  
            'variables': None,  # Fetch all, filter later
            'limit': -1  # unlimited
        }
        
        # Add bounding box if enabled
        if api_config.get('use_bbox', False):
            bbox = api_config['bbox']
            kwargs['bbox'] = [
                bbox['min_longitude'],
                bbox['min_latitude'],
                bbox['max_longitude'],
                bbox['max_latitude']
            ]
        
        df = uo_pyfetch.get_sensor_data(**kwargs)
        
        if isinstance(df, pd.DataFrame) and not df.empty:
            # Filter to only desired variables in code (API gets 500 with many vars)
            if variables:
                before_filter = len(df)
                df = df[df['Variable'].isin(variables)]
                print(f"Fetched {len(df)} records (filtered from {before_filter})")
            else:
                print(f"Fetched {len(df)} records")
            return df
        else:
            print("uo_pyfetch returned no data")
            return pd.DataFrame()
            
    except ImportError:
        print("uo_pyfetch not installed, falling back to direct API...")
    except Exception as e:
        print(f"uo_pyfetch failed: {type(e).__name__}: {str(e)}")
        print("Falling back to direct API...")
    
    # Fallback to direct requests API
    base_url = "https://api.v2.urbanobservatory.ac.uk/sensors/data/json"
    
    params = {
        'last_n_hours': 2,
        'limit': api_config.get('page_size', 10000),
        'offset': 0
    }
    
    # Don't filter by variables - causes 500 error, we'll filter in code
    # if variables:
    #     params['variables'] = ','.join(variables)
    
    if api_config.get('use_bbox', False):
        bbox = api_config['bbox']
        params['bbox_p1_x'] = bbox['min_longitude']
        params['bbox_p1_y'] = bbox['min_latitude']
        params['bbox_p2_x'] = bbox['max_longitude']
        params['bbox_p2_y'] = bbox['max_latitude']
    
    all_readings = []
    sensor_metadata = {}
    page_num = 0
    
    while True:
        try:
            page_num += 1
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
                break
            
            all_readings.extend(readings)
            sensor_metadata.update(sensors)
            
            print(f"  Page {page_num}: {len(readings)} readings (total: {len(all_readings)})")
            
            if not pagination.get('Next', False):
                break
            
            params['offset'] += params['limit']
            
        except Exception as e:
            print(f"API fetch failed: {type(e).__name__}: {str(e)}")
            return pd.DataFrame()
    
    if not all_readings:
        print("No new data from API")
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
            'Variable_Name': reading.get('Variable'),
            'Variable_Units': '',
            'Variable_Theme': ''
        })
    
    df = pd.DataFrame(rows)
    
    # Filter to only desired variables if specified
    if variables and not df.empty:
        before_filter = len(df)
        df = df[df['Variable'].isin(variables)]
        print(f"Fetched {len(df)} records (filtered from {before_filter})")
    else:
        print(f"Fetched {len(df)} total records")
    
    return df


def ingest_incremental(engine, df: pd.DataFrame):
    """
    Ingest new data into database.
    Only inserts new observations, skips existing ones.
    """
    if df.empty:
        print("No data to ingest")
        return
    
    with Session(engine) as session:
        print("Loading existing IDs from database...")
        
        # Load existing entities
        db_sensors = {s.sensor_id for s in session.query(Sensor.sensor_id).all()}
        db_variables = {v.code for v in session.query(Variable.code).all()}
        db_locations = {}
        
        for loc in session.query(Location).all():
            key = (float(loc.longitude), float(loc.latitude), 
                   float(loc.ground_elevation_m or 0))
            db_locations[key] = loc.location_id
        
        # Load existing relationships
        db_sensor_location = {(sl.sensor_id, sl.location_id) 
                             for sl in session.query(SensorLocation).all()}
        db_sensor_variable = {(sv.sensor_id, sv.variable_id) 
                             for sv in session.query(SensorVariable).all()}
        
        # Get variable ID mapping
        var_map = {v.code: v.variable_id 
                   for v in session.query(Variable).all()}
        
        # Check which observations already exist (recent ones only)
        min_ts = df['Timestamp'].min()
        existing_obs = session.query(
            Observation.sensor_id, 
            Observation.variable_id, 
            Observation.ts
        ).filter(Observation.ts >= min_ts).all()
        
        db_observations = {(o.sensor_id, o.variable_id, o.ts) 
                          for o in existing_obs}
        
        print(f"Found {len(db_observations)} existing observations in time range")
        
        # Process new data
        new_observations = []
        new_sensors = []
        new_variables = []
        new_sensor_locations = []
        new_sensor_variables = []
        
        for _, row in df.iterrows():
            # Handle Raw_ID (can be string or int)
            raw_id = row["Raw_ID"]
            try:
                sid = int(raw_id)
            except (ValueError, TypeError):
                # Hash string IDs to 32-bit integers
                sid = hash(str(raw_id)) % (2**31)
            sname = str(row["Sensor_Name"]).strip() or f"sensor_{sid}"
            var_code = str(row["Variable"]).strip()
            var_name = str(row.get("Variable_Name", var_code))
            var_units = str(row.get("Variable_Units", ""))
            var_theme = str(row.get("Variable_Theme", ""))
            
            # Handle location - skip if missing
            try:
                lon = float(row["Longitude"])
                lat = float(row["Latitude"])
                elev = float(row.get("Ground_Elevation", 0))
            except (ValueError, TypeError):
                continue  # Skip records with invalid coordinates
            
            # Skip if NaN
            if pd.isna(lon) or pd.isna(lat):
                continue
            
            if pd.isna(elev):
                elev = 0.0
            
            # Add location if new
            loc_key = (lon, lat, elev)
            if loc_key not in db_locations:
                loc_obj = Location(longitude=lon, latitude=lat, 
                                  ground_elevation_m=elev)
                session.add(loc_obj)
                session.flush()
                db_locations[loc_key] = loc_obj.location_id
            loc_id = db_locations[loc_key]
            
            # Add sensor if new
            if sid not in db_sensors:
                new_sensors.append({"sensor_id": sid, "name": sname})
                db_sensors.add(sid)
            
            # Add sensor-location link if new
            if (sid, loc_id) not in db_sensor_location:
                new_sensor_locations.append({
                    "sensor_id": sid, 
                    "location_id": loc_id
                })
                db_sensor_location.add((sid, loc_id))
            
            # Add variable if new
            if var_code not in db_variables:
                new_variables.append({
                    "code": var_code,
                    "name": var_name,
                    "units": var_units,
                    "theme": var_theme
                })
                db_variables.add(var_code)
                # Need to get new variable_id
                session.bulk_insert_mappings(Variable, [new_variables[-1]])
                session.flush()
                var_map[var_code] = session.query(Variable.variable_id).filter_by(
                    code=var_code
                ).scalar()
            
            var_id = var_map.get(var_code)
            
            # Add sensor-variable link if new
            if var_id and (sid, var_id) not in db_sensor_variable:
                new_sensor_variables.append({
                    "sensor_id": sid,
                    "variable_id": var_id
                })
                db_sensor_variable.add((sid, var_id))
            
            # Add observation if new
            ts = pd.to_datetime(row["Timestamp"])
            value = float(row["Value"]) if pd.notna(row["Value"]) else None
            
            obs_key = (sid, var_id, ts)
            if obs_key not in db_observations:
                new_observations.append({
                    "sensor_id": sid,
                    "variable_id": var_id,
                    "ts": ts,
                    "value": value,
                    "flagged": False
                })
        
        # Bulk insert new data with error handling for duplicates
        inserted_obs = 0
        
        try:
            if new_sensors:
                print(f"Adding {len(new_sensors)} new sensors")
                session.bulk_insert_mappings(Sensor, new_sensors)
            
            if new_sensor_locations:
                print(f"Adding {len(new_sensor_locations)} sensor-location links")
                session.bulk_insert_mappings(SensorLocation, new_sensor_locations)
            
            if new_sensor_variables:
                print(f"Adding {len(new_sensor_variables)} sensor-variable links")
                session.bulk_insert_mappings(SensorVariable, new_sensor_variables)
            
            if new_observations:
                print(f"Adding {len(new_observations)} new observations")
                session.bulk_insert_mappings(Observation, new_observations)
                inserted_obs = len(new_observations)
            
            session.commit()
            
        except Exception as e:
            error_name = type(e).__name__
            print(f"\n⚠️  Bulk insert failed: {error_name}")
            session.rollback()
            
            # Try inserting observations one-by-one to skip duplicates
            if new_observations:
                print(f"   Retrying with individual inserts to skip duplicates...")
                inserted_obs = 0
                
                for obs in new_observations:
                    try:
                        session.execute(
                            text("""
                                INSERT INTO observation (sensor_id, variable_id, ts, value, flagged)
                                VALUES (:sensor_id, :variable_id, :ts, :value, :flagged)
                            """),
                            obs
                        )
                        inserted_obs += 1
                    except Exception:
                        # Skip duplicate - already exists
                        pass
                
                session.commit()
                print(f"   Successfully inserted {inserted_obs} observations (skipped {len(new_observations) - inserted_obs} duplicates)")
        
        print(f"\nIngestion complete!")
        print(f"  - New observations: {inserted_obs}")
        print(f"  - Skipped (duplicates): {len(df) - inserted_obs}")


def main():
    """Main execution."""
    print("=" * 80)
    print("INCREMENTAL DATA INGESTION")
    print(f"Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 80)
    
    try:
        config = load_config()
        engine = create_db_engine_with_retry(max_retries=3, initial_delay=15)
        
        df = fetch_recent_data(config)
        ingest_incremental(engine, df)
        
        print(f"\nCompleted at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        return 0
        
    except Exception as e:
        print(f"\nFailed: {type(e).__name__}: {str(e)}")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit(main())