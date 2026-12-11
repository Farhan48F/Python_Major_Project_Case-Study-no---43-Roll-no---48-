"""Menu-driven command-line interface for HolidayHub."""

import sqlite3

from holidayhub.analytics import (
    benchmark_index_eqp,
    cross_check_sql_vs_pandas,
    get_hotel_channel_summary,
)
from holidayhub.config import get_settings
from holidayhub.db import BookingConflictError, DatabaseManager
from holidayhub.etl import fetch_table_counts, run_etl_pipeline
from holidayhub.logger import get_logger
from holidayhub.models import MemberGuest, RegularGuest

logger = get_logger("holidayhub.cli")


class HolidayHubCLI:
    """Interactive terminal application for HolidayHub management."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def print_menu(self) -> None:
        """Display main CLI menu."""
        print("\n=== HolidayHub Chandigarh - Reservation & Revenue System ===")
        print("1. View Chandigarh Hotels & Rooms")
        print("2. Add Guest (Regular / Member with Loyalty Discount)")
        print("3. Search / Update Guest Loyalty Tier")
        print("4. Create Reservation (with Overlap Check & Discount)")
        print("5. View / Update / Delete Reservation")
        print("6. Record Payment (INR or Foreign Currency)")
        print("7. Run Idempotent ETL Pipeline (Frankfurter FX + Pandas)")
        print("8. Business Question Report (Repeat Guests & EQP)")
        print("0. Exit")

    def run(self) -> None:
        """Main menu loop."""
        while True:
            self.print_menu()
            choice = input("Select an option (0-8): ").strip()
            try:
                if choice == "1":
                    self._handle_view_hotels()
                elif choice == "2":
                    self._handle_add_guest()
                elif choice == "3":
                    self._handle_update_guest()
                elif choice == "4":
                    self._handle_create_reservation()
                elif choice == "5":
                    self._handle_manage_reservation()
                elif choice == "6":
                    self._handle_record_payment()
                elif choice == "7":
                    self._handle_run_etl()
                elif choice == "8":
                    self._handle_reports()
                elif choice == "0":
                    print("Goodbye.")
                    break
                else:
                    print("Invalid option. Please choose 0-8.")
            except (ValueError, BookingConflictError, sqlite3.Error) as exc:
                print(f"[Error] {exc}")
                logger.warning("CLI operation error: %s", exc)

    def _handle_view_hotels(self) -> None:
        hotels = self.db.list_hotels()
        if not hotels:
            print("No hotels found. Run scripts/seed.py first.")
            return
        for h in hotels:
            print(
                f"[{h['hotel_id']}] {h['hotel_code']} - {h['name']} "
                f"({h['sector_address']}, {h['star_rating']}*)"
            )
        hid_raw = input("Enter Hotel ID to inspect rooms (or Enter): ").strip()
        if hid_raw.isdigit():
            rooms = self.db.list_rooms_by_hotel(int(hid_raw))
            for r in rooms[:15]:
                print(
                    f"  Room ID {r['room_id']} | #{r['room_number']} "
                    f"| {r['room_type']} | INR {r['base_rate_inr']:.2f} "
                    f"| Max {r['max_occupancy']} | {r['status']}"
                )

    def _handle_add_guest(self) -> None:
        code = input("Guest Code (e.g., GST-9001): ").strip()
        name = input("Full Name: ").strip()
        email = input("Email: ").strip()
        phone = input("Phone: ").strip()
        country = input("Country [India]: ").strip() or "India"
        gtype = input("Guest Type (Regular/Member) [Regular]: ").strip()
        gtype = gtype.title() if gtype else "Regular"

        if gtype == "Member":
            tier = input("Tier (Silver/Gold/Platinum) [Silver]: ").strip()
            guest = MemberGuest(
                guest_code=code,
                full_name=name,
                email=email,
                phone=phone,
                membership_tier=tier or "Silver",
                country=country,
            )
        else:
            guest = RegularGuest(
                guest_code=code,
                full_name=name,
                email=email,
                phone=phone,
                country=country,
            )

        gid = self.db.add_guest(guest)
        pct = guest.get_discount_rate() * 100
        print(f"Guest added (ID={gid}, Loyalty Discount={pct:.0f}%).")

    def _handle_update_guest(self) -> None:
        q = input("Search guest by name/email/code: ").strip()
        matches = self.db.search_guests(q)
        for m in matches:
            print(
                f"ID {m['guest_id']} | {m['guest_code']} | {m['full_name']} "
                f"| {m['guest_type']} ({m['membership_tier']})"
            )
        if not matches:
            print("No matching guests.")
            return
        gid = int(input("Guest ID to update (0 to cancel): ").strip() or "0")
        if gid <= 0:
            return
        gtype = input("New Guest Type (Regular/Member): ").strip().title()
        tier = "None"
        if gtype == "Member":
            tier = input("New Tier (Silver/Gold/Platinum): ").strip().title()
        if self.db.update_guest_tier(gid, gtype, tier):
            print("Guest loyalty tier updated.")
        else:
            print("Guest ID not found.")

    def _handle_create_reservation(self) -> None:
        bref = input("Booking Ref (e.g., BK-99001): ").strip()
        gid = int(input("Guest ID: ").strip())
        rid = int(input("Room ID: ").strip())
        channel = input("Channel (Website/Agent/Walk-in): ").strip()
        check_in = input("Check-in (YYYY-MM-DD): ").strip()
        check_out = input("Check-out (YYYY-MM-DD): ").strip()
        num_guests = int(input("Number of guests: ").strip())
        res_id = self.db.create_reservation(
            booking_ref=bref,
            guest_id=gid,
            room_id=rid,
            booking_channel=channel,
            check_in_date=check_in,
            check_out_date=check_out,
            num_guests=num_guests,
        )
        row = self.db.get_reservation(res_id)
        print(
            f"Reservation {row['booking_ref']} created (ID={res_id}). "
            f"Discount: {row['discount_applied_pct']}%, "
            f"Total: INR {row['quoted_total_inr']:.2f}"
        )

    def _handle_manage_reservation(self) -> None:
        rows = self.db.list_recent_reservations(limit=10)
        for r in rows:
            print(
                f"ID {r['reservation_id']} | {r['booking_ref']} | "
                f"{r['full_name']} | {r['hotel_code']} #{r['room_number']} | "
                f"{r['check_in_date']}->{r['check_out_date']} | "
                f"INR {r['quoted_total_inr']:.2f} | {r['status']}"
            )
        action = input("Action: (U)pdate status, (D)elete, (Enter) back: ")
        action = action.strip().upper()
        if action == "U":
            rid = int(input("Reservation ID: ").strip())
            status = input(
                "New Status (Confirmed/Checked-In/Checked-Out/Cancelled): "
            ).strip()
            if self.db.update_reservation_status(rid, status):
                print("Reservation status updated.")
        elif action == "D":
            rid = int(input("Reservation ID to delete: ").strip())
            if self.db.delete_reservation(rid):
                print("Reservation deleted.")

    def _handle_record_payment(self) -> None:
        pref = input("Payment Ref (e.g., PAY-99001): ").strip()
        rid = int(input("Reservation ID: ").strip())
        pdate = input("Payment Date (YYYY-MM-DD): ").strip()
        ccy = input("Currency (INR/USD/EUR/GBP/SGD): ").strip().upper()
        amt = float(input("Original Amount: ").strip())
        fx = float(input("FX Rate to INR [1.0 for INR]: ").strip() or "1.0")
        method = input("Method (Card/UPI/Cash/BankTransfer): ").strip()
        pid = self.db.record_payment(
            payment_ref=pref,
            reservation_id=rid,
            payment_date=pdate,
            original_currency=ccy,
            original_amount=amt,
            fx_rate_to_inr=fx,
            payment_method=method,
        )
        print(f"Payment recorded (ID={pid}, INR {amt * fx:.2f}).")

    def _handle_run_etl(self) -> None:
        settings = get_settings()
        stats = run_etl_pipeline(self.db, settings.raw_csv_path)
        counts = fetch_table_counts(self.db)
        print("ETL Run Complete:")
        print(f"  Raw rows: {stats.raw_rows} | Cleaned: {stats.cleaned_rows}")
        print(
            f"  Dropped invalid: {stats.dropped_invalid} | "
            f"Dup refs: {stats.duplicate_refs_removed} | "
            f"Overlaps removed: {stats.overlaps_removed}"
        )
        print(f"  FX Source: {stats.fx_source} ({stats.fx_date})")
        print(f"  Table Counts: {counts}")

    def _handle_reports(self) -> None:
        check = cross_check_sql_vs_pandas(self.db)
        print("\n--- Repeat Guests & Lifetime Spend (SQL vs Pandas) ---")
        print(
            f"Repeat Guests: SQL={check['sql_repeat_guests']} | "
            f"Pandas={check['pandas_repeat_guests']} | "
            f"Exact Match={check['exact_match']}"
        )
        print(
            f"Total Repeat Guest Spend: "
            f"INR {check['total_repeat_revenue_inr']:,.2f}"
        )
        print(
            check["top_10"][
                [
                    "guest_code",
                    "full_name",
                    "guest_type",
                    "membership_tier",
                    "total_stays",
                    "lifetime_spend_inr",
                ]
            ].to_string(index=False)
        )
        eqp = benchmark_index_eqp(self.db)
        print("\n--- EXPLAIN QUERY PLAN (Before vs After Index) ---")
        print("Before:", eqp["before"])
        print("After: ", eqp["after"])
        chan = get_hotel_channel_summary(self.db)
        print("\n--- Top Hotel x Channel Revenue ---")
        print(chan.head(6).to_string(index=False))
