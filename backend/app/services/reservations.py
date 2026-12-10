from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from app.config import settings

CURRENCY_QUANTUM = Decimal("0.01")


def quantize_currency(value: Decimal) -> Decimal:
    """Round an exact database total to currency precision."""
    return value.quantize(CURRENCY_QUANTUM, rounding=ROUND_HALF_UP)


def get_month_utc_bounds(
    year: int,
    month: int,
    timezone_name: str,
) -> tuple[datetime, datetime]:
    """Convert one property's local calendar month to UTC boundaries."""
    timezone = ZoneInfo(timezone_name)
    local_start = datetime(year, month, 1, tzinfo=timezone)

    if month == 12:
        local_end = datetime(year + 1, 1, 1, tzinfo=timezone)
    else:
        local_end = datetime(year, month + 1, 1, tzinfo=timezone)

    return local_start.astimezone(UTC), local_end.astimezone(UTC)


async def calculate_monthly_revenue(
    property_id: str,
    month: int,
    year: int,
    db_session: Any = None,
    *,
    tenant_id: str | None = None,
) -> Decimal:
    """Calculate one tenant's revenue for a property's local calendar month."""
    del db_session
    if tenant_id is None:
        raise ValueError("tenant_id is required for monthly revenue")

    connection = await asyncpg.connect(settings.database_url)
    try:
        timezone_name = await connection.fetchval(
            """
            SELECT timezone
            FROM properties
            WHERE id = $1
              AND tenant_id = $2
            """,
            property_id,
            tenant_id,
        )
        if timezone_name is None:
            raise ValueError("Property not found for tenant")

        start_date, end_date = get_month_utc_bounds(year, month, timezone_name)
        total = await connection.fetchval(
            """
            SELECT COALESCE(SUM(total_amount), 0)
            FROM reservations
            WHERE property_id = $1
              AND tenant_id = $2
              AND check_in_date >= $3
              AND check_in_date < $4
            """,
            property_id,
            tenant_id,
            start_date,
            end_date,
        )
    finally:
        await connection.close()

    return quantize_currency(Decimal(str(total)))


async def calculate_total_revenue(
    property_id: str,
    tenant_id: str,
) -> dict[str, object]:
    """Aggregate one tenant's reservation revenue using PostgreSQL NUMERIC."""
    connection = await asyncpg.connect(settings.database_url)
    try:
        row = await connection.fetchrow(
            """
            SELECT
                COALESCE(SUM(total_amount), 0) AS total_revenue,
                COUNT(*) AS reservation_count,
                COALESCE(MIN(currency), 'USD') AS currency
            FROM reservations
            WHERE property_id = $1
              AND tenant_id = $2
            """,
            property_id,
            tenant_id,
        )
    finally:
        await connection.close()

    if row is None:
        raise RuntimeError("Revenue query returned no aggregate row")

    total = quantize_currency(Decimal(str(row["total_revenue"])))
    return {
        "property_id": property_id,
        "tenant_id": tenant_id,
        "total": str(total),
        "currency": str(row["currency"]),
        "count": int(row["reservation_count"]),
    }
