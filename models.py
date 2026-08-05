import os
from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Boolean, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///flights.db")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    telegram_id = Column(String, unique=True, index=True)
    username = Column(String, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    searches = relationship("FlightSearch", back_populates="user", cascade="all, delete-orphan")
    found_flights = relationship("FoundFlight", back_populates="user", cascade="all, delete-orphan")


class FlightSearch(Base):
    __tablename__ = "flight_searches"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    departure_city = Column(String)
    departure_code = Column(String)
    arrival_city = Column(String)
    arrival_code = Column(String)
    outbound_date = Column(String)
    return_date = Column(String, nullable=True)
    max_price = Column(Float, default=150.0)
    airlines = Column(String, default="ryanair,wizz_air")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_checked = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="searches")
    found_flights = relationship("FoundFlight", back_populates="search", cascade="all, delete-orphan")


class FoundFlight(Base):
    __tablename__ = "found_flights"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    search_id = Column(Integer, ForeignKey("flight_searches.id"), index=True)
    airline = Column(String)
    departure_code = Column(String)
    arrival_code = Column(String)
    departure_time = Column(String)
    arrival_time = Column(String)
    price = Column(Float)
    currency = Column(String, default="EUR")
    booking_url = Column(String)
    found_at = Column(DateTime, default=datetime.utcnow)
    notified = Column(Boolean, default=False)
    notified_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="found_flights")
    search = relationship("FlightSearch", back_populates="found_flights")


Base.metadata.create_all(bind=engine)
