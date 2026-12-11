-- HolidayHub SQL Analysis Queries & Business Question View

-- 1. Business Question View:
-- "Which guests stay repeatedly, and what is their lifetime spend?"
DROP VIEW IF EXISTS vw_repeat_guest_lifetime_spend;
CREATE VIEW vw_repeat_guest_lifetime_spend AS
SELECT
    g.guest_id,
    g.guest_code,
    g.full_name,
    g.email,
    g.country,
    g.guest_type,
    g.membership_tier,
    COUNT(DISTINCT r.reservation_id) AS total_stays,
    COALESCE(SUM(
        CAST(julianday(r.check_out_date) - julianday(r.check_in_date) AS INTEGER)
    ), 0) AS total_nights,
    ROUND(COALESCE(SUM(p.amount_inr), 0.0), 2) AS lifetime_spend_inr,
    ROUND(COALESCE(AVG(p.amount_inr), 0.0), 2) AS avg_payment_inr,
    MIN(r.check_in_date) AS first_stay_date,
    MAX(r.check_in_date) AS last_stay_date
FROM guests g
INNER JOIN reservations r ON g.guest_id = r.guest_id
INNER JOIN payments p ON r.reservation_id = p.reservation_id
WHERE r.status != 'Cancelled'
  AND p.payment_status = 'Paid'
GROUP BY
    g.guest_id, g.guest_code, g.full_name, g.email,
    g.country, g.guest_type, g.membership_tier
HAVING COUNT(DISTINCT r.reservation_id) >= 2
ORDER BY lifetime_spend_inr DESC, total_stays DESC;

-- 2. CTE + Window Function (RANK & Running Total) for Repeat Guests
WITH guest_spend AS (
    SELECT
        g.guest_id,
        g.guest_code,
        g.full_name,
        g.guest_type,
        g.membership_tier,
        COUNT(DISTINCT r.reservation_id) AS stay_count,
        ROUND(SUM(p.amount_inr), 2) AS lifetime_spend_inr
    FROM guests g
    JOIN reservations r ON g.guest_id = r.guest_id
    JOIN payments p ON r.reservation_id = p.reservation_id
    WHERE r.status != 'Cancelled'
      AND p.payment_status = 'Paid'
    GROUP BY g.guest_id, g.guest_code, g.full_name, g.guest_type, g.membership_tier
    HAVING COUNT(DISTINCT r.reservation_id) >= 2
)
SELECT
    guest_code,
    full_name,
    guest_type,
    membership_tier,
    stay_count,
    lifetime_spend_inr,
    RANK() OVER (ORDER BY lifetime_spend_inr DESC) AS spend_rank,
    ROUND(SUM(lifetime_spend_inr) OVER (
        ORDER BY lifetime_spend_inr DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ), 2) AS cumulative_top_spend_inr
FROM guest_spend
LIMIT 15;

-- 3. Hotel & Booking Channel Revenue Summary (Joins + Aggregates)
SELECT
    h.hotel_code,
    h.name AS hotel_name,
    r.booking_channel,
    COUNT(DISTINCT r.reservation_id) AS total_bookings,
    ROUND(SUM(p.amount_inr), 2) AS total_revenue_inr,
    ROUND(AVG(p.amount_inr), 2) AS avg_booking_inr
FROM hotels h
JOIN rooms rm ON h.hotel_id = rm.hotel_id
JOIN reservations r ON rm.room_id = r.room_id
JOIN payments p ON r.reservation_id = p.reservation_id
WHERE r.status != 'Cancelled'
  AND p.payment_status = 'Paid'
GROUP BY h.hotel_id, h.hotel_code, h.name, r.booking_channel
ORDER BY total_revenue_inr DESC;
