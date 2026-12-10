import asyncio
import json
import redis.asyncio as redis
from typing import Dict, Any, Optional
import os

# Initialize Redis client (typically configured centrally).
redis_client = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))

async def get_revenue_summary(property_id: str, tenant_id: str, month: int, year: int) -> Optional[Dict[str, Any]]:
    """
    Fetches the monthly revenue summary, utilizing caching to improve performance.
    The month is defined in the property's own timezone.
    Returns None if the property does not exist for this tenant.
    """
    # Key must be scoped by tenant and month so cached figures are never
    # served across tenants or for a different month.
    cache_key = f"revenue:{tenant_id}:{property_id}:{year}-{month:02d}"

    # Try to get from cache
    cached = await redis_client.get(cache_key)
    if cached:
        return json.loads(cached)

    # Revenue calculation is delegated to the reservation service.
    import psycopg2
    from app.config import settings
    from app.services.reservations import calculate_monthly_revenue

    # Number of reservations checking in during the month, with the month
    # defined in the property's own timezone (same rule as calculate_monthly_revenue).
    count_query = """
        SELECT
            (SELECT COUNT(*) FROM reservations r
              WHERE r.property_id = p.id
                AND r.tenant_id = p.tenant_id
                AND r.check_in_date >= (make_timestamp(%(year)s, %(month)s, 1, 0, 0, 0) AT TIME ZONE p.timezone)
                AND r.check_in_date < ((make_timestamp(%(year)s, %(month)s, 1, 0, 0, 0) + INTERVAL '1 month') AT TIME ZONE p.timezone))
        FROM properties p
        WHERE p.id = %(property_id)s AND p.tenant_id = %(tenant_id)s
    """
    params = {"property_id": property_id, "tenant_id": tenant_id, "month": month, "year": year}

    def fetch_count():
        with psycopg2.connect(settings.database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(count_query, params)
                return cur.fetchone()

    row = await asyncio.to_thread(fetch_count)
    if not row:
        return None

    # Calculate revenue
    total = await calculate_monthly_revenue(property_id, month, year, tenant_id=tenant_id)

    result = {
        "property_id": property_id,
        "tenant_id": tenant_id,
        "total": str(total),
        "currency": "USD",
        "count": row[0],
        "month": month,
        "year": year,
    }

    # Cache the result for 5 minutes
    await redis_client.setex(cache_key, 300, json.dumps(result))

    return result
