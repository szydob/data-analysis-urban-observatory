"""
Urban Observatory Data Ingestion Pipeline
Fetches sensor data (API or mock) and loads it into Azure SQL Database
"""

import os
from datetime import datetime
from typing import Dict, Set, Tuple, List
from pathlib import Path

import pandas as pd
import yaml
from tqdm import tqdm
from sqlalchemy.orm import Session
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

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
    """Extract flat list of all variables from config."""
    variables = []
    for category, vars_list in config['variables'].items():
        variables.extend(vars_list)
    return variables


def get_bbox(config: dict) -> List[float]:
    """Extract bounding box as [min_lon, min_lat, max_lon, max_lat]."""
    bbox_config = config['geographic']['bbox']
    return [
        bbox_config['min_longitude'],
        bbox_config['min_latitude'],
        bbox_config['max_longitude'],
        bbox_config['max_latitude']
    ]


# ============================================================================
# DATA FETCHING
# ============================================================================

def fetch_sensor_data(config: dict) -> pd.DataFrame:
    """
    Fetch sensor data from Urban Observatory API or generate mock data.
    
    Args:
        config: Configuration dictionary
        
    Returns:
        DataFrame with sensor observations
    """
    use_mock = config['data_source']['use_mock']
    variables = get_variables_list(config)
    
    if not use_mock:
        try:
            print("Attempting to fetch from Urban Observatory API...")
            import uo_pyfetch
            
            api_config = config['api']
            sensor_data_df = uo_pyfetch.get_sensor_data(
                last_n_hours=api_config['last_n_hours'],
                variables=variables,
                limit=api_config['limit']
            )
            print(f"API success: {len(sensor_data_df)} records fetched")
            return sensor_data_df
            
        except Exception as e:
            print(f"API unavailable: {type(e).__name__}")
            print(f"Error: {str(e)[:100]}")
            
            if config['data_source']['api_fallback_to_mock']:
                print("Falling back to mock data...")
                use_mock = True
            else:
                raise
    
    if use_mock:
        print("Generating mock data (API is down)...")
        mock_config = config['mock']
        # bbox = get_bbox(config) # Uncomment if bounding box is needed
        
        sensor_data_df = generate_mock_sensor_data(
            n_sensors=mock_config['n_sensors'],
            last_n_hours=mock_config['last_n_hours'],
            freq_minutes=mock_config['freq_minutes'],
            variables=variables,
            # bbox=bbox  # Uncomment if bounding box is needed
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
                sid = int(row["Raw_ID"])
                sname = str(row["Sensor_Name"]).strip() or f"sensor_{sid}"
                variable_code = str(row["Variable"]).strip()
                variable_name = str(row.get("Variable_Name", variable_code))
                variable_units = str(row.get("Variable_Units", ""))
                variable_theme = str(row.get("Variable_Theme", ""))
                
                lon = float(row["Longitude"])
                lat = float(row["Latitude"])
                elev = float(row.get("Ground_Elevation", 0))
                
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
    print("URBAN OBSERVATORY DATA INGESTION PIPELINE")
    print("=" * 80)
    
    timestamp_format = "%Y-%m-%d %H:%M:%S"
    print(f"Started at: {datetime.now().strftime(timestamp_format)}")
    
    try:
        config = load_config(config_path)
        timestamp_format = config['logging']['timestamp_format']
        
        sensor_data_df = fetch_sensor_data(config)
        engine = create_db_engine(config)
        ingest_sensor_data(engine, sensor_data_df, config)
        
        print(f"\nPipeline completed at: {datetime.now().strftime(timestamp_format)}")
        return 0
        
    except Exception as e:
        print(f"\nPipeline failed: {type(e).__name__}")
        print(f"Error: {str(e)}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    import argparse
    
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