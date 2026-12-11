-- HolidayHub (Variant C: Chandigarh) - 3NF Relational Database Schema
PRAGMA foreign_keys = ON;

-- 1. Hotels Table (3NF: all attributes depend strictly on hotel_id)
CREATE TABLE IF NOT EXISTS hotels (
    hotel_id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    city TEXT NOT NULL CHECK (city = 'Chandigarh'),
    sector_address TEXT NOT NULL,
    star_rating INTEGER NOT NULL CHECK (star_rating BETWEEN 1 AND 5),
    total_rooms INTEGER NOT NULL CHECK (total_rooms > 0),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 2. Rooms Table (3NF: room attributes depend on room_id; hotel details live in hotels)
CREATE TABLE IF NOT EXISTS rooms (
    room_id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL,
    room_number TEXT NOT NULL,
    room_type TEXT NOT NULL CHECK (room_type IN ('Standard', 'Deluxe', 'Suite', 'Executive')),
    base_rate_inr REAL NOT NULL CHECK (base_rate_inr > 0),
    max_occupancy INTEGER NOT NULL CHECK (max_occupancy BETWEEN 1 AND 6),
    status TEXT NOT NULL DEFAULT 'Available' CHECK (status IN ('Available', 'Occupied', 'Maintenance')),
    UNIQUE (hotel_id, room_number),
    FOREIGN KEY (hotel_id) REFERENCES hotels(hotel_id) ON DELETE CASCADE ON UPDATE CASCADE
);

-- 3. Guests Table (3NF: guest profile and loyalty tier depend strictly on guest_id)
CREATE TABLE IF NOT EXISTS guests (
    guest_id INTEGER PRIMARY KEY AUTOINCREMENT,
    guest_code TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    phone TEXT NOT NULL,
    country TEXT NOT NULL,
    guest_type TEXT NOT NULL CHECK (guest_type IN ('Regular', 'Member')),
    membership_tier TEXT NOT NULL DEFAULT 'None' CHECK (membership_tier IN ('None', 'Silver', 'Gold', 'Platinum')),
    discount_rate REAL NOT NULL DEFAULT 0.0 CHECK (discount_rate >= 0.0 AND discount_rate <= 0.30),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 4. Reservations Table (3NF: booking facts depend on reservation_id; references guest & room)
CREATE TABLE IF NOT EXISTS reservations (
    reservation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_ref TEXT NOT NULL UNIQUE,
    guest_id INTEGER NOT NULL,
    room_id INTEGER NOT NULL,
    booking_channel TEXT NOT NULL CHECK (booking_channel IN ('Website', 'Agent', 'Walk-in')),
    check_in_date TEXT NOT NULL,
    check_out_date TEXT NOT NULL,
    num_guests INTEGER NOT NULL CHECK (num_guests >= 1),
    discount_applied_pct REAL NOT NULL DEFAULT 0.0 CHECK (discount_applied_pct >= 0.0 AND discount_applied_pct <= 30.0),
    quoted_total_inr REAL NOT NULL CHECK (quoted_total_inr >= 0.0),
    status TEXT NOT NULL DEFAULT 'Confirmed' CHECK (status IN ('Confirmed', 'Checked-In', 'Checked-Out', 'Cancelled')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (check_out_date > check_in_date),
    FOREIGN KEY (guest_id) REFERENCES guests(guest_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    FOREIGN KEY (room_id) REFERENCES rooms(room_id) ON DELETE RESTRICT ON UPDATE CASCADE
);

-- 5. Payments Table (3NF: payment transactions depend on payment_id; supports multi-currency FX audit)
CREATE TABLE IF NOT EXISTS payments (
    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_ref TEXT NOT NULL UNIQUE,
    reservation_id INTEGER NOT NULL,
    payment_date TEXT NOT NULL,
    original_currency TEXT NOT NULL CHECK (length(original_currency) = 3),
    original_amount REAL NOT NULL CHECK (original_amount > 0),
    fx_rate_to_inr REAL NOT NULL CHECK (fx_rate_to_inr > 0),
    amount_inr REAL NOT NULL CHECK (amount_inr > 0),
    payment_method TEXT NOT NULL CHECK (payment_method IN ('Card', 'UPI', 'Cash', 'BankTransfer')),
    payment_status TEXT NOT NULL DEFAULT 'Paid' CHECK (payment_status IN ('Paid', 'Refunded', 'Pending')),
    FOREIGN KEY (reservation_id) REFERENCES reservations(reservation_id) ON DELETE CASCADE ON UPDATE CASCADE
);

-- 6. Exchange Rates Table (3NF: daily FX rates keyed by date and currency pair)
CREATE TABLE IF NOT EXISTS exchange_rates (
    rate_id INTEGER PRIMARY KEY AUTOINCREMENT,
    rate_date TEXT NOT NULL,
    base_currency TEXT NOT NULL CHECK (length(base_currency) = 3),
    target_currency TEXT NOT NULL CHECK (length(target_currency) = 3),
    rate REAL NOT NULL CHECK (rate > 0),
    source TEXT NOT NULL DEFAULT 'Frankfurter API',
    fetched_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (rate_date, base_currency, target_currency)
);
