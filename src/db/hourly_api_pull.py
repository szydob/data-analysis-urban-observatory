"""
Incremental Urban Observatory Data Ingestion
Fetches last 15 minutes of data and adds to database
Designed to run as a cron job or GitHub Actions workflow
"""

import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import yaml
from sqlalchemy.orm import Session
from sqlalchemy import create_engine, text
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


def create_db_engine():
    """Create database engine with credentials from environment."""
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
        f"&Connection Timeout=30"
        f"&Login Timeout=30"
    )
    
    connection_str = f"mssql+pyodbc://{user}:{pw}@{host}:1433/{db}{connection_params}"
    
    return create_engine(connection_str, pool_pre_ping=True)


def fetch_recent_data(config: dict) -> pd.DataFrame:
    """Fetch last 15 minutes of data from Urban Observatory API."""
    try:
        import uo_pyfetch
        
        variables = []
        for category, vars_list in config['variables'].items():
            variables.extend(vars_list)
        
        print(f"Fetching last 15 minutes for {len(variables)} variables...")
        
        # Fetch last 15 minutes (with 5 min buffer for safety)
        sensor_data_df = uo_pyfetch.get_sensor_data(
            last_n_hours=0.33,  # 20 minutes to be safe
            variables=variables,
            limit=100000
        )
        
        print(f"Fetched {len(sensor_data_df)} records")
        return sensor_data_df
        
    except Exception as e:
        print(f"API fetch failed: {type(e).__name__}: {str(e)}")
        return pd.DataFrame()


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
        new_locations = []
        new_sensor_locations = []
        new_sensor_variables = []
        
        for _, row in df.iterrows():
            sid = int(row["Raw_ID"])
            sname = str(row["Sensor_Name"]).strip() or f"sensor_{sid}"
            var_code = str(row["Variable"]).strip()
            var_name = str(row.get("Variable_Name", var_code))
            var_units = str(row.get("Variable_Units", ""))
            var_theme = str(row.get("Variable_Theme", ""))
            
            lon = float(row["Longitude"])
            lat = float(row["Latitude"])
            elev = float(row.get("Ground_Elevation", 0))
            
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
        
        # Bulk insert new data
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
        
        session.commit()
        
        print(f"\nIngestion complete!")
        print(f"  - New observations: {len(new_observations)}")
        print(f"  - Skipped (duplicates): {len(df) - len(new_observations)}")


def main():
    """Main execution."""
    print("=" * 80)
    print("INCREMENTAL DATA INGESTION")
    print(f"Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 80)
    
    try:
        config = load_config()
        engine = create_db_engine()
        
        df = fetch_recent_data(config)
        ingest_incremental(engine, df)
        
        print(f"\nCompleted at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        return 0
        
    except Exception as e:
        print(f"\nFailed: {type(e).__name__}: {str(e)}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit(main())