"""Statistical analysis module for Urban Observatory data."""

from typing import Dict, List, Tuple, Optional

import pandas as pd
import numpy as np
from scipy import stats
from sklearn.preprocessing import StandardScaler
from sklearn.cluster import KMeans


class StatisticalAnalyzer:
    """Perform statistical analysis on sensor data."""

    def __init__(self, measurement_data: pd.DataFrame):
        """Initialize with measurement data.
        
        Args:
            measurement_data: DataFrame with measurement data
        """
        self.data = measurement_data.copy()
        self._prepare_data()

    def _prepare_data(self):
        """Prepare data for analysis."""
        if "measurement_timestamp" in self.data.columns:
            self.data["measurement_timestamp"] = pd.to_datetime(self.data["measurement_timestamp"])
        
        self.data["measurement_value"] = pd.to_numeric(
            self.data["measurement_value"],
            errors="coerce"
        )

    def get_summary_statistics(self, variable_id: Optional[str] = None) -> Dict:
        """Get summary statistics for measurements.
        
        Args:
            variable_id: Optional filter by variable
            
        Returns:
            Dictionary with statistical summary
        """
        if variable_id:
            data = self.data[self.data["variable_id"] == variable_id]
        else:
            data = self.data
        
        values = data["measurement_value"].dropna()
        
        if len(values) == 0:
            return {}
        
        return {
            "count": len(values),
            "mean": values.mean(),
            "median": values.median(),
            "std": values.std(),
            "min": values.min(),
            "max": values.max(),
            "q25": values.quantile(0.25),
            "q75": values.quantile(0.75),
            "variance": values.var(),
            "skewness": values.skew(),
            "kurtosis": values.kurtosis(),
        }

    def detect_anomalies(
        self,
        sensor_id: str,
        threshold: float = 2.5,
    ) -> pd.DataFrame:
        """Detect anomalies using z-score method.
        
        Args:
            sensor_id: Sensor to analyze
            threshold: Z-score threshold for anomaly detection
            
        Returns:
            DataFrame with anomalies marked
        """
        sensor_data = self.data[self.data["sensor_id"] == sensor_id].copy()
        sensor_data = sensor_data.sort_values("measurement_timestamp")
        
        values = sensor_data["measurement_value"].dropna()
        
        if len(values) < 2:
            sensor_data["is_anomaly"] = False
            return sensor_data
        
        z_scores = np.abs(stats.zscore(values))
        sensor_data.loc[sensor_data["measurement_value"].notna(), "is_anomaly"] = (
            z_scores > threshold
        )
        sensor_data["is_anomaly"] = sensor_data["is_anomaly"].fillna(False)
        
        return sensor_data

    def get_time_series_statistics(
        self,
        sensor_id: str,
        freq: str = "D",
    ) -> pd.DataFrame:
        """Get time series statistics aggregated by frequency.
        
        Args:
            sensor_id: Sensor to analyze
            freq: Frequency for aggregation ('D' for daily, 'H' for hourly, etc.)
            
        Returns:
            DataFrame with time series statistics
        """
        sensor_data = self.data[self.data["sensor_id"] == sensor_id].copy()
        sensor_data = sensor_data.sort_values("measurement_timestamp")
        sensor_data = sensor_data.set_index("measurement_timestamp")
        
        resampled = sensor_data["measurement_value"].resample(freq).agg([
            "count", "mean", "std", "min", "max"
        ])
        
        return resampled

    def get_correlation_matrix(self) -> pd.DataFrame:
        """Get correlation matrix between sensors measuring the same variable.
        
        Returns:
            Correlation matrix DataFrame
        """
        # Pivot data to get sensor measurements as columns
        pivot_data = self.data.pivot_table(
            index="measurement_timestamp",
            columns="sensor_id",
            values="measurement_value"
        )
        
        correlation = pivot_data.corr()
        return correlation

    def detect_data_gaps(self, sensor_id: str) -> pd.DataFrame:
        """Detect gaps in time series data.
        
        Args:
            sensor_id: Sensor to analyze
            
        Returns:
            DataFrame with gaps information
        """
        sensor_data = self.data[self.data["sensor_id"] == sensor_id].copy()
        sensor_data = sensor_data.sort_values("measurement_timestamp")
        
        # Calculate time differences
        sensor_data["time_diff"] = sensor_data["measurement_timestamp"].diff()
        
        # Get common frequency (most common time difference)
        time_diffs = sensor_data["time_diff"].dropna()
        if len(time_diffs) > 0:
            common_freq = time_diffs.mode()[0]
            threshold = common_freq * 1.5
            
            gaps = sensor_data[sensor_data["time_diff"] > threshold].copy()
            return gaps
        
        return pd.DataFrame()

    def trend_analysis(
        self,
        sensor_id: str,
        days: int = 7,
    ) -> Dict:
        """Analyze trend in sensor data.
        
        Args:
            sensor_id: Sensor to analyze
            days: Number of days to consider
            
        Returns:
            Dictionary with trend analysis results
        """
        sensor_data = self.data[self.data["sensor_id"] == sensor_id].copy()
        sensor_data = sensor_data.sort_values("measurement_timestamp")
        
        # Filter to recent data
        cutoff_date = sensor_data["measurement_timestamp"].max() - pd.Timedelta(days=days)
        recent_data = sensor_data[sensor_data["measurement_timestamp"] >= cutoff_date]
        
        if len(recent_data) < 2:
            return {"trend": None, "slope": None, "r_value": None}
        
        values = recent_data["measurement_value"].dropna()
        x = np.arange(len(values))
        
        if len(values) < 2:
            return {"trend": None, "slope": None, "r_value": None}
        
        slope, intercept, r_value, p_value, std_err = stats.linregress(x, values)
        
        if slope > 0:
            trend = "Increasing"
        elif slope < 0:
            trend = "Decreasing"
        else:
            trend = "Stable"
        
        return {
            "trend": trend,
            "slope": slope,
            "r_value": r_value,
            "p_value": p_value,
            "std_err": std_err,
        }

    def compare_sensors(
        self,
        variable_id: str,
        metric: str = "mean",
    ) -> pd.DataFrame:
        """Compare statistics across sensors for a variable.
        
        Args:
            variable_id: Variable to compare
            metric: Metric to compare ('mean', 'std', 'min', 'max')
            
        Returns:
            DataFrame with comparison results
        """
        var_data = self.data[self.data["variable_id"] == variable_id]
        
        if metric == "mean":
            comparison = var_data.groupby("sensor_id")["measurement_value"].mean()
        elif metric == "std":
            comparison = var_data.groupby("sensor_id")["measurement_value"].std()
        elif metric == "min":
            comparison = var_data.groupby("sensor_id")["measurement_value"].min()
        elif metric == "max":
            comparison = var_data.groupby("sensor_id")["measurement_value"].max()
        else:
            comparison = var_data.groupby("sensor_id")["measurement_value"].mean()
        
        # Add sensor names
        sensor_names = var_data.drop_duplicates("sensor_id")[["sensor_id", "sensor_name"]].set_index("sensor_id")
        comparison_df = pd.DataFrame({
            "sensor_id": comparison.index,
            metric: comparison.values,
        })
        comparison_df = comparison_df.merge(
            sensor_names.reset_index(),
            on="sensor_id"
        )
        
        return comparison_df.sort_values(metric, ascending=False)

    def cluster_sensors(
        self,
        n_clusters: int = 3,
        variables: Optional[List[str]] = None,
    ) -> Tuple[pd.DataFrame, KMeans]:
        """Cluster sensors based on their measurements.
        
        Args:
            n_clusters: Number of clusters
            variables: Optional list of variables to consider
            
        Returns:
            Tuple of (DataFrame with cluster assignments, KMeans model)
        """
        # Prepare data for clustering
        if variables:
            cluster_data = self.data[self.data["variable_id"].isin(variables)]
        else:
            cluster_data = self.data
        
        # Pivot to get sensors as rows and variables as columns
        pivot = cluster_data.pivot_table(
            index="sensor_id",
            columns="variable_id",
            values="measurement_value",
            aggfunc="mean"
        )
        
        # Fill NaN values and normalize
        pivot_filled = pivot.fillna(pivot.mean())
        scaler = StandardScaler()
        scaled_data = scaler.fit_transform(pivot_filled)
        
        # Fit KMeans
        kmeans = KMeans(n_clusters=n_clusters, random_state=42)
        clusters = kmeans.fit_predict(scaled_data)
        
        # Create results dataframe
        result_df = pd.DataFrame({
            "sensor_id": pivot.index,
            "cluster": clusters,
        })
        
        return result_df, kmeans

    def get_sensor_health_score(self, sensor_id: str) -> Dict:
        """Calculate health score for a sensor.
        
        Args:
            sensor_id: Sensor to analyze
            
        Returns:
            Dictionary with health metrics
        """
        sensor_data = self.data[self.data["sensor_id"] == sensor_id]
        
        total_records = len(sensor_data)
        recent_records = len(sensor_data[
            sensor_data["measurement_timestamp"] >= 
            sensor_data["measurement_timestamp"].max() - pd.Timedelta(days=1)
        ])
        
        missing_values = sensor_data["measurement_value"].isna().sum()
        data_quality = 1 - (missing_values / total_records) if total_records > 0 else 0
        
        # Uptime (assuming data should be continuous)
        if recent_records > 0:
            uptime_score = min(1.0, recent_records / 24)  # Expect 24 records per day
        else:
            uptime_score = 0
        
        # Combine scores
        health_score = (data_quality * 0.6 + uptime_score * 0.4)
        
        return {
            "sensor_id": sensor_id,
            "health_score": health_score,
            "data_quality": data_quality,
            "uptime_score": uptime_score,
            "total_records": total_records,
            "recent_records": recent_records,
            "missing_values": missing_values,
        }
