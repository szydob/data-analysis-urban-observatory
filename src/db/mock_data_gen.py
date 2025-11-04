"""
Temporary Urban Observatory data generator
Used when API is unavailable (502)
"""
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import List, Optional
from tqdm import tqdm

def generate_mock_sensor_data(
    n_sensors: int = 15,
    last_n_hours: int = 7,
    freq_minutes: int = 10,
    variables: Optional[List[str]] = None,
    bbox: Optional[List[float]] = None
) -> pd.DataFrame:
    """
    Generates realistic Urban Observatory test data.
    
    Args:
        n_sensors: number of sensors to generate
        last_n_hours: time range backwards (hours)
        freq_minutes: measurement frequency (minutes)
        variables: list of variables or None (will use defaults)
        bbox: [min_lon, min_lat, max_lon, max_lat] or None
    
    Returns:
        DataFrame with columns compatible with Urban Observatory API
    """
    print(f"Mock data generation started:")
    print(f"  - Sensors: {n_sensors}")
    print(f"  - Time range: {last_n_hours} hours")
    print(f"  - Frequency: {freq_minutes} minutes")
    print(f"  - Variables: {len(variables) if variables else 0}")
    
    if variables is None:
        variables = [
            "Temperature", "Humidity", "PM2.5", "NO2", "O3",
            "Pressure", "Wind Speed", "Wind Direction", "Rain"
        ]
    
    # Newcastle city center as base point
    if bbox:
        base_lon = (bbox[0] + bbox[2]) / 2
        base_lat = (bbox[1] + bbox[3]) / 2
        lon_range = (bbox[2] - bbox[0]) / 2
        lat_range = (bbox[3] - bbox[1]) / 2
    else:
        base_lon, base_lat = -1.6177, 54.9783
        lon_range, lat_range = 0.05, 0.03
    
    # Generate timestamps
    n_points = int(last_n_hours * 60 / freq_minutes)
    print(f"  - Generating {n_points:,} timestamps...")
    timestamps = pd.date_range(
        end=datetime.now(), 
        periods=n_points,
        freq=f"{freq_minutes}min"
    )
    
    # Variable mapping to realistic values
    variable_config = {
        "Temperature": {"base": 15, "noise": 3, "units": "°C", "theme": "Weather"},
        "Humidity": {"base": 70, "noise": 10, "units": "%", "theme": "Weather"},
        "PM2.5": {"base": 12, "noise": 6, "units": "µg/m³", "theme": "Air Quality"},
        "PM10": {"base": 20, "noise": 8, "units": "µg/m³", "theme": "Air Quality"},
        "PM1": {"base": 8, "noise": 4, "units": "µg/m³", "theme": "Air Quality"},
        "PM 4": {"base": 15, "noise": 7, "units": "µg/m³", "theme": "Air Quality"},
        "NO2": {"base": 25, "noise": 10, "units": "µg/m³", "theme": "Air Quality"},
        "NO": {"base": 15, "noise": 8, "units": "µg/m³", "theme": "Air Quality"},
        "NOx": {"base": 40, "noise": 15, "units": "µg/m³", "theme": "Air Quality"},
        "O3": {"base": 40, "noise": 15, "units": "µg/m³", "theme": "Air Quality"},
        "CO": {"base": 0.3, "noise": 0.1, "units": "mg/m³", "theme": "Air Quality"},
        "Particulate Count": {"base": 1000, "noise": 300, "units": "count", "theme": "Air Quality"},
        "Pressure": {"base": 1013, "noise": 5, "units": "hPa", "theme": "Weather"},
        "Wind Speed": {"base": 5, "noise": 3, "units": "m/s", "theme": "Weather"},
        "Wind Direction": {"base": 180, "noise": 60, "units": "°", "theme": "Weather"},
        "Rain": {"base": 0.1, "noise": 0.3, "units": "mm", "theme": "Weather"},
        "Visibility": {"base": 10000, "noise": 2000, "units": "m", "theme": "Weather"},
        "Sound": {"base": 55, "noise": 10, "units": "dB", "theme": "Noise"},
        "Walking": {"base": 20, "noise": 15, "units": "count", "theme": "People"},
        "Plates In": {"base": 50, "noise": 20, "units": "count", "theme": "Vehicles"},
        "Plates Out": {"base": 50, "noise": 20, "units": "count", "theme": "Vehicles"},
        "Plates Matching": {"base": 45, "noise": 18, "units": "count", "theme": "Vehicles"},
        "Journey Time": {"base": 300, "noise": 120, "units": "seconds", "theme": "Vehicles"},
    }
    
    records = []
    sensor_base_id = 1000
    
    total_records = n_sensors * len(variables) * len(timestamps)
    print(f"  - Generating {total_records:,} total records...")
    
    with tqdm(total=n_sensors, desc="Generating sensor data", unit=" sensor") as pbar:
        for i in range(n_sensors):
            sensor_id = sensor_base_id + i
            
            # Unique location for each sensor
            lon = base_lon + np.random.uniform(-lon_range, lon_range)
            lat = base_lat + np.random.uniform(-lat_range, lat_range)
            elev = np.random.uniform(10, 100)
            
            sensor_name = f"Mock Sensor {sensor_id} (Newcastle)"
            
            for var in variables:
                if var not in variable_config:
                    # Unknown variable - use default values
                    config = {"base": 50, "noise": 20, "units": "unit", "theme": "Unknown"}
                else:
                    config = variable_config[var]
                
                for ts in timestamps:
                    # Add realistic temporal patterns
                    hour_of_day = ts.hour
                    
                    # Temperature: higher during day, lower at night
                    if var == "Temperature":
                        diurnal_factor = np.sin((hour_of_day - 6) * np.pi / 12) * 0.4
                    # Pedestrian traffic: higher during rush hours
                    elif var == "Walking":
                        if 7 <= hour_of_day <= 9 or 16 <= hour_of_day <= 18:
                            diurnal_factor = 0.5
                        else:
                            diurnal_factor = -0.3
                    # Noise: higher during day
                    elif var == "Sound":
                        diurnal_factor = 0.3 if 8 <= hour_of_day <= 20 else -0.3
                    # Vehicle traffic: higher during rush hours
                    elif var in ["Plates In", "Plates Out", "Plates Matching"]:
                        if 7 <= hour_of_day <= 9 or 16 <= hour_of_day <= 19:
                            diurnal_factor = 0.6
                        elif 22 <= hour_of_day or hour_of_day <= 5:
                            diurnal_factor = -0.5
                        else:
                            diurnal_factor = 0
                    # Air quality: worse during rush hours
                    elif var in ["PM2.5", "PM10", "NO2", "NOx"]:
                        if 7 <= hour_of_day <= 9 or 16 <= hour_of_day <= 19:
                            diurnal_factor = 0.3
                        else:
                            diurnal_factor = -0.2
                    else:
                        diurnal_factor = 0
                    
                    # Generate value with noise and temporal pattern
                    value = config["base"] * (1 + diurnal_factor) + np.random.normal(0, config["noise"])
                    
                    # Ensure realistic ranges (no negative values except temperature)
                    if var != "Temperature":
                        value = max(0, value)
                    
                    records.append({
                        "Raw_ID": sensor_id,
                        "Sensor_Name": sensor_name,
                        "Variable": var,
                        "Variable_Name": var,
                        "Variable_Units": config["units"],
                        "Variable_Theme": config.get("theme", "Unknown"),
                        "Timestamp": ts,
                        "Value": round(value, 2),
                        "Longitude": round(lon, 6),
                        "Latitude": round(lat, 6),
                        "Ground_Elevation": round(elev, 1)
                    })
            
            pbar.update(1)
    
    print("  - Creating DataFrame...")
    df = pd.DataFrame(records)
    print(f"Mock data complete: {len(df):,} records | {n_sensors} sensors | {len(variables)} variables")
    return df