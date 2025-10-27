from dotenv import load_dotenv
import os

from sqlalchemy import Boolean, create_engine, Column, Integer, BigInteger, String, DECIMAL, Float, DateTime, SmallInteger, ForeignKey, UniqueConstraint
from sqlalchemy.orm import declarative_base

load_dotenv()

user = os.getenv("AZURE_SQL_USER")
pw = os.getenv("AZURE_SQL_PASSWORD")
host = os.getenv("AZURE_SQL_HOST")
db = os.getenv("AZURE_SQL_DB")

driver = "ODBC+Driver+18+for+SQL+Server"

connection_str = f"mssql+pyodbc://{user}:{pw}@{host}:1433/{db}?driver={driver}"
engine = create_engine(connection_str, echo=True)

Base = declarative_base()

class Sensor(Base):
    __tablename__ = "sensor"
    sensor_id = Column(Integer, primary_key=True)
    name = Column(String(128), unique=True, nullable=False)  # sensor_name from API
    raw_id = Column(BigInteger, unique=True)  

class Variable(Base):
    __tablename__ = "variable"
    variable_id = Column(Integer, primary_key=True)
    code = Column(String(64), unique=True, nullable=False)   # e.g. "O3"
    name = Column(String(128), nullable=False)               # descriptive name e.g. "Ozone"
    units = Column(String(32))                               # default unit
    upper_limit = Column(Float)                              # threshold (optional)
    lower_limit = Column(Float)                              # threshold (optional)
    theme = Column(String(64))                               # e.g. "Air Quality"

class Location(Base):
    __tablename__ = "location"
    location_id = Column(Integer, primary_key=True)          # autoincremented ID
    longitude = Column(DECIMAL(9, 6))                          # longitude
    latitude  = Column(DECIMAL(9, 6))                          # latitude
    ground_elevation_m = Column(DECIMAL(7, 2))                 # ground elevation

class Observation(Base):
    __tablename__ = "observation"
    observation_id = Column(Integer, primary_key=True)
    sensor_id = Column(Integer, ForeignKey("sensor.sensor_id"), nullable=False)
    variable_id = Column(Integer, ForeignKey("variable.variable_id"), nullable=False)
    ts = Column(DateTime, nullable=False)     # timestamp
    value = Column(Float, nullable=False)
    flagged = Column(Boolean)                 # whether flagged from API

# Create tables
Base.metadata.create_all(engine)
print("All tables created successfully!")