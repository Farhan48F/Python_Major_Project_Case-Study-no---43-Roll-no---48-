"""Entry point for HolidayHub Reservation & Revenue Management CLI."""

from holidayhub.cli import HolidayHubCLI
from holidayhub.config import get_settings
from holidayhub.db import DatabaseManager


def main() -> None:
    """Initialize database and launch interactive CLI."""
    settings = get_settings()
    db = DatabaseManager(settings.db_path)
    db.init_schema("sql/schema.sql")
    cli = HolidayHubCLI(db)
    try:
        cli.run()
    finally:
        db.close()


if __name__ == "__main__":
    main()
