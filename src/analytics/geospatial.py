"""Geospatial analysis and visualization module."""

from typing import Optional, List, Tuple

import geopandas as gpd
import pandas as pd
import folium
from folium import plugins
import numpy as np
from shapely.geometry import Point


class GeospatialAnalyzer:
    """Create geospatial visualizations and analyses."""

    def __init__(self, sensor_data: pd.DataFrame):
        """Initialize with sensor data.
        
        Args:
            sensor_data: DataFrame with sensor information including latitude and longitude
        """
        self.sensor_data = sensor_data
        self.gdf = self._create_geodataframe()

    def _create_geodataframe(self) -> gpd.GeoDataFrame:
        """Create GeoDataFrame from sensor data.
        
        Returns:
            GeoDataFrame with geometry column
        """
        geometry = [Point(xy) for xy in zip(self.sensor_data.longitude, self.sensor_data.latitude)]
        gdf = gpd.GeoDataFrame(
            self.sensor_data,
            geometry=geometry,
            crs="EPSG:4326"
        )
        return gdf

    def create_sensor_map(
        self,
        measurement_data: Optional[pd.DataFrame] = None,
        zoom_start: int = 12,
        title: str = "Urban Observatory Sensors",
    ) -> folium.Map:
        """Create interactive map of sensors.
        
        Args:
            measurement_data: Optional measurement data to color-code sensors
            zoom_start: Initial zoom level
            title: Map title
            
        Returns:
            Folium map object
        """
        # Calculate center of map
        center_lat = self.gdf.latitude.mean()
        center_lon = self.gdf.longitude.mean()
        
        # Create base map
        m = folium.Map(
            location=[center_lat, center_lon],
            zoom_start=zoom_start,
            tiles="OpenStreetMap"
        )
        
        # Add title using HTML
        title_html = '''
             <div style="position: fixed; 
                     top: 10px; left: 50px; width: 200px; height: 60px; 
                     background-color: white; border:2px solid grey; z-index:9999; 
                     font-size:16px; padding: 10px">
             <b>{}</b>
             </div>
             '''.format(title)
        m.get_root().html.add_child(folium.Element(title_html))
        
        # Add sensors
        for idx, row in self.gdf.iterrows():
            popup_text = f"""
            <b>{row['sensor_name']}</b><br>
            ID: {row['sensor_id']}<br>
            Type: {row.get('sensor_type', 'N/A')}<br>
            Status: {row.get('status', 'N/A')}
            """
            
            folium.CircleMarker(
                location=[row.latitude, row.longitude],
                radius=8,
                popup=folium.Popup(popup_text, max_width=250),
                color="blue",
                fill=True,
                fillColor="blue",
                fillOpacity=0.7,
                weight=2,
            ).add_to(m)
        
        return m

    def create_heatmap(
        self,
        measurement_data: pd.DataFrame,
        value_column: str = "measurement_value",
        zoom_start: int = 12,
    ) -> folium.Map:
        """Create heatmap visualization of measurements.
        
        Args:
            measurement_data: DataFrame with measurement values and coordinates
            value_column: Column name with values to visualize
            zoom_start: Initial zoom level
            
        Returns:
            Folium map with heatmap layer
        """
        # Group by sensor and get latest/average value
        grouped = measurement_data.groupby("sensor_id").agg({
            "measurement_value": "mean",
            "latitude": "first",
            "longitude": "first",
            "sensor_name": "first"
        }).reset_index()
        
        # Normalize values for color mapping
        values = pd.to_numeric(grouped["measurement_value"], errors="coerce")
        v_min = values.min()
        v_max = values.max()
        values_normalized = (values - v_min) / (v_max - v_min) if v_max > v_min else values
        
        # Create base map
        center_lat = grouped.latitude.mean()
        center_lon = grouped.longitude.mean()
        
        m = folium.Map(
            location=[center_lat, center_lon],
            zoom_start=zoom_start,
            tiles="OpenStreetMap"
        )
        
        # Add markers with color gradient
        for idx, row in grouped.iterrows():
            color_intensity = values_normalized.iloc[idx]
            
            # Determine color based on intensity
            if color_intensity < 0.33:
                color = "green"
            elif color_intensity < 0.67:
                color = "orange"
            else:
                color = "red"
            
            popup_text = f"""
            <b>{row['sensor_name']}</b><br>
            Value: {row['measurement_value']:.2f}
            """
            
            folium.CircleMarker(
                location=[row.latitude, row.longitude],
                radius=12,
                popup=folium.Popup(popup_text, max_width=250),
                color=color,
                fill=True,
                fillColor=color,
                fillOpacity=0.7,
                weight=2,
            ).add_to(m)
        
        return m

    def create_cluster_map(
        self,
        measurement_data: pd.DataFrame,
        zoom_start: int = 12,
    ) -> folium.Map:
        """Create map with marker clusters.
        
        Args:
            measurement_data: DataFrame with measurement data
            zoom_start: Initial zoom level
            
        Returns:
            Folium map with clustered markers
        """
        # Prepare data
        grouped = measurement_data.groupby("sensor_id").agg({
            "measurement_value": "mean",
            "latitude": "first",
            "longitude": "first",
            "sensor_name": "first"
        }).reset_index()
        
        # Create base map
        center_lat = grouped.latitude.mean()
        center_lon = grouped.longitude.mean()
        
        m = folium.Map(
            location=[center_lat, center_lon],
            zoom_start=zoom_start,
            tiles="OpenStreetMap"
        )
        
        # Add marker cluster
        marker_cluster = plugins.MarkerCluster().add_to(m)
        
        for idx, row in grouped.iterrows():
            popup_text = f"""
            <b>{row['sensor_name']}</b><br>
            Value: {row['measurement_value']:.2f}
            """
            
            folium.Marker(
                location=[row.latitude, row.longitude],
                popup=folium.Popup(popup_text, max_width=250),
                icon=folium.Icon(color="blue", icon="info-sign"),
            ).add_to(marker_cluster)
        
        return m

    def get_bounding_box(self) -> Tuple[float, float, float, float]:
        """Get bounding box of all sensors.
        
        Returns:
            Tuple of (min_lat, max_lat, min_lon, max_lon)
        """
        return (
            self.gdf.latitude.min(),
            self.gdf.latitude.max(),
            self.gdf.longitude.min(),
            self.gdf.longitude.max(),
        )

    def get_sensor_density(self, grid_size: int = 10) -> gpd.GeoDataFrame:
        """Calculate sensor density in grid cells.
        
        Args:
            grid_size: Number of grid cells per side
            
        Returns:
            GeoDataFrame with grid and sensor counts
        """
        min_lat, max_lat, min_lon, max_lon = self.get_bounding_box()
        
        # Create grid
        lat_step = (max_lat - min_lat) / grid_size
        lon_step = (max_lon - min_lon) / grid_size
        
        cells = []
        for i in range(grid_size):
            for j in range(grid_size):
                cell_bounds = (
                    min_lat + i * lat_step,
                    min_lat + (i + 1) * lat_step,
                    min_lon + j * lon_step,
                    min_lon + (j + 1) * lon_step,
                )
                
                # Count sensors in cell
                sensor_count = len(self.gdf[
                    (self.gdf.latitude >= cell_bounds[0]) &
                    (self.gdf.latitude < cell_bounds[1]) &
                    (self.gdf.longitude >= cell_bounds[2]) &
                    (self.gdf.longitude < cell_bounds[3])
                ])
                
                # Create cell geometry
                from shapely.geometry import box
                cell_geom = box(cell_bounds[2], cell_bounds[0], cell_bounds[3], cell_bounds[1])
                cells.append({
                    "geometry": cell_geom,
                    "sensor_count": sensor_count
                })
        
        grid_gdf = gpd.GeoDataFrame(cells, crs="EPSG:4326")
        return grid_gdf
