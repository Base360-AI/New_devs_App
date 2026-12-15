from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Optional

import pytz
from sqlalchemy import text

MONEY_QUANTUM = Decimal("0.01")

MONTHLY_REVENUE_QUERY = text(
    """
    SELECT COALESCE(SUM(total_amount), 0) AS total
    FROM reservations
    WHERE property_id = :property_id
      AND tenant_id = :tenant_id
      AND check_in_date >= :start_date
      AND check_in_date < :end_date
    """
)


def _round_money(value: Any) -> Decimal:
    """Round a monetary value to cents using standard financial rounding."""
    if value is None:
        return Decimal("0.00")
    amount = value if isinstance(value, Decimal) else Decimal(str(value))
    return amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _format_money(value: Decimal) -> str:
    return f"{value:.2f}"


def _scalar_from_result(result: Any) -> Any:
    """Extract the first column of a SQLAlchemy result (or a test double)."""
    if result is None:
        return None
    for attr in ("scalar_one_or_none", "scalar_one", "scalar", "first"):
        if hasattr(result, attr):
            value = getattr(result, attr)()
            if isinstance(value, (tuple, list)):
                return value[0] if value else None
            # SQLAlchemy Row supports index access and exposes _mapping.
            if hasattr(value, "_mapping"):
                return value[0]
            return value
    return result


def _resolve_tenant_id(tenant_id: Optional[str]) -> str:
    if tenant_id:
        return tenant_id
    try:
        from app.core.tenant_context import get_tenant_id

        context_tenant = get_tenant_id()
        if context_tenant:
            return context_tenant
    except Exception:
        pass
    raise ValueError("tenant_id is required to calculate revenue")


def _month_utc_bounds(year: int, month: int, timezone_name: str):
    """Return [start, end) for a calendar month in the property's local timezone."""
    local_tz = pytz.timezone(timezone_name or "UTC")
    start_local = local_tz.localize(datetime(year, month, 1))
    if month < 12:
        end_local = local_tz.localize(datetime(year, month + 1, 1))
    else:
        end_local = local_tz.localize(datetime(year + 1, 1, 1))
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


async def _calculate_monthly_revenue_with_session(
    session: Any, property_id: str, tenant_id: str, month: int, year: int
) -> Decimal:
    tz_query = text(
        """
        SELECT timezone
        FROM properties
        WHERE id = :property_id AND tenant_id = :tenant_id
        LIMIT 1
        """
    )
    tz_result = await session.execute(
        tz_query, {"property_id": property_id, "tenant_id": tenant_id}
    )
    local_tz_name = _scalar_from_result(tz_result) or "UTC"
    start_date, end_date = _month_utc_bounds(year, month, local_tz_name)

    result = await session.execute(
        MONTHLY_REVENUE_QUERY,
        {
            "property_id": property_id,
            "tenant_id": tenant_id,
            "start_date": start_date,
            "end_date": end_date,
        },
    )
    return _round_money(_scalar_from_result(result))


async def calculate_monthly_revenue(
    property_id: str,
    month: int,
    year: int,
    db_session=None,
    tenant_id: Optional[str] = None,
) -> Decimal:
    """
    Calculates revenue for a specific calendar month in the property's local
    timezone.

    Month boundaries are built in the property's IANA timezone and converted
    to UTC before comparing with the TIMESTAMPTZ column, so a stay checking in
    at e.g. 2024-02-29 23:30 UTC in Europe/Paris (2024-03-01 00:30 local)
    belongs to March.
    """
    if not 1 <= month <= 12:
        raise ValueError("month must be between 1 and 12")

    # Backwards-compatible convenience: allow tenant_id as 4th positional arg.
    if isinstance(db_session, str) and tenant_id is None:
        tenant_id = db_session
        db_session = None

    tenant_id = _resolve_tenant_id(tenant_id)

    if db_session is not None:
        # A caller-supplied session owns its transaction/lifecycle.
        return await _calculate_monthly_revenue_with_session(
            db_session, property_id, tenant_id, month, year
        )

    from app.core.database_pool import db_pool

    await db_pool.initialize()
    async with db_pool.get_session() as session:
        return await _calculate_monthly_revenue_with_session(
            session, property_id, tenant_id, month, year
        )


async def calculate_total_revenue(property_id: str, tenant_id: str) -> Dict[str, Any]:
    """
    Aggregates revenue from database, strictly scoped to the tenant.
    """
    tenant_id = _resolve_tenant_id(tenant_id)

    from app.core.database_pool import db_pool

    await db_pool.initialize()
    if not db_pool.session_factory:
        raise RuntimeError("Database pool not available")

    async with db_pool.get_session() as session:
        query = text(
            """
            SELECT
                SUM(total_amount) AS total_revenue,
                COUNT(*) AS reservation_count
            FROM reservations
            WHERE property_id = :property_id AND tenant_id = :tenant_id
            GROUP BY property_id
            """
        )

        result = await session.execute(
            query, {"property_id": property_id, "tenant_id": tenant_id}
        )
        row = result.fetchone()

        if row:
            total_revenue = _round_money(row.total_revenue)
            return {
                "property_id": property_id,
                "tenant_id": tenant_id,
                "total": _format_money(total_revenue),
                "currency": "USD",
                "count": row.reservation_count,
            }

        # No reservations found for this property in this tenant
        return {
            "property_id": property_id,
            "tenant_id": tenant_id,
            "total": "0.00",
            "currency": "USD",
            "count": 0,
        }
