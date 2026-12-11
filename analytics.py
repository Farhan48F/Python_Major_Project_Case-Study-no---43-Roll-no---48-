"""SQL analytics, Pandas cross-check, and EXPLAIN QUERY PLAN benchmark."""

from typing import Any

import pandas as pd

from holidayhub.db import DatabaseManager
from holidayhub.logger import get_logger

logger = get_logger("holidayhub.analytics")


def ensure_analysis_views(
    db: DatabaseManager, analysis_sql_path: str = "sql/analysis.sql"
) -> None:
    """Create the business-question SQL view in the database."""
    with open(analysis_sql_path, "r", encoding="utf-8") as fh:
        sql_text = fh.read()
    # Execute up to the end of the CREATE VIEW statement
    view_end = sql_text.find(";")
    second_semi = sql_text.find(";", view_end + 1)
    view_sql = sql_text[: second_semi + 1]
    with db.transaction() as conn:
        conn.executescript(view_sql)
    logger.info("Created SQL view vw_repeat_guest_lifetime_spend.")


def get_repeat_guests_from_sql_view(db: DatabaseManager) -> pd.DataFrame:
    """Query vw_repeat_guest_lifetime_spend into a DataFrame."""
    ensure_analysis_views(db)
    with db.transaction() as conn:
        return pd.read_sql_query(
            "SELECT * FROM vw_repeat_guest_lifetime_spend;", conn
        )


def get_repeat_guests_from_pandas(db: DatabaseManager) -> pd.DataFrame:
    """Recompute repeat guests using Pandas groupby and merge."""
    with db.transaction() as conn:
        guests = pd.read_sql_query("SELECT * FROM guests;", conn)
        res = pd.read_sql_query(
            "SELECT * FROM reservations WHERE status != 'Cancelled';", conn
        )
        pay = pd.read_sql_query(
            "SELECT * FROM payments WHERE payment_status = 'Paid';", conn
        )

    res["check_in_dt"] = pd.to_datetime(res["check_in_date"])
    res["check_out_dt"] = pd.to_datetime(res["check_out_date"])
    res["nights"] = (res["check_out_dt"] - res["check_in_dt"]).dt.days
    merged = res.merge(pay, on="reservation_id", how="inner")

    merged = res.merge(
        pay, on="reservation_id", how="inner"
    )
    grouped = (
        merged.groupby("guest_id", as_index=False)
        .agg(
            total_stays=("reservation_id", "nunique"),
            total_nights=("nights", "sum"),
            lifetime_spend_inr=("amount_inr", "sum"),
            avg_payment_inr=("amount_inr", "mean"),
            first_stay_date=("check_in_date", "min"),
            last_stay_date=("check_in_date", "max"),
        )
    )
    repeat = grouped[grouped["total_stays"] >= 2].merge(
        guests, on="guest_id", how="inner"
    )
    repeat["lifetime_spend_inr"] = repeat["lifetime_spend_inr"].round(2)
    repeat["avg_payment_inr"] = repeat["avg_payment_inr"].round(2)
    cols = [
        "guest_id",
        "guest_code",
        "full_name",
        "email",
        "country",
        "guest_type",
        "membership_tier",
        "total_stays",
        "total_nights",
        "lifetime_spend_inr",
        "avg_payment_inr",
        "first_stay_date",
        "last_stay_date",
    ]
    return (
        repeat[cols]
        .sort_values(
            ["lifetime_spend_inr", "total_stays"], ascending=[False, False]
        )
        .reset_index(drop=True)
    )


def cross_check_sql_vs_pandas(db: DatabaseManager) -> dict[str, Any]:
    """Verify SQL view results match Pandas groupby/merge calculations."""
    sql_df = get_repeat_guests_from_sql_view(db)
    pd_df = get_repeat_guests_from_pandas(db)

    merged = sql_df[["guest_id", "total_stays", "lifetime_spend_inr"]].merge(
        pd_df[["guest_id", "total_stays", "lifetime_spend_inr"]],
        on="guest_id",
        suffixes=("_sql", "_pd"),
        how="outer",
    )
    merged["spend_diff"] = (
        merged["lifetime_spend_inr_sql"] - merged["lifetime_spend_inr_pd"]
    ).abs()
    all_match = (
        len(sql_df) == len(pd_df)
        and (merged["total_stays_sql"] == merged["total_stays_pd"]).all()
        and (merged["spend_diff"] < 0.05).all()
    )
    return {
        "sql_repeat_guests": len(sql_df),
        "pandas_repeat_guests": len(pd_df),
        "total_repeat_revenue_inr": round(
            float(sql_df["lifetime_spend_inr"].sum()), 2
        ),
        "exact_match": bool(all_match),
        "top_10": sql_df.head(10),
    }


def benchmark_index_eqp(db: DatabaseManager) -> dict[str, list[str]]:
    """Compare EXPLAIN QUERY PLAN before and after creating indexes."""
    target_query = """
        EXPLAIN QUERY PLAN
        SELECT r.booking_ref, r.check_in_date, p.amount_inr
        FROM reservations r
        JOIN payments p ON r.reservation_id = p.reservation_id
        WHERE r.guest_id = 42 AND r.status = 'Checked-Out'
          AND p.payment_status = 'Paid';
    """
    with db.transaction() as conn:
        conn.execute("DROP INDEX IF EXISTS idx_res_guest_status;")
        conn.execute("DROP INDEX IF EXISTS idx_pay_res_status;")
        before = [
            row["detail"] for row in conn.execute(target_query).fetchall()
        ]

        conn.execute(
            "CREATE INDEX idx_res_guest_status "
            "ON reservations(guest_id, status);"
        )
        conn.execute(
            "CREATE INDEX idx_pay_res_status "
            "ON payments(reservation_id, payment_status);"
        )
        after = [
            row["detail"] for row in conn.execute(target_query).fetchall()
        ]

    logger.info("EQP before index: %s | after index: %s", before, after)
    return {"before": before, "after": after}


def get_hotel_channel_summary(db: DatabaseManager) -> pd.DataFrame:
    """Return hotel and booking channel revenue summary."""
    query = """
        SELECT
            h.hotel_code,
            h.name AS hotel_name,
            r.booking_channel,
            COUNT(DISTINCT r.reservation_id) AS total_bookings,
            ROUND(SUM(p.amount_inr), 2) AS total_revenue_inr
        FROM hotels h
        JOIN rooms rm ON h.hotel_id = rm.hotel_id
        JOIN reservations r ON rm.room_id = r.room_id
        JOIN payments p ON r.reservation_id = p.reservation_id
        WHERE r.status != 'Cancelled' AND p.payment_status = 'Paid'
        GROUP BY h.hotel_id, h.hotel_code, h.name, r.booking_channel
        ORDER BY total_revenue_inr DESC;
    """
    with db.transaction() as conn:
        return pd.read_sql_query(query, conn)
