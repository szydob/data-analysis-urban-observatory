from dotenv import load_dotenv
import os

from sqlalchemy import create_engine, Column, Integer, BigInteger, String, DECIMAL, Float, DateTime, SmallInteger, ForeignKey, UniqueConstraint
from sqlalchemy.orm import declarative_base

load_dotenv()

user = os.getenv("AZURE_SQL_USER")
pw = os.getenv("AZURE_SQL_PASSWORD")
host = os.getenv("AZURE_SQL_HOST")
db = os.getenv("AZURE_SQL_DB")

# Use ODBC connection string for Azure SQL
# pip install pyodbc

driver = "ODBC+Driver+18+for+SQL+Server"  # or the actual driver name installed on your machine

connection_str = f"mssql+pyodbc://{user}:{pw}@{host}:1433/{db}?driver={driver}"
engine = create_engine(connection_str, echo=True)

Base = declarative_base()

class Location(Base):
    __tablename__ = "location"
    location_id = Column(Integer, primary_key=True)
    name = Column(String(128))
    longitude = Column(DECIMAL(9, 6))
    latitude = Column(DECIMAL(9, 6))
    ground_elevation_m = Column(DECIMAL(7, 2))

class Sensor(Base):
    __tablename__ = "sensor"
    sensor_id = Column(Integer, primary_key=True)
    raw_id = Column(BigInteger, unique=True)
    name = Column(String(128), nullable=False)
    location_id = Column(Integer, ForeignKey("location.location_id"), nullable=True)
    latitude = Column(DECIMAL(9, 6))
    longitude = Column(DECIMAL(9, 6))
    sensor_height_m = Column(DECIMAL(6, 2))
    status = Column(SmallInteger)  # 1=active, 0=inactive
    installed_at = Column(DateTime)
    decommissioned_at = Column(DateTime)
    created_at = Column(DateTime, server_default="CURRENT_TIMESTAMP")
    updated_at = Column(DateTime, server_default="CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP")

class Variable(Base):
    __tablename__ = "variable"
    variable_id = Column(Integer, primary_key=True)
    code = Column(String(64), unique=True, nullable=False)
    name = Column(String(128), nullable=False)
    category = Column(String(32), nullable=False)

class Stream(Base):
    __tablename__ = "stream"
    stream_id = Column(Integer, primary_key=True)
    sensor_id = Column(Integer, ForeignKey("sensor.sensor_id"), nullable=False)
    variable_id = Column(Integer, ForeignKey("variable.variable_id"), nullable=False)
    unit_symbol = Column(String(16), nullable=False)
    granularity_s = Column(SmallInteger, nullable=False)
    active = Column(SmallInteger, server_default="1")
    created_at = Column(DateTime, server_default="CURRENT_TIMESTAMP")
    __table_args__ = (UniqueConstraint("sensor_id", "variable_id", "granularity_s"), )

class Observation(Base):
    __tablename__ = "observation"
    stream_id = Column(Integer, ForeignKey("stream.stream_id"), primary_key=True)
    ts = Column(DateTime, primary_key=True)  # UTC start time
    mean_value = Column(Float, nullable=False)
    count_records = Column(SmallInteger)
    quality_flag = Column(SmallInteger)

# Create tables
Base.metadata.create_all(engine)
print("All tables created successfully!")