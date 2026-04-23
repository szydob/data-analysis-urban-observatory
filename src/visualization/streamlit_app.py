"""Streamlit dashboard for Urban Observatory data visualization and analysis."""

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import numpy as np
from datetime import datetime, timedelta
from typing import Optional

from src.analytics import DataFetcher, GeospatialAnalyzer, StatisticalAnalyzer


@st.cache_resource
def get_data_fetcher():
    """Get or create database fetcher with error handling."""
    try:
        return DataFetcher(), False
    except Exception as e:
        return None, str(e)


def generate_demo_data():
    """Generate demo data when database is unavailable."""
    np.random.seed(42)
    
    # Create sample sensors
    sensors = pd.DataFrame({
        "sensor_id": [f"DEMO_SENSOR_{i:03d}" for i in range(1, 11)],
        "sensor_name": [
            "Newcastle City Center", "Haymarket Station", "Grey's Monument",
            "University of Newcastle", "Civic Centre", "Tyne Bridge",
            "Quayside", "Team Valley", "Metro Center", "Washington"
        ],
        "latitude": np.random.uniform(54.95, 55.05, 10),
        "longitude": np.random.uniform(-1.65, -1.55, 10),
        "sensor_type": np.random.choice(["Weather", "Air Quality", "Traffic"], 10),
        "status": "Active"
    })
    
    # Create sample variables
    variables = pd.DataFrame({
        "variable_id": ["temp", "humidity", "pm25", "co2", "wind_speed"],
        "variable_name": ["Temperature", "Humidity", "PM2.5", "CO2", "Wind Speed"],
        "variable_description": [
            "Air temperature in Celsius",
            "Relative humidity in percentage",
            "Particulate Matter 2.5 micrometers",
            "Carbon Dioxide concentration",
            "Wind speed in m/s"
        ],
        "variable_unit": ["°C", "%", "µg/m³", "ppm", "m/s"]
    })
    
    # Create sample measurements
    measurements = []
    base_time = datetime.now() - timedelta(days=7)
    
    for sensor_id in sensors["sensor_id"]:
        for var_id in variables["variable_id"]:
            for hour in range(0, 168, 6):  # Data every 6 hours for 7 days
                timestamp = base_time + timedelta(hours=hour)
                
                # Generate realistic values
                if var_id == "temp":
                    value = 15 + np.random.normal(0, 3)
                elif var_id == "humidity":
                    value = 65 + np.random.normal(0, 10)
                    value = max(0, min(100, value))
                elif var_id == "pm25":
                    value = 25 + np.random.exponential(5)
                elif var_id == "co2":
                    value = 400 + np.random.normal(0, 50)
                else:  # wind_speed
                    value = 5 + np.random.exponential(3)
                
                measurements.append({
                    "measurement_timestamp": timestamp,
                    "sensor_id": sensor_id,
                    "variable_id": var_id,
                    "measurement_value": value,
                    "measurement_unit": variables[variables["variable_id"] == var_id]["variable_unit"].values[0]
                })
    
    measurements_df = pd.DataFrame(measurements)
    
    # Merge with sensor and variable info
    measurements_df = measurements_df.merge(sensors[["sensor_id", "sensor_name"]], on="sensor_id")
    measurements_df = measurements_df.merge(variables[["variable_id", "variable_name"]], on="variable_id")
    
    return sensors, variables, measurements_df


def run_dashboard():
    """Run the Streamlit dashboard."""
    
    # Page configuration
    st.set_page_config(
        page_title="Urban Observatory Dashboard",
        page_icon="📊",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    
    # Custom CSS
    st.markdown("""
    <style>
    .main {
        padding-top: 2rem;
    }
    .metric-card {
        background-color: #f0f2f6;
        padding: 1.5rem;
        border-radius: 0.5rem;
        margin: 0.5rem 0;
    }
    </style>
    """, unsafe_allow_html=True)
    
    st.title("🌍 Urban Observatory Dashboard")
    st.markdown("Real-time sensor data visualization and analysis")
    
    # Initialize session state
    if "data_fetcher" not in st.session_state:
        fetcher, error = get_data_fetcher()
        if fetcher is None:
            st.session_state.data_fetcher = None
            st.session_state.demo_mode = True
            st.session_state.error_message = error
            st.warning(
                f"📊 **Demo Mode**: Database unavailable. Showing example data.\n\n"
                f"Error: {error}"
            )
            # Generate demo data
            st.session_state.demo_sensors, st.session_state.demo_variables, st.session_state.demo_measurements = generate_demo_data()
        else:
            st.session_state.data_fetcher = fetcher
            st.session_state.demo_mode = False
    
    # Sidebar navigation
    st.sidebar.title("Navigation")
    page = st.sidebar.radio(
        "Select a page:",
        ["Overview", "Sensors Map", "Measurements", "Statistics", "Analysis", "Health Check"]
    )
    
    # Render selected page
    if page == "Overview":
        show_overview()
    elif page == "Sensors Map":
        show_sensors_map()
    elif page == "Measurements":
        show_measurements()
    elif page == "Statistics":
        show_statistics()
    elif page == "Analysis":
        show_analysis()
    elif page == "Health Check":
        show_health_check()


def show_overview():
    """Display overview page with key metrics."""
    st.header("Dashboard Overview")
    
    try:
        if st.session_state.demo_mode:
            sensors_df = st.session_state.demo_sensors
            variables_df = st.session_state.demo_variables
            recent_data = st.session_state.demo_measurements.tail(100)
        else:
            fetcher = st.session_state.data_fetcher
            sensors_df = fetcher.get_sensors()
            variables_df = fetcher.get_variables()
            recent_data = fetcher.get_sensor_data(limit=1000)
        
        # Display metrics
        col1, col2, col3, col4 = st.columns(4)
        
        with col1:
            st.metric(
                label="Total Sensors",
                value=len(sensors_df),
                delta=None,
                delta_color="off"
            )
        
        with col2:
            st.metric(
                label="Variables Tracked",
                value=len(variables_df),
                delta=None,
                delta_color="off"
            )
        
        with col3:
            st.metric(
                label="Recent Measurements",
                value=len(recent_data),
                delta=None,
                delta_color="off"
            )
        
        with col4:
            if len(recent_data) > 0:
                latest_timestamp = recent_data["measurement_timestamp"].max()
                hours_ago = (datetime.now() - latest_timestamp).total_seconds() / 3600
                st.metric(
                    label="Latest Data (hours ago)",
                    value=f"{hours_ago:.1f}h",
                    delta=None,
                    delta_color="off"
                )
        
        # Display recent measurements table
        st.subheader("Recent Measurements")
        if len(recent_data) > 0:
            display_df = recent_data[[
                "measurement_timestamp", "sensor_name", "variable_name",
                "measurement_value", "measurement_unit"
            ]].head(20)
            st.dataframe(display_df, use_container_width=True)
        
        # Variable distribution
        st.subheader("Measurements by Variable")
        var_counts = recent_data.groupby("variable_name").size().reset_index(name="count")
        fig = px.bar(
            var_counts,
            x="variable_name",
            y="count",
            title="Number of Measurements by Variable Type",
            labels={"variable_name": "Variable", "count": "Measurements"}
        )
        st.plotly_chart(fig, use_container_width=True)
        
    except Exception as e:
        st.error(f"Error loading overview: {e}")


def show_sensors_map():
    """Display interactive sensor map."""
    st.header("Sensor Map")
    
    try:
        if st.session_state.demo_mode:
            sensors_df = st.session_state.demo_sensors
            recent_data = st.session_state.demo_measurements
        else:
            fetcher = st.session_state.data_fetcher
            sensors_df = fetcher.get_sensors()
            recent_data = fetcher.get_sensor_data(limit=5000)
        
        # Map type selection
        col1, col2, col3 = st.columns(3)
        with col1:
            map_type = st.radio(
                "Map Type:",
                ["Sensor Locations", "Heatmap", "Cluster Map"],
                horizontal=True
            )
        
        with col2:
            zoom_level = st.slider("Zoom Level", 10, 18, 12)
        
        # Create analyzer
        geo_analyzer = GeospatialAnalyzer(sensors_df)
        
        # Generate map based on type
        if map_type == "Sensor Locations":
            map_obj = geo_analyzer.create_sensor_map(zoom_start=zoom_level)
        elif map_type == "Heatmap":
            if len(recent_data) > 0:
                map_obj = geo_analyzer.create_heatmap(recent_data, zoom_start=zoom_level)
            else:
                st.warning("No measurement data available for heatmap")
                return
        else:  # Cluster Map
            if len(recent_data) > 0:
                map_obj = geo_analyzer.create_cluster_map(recent_data, zoom_start=zoom_level)
            else:
                st.warning("No measurement data available for cluster map")
                return
        
        # Display map
        st.components.v1.html(map_obj._repr_html_(), height=600)
        
        # Statistics about sensor distribution
        st.subheader("Sensor Distribution")
        col1, col2 = st.columns(2)
        
        with col1:
            min_lat, max_lat, min_lon, max_lon = geo_analyzer.get_bounding_box()
            st.write(f"""
            **Geographic Bounds:**
            - Latitude: {min_lat:.4f}° to {max_lat:.4f}°
            - Longitude: {min_lon:.4f}° to {max_lon:.4f}°
            """)
        
        with col2:
            density_gdf = geo_analyzer.get_sensor_density(grid_size=5)
            max_density = density_gdf["sensor_count"].max()
            avg_density = density_gdf["sensor_count"].mean()
            st.write(f"""
            **Sensor Density:**
            - Max sensors in grid cell: {max_density}
            - Avg sensors per grid cell: {avg_density:.1f}
            """)
        
    except Exception as e:
        st.error(f"Error loading map: {e}")


def show_measurements():
    """Display measurements and filtering."""
    st.header("Measurements")
    
    fetcher = st.session_state.data_fetcher
    
    try:
        # Get available sensors and variables
        sensors_df = fetcher.get_sensors()
        variables_df = fetcher.get_variables()
        
        # Filters
        col1, col2, col3 = st.columns(3)
        
        with col1:
            selected_sensor = st.selectbox(
                "Select Sensor:",
                options=[None] + list(sensors_df["sensor_id"].unique()),
                format_func=lambda x: "All Sensors" if x is None else
                    sensors_df[sensors_df["sensor_id"] == x]["sensor_name"].values[0]
            )
        
        with col2:
            selected_variable = st.selectbox(
                "Select Variable:",
                options=[None] + list(variables_df["variable_id"].unique()),
                format_func=lambda x: "All Variables" if x is None else
                    variables_df[variables_df["variable_id"] == x]["variable_name"].values[0]
            )
        
        with col3:
            date_range = st.date_input(
                "Date Range:",
                value=(datetime.now().date() - timedelta(days=7), datetime.now().date()),
                max_value=datetime.now().date()
            )
        
        # Get data
        start_date = datetime.combine(date_range[0], datetime.min.time())
        end_date = datetime.combine(date_range[1] if len(date_range) > 1 else date_range[0], datetime.max.time())
        
        data = fetcher.get_sensor_data(
            sensor_id=selected_sensor,
            variable_id=selected_variable,
            start_date=start_date,
            end_date=end_date,
            limit=5000
        )
        
        # Display metrics
        if len(data) > 0:
            col1, col2, col3, col4 = st.columns(4)
            values = pd.to_numeric(data["measurement_value"], errors="coerce").dropna()
            
            with col1:
                st.metric("Total Records", len(data))
            with col2:
                st.metric("Mean Value", f"{values.mean():.2f}")
            with col3:
                st.metric("Min Value", f"{values.min():.2f}")
            with col4:
                st.metric("Max Value", f"{values.max():.2f}")
        
        # Display time series chart
        if len(data) > 0:
            st.subheader("Time Series")
            
            # Prepare data for plotting
            plot_data = data[[
                "measurement_timestamp", "sensor_name", "measurement_value"
            ]].copy()
            plot_data["measurement_value"] = pd.to_numeric(plot_data["measurement_value"], errors="coerce")
            plot_data = plot_data.dropna(subset=["measurement_value"])
            
            if len(plot_data) > 0:
                fig = px.line(
                    plot_data,
                    x="measurement_timestamp",
                    y="measurement_value",
                    color="sensor_name",
                    title="Measurement Values Over Time",
                    labels={
                        "measurement_timestamp": "Time",
                        "measurement_value": "Value",
                        "sensor_name": "Sensor"
                    }
                )
                st.plotly_chart(fig, use_container_width=True)
        
        # Display data table
        st.subheader("Data Table")
        if len(data) > 0:
            display_df = data[[
                "measurement_timestamp", "sensor_name", "variable_name",
                "measurement_value", "measurement_unit"
            ]]
            st.dataframe(display_df, use_container_width=True)
        else:
            st.info("No data available for selected filters")
        
    except Exception as e:
        st.error(f"Error loading measurements: {e}")


def show_statistics():
    """Display statistical analysis."""
    st.header("Statistical Analysis")
    
    fetcher = st.session_state.data_fetcher
    
    try:
        variables_df = fetcher.get_variables()
        
        # Select variable
        selected_variable = st.selectbox(
            "Select Variable for Analysis:",
            options=list(variables_df["variable_id"].unique()),
            format_func=lambda x: variables_df[variables_df["variable_id"] == x]["variable_name"].values[0]
        )
        
        # Get data
        data = fetcher.get_sensor_data(
            variable_id=selected_variable,
            start_date=datetime.now() - timedelta(days=30),
            limit=10000
        )
        
        if len(data) == 0:
            st.warning("No data available for selected variable")
            return
        
        # Statistical analysis
        analyzer = StatisticalAnalyzer(data)
        
        # Summary statistics
        st.subheader("Summary Statistics")
        summary = analyzer.get_summary_statistics(selected_variable)
        
        if summary:
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                st.metric("Mean", f"{summary['mean']:.2f}")
            with col2:
                st.metric("Median", f"{summary['median']:.2f}")
            with col3:
                st.metric("Std Dev", f"{summary['std']:.2f}")
            with col4:
                st.metric("Count", f"{summary['count']}")
        
        # Sensor comparison
        st.subheader("Sensor Comparison")
        comparison_type = st.selectbox("Compare by:", ["Mean", "Max", "Min", "Std"])
        comparison_df = analyzer.compare_sensors(selected_variable, metric=comparison_type.lower())
        
        fig = px.bar(
            comparison_df,
            x="sensor_name",
            y=comparison_type.lower(),
            title=f"{comparison_type} Value by Sensor",
            labels={"sensor_name": "Sensor", comparison_type.lower(): comparison_type}
        )
        st.plotly_chart(fig, use_container_width=True)
        
        # Distribution plot
        st.subheader("Value Distribution")
        fig = px.histogram(
            data,
            x="measurement_value",
            title="Distribution of Measurements",
            nbins=50,
            labels={"measurement_value": "Measurement Value"}
        )
        st.plotly_chart(fig, use_container_width=True)
        
    except Exception as e:
        st.error(f"Error loading statistics: {e}")


def show_analysis():
    """Display advanced analysis."""
    st.header("Advanced Analysis")
    
    fetcher = st.session_state.data_fetcher
    sensors_df = fetcher.get_sensors()
    
    try:
        # Analysis type selection
        analysis_type = st.selectbox(
            "Select Analysis Type:",
            ["Trend Analysis", "Anomaly Detection", "Data Gaps", "Sensor Clustering"]
        )
        
        data = fetcher.get_sensor_data(
            start_date=datetime.now() - timedelta(days=30),
            limit=10000
        )
        analyzer = StatisticalAnalyzer(data)
        
        if analysis_type == "Trend Analysis":
            st.subheader("Trend Analysis")
            selected_sensor = st.selectbox(
                "Select Sensor:",
                options=sensors_df["sensor_id"].unique(),
                format_func=lambda x: sensors_df[sensors_df["sensor_id"] == x]["sensor_name"].values[0]
            )
            
            days = st.slider("Days to analyze:", 1, 30, 7)
            trend_result = analyzer.trend_analysis(selected_sensor, days=days)
            
            if trend_result["trend"]:
                col1, col2, col3 = st.columns(3)
                with col1:
                    st.metric("Trend", trend_result["trend"])
                with col2:
                    st.metric("Slope", f"{trend_result['slope']:.4f}")
                with col3:
                    st.metric("R-value", f"{trend_result['r_value']:.4f}")
        
        elif analysis_type == "Anomaly Detection":
            st.subheader("Anomaly Detection")
            selected_sensor = st.selectbox(
                "Select Sensor:",
                options=sensors_df["sensor_id"].unique(),
                format_func=lambda x: sensors_df[sensors_df["sensor_id"] == x]["sensor_name"].values[0],
                key="anomaly_sensor"
            )
            
            threshold = st.slider("Z-score Threshold:", 1.0, 5.0, 2.5)
            anomalies_df = analyzer.detect_anomalies(selected_sensor, threshold=threshold)
            
            anomalies = anomalies_df[anomalies_df["is_anomaly"] == True]
            st.metric("Anomalies Detected", len(anomalies))
            
            if len(anomalies) > 0:
                st.dataframe(anomalies[[
                    "measurement_timestamp", "measurement_value", "sensor_name"
                ]], use_container_width=True)
        
        elif analysis_type == "Data Gaps":
            st.subheader("Data Gaps Analysis")
            selected_sensor = st.selectbox(
                "Select Sensor:",
                options=sensors_df["sensor_id"].unique(),
                format_func=lambda x: sensors_df[sensors_df["sensor_id"] == x]["sensor_name"].values[0],
                key="gap_sensor"
            )
            
            gaps_df = analyzer.detect_data_gaps(selected_sensor)
            st.metric("Data Gaps Detected", len(gaps_df))
            
            if len(gaps_df) > 0:
                st.dataframe(gaps_df[[
                    "measurement_timestamp", "time_diff", "measurement_value"
                ]], use_container_width=True)
        
        elif analysis_type == "Sensor Clustering":
            st.subheader("Sensor Clustering Analysis")
            n_clusters = st.slider("Number of clusters:", 2, 10, 3)
            
            cluster_df, kmeans = analyzer.cluster_sensors(n_clusters=n_clusters)
            
            # Merge with sensor names
            cluster_df = cluster_df.merge(
                sensors_df[["sensor_id", "sensor_name"]],
                on="sensor_id",
                how="left"
            )
            
            # Visualize clusters
            if len(cluster_df) > 0:
                fig = px.scatter(
                    cluster_df,
                    x="cluster",
                    y="sensor_id",
                    color="cluster",
                    hover_data=["sensor_name"],
                    title="Sensor Clusters"
                )
                st.plotly_chart(fig, use_container_width=True)
                
                st.dataframe(cluster_df, use_container_width=True)
    
    except Exception as e:
        st.error(f"Error in advanced analysis: {e}")


def show_health_check():
    """Display sensor health information."""
    st.header("Sensor Health Check")
    
    fetcher = st.session_state.data_fetcher
    sensors_df = fetcher.get_sensors()
    
    try:
        data = fetcher.get_sensor_data(
            start_date=datetime.now() - timedelta(days=7),
            limit=50000
        )
        
        if len(data) == 0:
            st.warning("No recent data available for health check")
            return
        
        analyzer = StatisticalAnalyzer(data)
        
        # Health scores for all sensors
        health_scores = []
        for sensor_id in sensors_df["sensor_id"].unique():
            health_info = analyzer.get_sensor_health_score(sensor_id)
            sensor_name = sensors_df[sensors_df["sensor_id"] == sensor_id]["sensor_name"].values[0]
            health_info["sensor_name"] = sensor_name
            health_scores.append(health_info)
        
        health_df = pd.DataFrame(health_scores)
        
        # Display health metrics
        st.subheader("Overall Health")
        col1, col2, col3 = st.columns(3)
        
        with col1:
            avg_health = health_df["health_score"].mean()
            st.metric("Average Health Score", f"{avg_health:.2%}")
        
        with col2:
            good_sensors = len(health_df[health_df["health_score"] >= 0.8])
            st.metric("Healthy Sensors", f"{good_sensors}/{len(health_df)}")
        
        with col3:
            problematic = len(health_df[health_df["health_score"] < 0.5])
            st.metric("Problematic Sensors", problematic)
        
        # Health visualization
        fig = px.bar(
            health_df.sort_values("health_score"),
            x="sensor_name",
            y="health_score",
            color="health_score",
            color_continuous_scale="RdYlGn",
            title="Sensor Health Scores",
            labels={"sensor_name": "Sensor", "health_score": "Health Score"}
        )
        st.plotly_chart(fig, use_container_width=True)
        
        # Detailed health table
        st.subheader("Detailed Health Information")
        display_df = health_df[[
            "sensor_name", "health_score", "data_quality", "uptime_score",
            "total_records", "recent_records", "missing_values"
        ]].sort_values("health_score", ascending=False)
        
        st.dataframe(display_df, use_container_width=True)
    
    except Exception as e:
        st.error(f"Error in health check: {e}")


if __name__ == "__main__":
    run_dashboard()
