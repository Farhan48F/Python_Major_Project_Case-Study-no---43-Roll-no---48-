"""Re-runnable ETL pipeline: Frankfurter FX API + Pandas cleaning + SQLite."""

from dataclasses import dataclass
from datetime import date
import sqlite3
from typing import Optional

import pandas as pd
import requests

from holidayhub.config import get_settings
from holidayhub.db import DatabaseManager
from holidayhub.logger import get_logger
from holidayhub.models import build_guest

logger = get_logger("holidayhub.etl")

SUPPORTED_CURRENCIES = ("INR", "USD", "EUR", "GBP", "SGD", "AUD", "CAD")
FALLBACK_RATES_TO_INR = {
    "INR": 1.0,
    "EUR": 100.71,
    "USD": 92.78,
    "GBP": 120.73,
    "SGD": 71.75,
    "AUD": 60.50,
    "CAD": 66.20,
}


@dataclass
class ETLStats:
    """Summary metrics from an ETL pipeline run."""

    raw_rows: int
    dropped_invalid: int
    duplicate_refs_removed: int
    overlaps_removed: int
    cleaned_rows: int
    fx_source: str
    fx_date: str
    guests_upserted: int
    reservations_upserted: int
    payments_upserted: int


def fetch_frankfurter_rates(
    api_url: Optional[str] = None,
    timeout: int = 8,
) -> tuple[dict[str, float], str, str]:
    """Fetch EUR-base rates from Frankfurter API and convert to X -> INR."""
    url = api_url or get_settings().frankfurter_api_url
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (compatible; HolidayHub-ETL/1.0; "
            "+https://api.frankfurter.app)"
        )
    }
    try:
        resp = requests.get(
            f"{url}?from=EUR&to=INR,USD,GBP,SGD,AUD,CAD",
            headers=headers,
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
        eur_rates = payload["rates"]
        eur_to_inr = float(eur_rates["INR"])
        rates_to_inr: dict[str, float] = {
            "INR": 1.0,
            "EUR": round(eur_to_inr, 4),
        }
        for ccy, eur_to_ccy in eur_rates.items():
            if ccy != "INR" and float(eur_to_ccy) > 0:
                rates_to_inr[ccy] = round(eur_to_inr / float(eur_to_ccy), 4)
        rate_date = str(payload.get("date", date.today().isoformat()))
        logger.info(
            "Fetched live FX rates from Frankfurter API (%s): %s",
            rate_date,
            rates_to_inr,
        )
        return rates_to_inr, "Frankfurter API", rate_date
    except Exception as exc:
        logger.warning(
            "Frankfurter API unavailable (%s); using fallback FX rates.", exc
        )
        return (
            dict(FALLBACK_RATES_TO_INR),
            "Fallback Cache",
            date.today().isoformat(),
        )


def clean_bookings_dataframe(
    raw_df: pd.DataFrame,
    rates_to_inr: dict[str, float],
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Clean raw booking records, resolve overlaps, and engineer features."""
    df = raw_df.copy()
    raw_count = len(df)

    # 1. Standardize strings and email casing
    df["guest_name"] = df["guest_name"].astype(str).str.strip().str.title()
    df["guest_email"] = df["guest_email"].astype(str).str.strip().str.lower()
    df["guest_phone"] = df["guest_phone"].astype(str).str.strip()
    df["country"] = df["country"].astype(str).str.strip().str.title()
    df["hotel_code"] = df["hotel_code"].astype(str).str.strip().str.upper()
    df["room_number"] = df["room_number"].astype(str).str.strip()
    df["booking_ref"] = df["booking_ref"].astype(str).str.strip().str.upper()
    df["payment_ref"] = df["payment_ref"].astype(str).str.strip().str.upper()
    df["original_currency"] = (
        df["original_currency"].astype(str).str.strip().str.upper()
    )
    df["booking_channel"] = (
        df["booking_channel"].astype(str).str.strip().str.title()
    )
    df["booking_channel"] = df["booking_channel"].replace(
        {"Walk In": "Walk-in", "Walk-In": "Walk-in"}
    )

    # 2. Filter invalid currencies, amounts, and emails
    df["original_amount"] = pd.to_numeric(
        df["original_amount"], errors="coerce"
    )
    valid_mask = (
        df["guest_email"].str.contains("@", na=False)
        & df["original_currency"].isin(SUPPORTED_CURRENCIES)
        & (df["original_amount"] > 0)
        & df["booking_channel"].isin(["Website", "Agent", "Walk-in"])
    )
    df = df[valid_mask].copy()

    # 3. Parse dates and enforce check_out_date > check_in_date
    df["check_in_dt"] = pd.to_datetime(df["check_in_date"], errors="coerce")
    df["check_out_dt"] = pd.to_datetime(df["check_out_date"], errors="coerce")
    df["payment_dt"] = pd.to_datetime(df["payment_date"], errors="coerce")
    df = df.dropna(subset=["check_in_dt", "check_out_dt", "payment_dt"])
    df = df[df["check_out_dt"] > df["check_in_dt"]].copy()
    dropped_invalid = raw_count - len(df)

    # 4. Deduplicate exact booking_ref duplicates
    before_dedup = len(df)
    df = df.sort_values("booking_ref").drop_duplicates(
        subset=["booking_ref"], keep="first"
    )
    duplicate_refs_removed = before_dedup - len(df)

    # 5. Resolve overlapping stays for the same (hotel_code, room_number)
    df = df.sort_values(
        ["hotel_code", "room_number", "check_in_dt", "booking_ref"]
    ).reset_index(drop=True)
    keep_indices = []
    last_checkout: dict[tuple[str, str], pd.Timestamp] = {}
    for idx, row in df.iterrows():
        key = (row["hotel_code"], row["room_number"])
        prev_out = last_checkout.get(key)
        if prev_out is None or row["check_in_dt"] >= prev_out:
            keep_indices.append(idx)
            last_checkout[key] = row["check_out_dt"]
    overlaps_removed = len(df) - len(keep_indices)
    df = df.loc[keep_indices].copy()

    # 6. Merge FX rates and engineer analytical columns
    fx_df = pd.DataFrame(
        list(rates_to_inr.items()),
        columns=["original_currency", "fx_rate_to_inr"],
    )
    df = df.merge(fx_df, on="original_currency", how="left")
    df["fx_rate_to_inr"] = df["fx_rate_to_inr"].fillna(1.0)
    df["nights"] = (df["check_out_dt"] - df["check_in_dt"]).dt.days
    df["amount_inr"] = (df["original_amount"] * df["fx_rate_to_inr"]).round(2)
    df["revenue_per_night_inr"] = (df["amount_inr"] / df["nights"]).round(2)
    df["stay_month"] = df["check_in_dt"].dt.to_period("M").astype(str)
    df["is_foreign_currency"] = df["original_currency"] != "INR"
    df["check_in_date"] = df["check_in_dt"].dt.strftime("%Y-%m-%d")
    df["check_out_date"] = df["check_out_dt"].dt.strftime("%Y-%m-%d")
    df["payment_date"] = df["payment_dt"].dt.strftime("%Y-%m-%d")

    stats = {
        "raw_rows": raw_count,
        "dropped_invalid": dropped_invalid,
        "duplicate_refs_removed": duplicate_refs_removed,
        "overlaps_removed": overlaps_removed,
        "cleaned_rows": len(df),
    }
    logger.info("Pandas cleaning summary: %s", stats)
    return df, stats


def compute_repeat_guests_pandas(cleaned_df: pd.DataFrame) -> pd.DataFrame:
    """Answer the business question using Pandas groupby and merge."""
    active = cleaned_df[cleaned_df["status"] != "Cancelled"].copy()
    guest_meta = (
        active[
            [
                "guest_email",
                "guest_code",
                "guest_name",
                "country",
                "guest_type",
                "membership_tier",
            ]
        ]
        .drop_duplicates(subset=["guest_email"], keep="last")
    )
    agg = (
        active.groupby("guest_email", as_index=False)
        .agg(
            total_stays=("booking_ref", "nunique"),
            total_nights=("nights", "sum"),
            lifetime_spend_inr=("amount_inr", "sum"),
            avg_payment_inr=("amount_inr", "mean"),
            first_stay_date=("check_in_date", "min"),
            last_stay_date=("check_in_date", "max"),
        )
    )
    merged = agg.merge(guest_meta, on="guest_email", how="inner")
    repeat = merged[merged["total_stays"] >= 2].copy()
    repeat["lifetime_spend_inr"] = repeat["lifetime_spend_inr"].round(2)
    repeat["avg_payment_inr"] = repeat["avg_payment_inr"].round(2)
    return repeat.sort_values(
        ["lifetime_spend_inr", "total_stays"], ascending=[False, False]
    ).reset_index(drop=True)


def run_etl_pipeline(
    db: DatabaseManager,
    raw_csv_path: Optional[str] = None,
    api_url: Optional[str] = None,
) -> ETLStats:
    """Execute idempotent Extract-Transform-Load into SQLite."""
    csv_path = raw_csv_path or get_settings().raw_csv_path
    logger.info("Starting ETL run using CSV: %s", csv_path)

    rates_to_inr, fx_source, fx_date = fetch_frankfurter_rates(api_url)
    raw_df = pd.read_csv(csv_path)
    cleaned_df, clean_stats = clean_bookings_dataframe(raw_df, rates_to_inr)

    guests_upserted = 0
    reservations_upserted = 0
    payments_upserted = 0

    with db.transaction() as conn:
        # 1. Upsert FX rates
        for ccy, rate in rates_to_inr.items():
            conn.execute(
                """
                INSERT INTO exchange_rates (
                    rate_date, base_currency, target_currency, rate, source
                ) VALUES (?, ?, 'INR', ?, ?)
                ON CONFLICT(rate_date, base_currency, target_currency)
                DO UPDATE SET rate = excluded.rate, source = excluded.source;
                """,
                (fx_date, ccy, rate, fx_source),
            )

        # Lookup map for (hotel_code, room_number) -> room_id
        room_rows = conn.execute(
            """
            SELECT rm.room_id, h.hotel_code, rm.room_number
            FROM rooms rm
            JOIN hotels h ON rm.hotel_id = h.hotel_id;
            """
        ).fetchall()
        room_map = {
            (r["hotel_code"], r["room_number"]): int(r["room_id"])
            for r in room_rows
        }

        # 2. Upsert deduplicated guests
        guest_cols = [
            "guest_code",
            "guest_name",
            "guest_email",
            "guest_phone",
            "country",
            "guest_type",
            "membership_tier",
        ]
        unique_guests = cleaned_df[guest_cols].drop_duplicates(
            subset=["guest_email"], keep="last"
        )
        guest_id_map: dict[str, int] = {}

        for _, grow in unique_guests.iterrows():
            guest_obj = build_guest(
                guest_code=grow["guest_code"],
                full_name=grow["guest_name"],
                email=grow["guest_email"],
                phone=grow["guest_phone"],
                country=grow["country"],
                guest_type=grow["guest_type"],
                membership_tier=grow["membership_tier"],
            )
            conn.execute(
                """
                INSERT INTO guests (
                    guest_code, full_name, email, phone, country,
                    guest_type, membership_tier, discount_rate
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    full_name = excluded.full_name,
                    phone = excluded.phone,
                    country = excluded.country,
                    guest_type = excluded.guest_type,
                    membership_tier = excluded.membership_tier,
                    discount_rate = excluded.discount_rate;
                """,
                (
                    guest_obj.guest_code,
                    guest_obj.full_name,
                    guest_obj.email,
                    guest_obj.phone,
                    guest_obj.country,
                    guest_obj.guest_type,
                    guest_obj.membership_tier,
                    guest_obj.get_discount_rate(),
                ),
            )
            guests_upserted += 1
            gid_row = conn.execute(
                "SELECT guest_id FROM guests WHERE email = ?;",
                (guest_obj.email,),
            ).fetchone()
            guest_id_map[guest_obj.email] = int(gid_row["guest_id"])

        # 3. Upsert reservations & payments (skipping room-date conflicts
        #    against already-stored different bookings)
        for _, row in cleaned_df.iterrows():
            room_id = room_map.get((row["hotel_code"], row["room_number"]))
            guest_id = guest_id_map.get(row["guest_email"])
            if room_id is None or guest_id is None:
                continue

            existing_res = conn.execute(
                "SELECT reservation_id FROM reservations "
                "WHERE booking_ref = ?;",
                (row["booking_ref"],),
            ).fetchone()

            if existing_res is None and db.has_room_overlap(
                conn, room_id, row["check_in_date"], row["check_out_date"]
            ):
                continue

            guest_obj = build_guest(
                guest_code=row["guest_code"],
                full_name=row["guest_name"],
                email=row["guest_email"],
                phone=row["guest_phone"],
                country=row["country"],
                guest_type=row["guest_type"],
                membership_tier=row["membership_tier"],
            )
            discount_pct = round(guest_obj.get_discount_rate() * 100.0, 2)

            conn.execute(
                """
                INSERT INTO reservations (
                    booking_ref, guest_id, room_id, booking_channel,
                    check_in_date, check_out_date, num_guests,
                    discount_applied_pct, quoted_total_inr, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(booking_ref) DO UPDATE SET
                    status = excluded.status,
                    quoted_total_inr = excluded.quoted_total_inr;
                """,
                (
                    row["booking_ref"],
                    guest_id,
                    room_id,
                    row["booking_channel"],
                    row["check_in_date"],
                    row["check_out_date"],
                    int(row["num_guests"]),
                    discount_pct,
                    float(row["amount_inr"]),
                    row["status"],
                ),
            )
            reservations_upserted += 1

            res_id_row = conn.execute(
                "SELECT reservation_id FROM reservations "
                "WHERE booking_ref = ?;",
                (row["booking_ref"],),
            ).fetchone()
            res_id = int(res_id_row["reservation_id"])

            conn.execute(
                """
                INSERT INTO payments (
                    payment_ref, reservation_id, payment_date,
                    original_currency, original_amount, fx_rate_to_inr,
                    amount_inr, payment_method, payment_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Paid')
                ON CONFLICT(payment_ref) DO UPDATE SET
                    fx_rate_to_inr = excluded.fx_rate_to_inr,
                    amount_inr = excluded.amount_inr;
                """,
                (
                    row["payment_ref"],
                    res_id,
                    row["payment_date"],
                    row["original_currency"],
                    float(row["original_amount"]),
                    float(row["fx_rate_to_inr"]),
                    float(row["amount_inr"]),
                    row["payment_method"],
                ),
            )
            payments_upserted += 1

    result = ETLStats(
        raw_rows=clean_stats["raw_rows"],
        dropped_invalid=clean_stats["dropped_invalid"],
        duplicate_refs_removed=clean_stats["duplicate_refs_removed"],
        overlaps_removed=clean_stats["overlaps_removed"],
        cleaned_rows=clean_stats["cleaned_rows"],
        fx_source=fx_source,
        fx_date=fx_date,
        guests_upserted=guests_upserted,
        reservations_upserted=reservations_upserted,
        payments_upserted=payments_upserted,
    )
    logger.info("ETL completed: %s", result)
    return result


def fetch_table_counts(db: DatabaseManager) -> dict[str, int]:
    """Return row counts for core tables to verify idempotency."""
    tables = ("hotels", "rooms", "guests", "reservations", "payments")
    counts: dict[str, int] = {}
    with db.transaction() as conn:
        for tbl in tables:
            row = conn.execute(f"SELECT COUNT(*) AS c FROM {tbl};").fetchone()
            counts[tbl] = int(row["c"])
    return counts


def sqlite_row_to_dict(row: sqlite3.Row) -> dict:
    """Convert sqlite3.Row to plain dict."""
    return {k: row[k] for k in row.keys()}
