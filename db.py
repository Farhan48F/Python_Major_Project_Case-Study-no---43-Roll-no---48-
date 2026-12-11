"""SQLite database manager with foreign keys, transactions, and CRUD."""

from contextlib import contextmanager
from datetime import date
import os
import sqlite3
from typing import Any, Iterator, Optional

from holidayhub.logger import get_logger
from holidayhub.models import Guest, build_guest

logger = get_logger("holidayhub.db")


class BookingConflictError(Exception):
    """Raised when a room is already booked for overlapping dates."""


class DatabaseManager:
    """Manages SQLite connections, schema setup, and safe CRUD operations."""

    def __init__(self, db_path: str = "data/holidayhub.db") -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            db_dir = os.path.dirname(db_path)
            if db_dir:
                os.makedirs(db_dir, exist_ok=True)
        self._shared_conn: Optional[sqlite3.Connection] = None
        if db_path == ":memory:":
            self._shared_conn = sqlite3.connect(":memory:")
            self._shared_conn.row_factory = sqlite3.Row
            self._shared_conn.execute("PRAGMA foreign_keys = ON;")

    def _connect(self) -> sqlite3.Connection:
        if self._shared_conn is not None:
            return self._shared_conn
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Provide a transactional connection with commit/rollback."""
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception as exc:
            conn.rollback()
            logger.error("Transaction rolled back: %s", exc)
            raise
        finally:
            if self._shared_conn is None:
                conn.close()

    def close(self) -> None:
        """Close persistent in-memory connection if open."""
        if self._shared_conn is not None:
            self._shared_conn.close()
            self._shared_conn = None

    def init_schema(self, schema_path: str = "sql/schema.sql") -> None:
        """Execute schema.sql to create tables and constraints."""
        with open(schema_path, "r", encoding="utf-8") as fh:
            schema_sql = fh.read()
        with self.transaction() as conn:
            conn.executescript(schema_sql)
        logger.info("Database schema initialized from %s", schema_path)

    # --- Hotel & Room Read Operations ---

    def list_hotels(self) -> list[sqlite3.Row]:
        """Return all Chandigarh hotels ordered by hotel_code."""
        with self.transaction() as conn:
            cur = conn.execute(
                "SELECT * FROM hotels ORDER BY hotel_code;"
            )
            return cur.fetchall()

    def list_rooms_by_hotel(self, hotel_id: int) -> list[sqlite3.Row]:
        """Return rooms for a given hotel_id."""
        with self.transaction() as conn:
            cur = conn.execute(
                "SELECT * FROM rooms WHERE hotel_id = ? ORDER BY room_number;",
                (hotel_id,),
            )
            return cur.fetchall()

    # --- Guest CRUD (Parameterised + OOP Inheritance) ---

    def add_guest(self, guest: Guest) -> int:
        """Insert a RegularGuest or MemberGuest and return guest_id."""
        with self.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO guests (
                    guest_code, full_name, email, phone, country,
                    guest_type, membership_tier, discount_rate
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    guest.guest_code,
                    guest.full_name,
                    guest.email,
                    guest.phone,
                    guest.country,
                    guest.guest_type,
                    guest.membership_tier,
                    guest.get_discount_rate(),
                ),
            )
            guest_id = int(cur.lastrowid)
        logger.info("Added guest %s (%s)", guest.guest_code, guest.guest_type)
        return guest_id

    def get_guest_by_id(self, guest_id: int) -> Optional[Guest]:
        """Fetch a guest row and hydrate into RegularGuest or MemberGuest."""
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM guests WHERE guest_id = ?;",
                (guest_id,),
            ).fetchone()
        if row is None:
            return None
        return build_guest(
            guest_id=row["guest_id"],
            guest_code=row["guest_code"],
            full_name=row["full_name"],
            email=row["email"],
            phone=row["phone"],
            country=row["country"],
            guest_type=row["guest_type"],
            membership_tier=row["membership_tier"],
        )

    def search_guests(self, query: str) -> list[sqlite3.Row]:
        """Search guests by name, email, or code."""
        pattern = f"%{query.strip()}%"
        with self.transaction() as conn:
            return conn.execute(
                """
                SELECT guest_id, guest_code, full_name, email, country,
                       guest_type, membership_tier, discount_rate
                FROM guests
                WHERE full_name LIKE ? OR email LIKE ? OR guest_code LIKE ?
                ORDER BY guest_id DESC
                LIMIT 25;
                """,
                (pattern, pattern, pattern),
            ).fetchall()

    def update_guest_tier(
        self, guest_id: int, guest_type: str, membership_tier: str
    ) -> bool:
        """Upgrade or modify a guest's loyalty tier and discount_rate."""
        existing = self.get_guest_by_id(guest_id)
        if existing is None:
            return False
        updated = build_guest(
            guest_id=existing.guest_id,
            guest_code=existing.guest_code,
            full_name=existing.full_name,
            email=existing.email,
            phone=existing.phone,
            country=existing.country,
            guest_type=guest_type,
            membership_tier=membership_tier,
        )
        with self.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE guests
                SET guest_type = ?, membership_tier = ?, discount_rate = ?
                WHERE guest_id = ?;
                """,
                (
                    updated.guest_type,
                    updated.membership_tier,
                    updated.get_discount_rate(),
                    guest_id,
                ),
            )
            return cur.rowcount > 0

    def delete_guest(self, guest_id: int) -> bool:
        """Delete a guest if no reservations reference them."""
        with self.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM guests WHERE guest_id = ?;",
                (guest_id,),
            )
            return cur.rowcount > 0

    # --- Reservation CRUD with Overlap Protection & Loyalty Discount ---

    def has_room_overlap(
        self,
        conn: sqlite3.Connection,
        room_id: int,
        check_in: str,
        check_out: str,
        exclude_reservation_id: Optional[int] = None,
    ) -> bool:
        """Return True if a booking overlaps [check_in, check_out)."""
        sql = """
            SELECT 1 FROM reservations
            WHERE room_id = ?
              AND status != 'Cancelled'
              AND check_in_date < ?
              AND check_out_date > ?
        """
        params: list[Any] = [room_id, check_out, check_in]
        if exclude_reservation_id is not None:
            sql += " AND reservation_id != ?"
            params.append(exclude_reservation_id)
        return conn.execute(sql, params).fetchone() is not None

    def create_reservation(
        self,
        booking_ref: str,
        guest_id: int,
        room_id: int,
        booking_channel: str,
        check_in_date: str,
        check_out_date: str,
        num_guests: int,
    ) -> int:
        """Create a reservation applying Guest loyalty discount safely."""
        d_in = date.fromisoformat(check_in_date)
        d_out = date.fromisoformat(check_out_date)
        nights = (d_out - d_in).days
        if nights <= 0:
            raise ValueError("check_out_date must be after check_in_date.")

        guest = self.get_guest_by_id(guest_id)
        if guest is None:
            raise ValueError(f"Guest ID {guest_id} not found.")

        with self.transaction() as conn:
            room = conn.execute(
                "SELECT base_rate_inr, max_occupancy FROM rooms "
                "WHERE room_id = ?;",
                (room_id,),
            ).fetchone()
            if room is None:
                raise ValueError(f"Room ID {room_id} not found.")
            if num_guests > room["max_occupancy"]:
                raise ValueError(
                    f"num_guests ({num_guests}) exceeds capacity "
                    f"({room['max_occupancy']})."
                )
            if self.has_room_overlap(
                conn, room_id, check_in_date, check_out_date
            ):
                raise BookingConflictError(
                    f"Room {room_id} is already booked for "
                    f"{check_in_date} to {check_out_date}."
                )

            base_total = float(room["base_rate_inr"]) * nights
            quoted_total = guest.calculate_discounted_total(base_total)
            discount_pct = round(guest.get_discount_rate() * 100.0, 2)

            cur = conn.execute(
                """
                INSERT INTO reservations (
                    booking_ref, guest_id, room_id, booking_channel,
                    check_in_date, check_out_date, num_guests,
                    discount_applied_pct, quoted_total_inr, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Confirmed');
                """,
                (
                    booking_ref.strip().upper(),
                    guest_id,
                    room_id,
                    booking_channel,
                    check_in_date,
                    check_out_date,
                    num_guests,
                    discount_pct,
                    quoted_total,
                ),
            )
            res_id = int(cur.lastrowid)
        logger.info(
            "Created reservation %s (guest=%s, room=%s, total=%.2f INR)",
            booking_ref,
            guest_id,
            room_id,
            quoted_total,
        )
        return res_id

    def get_reservation(self, reservation_id: int) -> Optional[sqlite3.Row]:
        """Fetch a single reservation with guest and hotel details."""
        with self.transaction() as conn:
            return conn.execute(
                """
                SELECT r.*, g.full_name, g.guest_type, g.membership_tier,
                       rm.room_number, h.name AS hotel_name
                FROM reservations r
                JOIN guests g ON r.guest_id = g.guest_id
                JOIN rooms rm ON r.room_id = rm.room_id
                JOIN hotels h ON rm.hotel_id = h.hotel_id
                WHERE r.reservation_id = ?;
                """,
                (reservation_id,),
            ).fetchone()

    def list_recent_reservations(self, limit: int = 15) -> list[sqlite3.Row]:
        """Return most recent reservations."""
        with self.transaction() as conn:
            return conn.execute(
                """
                SELECT r.reservation_id, r.booking_ref, g.full_name,
                       h.hotel_code, rm.room_number, r.booking_channel,
                       r.check_in_date, r.check_out_date,
                       r.quoted_total_inr, r.status
                FROM reservations r
                JOIN guests g ON r.guest_id = g.guest_id
                JOIN rooms rm ON r.room_id = rm.room_id
                JOIN hotels h ON rm.hotel_id = h.hotel_id
                ORDER BY r.reservation_id DESC
                LIMIT ?;
                """,
                (limit,),
            ).fetchall()

    def update_reservation_status(
        self, reservation_id: int, new_status: str
    ) -> bool:
        """Update reservation status safely."""
        with self.transaction() as conn:
            cur = conn.execute(
                "UPDATE reservations SET status = ? WHERE reservation_id = ?;",
                (new_status, reservation_id),
            )
            return cur.rowcount > 0

    def delete_reservation(self, reservation_id: int) -> bool:
        """Delete a reservation (cascades to payments)."""
        with self.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM reservations WHERE reservation_id = ?;",
                (reservation_id,),
            )
            return cur.rowcount > 0

    # --- Payments ---

    def record_payment(
        self,
        payment_ref: str,
        reservation_id: int,
        payment_date: str,
        original_currency: str,
        original_amount: float,
        fx_rate_to_inr: float,
        payment_method: str,
        payment_status: str = "Paid",
    ) -> int:
        """Insert a payment record with INR conversion."""
        amount_inr = round(original_amount * fx_rate_to_inr, 2)
        with self.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO payments (
                    payment_ref, reservation_id, payment_date,
                    original_currency, original_amount, fx_rate_to_inr,
                    amount_inr, payment_method, payment_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    payment_ref.strip().upper(),
                    reservation_id,
                    payment_date,
                    original_currency.strip().upper(),
                    original_amount,
                    fx_rate_to_inr,
                    amount_inr,
                    payment_method,
                    payment_status,
                ),
            )
            return int(cur.lastrowid)
