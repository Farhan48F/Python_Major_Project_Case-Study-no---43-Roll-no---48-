"""OOP domain models for HolidayHub, including Guest loyalty inheritance."""

from dataclasses import dataclass
from typing import Optional


class Guest:
    """Base class representing a HolidayHub hotel guest."""

    guest_type: str = "Regular"

    def __init__(
        self,
        guest_code: str,
        full_name: str,
        email: str,
        phone: str,
        country: str = "India",
        guest_id: Optional[int] = None,
    ) -> None:
        if not full_name or not full_name.strip():
            raise ValueError("Guest full_name cannot be empty.")
        if "@" not in email:
            raise ValueError(f"Invalid email address: {email}")
        self.guest_id = guest_id
        self.guest_code = guest_code.strip().upper()
        self.full_name = full_name.strip()
        self.email = email.strip().lower()
        self.phone = phone.strip()
        self.country = country.strip()
        self.membership_tier = "None"

    def get_discount_rate(self) -> float:
        """Return fractional loyalty discount rate (0.0 to 0.30)."""
        return 0.0

    def calculate_discounted_total(self, base_amount: float) -> float:
        """Apply guest loyalty discount to a base room charge."""
        if base_amount < 0:
            raise ValueError("Base amount cannot be negative.")
        rate = self.get_discount_rate()
        return round(base_amount * (1.0 - rate), 2)

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}(code={self.guest_code!r}, "
            f"name={self.full_name!r}, tier={self.membership_tier!r})"
        )


class RegularGuest(Guest):
    """Walk-in or standard guest with no active loyalty tier."""

    guest_type: str = "Regular"

    def __init__(
        self,
        guest_code: str,
        full_name: str,
        email: str,
        phone: str,
        country: str = "India",
        guest_id: Optional[int] = None,
    ) -> None:
        super().__init__(
            guest_code=guest_code,
            full_name=full_name,
            email=email,
            phone=phone,
            country=country,
            guest_id=guest_id,
        )
        self.membership_tier = "None"

    def get_discount_rate(self) -> float:
        """Regular guests receive 0% base loyalty discount."""
        return 0.0


class MemberGuest(Guest):
    """Loyalty program member guest with tier-based discount rates."""

    guest_type: str = "Member"
    TIER_DISCOUNTS = {
        "Silver": 0.10,
        "Gold": 0.15,
        "Platinum": 0.20,
    }

    def __init__(
        self,
        guest_code: str,
        full_name: str,
        email: str,
        phone: str,
        membership_tier: str = "Silver",
        country: str = "India",
        guest_id: Optional[int] = None,
    ) -> None:
        super().__init__(
            guest_code=guest_code,
            full_name=full_name,
            email=email,
            phone=phone,
            country=country,
            guest_id=guest_id,
        )
        tier = membership_tier.strip().title()
        if tier not in self.TIER_DISCOUNTS:
            raise ValueError(
                f"Invalid membership_tier {membership_tier!r}. "
                f"Expected one of {list(self.TIER_DISCOUNTS)}."
            )
        self.membership_tier = tier

    def get_discount_rate(self) -> float:
        """Return tier-specific loyalty discount rate."""
        return self.TIER_DISCOUNTS[self.membership_tier]


def build_guest(
    guest_code: str,
    full_name: str,
    email: str,
    phone: str,
    country: str,
    guest_type: str,
    membership_tier: str = "None",
    guest_id: Optional[int] = None,
) -> Guest:
    """Factory returning RegularGuest or MemberGuest based on guest_type."""
    if guest_type == "Member":
        return MemberGuest(
            guest_code=guest_code,
            full_name=full_name,
            email=email,
            phone=phone,
            membership_tier=membership_tier,
            country=country,
            guest_id=guest_id,
        )
    return RegularGuest(
        guest_code=guest_code,
        full_name=full_name,
        email=email,
        phone=phone,
        country=country,
        guest_id=guest_id,
    )


@dataclass
class Hotel:
    """Represents a HolidayHub hotel property in Chandigarh."""

    hotel_code: str
    name: str
    sector_address: str
    star_rating: int
    total_rooms: int
    city: str = "Chandigarh"
    hotel_id: Optional[int] = None


@dataclass
class Room:
    """Represents an individual bookable room in a hotel."""

    hotel_id: int
    room_number: str
    room_type: str
    base_rate_inr: float
    max_occupancy: int
    status: str = "Available"
    room_id: Optional[int] = None


@dataclass
class Reservation:
    """Represents a guest room reservation."""

    booking_ref: str
    guest_id: int
    room_id: int
    booking_channel: str
    check_in_date: str
    check_out_date: str
    num_guests: int
    discount_applied_pct: float
    quoted_total_inr: float
    status: str = "Confirmed"
    reservation_id: Optional[int] = None
