from urllib.parse import quote

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis_client import redis_client
from app.services.reservations import RevenueSummary, calculate_monthly_revenue


async def get_revenue_summary(
    session: AsyncSession,
    *,
    tenant_id: str,
    property_id: str,
    timezone: str,
    year: int,
    month: int,
) -> RevenueSummary:
    """Look up an already authorized property. Never read old property-only keys."""
    key = (
        f"revenue:v2:{quote(tenant_id, safe='')}:{quote(property_id, safe='')}:"
        f"{year:04d}-{month:02d}:{quote(timezone, safe='')}"
    )
    scope = dict(
        tenant_id=tenant_id, property_id=property_id, timezone=timezone, year=year, month=month
    )
    # The shared Redis client treats outages as misses. Reject stale or malformed data too.
    cached = await redis_client.get(key)
    if isinstance(cached, dict) and all(cached.get(k) == v for k, v in scope.items()):
        try:
            return RevenueSummary.model_validate(cached, strict=True)
        except ValidationError:
            pass

    summary = await calculate_monthly_revenue(session, **scope)
    await redis_client.set(key, {**scope, **summary.model_dump()}, ttl=300)
    return summary
