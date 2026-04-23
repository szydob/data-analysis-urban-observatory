"""
Example 2: Statistical Analysis - Anomaly Detection and Trends

This script demonstrates:
- Detecting anomalies in sensor data
- Identifying trends
- Analyzing data gaps
- Calculating sensor health scores
"""

import sys
from pathlib import Path
from datetime import datetime, timedelta

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.analytics import DataFetcher, StatisticalAnalyzer


def main():
    print("=" * 60)
    print("Urban Observatory - Statistical Analysis Example")
    print("=" * 60)
    
    # Initialize
    fetcher = DataFetcher()
    sensors = fetcher.get_sensors()
    
    if len(sensors) == 0:
        print("No sensors found in database")
        return
    
    # Get data
    print("\n1. Retrieving data...")
    data = fetcher.get_sensor_data(
        start_date=datetime.now() - timedelta(days=30),
        limit=5000
    )
    
    if len(data) == 0:
        print("No measurement data available")
        return
    
    analyzer = StatisticalAnalyzer(data)
    print(f"✓ Loaded {len(data)} measurements")
    
    # Select a sensor for detailed analysis
    sensor_id = sensors["sensor_id"].iloc[0]
    sensor_name = sensors[sensors["sensor_id"] == sensor_id]["sensor_name"].values[0]
    
    print(f"\n2. Analyzing sensor: {sensor_name} ({sensor_id})")
    
    # Anomaly Detection
    print("\n3. Detecting anomalies (z-score threshold > 2.5)...")
    try:
        anomalies = analyzer.detect_anomalies(sensor_id, threshold=2.5)
        anomaly_count = len(anomalies[anomalies["is_anomaly"] == True])
        print(f"✓ Found {anomaly_count} anomalies")
        
        if anomaly_count > 0:
            print("  Top anomalies:")
            anom_data = anomalies[anomalies["is_anomaly"] == True][
                ["measurement_timestamp", "measurement_value"]
            ].head(5)
            for idx, row in anom_data.iterrows():
                print(f"  - {row['measurement_timestamp']}: {row['measurement_value']}")
    except Exception as e:
        print(f"✗ Anomaly detection failed: {e}")
    
    # Trend Analysis
    print("\n4. Analyzing trends (last 7 days)...")
    try:
        trend = analyzer.trend_analysis(sensor_id, days=7)
        if trend["trend"]:
            print(f"✓ Trend direction: {trend['trend']}")
            print(f"  - Slope: {trend['slope']:.6f}")
            print(f"  - R-value (strength): {trend['r_value']:.4f}")
            print(f"  - P-value (significance): {trend['p_value']:.6f}")
    except Exception as e:
        print(f"✗ Trend analysis failed: {e}")
    
    # Data Gaps
    print("\n5. Checking for data gaps...")
    try:
        gaps = analyzer.detect_data_gaps(sensor_id)
        print(f"✓ Found {len(gaps)} gaps in data")
        
        if len(gaps) > 0:
            print("  Largest gaps:")
            for idx, row in gaps.nlargest(3, "time_diff").iterrows():
                gap_hours = row["time_diff"].total_seconds() / 3600
                print(f"  - {row['measurement_timestamp']}: {gap_hours:.1f} hours")
    except Exception as e:
        print(f"✗ Gap detection failed: {e}")
    
    # Time Series Statistics
    print("\n6. Time series statistics (daily aggregation)...")
    try:
        ts_stats = analyzer.get_time_series_statistics(sensor_id, freq="D")
        print(f"✓ Aggregated to {len(ts_stats)} days")
        print("\nDaily statistics (last 5 days):")
        print(ts_stats.tail())
    except Exception as e:
        print(f"✗ Time series analysis failed: {e}")
    
    # Sensor Health
    print("\n7. Computing sensor health score...")
    try:
        health = analyzer.get_sensor_health_score(sensor_id)
        print(f"✓ Health Score: {health['health_score']:.2%}")
        print(f"  - Data Quality: {health['data_quality']:.2%}")
        print(f"  - Uptime Score: {health['uptime_score']:.2%}")
        print(f"  - Total Records: {health['total_records']}")
        print(f"  - Recent Records (24h): {health['recent_records']}")
        print(f"  - Missing Values: {health['missing_values']}")
    except Exception as e:
        print(f"✗ Health calculation failed: {e}")
    
    # All sensors health check
    print("\n8. Health scores for all sensors...")
    try:
        health_scores = []
        for sid in sensors["sensor_id"]:
            health = analyzer.get_sensor_health_score(sid)
            health_scores.append(health)
        
        # Sort by health score
        health_scores.sort(key=lambda x: x["health_score"], reverse=True)
        
        print("✓ Top 5 healthiest sensors:")
        for health in health_scores[:5]:
            print(f"  - {health['sensor_id']}: {health['health_score']:.2%}")
        
        print("\n  Bottom 3 sensors:")
        for health in health_scores[-3:]:
            print(f"  - {health['sensor_id']}: {health['health_score']:.2%}")
    except Exception as e:
        print(f"✗ Multi-sensor health check failed: {e}")
    
    fetcher.close()
    
    print("\n" + "=" * 60)
    print("Statistical analysis completed!")
    print("=" * 60)


if __name__ == "__main__":
    main()
