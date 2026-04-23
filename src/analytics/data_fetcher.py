"""Data fetcher module for retrieving data from Urban Observatory database."""

import os
from datetime import datetime, timedelta
from typing import Optional, List

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool
from dotenv import load_dotenv


class DataFetcher:
    """Fetch sensor data from Urban Observatory database."""

    def __init__(self, config_path: Optional[str] = None):
        """Initialize database connection.
        
        Args:
            config_path: Optional path to .env file. If None, uses default .env
        """
        load_dotenv(config_path)
        
        # Get connection parameters
        self.host = os.getenv("AZURE_SQL_HOST", os.getenv("DB_HOST"))
        self.user = os.getenv("AZURE_SQL_USER", os.getenv("DB_USER"))
        self.password = os.getenv("AZURE_SQL_PASSWORD", os.getenv("DB_PASSWORD"))
        self.database = os.getenv("AZURE_SQL_DB", os.getenv("DB_NAME"))
        
        # Create connection string
        if "database.windows.net" in (self.host or "") or "windows.net" in (self.host or ""):
            # Azure SQL Server - use TDS driver (FreeTDS) instead of ODBC
            # Format: mssql+pymssql://user:password@host/database
            self.connection_string = (
                f"mssql+pymssql://{self.user}:{self.password}@"
                f"{self.host}/{self.database}"
            )
        else:
            # MySQL
            self.connection_string = (
                f"mysql+pymysql://{self.user}:{self.password}@"
                f"{self.host}/{self.database}"
            )
        
        self.engine = create_engine(
            self.connection_string,
            poolclass=QueuePool,
            pool_size=10,
            max_overflow=20,
        )

    def get_sensors(self) -> pd.DataFrame:
        """Retrieve all sensors with their metadata and locations.
        
        Returns:
            DataFrame with sensor information including location coordinates
        """
        query = text("""
            SELECT 
                s.sensor_id,
                s.name AS sensor_name,
                'N/A' AS sensor_description,
                'N/A' AS sensor_type,
                l.latitude,
                l.longitude,
                GETDATE() AS installation_date,
                'active' AS status
            FROM sensor s
            INNER JOIN sensor_location sl ON s.sensor_id = sl.sensor_id
            INNER JOIN location l ON sl.location_id = l.location_id
            WHERE l.latitude IS NOT NULL AND l.longitude IS NOT NULL
            ORDER BY s.name
        """)
        
        with self.engine.connect() as conn:
            result = pd.read_sql_query(query, conn)
        
        return result

    def get_sensor_data(
        self,
        sensor_id: Optional[str] = None,
        variable_id: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        limit: Optional[int] = None,
    ) -> pd.DataFrame:
        """Retrieve sensor measurements data.
        
        Args:
            sensor_id: Filter by specific sensor
            variable_id: Filter by specific variable/measurement type
            start_date: Start date for data retrieval (default: last 7 days)
            end_date: End date for data retrieval (default: now)
            limit: Maximum number of records to retrieve
            
        Returns:
            DataFrame with measurement data
        """
        if start_date is None:
            start_date = datetime.now() - timedelta(days=7)
        if end_date is None:
            end_date = datetime.now()
        
        conditions = ["1=1"]
        params = {"start_date": start_date, "end_date": end_date}
        
        if sensor_id:
            conditions.append("o.sensor_id = :sensor_id")
            params["sensor_id"] = sensor_id
        
        if variable_id:
            conditions.append("o.variable_id = :variable_id")
            params["variable_id"] = variable_id
        
        where_clause = " AND ".join(conditions)
        limit_clause = f"TOP {limit}" if limit else ""
        
        query = text(f"""
            SELECT {limit_clause}
                o.observation_id,
                o.sensor_id,
                o.variable_id,
                o.value AS measurement_value,
                v.units AS measurement_unit,
                o.ts AS measurement_timestamp,
                s.name AS sensor_name,
                l.latitude,
                l.longitude,
                v.name AS variable_name,
                'N/A' AS variable_description
            FROM observation o
            JOIN sensor s ON o.sensor_id = s.sensor_id
            JOIN sensor_location sl ON s.sensor_id = sl.sensor_id
            JOIN location l ON sl.location_id = l.location_id
            JOIN variable v ON o.variable_id = v.variable_id
            WHERE {where_clause}
                AND o.ts BETWEEN :start_date AND :end_date
            ORDER BY o.ts DESC
        """)
        
        with self.engine.connect() as conn:
            result = pd.read_sql_query(query, conn, params=params)
        
        if "measurement_timestamp" in result.columns:
            result["measurement_timestamp"] = pd.to_datetime(result["measurement_timestamp"])
        
        return result

    def get_aggregated_data(
        self,
        variable_id: str,
        aggregation: str = "hourly",
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> pd.DataFrame:
        """Get aggregated sensor data (hourly, daily, weekly averages).
        
        Args:
            variable_id: Variable to aggregate
            aggregation: Aggregation level ('hourly', 'daily', 'weekly')
            start_date: Start date for aggregation
            end_date: End date for aggregation
            
        Returns:
            DataFrame with aggregated data
        """
        if start_date is None:
            start_date = datetime.now() - timedelta(days=30)
        if end_date is None:
            end_date = datetime.now()
        
        date_format_map = {
            "hourly": "%Y-%m-%d %H:00:00",
            "daily": "%Y-%m-%d",
            "weekly": "%Y-W%U",
        }
        
        date_format = date_format_map.get(aggregation, "%Y-%m-%d")
        
        query = text(f"""
            SELECT 
                s.sensor_id,
                s.name AS sensor_name,
                v.name AS variable_name,
                CONVERT(VARCHAR(20), o.ts, {self._get_sql_date_format(aggregation)}) as time_bucket,
                AVG(CAST(o.value AS FLOAT)) as avg_value,
                MIN(CAST(o.value AS FLOAT)) as min_value,
                MAX(CAST(o.value AS FLOAT)) as max_value,
                COUNT(*) as measurement_count
            FROM observation o
            JOIN sensor s ON o.sensor_id = s.sensor_id
            JOIN variable v ON o.variable_id = v.variable_id
            WHERE o.variable_id = :variable_id
                AND o.ts BETWEEN :start_date AND :end_date
            GROUP BY s.sensor_id, s.name, v.name,
                     CONVERT(VARCHAR(20), o.ts, {self._get_sql_date_format(aggregation)})
            ORDER BY s.sensor_id, time_bucket
        """)
        
        with self.engine.connect() as conn:
            result = pd.read_sql_query(
                query,
                conn,
                params={"variable_id": variable_id, "start_date": start_date, "end_date": end_date}
            )
        
        return result

    def get_variables(self) -> pd.DataFrame:
        """Retrieve all available variables/measurement types.
        
        Returns:
            DataFrame with variable metadata
        """
        query = text("""
            SELECT 
                variable_id,
                name AS variable_name,
                'N/A' AS variable_description,
                units AS variable_unit
            FROM variable
            ORDER BY name
        """)
        
        with self.engine.connect() as conn:
            result = pd.read_sql_query(query, conn)
        
        return result

    @staticmethod
    def _get_sql_date_format(aggregation: str) -> int:
        """Get SQL Server date format code for aggregation level.
        
        Args:
            aggregation: Type of aggregation
            
        Returns:
            SQL Server date format code
        """
        format_map = {
            "hourly": 120,  # YYYY-MM-DD HH:mm:ss
            "daily": 23,    # YYYY-MM-DD
            "weekly": 21,   # dd/mm/yy
        }
        return format_map.get(aggregation, 23)

    def close(self):
        """Close database connection."""
        self.engine.dispose()
