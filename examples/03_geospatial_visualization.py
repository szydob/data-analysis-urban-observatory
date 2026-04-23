"""
Example 3: Geospatial Visualization

This script demonstrates:
- Creating interactive maps with sensor locations
- Generating heatmaps
- Creating cluster visualizations
- Analyzing geographic sensor distribution
"""

import sys
from pathlib import Path
from datetime import datetime, timedelta

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.analytics import DataFetcher, GeospatialAnalyzer


def main():
    print("=" * 60)
    print("Urban Observatory - Geospatial Visualization Example")
    print("=" * 60)
    
    # Initialize
    print("\n1. Loading data...")
    fetcher = DataFetcher()
    
    sensors = fetcher.get_sensors()
    print(f"✓ Loaded {len(sensors)} sensors")
    
    data = fetcher.get_sensor_data(
        start_date=datetime.now() - timedelta(days=7),
        limit=5000
    )
    print(f"✓ Loaded {len(data)} measurements")
    
    # Create analyzer
    print("\n2. Initializing geospatial analyzer...")
    try:
        geo = GeospatialAnalyzer(sensors)
        print("✓ Analyzer ready")
    except Exception as e:
        print(f"✗ Failed to initialize: {e}")
        return
    
    # Get geographic bounds
    print("\n3. Analyzing geographic distribution...")
    try:
        min_lat, max_lat, min_lon, max_lon = geo.get_bounding_box()
        print(f"✓ Geographic bounds:")
        print(f"  - Latitude: {min_lat:.4f}° to {max_lat:.4f}°")
        print(f"  - Longitude: {min_lon:.4f}° to {max_lon:.4f}°")
        print(f"  - Coverage area: ~{(max_lat-min_lat)*(max_lon-min_lon)*111:.1f} km²")
    except Exception as e:
        print(f"✗ Failed to analyze bounds: {e}")
        return
    
    # Get sensor density
    print("\n4. Analyzing sensor density...")
    try:
        density = geo.get_sensor_density(grid_size=5)
        max_density = density["sensor_count"].max()
        min_density = density["sensor_count"].min()
        avg_density = density["sensor_count"].mean()
        
        print(f"✓ Density statistics (5x5 grid):")
        print(f"  - Max sensors in cell: {max_density}")
        print(f"  - Min sensors in cell: {min_density}")
        print(f"  - Average per cell: {avg_density:.1f}")
        print(f"  - Total cells: {len(density)}")
    except Exception as e:
        print(f"✗ Failed to analyze density: {e}")
        return
    
    # Create sensor location map
    print("\n5. Creating sensor location map...")
    try:
        sensor_map = geo.create_sensor_map(zoom_start=12, title="Urban Observatory Sensors")
        output_file = "sensor_map.html"
        sensor_map.save(output_file)
        print(f"✓ Map created and saved to '{output_file}'")
    except Exception as e:
        print(f"✗ Failed to create sensor map: {e}")
    
    # Create heatmap
    if len(data) > 0:
        print("\n6. Creating heatmap of measurements...")
        try:
            heatmap = geo.create_heatmap(data, zoom_start=12)
            output_file = "measurement_heatmap.html"
            heatmap.save(output_file)
            print(f"✓ Heatmap created and saved to '{output_file}'")
        except Exception as e:
            print(f"✗ Failed to create heatmap: {e}")
        
        # Create cluster map
        print("\n7. Creating cluster map...")
        try:
            cluster_map = geo.create_cluster_map(data, zoom_start=12)
            output_file = "cluster_map.html"
            cluster_map.save(output_file)
            print(f"✓ Cluster map created and saved to '{output_file}'")
        except Exception as e:
            print(f"✗ Failed to create cluster map: {e}")
    else:
        print("\n6-7. No measurement data available for heatmap/cluster map")
    
    # Summary
    print("\n8. Geographic Summary")
    try:
        sensor_coords = sensors[["sensor_id", "sensor_name", "latitude", "longitude"]]
        
        print(f"✓ Northernmost sensor: {sensor_coords.loc[sensor_coords['latitude'].idxmax(), 'sensor_name']}")
        print(f"  Latitude: {sensor_coords['latitude'].max():.4f}°")
        
        print(f"\n✓ Southernmost sensor: {sensor_coords.loc[sensor_coords['latitude'].idxmin(), 'sensor_name']}")
        print(f"  Latitude: {sensor_coords['latitude'].min():.4f}°")
        
        print(f"\n✓ Easternmost sensor: {sensor_coords.loc[sensor_coords['longitude'].idxmax(), 'sensor_name']}")
        print(f"  Longitude: {sensor_coords['longitude'].max():.4f}°")
        
        print(f"\n✓ Westernmost sensor: {sensor_coords.loc[sensor_coords['longitude'].idxmin(), 'sensor_name']}")
        print(f"  Longitude: {sensor_coords['longitude'].min():.4f}°")
    except Exception as e:
        print(f"✗ Failed to create summary: {e}")
    
    fetcher.close()
    
    print("\n" + "=" * 60)
    print("Geospatial visualization completed!")
    print("Check the generated .html files in the current directory")
    print("=" * 60)


if __name__ == "__main__":
    main()
