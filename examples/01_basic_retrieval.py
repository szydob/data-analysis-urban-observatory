"""
Example 1: Basic Data Retrieval and Summary Statistics

This script demonstrates how to:
- Connect to the Urban Observatory database
- Retrieve sensor and measurement data
- Calculate basic statistics
"""

import sys
from pathlib import Path
from datetime import datetime, timedelta

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.analytics import DataFetcher, StatisticalAnalyzer


def main():
    print("=" * 60)
    print("Urban Observatory - Basic Data Retrieval Example")
    print("=" * 60)
    
    # Initialize database connection
    print("\n1. Connecting to database...")
    try:
        fetcher = DataFetcher()
        print("✓ Database connection successful")
    except Exception as e:
        print(f"✗ Connection failed: {e}")
        return
    
    # Get sensor information
    print("\n2. Retrieving sensor information...")
    try:
        sensors = fetcher.get_sensors()
        print(f"✓ Found {len(sensors)} sensors")
        print("\nFirst 5 sensors:")
        print(sensors[["sensor_id", "sensor_name", "latitude", "longitude"]].head())
    except Exception as e:
        print(f"✗ Failed to retrieve sensors: {e}")
        return
    
    # Get available variables
    print("\n3. Retrieving available variables...")
    try:
        variables = fetcher.get_variables()
        print(f"✓ Found {len(variables)} variables")
        print("\nAvailable variables:")
        print(variables[["variable_id", "variable_name", "variable_unit"]])
    except Exception as e:
        print(f"✗ Failed to retrieve variables: {e}")
        return
    
    # Get recent measurements
    print("\n4. Retrieving recent measurements...")
    try:
        data = fetcher.get_sensor_data(
            start_date=datetime.now() - timedelta(days=7),
            limit=1000
        )
        print(f"✓ Retrieved {len(data)} measurements from last 7 days")
        print("\nSample measurements:")
        print(data[["measurement_timestamp", "sensor_name", "variable_name", 
                    "measurement_value"]].head(10))
    except Exception as e:
        print(f"✗ Failed to retrieve data: {e}")
        return
    
    # Calculate statistics
    print("\n5. Calculating statistics...")
    try:
        analyzer = StatisticalAnalyzer(data)
        
        # Get summary for first variable
        first_var = variables["variable_id"].iloc[0]
        summary = analyzer.get_summary_statistics(first_var)
        
        print(f"✓ Statistics for {variables[variables['variable_id'] == first_var]['variable_name'].values[0]}:")
        print(f"  - Mean: {summary['mean']:.2f}")
        print(f"  - Median: {summary['median']:.2f}")
        print(f"  - Std Dev: {summary['std']:.2f}")
        print(f"  - Min: {summary['min']:.2f}")
        print(f"  - Max: {summary['max']:.2f}")
        print(f"  - Count: {summary['count']}")
    except Exception as e:
        print(f"✗ Failed to calculate statistics: {e}")
        return
    
    # Compare sensors
    print("\n6. Comparing sensors by mean value...")
    try:
        comparison = analyzer.compare_sensors(first_var, metric="mean")
        print(f"✓ Top 5 sensors by mean value:")
        print(comparison[["sensor_name", "mean"]].head())
    except Exception as e:
        print(f"✗ Failed to compare sensors: {e}")
        return
    
    # Close connection
    fetcher.close()
    
    print("\n" + "=" * 60)
    print("Example completed successfully!")
    print("=" * 60)


if __name__ == "__main__":
    main()
