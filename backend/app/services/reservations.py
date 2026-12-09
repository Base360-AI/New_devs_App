from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any

from sqlalchemy import text

from app.core.database_pool import db_pool

CENTS = Decimal("0.01")


def _to_cents(amount) -> Decimal:
    # Sum at full NUMERIC precision, round once at the end (half-up, to cents).
    return Decimal(amount).quantize(CENTS, rounding=ROUND_HALF_UP)


async def calculate_monthly_revenue(property_id: str, tenant_id: str, month: int, year: int) -> Decimal:
    """
    Calculates revenue for a specific month.

    Month boundaries are evaluated in the property's own timezone: a booking at
    2024-02-29 23:30 UTC is 1 March in Paris and belongs to the March report.
    """
    if not db_pool.session_factory:
        await db_pool.initialize()

    query = text("""
        SELECT COALESCE(SUM(r.total_amount), 0) AS total
        FROM reservations r
        JOIN properties p ON p.id = r.property_id AND p.tenant_id = r.tenant_id
        WHERE r.property_id = :property_id
        AND r.tenant_id = :tenant_id
        AND (r.check_in_date AT TIME ZONE p.timezone) >= make_date(:year, :month, 1)
        AND (r.check_in_date AT TIME ZONE p.timezone) < make_date(:year, :month, 1) + INTERVAL '1 month'
    """)
    async with db_pool.get_session() as session:
        total = (await session.execute(query, {
            "property_id": property_id, "tenant_id": tenant_id, "month": month, "year": year,
        })).scalar_one()

    return _to_cents(total)


async def calculate_total_revenue(property_id: str, tenant_id: str) -> Dict[str, Any]:
    """
    Aggregates revenue from database.
    """
    if not db_pool.session_factory:
        await db_pool.initialize()
    query = text("""
        SELECT COALESCE(SUM(total_amount), 0) AS total_revenue, COUNT(*) AS reservation_count
        FROM reservations
        WHERE property_id = :property_id AND tenant_id = :tenant_id
    """)
    # No try/except mock fallback: only show real data on a dashboard in production/live environment, only fallback to a error case.
    async with db_pool.get_session() as session:
        row = (await session.execute(query, {
            "property_id": property_id, "tenant_id": tenant_id,
        })).one()

    return {
        "property_id": property_id,
        "tenant_id": tenant_id,
        "total": str(_to_cents(row.total_revenue)),
        "currency": "USD",
        "count": row.reservation_count,
    }
