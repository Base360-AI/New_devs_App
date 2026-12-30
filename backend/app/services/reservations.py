from datetime import UTC, datetime
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class RevenueSummary(BaseModel):
    property_id: str
    year: int
    month: int
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    total_revenue: str = Field(pattern=r"^-?\d+\.\d{2}$")
    reservations_count: int = Field(ge=0)


class UnsupportedCurrency(ValueError):
    """The dashboard cannot combine different or unspecified currencies."""


def month_bounds(year: int, month: int, timezone: str) -> tuple[datetime, datetime]:
    """Return the inclusive start and exclusive end of a property-local month."""
    try:
        zone = ZoneInfo(timezone)
    except ValueError as exc:
        # Malformed names (e.g. an empty string) are also configuration errors.
        raise ZoneInfoNotFoundError(timezone) from exc
    start = datetime(year, month, 1, tzinfo=zone)
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
    end = datetime(next_year, next_month, 1, tzinfo=zone)
    # Offsets can differ across a DST transition.
    return start.astimezone(UTC), end.astimezone(UTC)


def format_total(amount: Decimal) -> str:
    rounded = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return str(rounded) if rounded else "0.00"


async def calculate_monthly_revenue(
    session: AsyncSession,
    *,
    tenant_id: str,
    property_id: str,
    timezone: str,
    year: int,
    month: int,
) -> RevenueSummary:
    start, end = month_bounds(year, month, timezone)
    result = await session.execute(
        text("""
            SELECT currency, SUM(total_amount) AS total, COUNT(*) AS bookings
            FROM reservations
            WHERE tenant_id = :tenant_id AND property_id = :property_id
              AND check_in_date >= :start AND check_in_date < :end
            GROUP BY currency
        """),
        {"tenant_id": tenant_id, "property_id": property_id, "start": start, "end": end},
    )
    rows = result.all()
    if len(rows) > 1:
        raise UnsupportedCurrency
    # The schema defaults to USD and has no property-level currency for empty months.
    currency, total, bookings = rows[0] if rows else ("USD", Decimal(0), 0)
    if not currency or len(currency) != 3 or not currency.isascii() or not currency.isalpha():
        raise UnsupportedCurrency

    return RevenueSummary(
        property_id=property_id,
        year=year,
        month=month,
        currency=currency.upper(),
        total_revenue=format_total(total),
        reservations_count=bookings,
    )
