"""Run idempotency check, SQL vs Pandas cross-check, and EQP benchmark."""

import os
import sys

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
)

from holidayhub.analytics import (  # noqa: E402
    benchmark_index_eqp,
    cross_check_sql_vs_pandas,
    get_hotel_channel_summary,
)
from holidayhub.config import get_settings  # noqa: E402
from holidayhub.db import DatabaseManager  # noqa: E402
from holidayhub.etl import fetch_table_counts, run_etl_pipeline  # noqa: E402


def main() -> None:
    """Execute verification suite and save evidence reports."""
    settings = get_settings()
    db = DatabaseManager(settings.db_path)
    os.makedirs("reports", exist_ok=True)

    # 1. Verify ETL idempotency (run twice and compare row counts)
    counts_before = fetch_table_counts(db)
    etl_second = run_etl_pipeline(db, settings.raw_csv_path)
    counts_after = fetch_table_counts(db)
    idempotent = counts_before == counts_after

    # 2. SQL View vs Pandas cross-check
    check = cross_check_sql_vs_pandas(db)

    # 3. EXPLAIN QUERY PLAN before & after index
    eqp = benchmark_index_eqp(db)

    # 4. Hotel x Channel summary
    chan_df = get_hotel_channel_summary(db)

    summary_lines = [
        "=== HolidayHub Verification & Analytics Report ===",
        f"Table Counts Before 2nd ETL: {counts_before}",
        f"Table Counts After 2nd ETL:  {counts_after}",
        f"Idempotent (Zero Duplicates): {idempotent}",
        f"2nd ETL Stats: {etl_second}",
        "",
        "--- Business Question: Repeat Guests & Lifetime Spend ---",
        f"SQL View Count: {check['sql_repeat_guests']}",
        f"Pandas Count:   {check['pandas_repeat_guests']}",
        f"Exact Match:    {check['exact_match']}",
        f"Total Repeat Spend (INR): {check['total_repeat_revenue_inr']:,.2f}",
        "",
        "Top 10 Repeat Guests:",
        check["top_10"][
            [
                "guest_code",
                "full_name",
                "country",
                "guest_type",
                "membership_tier",
                "total_stays",
                "total_nights",
                "lifetime_spend_inr",
            ]
        ].to_string(index=False),
        "",
        "--- Hotel x Channel Revenue (Top 10) ---",
        chan_df.head(10).to_string(index=False),
    ]
    with open("reports/analysis_summary.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(summary_lines) + "\n")

    eqp_lines = [
        "=== EXPLAIN QUERY PLAN Comparison ===",
        "Target Query: reservations JOIN payments WHERE guest_id=42 "
        "AND status='Checked-Out' AND payment_status='Paid'",
        "",
        "BEFORE INDEXES:",
        *[f"  - {line}" for line in eqp["before"]],
        "",
        "AFTER INDEXES (idx_res_guest_status, idx_pay_res_status):",
        *[f"  - {line}" for line in eqp["after"]],
    ]
    with open("reports/explain_query_plan.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(eqp_lines) + "\n")

    print("\n".join(summary_lines))
    print("\n" + "\n".join(eqp_lines))
    db.close()


if __name__ == "__main__":
    main()
