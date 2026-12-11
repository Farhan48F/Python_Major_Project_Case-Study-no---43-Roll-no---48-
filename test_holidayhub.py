"""Pytest suite for HolidayHub using an in-memory SQLite fixture."""

import os
import sqlite3
import sys

import pandas as pd
import pytest

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
)

from holidayhub.analytics import (  # noqa: E402
    benchmark_index_eqp,
    cross_check_sql_vs_pandas,
)
from holidayhub.db import BookingConflictError, DatabaseManager  # noqa: E402
from holidayhub.etl import (  # noqa: E402
    clean_bookings_dataframe,
    fetch_table_counts,
    run_etl_pipeline,
)
from holidayhub.models import MemberGuest, RegularGuest  # noqa: E402


@pytest.fixture()
def db():
    """Provide a fresh in-memory SQLite database with 3NF schema and hotel."""
    manager = DatabaseManager(":memory:")
    manager.init_schema("sql/schema.sql")
    with manager.transaction() as conn:
        conn.execute(
            """
            INSERT INTO hotels (
                hotel_code, name, city, sector_address,
                star_rating, total_rooms
            ) VALUES (
                'HH-CHD-01', 'HolidayHub Sector 17 Plaza', 'Chandigarh',
                'Sector 17-E', 5, 20
            );
            """
        )
        conn.execute(
            """
            INSERT INTO rooms (
                hotel_id, room_number, room_type,
                base_rate_inr, max_occupancy, status
            ) VALUES (1, '101', 'Deluxe', 5000.0, 2, 'Available');
            """
        )
    yield manager
    manager.close()


def test_loyalty_discount_inheritance():
    """RegularGuest gets 0%; MemberGuest gets Silver/Gold/Platinum rates."""
    reg = RegularGuest("GST-1", "Rohan Sharma", "rohan@ex.com", "9999999999")
    silver = MemberGuest(
        "GST-2", "Priya Verma", "priya@ex.com", "8888888888", "Silver"
    )
    gold = MemberGuest(
        "GST-3", "Liam Smith", "liam@ex.com", "7777777777", "Gold"
    )
    plat = MemberGuest(
        "GST-4", "Emma Brown", "emma@ex.com", "6666666666", "Platinum"
    )

    assert reg.get_discount_rate() == 0.0
    assert reg.calculate_discounted_total(10000.0) == 10000.0
    assert silver.calculate_discounted_total(10000.0) == 9000.0
    assert gold.calculate_discounted_total(10000.0) == 8500.0
    assert plat.calculate_discounted_total(10000.0) == 8000.0


def test_foreign_key_and_check_constraints(db):
    """PRAGMA foreign_keys and CHECK constraints reject invalid records."""
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO hotels (
                    hotel_code, name, city, sector_address,
                    star_rating, total_rooms
                ) VALUES ('HH-DEL-01', 'Invalid City', 'Delhi', 'CP', 4, 10);
                """
            )

    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO rooms (
                    hotel_id, room_number, room_type,
                    base_rate_inr, max_occupancy
                ) VALUES (999, '999', 'Suite', 9000.0, 2);
                """
            )


def test_crud_and_overlap_prevention(db):
    """CRUD works safely and overlapping reservations raise conflict."""
    member = MemberGuest(
        "GST-10", "Ananya Gill", "ananya@ex.com", "9811111111", "Gold"
    )
    gid = db.add_guest(member)
    res_id = db.create_reservation(
        booking_ref="BK-1001",
        guest_id=gid,
        room_id=1,
        booking_channel="Website",
        check_in_date="2026-11-10",
        check_out_date="2026-11-12",
        num_guests=2,
    )
    row = db.get_reservation(res_id)
    assert row is not None
    # 2 nights * 5000 = 10000; Gold 15% discount => 8500.0
    assert row["quoted_total_inr"] == 8500.0

    with pytest.raises(BookingConflictError):
        db.create_reservation(
            booking_ref="BK-1002",
            guest_id=gid,
            room_id=1,
            booking_channel="Agent",
            check_in_date="2026-11-11",
            check_out_date="2026-11-13",
            num_guests=1,
        )

    assert db.update_reservation_status(res_id, "Checked-Out")
    assert db.delete_reservation(res_id)
    assert db.delete_guest(gid)


def test_transaction_rollback_on_error(db):
    """Failed transaction rolls back partial writes."""
    reg = RegularGuest("GST-20", "Kabir Nair", "kabir@ex.com", "9822222222")
    db.add_guest(reg)
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO guests (
                    guest_code, full_name, email, phone, country,
                    guest_type, membership_tier, discount_rate
                ) VALUES (
                    'GST-21', 'Temp', 'temp@ex.com', '123',
                    'India', 'Regular', 'None', 0.0
                );
                """
            )
            # Duplicate email triggers IntegrityError and rolls back GST-21
            conn.execute(
                """
                INSERT INTO guests (
                    guest_code, full_name, email, phone, country,
                    guest_type, membership_tier, discount_rate
                ) VALUES (
                    'GST-22', 'Dup', 'kabir@ex.com', '123',
                    'India', 'Regular', 'None', 0.0
                );
                """
            )
    assert db.search_guests("GST-21") == []


def test_pandas_cleaning_and_idempotent_etl(db, tmp_path):
    """Cleaning removes duplicates/overlaps/bad rows; ETL twice = 0 dups."""
    raw_df = pd.DataFrame(
        [
            {
                "booking_ref": "BK-A1",
                "payment_ref": "PAY-A1",
                "guest_code": "GST-A1",
                "guest_name": "  alice smith ",
                "guest_email": "ALICE@EXAMPLE.COM",
                "guest_phone": "+1-555-0100",
                "country": "United States",
                "guest_type": "Member",
                "membership_tier": "Silver",
                "hotel_code": "HH-CHD-01",
                "room_number": "101",
                "booking_channel": "Website",
                "check_in_date": "2026-10-01",
                "check_out_date": "2026-10-03",
                "num_guests": 1,
                "status": "Checked-Out",
                "payment_date": "2026-10-01",
                "original_currency": " usd ",
                "original_amount": 100.0,
                "payment_method": "Card",
            },
            # Duplicate booking_ref
            {
                "booking_ref": "BK-A1",
                "payment_ref": "PAY-A1",
                "guest_code": "GST-A1",
                "guest_name": "alice smith",
                "guest_email": "alice@example.com",
                "guest_phone": "+1-555-0100",
                "country": "United States",
                "guest_type": "Member",
                "membership_tier": "Silver",
                "hotel_code": "HH-CHD-01",
                "room_number": "101",
                "booking_channel": "Website",
                "check_in_date": "2026-10-01",
                "check_out_date": "2026-10-03",
                "num_guests": 1,
                "status": "Checked-Out",
                "payment_date": "2026-10-01",
                "original_currency": "USD",
                "original_amount": 100.0,
                "payment_method": "Card",
            },
            # Overlapping room stay
            {
                "booking_ref": "BK-A2",
                "payment_ref": "PAY-A2",
                "guest_code": "GST-A1",
                "guest_name": "alice smith",
                "guest_email": "alice@example.com",
                "guest_phone": "+1-555-0100",
                "country": "United States",
                "guest_type": "Member",
                "membership_tier": "Silver",
                "hotel_code": "HH-CHD-01",
                "room_number": "101",
                "booking_channel": "Agent",
                "check_in_date": "2026-10-02",
                "check_out_date": "2026-10-04",
                "num_guests": 1,
                "status": "Checked-Out",
                "payment_date": "2026-10-02",
                "original_currency": "USD",
                "original_amount": 100.0,
                "payment_method": "Card",
            },
            # Valid 2nd stay for repeat guest check
            {
                "booking_ref": "BK-A3",
                "payment_ref": "PAY-A3",
                "guest_code": "GST-A1",
                "guest_name": "alice smith",
                "guest_email": "alice@example.com",
                "guest_phone": "+1-555-0100",
                "country": "United States",
                "guest_type": "Member",
                "membership_tier": "Silver",
                "hotel_code": "HH-CHD-01",
                "room_number": "101",
                "booking_channel": "Website",
                "check_in_date": "2026-10-10",
                "check_out_date": "2026-10-12",
                "num_guests": 1,
                "status": "Checked-Out",
                "payment_date": "2026-10-10",
                "original_currency": "INR",
                "original_amount": 9000.0,
                "payment_method": "UPI",
            },
            # Invalid currency row
            {
                "booking_ref": "BK-BAD",
                "payment_ref": "PAY-BAD",
                "guest_code": "GST-B",
                "guest_name": "Bad Row",
                "guest_email": "bad@example.com",
                "guest_phone": "123",
                "country": "India",
                "guest_type": "Regular",
                "membership_tier": "None",
                "hotel_code": "HH-CHD-01",
                "room_number": "101",
                "booking_channel": "Walk-in",
                "check_in_date": "2026-10-15",
                "check_out_date": "2026-10-16",
                "num_guests": 1,
                "status": "Confirmed",
                "payment_date": "2026-10-15",
                "original_currency": "XXX",
                "original_amount": 1000.0,
                "payment_method": "Cash",
            },
        ]
    )

    cleaned, stats = clean_bookings_dataframe(
        raw_df, {"INR": 1.0, "USD": 90.0}
    )
    assert stats["dropped_invalid"] == 1
    assert stats["duplicate_refs_removed"] == 1
    assert stats["overlaps_removed"] == 1
    assert stats["cleaned_rows"] == 2
    assert cleaned["nights"].tolist() == [2, 2]

    csv_file = tmp_path / "sample.csv"
    raw_df.to_csv(csv_file, index=False)

    run_etl_pipeline(db, str(csv_file), api_url="http://127.0.0.1:9/invalid")
    counts_1 = fetch_table_counts(db)
    run_etl_pipeline(db, str(csv_file), api_url="http://127.0.0.1:9/invalid")
    counts_2 = fetch_table_counts(db)
    assert counts_1 == counts_2
    assert counts_2["reservations"] == 2

    check = cross_check_sql_vs_pandas(db)
    assert check["exact_match"] is True
    assert check["sql_repeat_guests"] == 1

    eqp = benchmark_index_eqp(db)
    assert any("SCAN" in line for line in eqp["before"])
    assert any("INDEX" in line for line in eqp["after"])
