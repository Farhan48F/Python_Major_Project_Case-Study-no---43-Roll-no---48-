"""Seed 10 Chandigarh hotels, 200 rooms, and 1,200+ dirty/clean bookings."""

import csv
from datetime import date, timedelta
import os
import random
import sys

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
)

from holidayhub.config import get_settings  # noqa: E402
from holidayhub.db import DatabaseManager  # noqa: E402
from holidayhub.etl import run_etl_pipeline  # noqa: E402

CHANDIGARH_HOTELS = [
    ("HH-CHD-01", "HolidayHub Sector 17 Plaza", "Sector 17-E", 5),
    ("HH-CHD-02", "HolidayHub Sukhna Lake View", "Sector 6, Chandigarh", 5),
    ("HH-CHD-03", "HolidayHub IT Park Suites", "IT Park, CHD", 4),
    ("HH-CHD-04", "HolidayHub Elante Grand", "Ind. Area Phase I", 4),
    ("HH-CHD-05", "HolidayHub Sector 22 Heritage", "Sector 22-B", 4),
    ("HH-CHD-06", "HolidayHub Rose Garden Inn", "Sector 16-A", 3),
    ("HH-CHD-07", "HolidayHub Sector 35 Regency", "Sector 35-C", 4),
    ("HH-CHD-08", "HolidayHub Capitol Residency", "Sector 9-D, Chandigarh", 5),
    ("HH-CHD-09", "HolidayHub Sector 43 Express", "Sector 43-B", 3),
    ("HH-CHD-10", "HolidayHub Airport Courtyard", "Zirakpur-CHD Hwy", 3),
]

ROOM_TYPES = [
    ("Standard", 3800.0, 2),
    ("Deluxe", 5400.0, 3),
    ("Executive", 7600.0, 3),
    ("Suite", 11500.0, 4),
]

FIRST_NAMES = [
    "Aarav", "Priya", "Rohan", "Ananya", "Vikram", "Neha", "Kabir", "Simran",
    "Arjun", "Meera", "Ethan", "Sophia", "Liam", "Olivia", "Noah", "Emma",
    "Oliver", "Chloe", "Lucas", "Hannah",
]
LAST_NAMES = [
    "Sharma", "Verma", "Gill", "Sandhu", "Kapoor", "Mehta", "Nair", "Patel",
    "Smith", "Johnson", "Williams", "Brown", "Taylor", "Wilson", "Lim", "Tan",
]
COUNTRIES_CCY = [
    ("India", "INR"),
    ("India", "INR"),
    ("India", "INR"),
    ("United States", "USD"),
    ("United Kingdom", "GBP"),
    ("Germany", "EUR"),
    ("Singapore", "SGD"),
]
CHANNELS = ["Website", "Agent", "Walk-in"]
PAY_METHODS = ["Card", "UPI", "Cash", "BankTransfer"]


def seed_hotels_and_rooms(db: DatabaseManager) -> list[tuple[str, str, float]]:
    """Insert 10 Chandigarh hotels and 20 rooms per hotel (200 rooms)."""
    room_catalog: list[tuple[str, str, float]] = []
    with db.transaction() as conn:
        for hcode, name, addr, stars in CHANDIGARH_HOTELS:
            conn.execute(
                """
                INSERT INTO hotels (
                    hotel_code, name, city, sector_address,
                    star_rating, total_rooms
                ) VALUES (?, ?, 'Chandigarh', ?, ?, 20)
                ON CONFLICT(hotel_code) DO NOTHING;
                """,
                (hcode, name, addr, stars),
            )
            hrow = conn.execute(
                "SELECT hotel_id FROM hotels WHERE hotel_code = ?;",
                (hcode,),
            ).fetchone()
            hotel_id = int(hrow["hotel_id"])

            for idx in range(1, 21):
                floor = (idx - 1) // 5 + 1
                num = f"{floor}0{(idx - 1) % 5 + 1}"
                rtype, rate, occ = ROOM_TYPES[(idx - 1) % len(ROOM_TYPES)]
                adj_rate = round(rate * (0.9 + 0.05 * stars), 2)
                conn.execute(
                    """
                    INSERT INTO rooms (
                        hotel_id, room_number, room_type,
                        base_rate_inr, max_occupancy, status
                    ) VALUES (?, ?, ?, ?, ?, 'Available')
                    ON CONFLICT(hotel_id, room_number) DO NOTHING;
                    """,
                    (hotel_id, num, rtype, adj_rate, occ),
                )
                room_catalog.append((hcode, num, adj_rate))
    return room_catalog


def generate_raw_bookings_csv(
    csv_path: str,
    room_catalog: list[tuple[str, str, float]],
    total_valid: int = 1200,
) -> None:
    """Generate ~1,260 raw rows including intentional dirty records."""
    rng = random.Random(42)
    os.makedirs(os.path.dirname(csv_path), exist_ok=True)

    # Create 320 guest profiles (many will stay repeatedly)
    guests = []
    for i in range(1, 321):
        fn = rng.choice(FIRST_NAMES)
        ln = rng.choice(LAST_NAMES)
        country, ccy = rng.choice(COUNTRIES_CCY)
        gtype = "Member" if rng.random() < 0.45 else "Regular"
        tier = (
            rng.choice(["Silver", "Gold", "Platinum"])
            if gtype == "Member"
            else "None"
        )
        guests.append(
            {
                "guest_code": f"GST-{1000 + i}",
                "guest_name": f"{fn} {ln}",
                "guest_email": f"{fn.lower()}.{ln.lower()}.{i}@example.com",
                "guest_phone": f"+91-98{rng.randint(10000000, 99999999)}",
                "country": country,
                "default_ccy": ccy,
                "guest_type": gtype,
                "membership_tier": tier,
            }
        )

    # Weight first 90 guests higher so we have clear repeat guests
    weights = [4.0 if idx < 90 else 1.0 for idx in range(len(guests))]

    base_start = date(2026, 9, 1)
    rows = []
    room_next_free: dict[tuple[str, str], date] = {}

    for b_idx in range(1, total_valid + 1):
        hcode, rnum, rate_inr = rng.choice(room_catalog)
        key = (hcode, rnum)
        earliest = room_next_free.get(key, base_start)
        gap_days = rng.randint(0, 4)
        cin = earliest + timedelta(days=gap_days)
        nights = rng.randint(1, 5)
        cout = cin + timedelta(days=nights)
        room_next_free[key] = cout

        g = rng.choices(guests, weights=weights, k=1)[0]
        ccy = g["default_ccy"]
        approx_fx = {
            "INR": 1.0,
            "USD": 92.78,
            "EUR": 100.71,
            "GBP": 120.73,
            "SGD": 71.75,
        }[ccy]
        tiers = {
            "None": 0.0, "Silver": 0.10, "Gold": 0.15, "Platinum": 0.20
        }
        discount = tiers[
            g["membership_tier"]
        ]
        net_inr = rate_inr * nights * (1.0 - discount)
        orig_amt = round(net_inr / approx_fx, 2)

        # Inject messy formatting on some cleanable rows
        email_val = (
            f"  {g['guest_email'].upper()} "
            if b_idx % 17 == 0
            else g["guest_email"]
        )
        ccy_val = f" {ccy.lower()} " if b_idx % 19 == 0 else ccy

        rows.append(
            {
                "booking_ref": f"BK-{10000 + b_idx}",
                "payment_ref": f"PAY-{10000 + b_idx}",
                "guest_code": g["guest_code"],
                "guest_name": g["guest_name"],
                "guest_email": email_val,
                "guest_phone": g["guest_phone"],
                "country": g["country"],
                "guest_type": g["guest_type"],
                "membership_tier": g["membership_tier"],
                "hotel_code": hcode,
                "room_number": rnum,
                "booking_channel": rng.choice(CHANNELS),
                "check_in_date": cin.isoformat(),
                "check_out_date": cout.isoformat(),
                "num_guests": rng.randint(1, 2),
                "status": (
                    "Checked-Out"
                    if cout < date(2026, 12, 1)
                    else "Confirmed"
                ),
                "payment_date": cin.isoformat(),
                "original_currency": ccy_val,
                "original_amount": orig_amt,
                "payment_method": rng.choice(PAY_METHODS),
            }
        )

    # Inject 20 exact duplicate booking_refs
    for d_idx in range(20):
        rows.append(dict(rows[d_idx * 15]))

    # Inject 25 overlapping stay-date conflicts on the same room
    for o_idx in range(25):
        conflict = dict(rows[o_idx * 10 + 1])
        conflict["booking_ref"] = f"BK-OVL-{o_idx + 1}"
        conflict["payment_ref"] = f"PAY-OVL-{o_idx + 1}"
        rows.append(conflict)

    # Inject 15 invalid rows (bad currency, negative amount, bad dates)
    for bad_idx in range(15):
        bad = dict(rows[bad_idx * 5 + 2])
        bad["booking_ref"] = f"BK-BAD-{bad_idx + 1}"
        bad["payment_ref"] = f"PAY-BAD-{bad_idx + 1}"
        if bad_idx % 3 == 0:
            bad["original_currency"] = "XXX"
        elif bad_idx % 3 == 1:
            bad["original_amount"] = -500.0
        else:
            bad["check_out_date"] = bad["check_in_date"]
        rows.append(bad)

    fieldnames = list(rows[0].keys())
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    """Initialize schema, seed hotels/rooms, generate CSV, and run ETL."""
    settings = get_settings()
    db = DatabaseManager(settings.db_path)
    db.init_schema("sql/schema.sql")
    catalog = seed_hotels_and_rooms(db)
    generate_raw_bookings_csv(settings.raw_csv_path, catalog, total_valid=1200)
    stats = run_etl_pipeline(db, settings.raw_csv_path)
    print(f"Seeded successfully: {stats}")
    db.close()


if __name__ == "__main__":
    main()
