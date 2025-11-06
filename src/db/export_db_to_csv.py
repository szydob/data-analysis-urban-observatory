"""
Export Azure SQL Database tables to CSV files.

This script exports all tables (observation, sensor, variable, location, etc.)
to CSV files for backup or offline analysis.
"""

import os
import yaml
from pathlib import Path
from datetime import datetime
from sqlalchemy import create_engine, text, inspect
import pandas as pd
from dotenv import load_dotenv
import logging

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def load_config():
    """Load database configuration from YAML file."""
    config_path = Path(__file__).parent / "db_config.yaml"
    with open(config_path, 'r') as f:
        config = yaml.safe_load(f)
    return config


def create_db_engine():
    """Create SQLAlchemy engine for database connection."""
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
        f"&Connection Timeout=120"
        f"&Login Timeout=120"
    )
    
    connection_str = f"mssql+pyodbc://{user}:{pw}@{host}:1433/{db}{connection_params}"
    return create_engine(connection_str, pool_pre_ping=True)


def get_table_names(engine):
    """Get all table names from database."""
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    logger.info(f"Found {len(tables)} tables: {', '.join(tables)}")
    return tables


def get_table_row_count(engine, table_name):
    """Get row count for a table."""
    query = text(f"SELECT COUNT(*) FROM [{table_name}]")
    with engine.connect() as conn:
        result = conn.execute(query)
        return result.scalar()


def export_table_to_csv(engine, table_name, output_dir, chunk_size=50000):
    """
    Export a table to CSV file.
    For large tables, exports in chunks to avoid memory issues.
    """
    logger.info(f"Exporting table: {table_name}")
    
    # Get row count
    row_count = get_table_row_count(engine, table_name)
    logger.info(f"  Total rows: {row_count:,}")
    
    if row_count == 0:
        logger.warning(f"  Table {table_name} is empty, skipping")
        return None
    
    output_file = output_dir / f"{table_name}.csv"
    
    # For small tables, export directly
    if row_count < chunk_size:
        query = f"SELECT * FROM [{table_name}]"
        df = pd.read_sql(query, engine)
        df.to_csv(output_file, index=False)
        logger.info(f"  ✓ Exported to {output_file}")
        return output_file
    
    # For large tables, export in chunks
    logger.info(f"  Large table - exporting in chunks of {chunk_size:,} rows...")
    query = f"SELECT * FROM [{table_name}]"
    
    first_chunk = True
    total_exported = 0
    
    for chunk_df in pd.read_sql(query, engine, chunksize=chunk_size):
        mode = 'w' if first_chunk else 'a'
        header = first_chunk
        chunk_df.to_csv(output_file, mode=mode, header=header, index=False)
        
        total_exported += len(chunk_df)
        logger.info(f"    Progress: {total_exported:,}/{row_count:,} rows ({total_exported/row_count*100:.1f}%)")
        first_chunk = False
    
    logger.info(f"  ✓ Exported {total_exported:,} rows to {output_file}")
    return output_file


def export_table_with_filters(engine, table_name, output_dir, where_clause=None, order_by=None):
    """
    Export table with custom SQL filters.
    
    Example:
        export_table_with_filters(engine, "observation", output_dir, 
                                 where_clause="ts >= '2025-11-01'",
                                 order_by="ts DESC")
    """
    logger.info(f"Exporting {table_name} with filters...")
    
    query = f"SELECT * FROM [{table_name}]"
    if where_clause:
        query += f" WHERE {where_clause}"
    if order_by:
        query += f" ORDER BY {order_by}"
    
    logger.info(f"  Query: {query}")
    
    df = pd.read_sql(query, engine)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = output_dir / f"{table_name}_filtered_{timestamp}.csv"
    df.to_csv(output_file, index=False)
    
    logger.info(f"  ✓ Exported {len(df):,} rows to {output_file}")
    return output_file


def export_database(output_dir=None, tables=None, chunk_size=50000):
    """
    Export entire database or specific tables to CSV files.
    
    Args:
        output_dir: Directory to save CSV files (default: exports/TIMESTAMP)
        tables: List of table names to export (default: all tables)
        chunk_size: Rows per chunk for large tables (default: 50000)
    """
    # Load environment variables
    env_path = Path(__file__).parent.parent.parent / ".env"
    if env_path.exists():
        load_dotenv(env_path)
    
    # Create output directory
    if output_dir is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_dir = Path(__file__).parent / "exports" / f"export_{timestamp}"
    else:
        output_dir = Path(output_dir)
    
    output_dir.mkdir(parents=True, exist_ok=True)
    logger.info(f"Export directory: {output_dir}")
    
    # Connect to database
    logger.info("Connecting to database...")
    engine = create_db_engine()
    
    # Get tables to export
    if tables is None:
        tables = get_table_names(engine)
    
    # Export each table
    exported_files = {}
    total_start = datetime.now()
    
    for table_name in tables:
        try:
            start_time = datetime.now()
            output_file = export_table_to_csv(engine, table_name, output_dir, chunk_size)
            duration = (datetime.now() - start_time).total_seconds()
            
            if output_file:
                exported_files[table_name] = output_file
                logger.info(f"  Time taken: {duration:.1f} seconds")
        
        except Exception as e:
            logger.error(f"Failed to export {table_name}: {e}", exc_info=True)
    
    total_duration = (datetime.now() - total_start).total_seconds()
    
    # Summary
    print("\n" + "="*80)
    print("EXPORT SUMMARY")
    print("="*80)
    print(f"Total tables exported: {len(exported_files)}/{len(tables)}")
    print(f"Output directory: {output_dir}")
    print(f"Total time: {total_duration/60:.1f} minutes")
    print("\nExported files:")
    for table, file_path in exported_files.items():
        size_mb = file_path.stat().st_size / (1024 * 1024)
        print(f"  {table}: {file_path.name} ({size_mb:.1f} MB)")
    print("="*80 + "\n")
    
    return exported_files


def main():
    """Main execution with interactive options."""
    import argparse
    
    parser = argparse.ArgumentParser(description='Export Azure SQL Database to CSV')
    parser.add_argument('--tables', nargs='+', help='Specific tables to export (default: all)')
    parser.add_argument('--output', help='Output directory (default: exports/TIMESTAMP)')
    parser.add_argument('--chunk-size', type=int, default=50000, 
                       help='Chunk size for large tables (default: 50000)')
    parser.add_argument('--recent', action='store_true',
                       help='Export only recent observations (last 30 days)')
    
    args = parser.parse_args()
    
    if args.recent:
        # Export only recent data
        env_path = Path(__file__).parent.parent.parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)
        
        output_dir = Path(__file__).parent / "exports" / "recent_data"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        engine = create_db_engine()
        
        # Export recent observations
        export_table_with_filters(
            engine, "observation", output_dir,
            where_clause="ts >= DATEADD(day, -30, GETUTCDATE())",
            order_by="ts DESC"
        )
        
        # Export all metadata tables
        for table in ['sensor', 'variable', 'location', 'sensor_location', 'sensor_variable']:
            try:
                export_table_to_csv(engine, table, output_dir, chunk_size=args.chunk_size)
            except Exception as e:
                logger.warning(f"Could not export {table}: {e}")
    else:
        # Full export
        export_database(
            output_dir=args.output,
            tables=args.tables,
            chunk_size=args.chunk_size
        )


if __name__ == "__main__":
    main()
