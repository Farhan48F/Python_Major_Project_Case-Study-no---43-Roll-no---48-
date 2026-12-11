"""Configuration loader using python-dotenv."""

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables."""

    db_path: str = os.getenv("DB_PATH", "data/holidayhub.db")
    frankfurter_api_url: str = os.getenv(
        "FRANKFURTER_API_URL", "https://api.frankfurter.app/latest"
    )
    base_currency: str = os.getenv("BASE_CURRENCY", "INR")
    raw_csv_path: str = os.getenv(
        "RAW_CSV_PATH", "data/raw_daily_bookings.csv"
    )
    log_file: str = os.getenv("LOG_FILE", "logs/holidayhub.log")
    log_level: str = os.getenv("LOG_LEVEL", "INFO")


def get_settings() -> Settings:
    """Return current application settings."""
    return Settings(
        db_path=os.getenv("DB_PATH", "data/holidayhub.db"),
        frankfurter_api_url=os.getenv(
            "FRANKFURTER_API_URL", "https://api.frankfurter.app/latest"
        ),
        base_currency=os.getenv("BASE_CURRENCY", "INR"),
        raw_csv_path=os.getenv("RAW_CSV_PATH", "data/raw_daily_bookings.csv"),
        log_file=os.getenv("LOG_FILE", "logs/holidayhub.log"),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
    )
