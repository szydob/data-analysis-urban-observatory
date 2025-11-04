from dotenv import load_dotenv
import os
from urllib.parse import quote_plus
from sqlalchemy import (
    Boolean,
    create_engine,
    Column,
    Integer,
    String,
    DECIMAL,
    Float,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    Index,
    engine,
)
from sqlalchemy.orm import declarative_base

load_dotenv()

user = os.getenv("AZURE_SQL_USER")
pw = os.getenv("AZURE_SQL_PASSWORD")
host = os.getenv("AZURE_SQL_HOST")
db = os.getenv("AZURE_SQL_DB")
# allow overriding the driver via env (default to the MS driver name)
driver = os.getenv("AZURE_SQL_DRIVER", "ODBC Driver 18 for SQL Server")

conn_url = engine.URL.create(
    "mssql+pyodbc",
    username=user,
    password=pw,
    host=host,
    database=db,
    query={
        "driver": driver,        # pass the raw driver name
        "Encrypt": "no",
    },
)

try:
    engine_created = create_engine(conn_url)
except ModuleNotFoundError:
    print("pyodbc not installed in this Python environment. Install pyodbc into your venv.")
    raise
except Exception as e:
    print("ODBC driver connect error. Ensure the native ODBC driver is installed and the driver name matches.")
    print("Requested driver:", driver)
    raise

Base = declarative_base()


class Sensor(Base):
    __tablename__ = "sensor"
    sensor_id = Column(Integer, primary_key=True)
    name = Column(String(128), unique=True, nullable=False)  # sensor_name from API


class Variable(Base):
    __tablename__ = "variable"
    variable_id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(64), unique=True, nullable=False)  # e.g. "O3"
    name = Column(String(128), nullable=False)  # descriptive name e.g. "Ozone"
    units = Column(String(32))  # default unit
    theme = Column(String(64))  # e.g. "Air Quality"


class Location(Base):
    __tablename__ = "location"
    location_id = Column(
        Integer, primary_key=True, autoincrement=True
    )  # autoincremented ID
    longitude = Column(DECIMAL(9, 6))  # longitude
    latitude = Column(DECIMAL(9, 6))  # latitude
    ground_elevation_m = Column(DECIMAL(7, 2))  # ground elevation


class Observation(Base):
    __tablename__ = "observation"
    observation_id = Column(Integer, primary_key=True, autoincrement=True)
    sensor_id = Column(Integer, ForeignKey("sensor.sensor_id"), nullable=False)
    variable_id = Column(Integer, ForeignKey("variable.variable_id"), nullable=False)
    ts = Column(DateTime, nullable=False)  # timestamp
    value = Column(Float, nullable=True)  # allow missing values
    flagged = Column(Boolean, nullable=False, default=False)  # default False

    __table_args__ = (
        UniqueConstraint("sensor_id", "variable_id", "ts", name="u_sensor_var_ts"),
        Index("ix_observation_sensor_var_ts", "sensor_id", "variable_id", "ts"),
    )

class SensorLocation(Base):
    __tablename__ = "sensor_location"
    sensor_id   = Column(Integer, ForeignKey("sensor.sensor_id"), primary_key=True, nullable=False)
    location_id = Column(Integer, ForeignKey("location.location_id"), primary_key=True, nullable=False)


class SensorVariable(Base):
    __tablename__ = "sensor_variable"
    sensor_id   = Column(Integer, ForeignKey("sensor.sensor_id"), primary_key=True, nullable=False)
    variable_id = Column(Integer, ForeignKey("variable.variable_id"), primary_key=True, nullable=False)

# Create tables - uncomment to run - it shall be ran only once to create the tables in the database (At this stage they are already created)
# Base.metadata.create_all(engine_created)
# print("All tables created successfully!")
