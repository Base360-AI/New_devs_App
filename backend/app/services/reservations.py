from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import asyncpg

from app.config import settings

CURRENCY_QUANTUM = Decimal("0.01")


def quantize_currency(value: Decimal) -> Decimal:
    """Round an exact database total to currency precision."""
    return value.quantize(CURRENCY_QUANTUM, rounding=ROUND_HALF_UP)


async def calculate_monthly_revenue(
    property_id: str,
    month: int,
    year: int,
    db_session: Any = None,
) -> Decimal:
    """Calculate revenue for a specific month."""
    start_date = datetime(year, month, 1)
    if month < 12:
        end_date = datetime(year, month + 1, 1)
    else:
        end_date = datetime(year + 1, 1, 1)

    print(f"DEBUG: Querying revenue for {property_id} from {start_date} to {end_date}")
    return Decimal("0")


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
