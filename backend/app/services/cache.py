import json
import logging
import os
from typing import Any, Dict

import redis.asyncio as redis

logger = logging.getLogger(__name__)

# Initialize Redis client (typically configured centrally). Short timeouts keep
# requests fast when Redis is temporarily unavailable; cache is an optimization.
redis_client = redis.Redis.from_url(
    os.getenv("REDIS_URL", "redis://localhost:6379/0"),
    socket_connect_timeout=1,
    socket_timeout=1,
)


def build_revenue_cache_key(tenant_id: str, property_id: str) -> str:
    """Build a tenant-scoped cache key.

    The tenant must always be part of the key: property ids are only unique
    inside a tenant (the seed data has `prop-001` for both tenants), so omitting
    it allows one tenant to read another tenant's cached revenue.
    """
    if not tenant_id:
        raise ValueError("tenant_id is required to build a revenue cache key")
    return f"revenue:{tenant_id}:{property_id}"


async def get_revenue_summary(property_id: str, tenant_id: str) -> Dict[str, Any]:
    """
    Fetches revenue summary, utilizing caching to improve performance.
    """
    if not tenant_id:
        raise ValueError("tenant_id is required to fetch a revenue summary")

    cache_key = build_revenue_cache_key(tenant_id, property_id)

    # Try to get from cache. Redis is an optimization only: if it is
    # unavailable we still return the freshly calculated value.
    try:
        cached = await redis_client.get(cache_key)
        if cached:
            parsed = json.loads(cached)
            # Defensive check: never serve an entry belonging to another tenant.
            if parsed.get("tenant_id") == tenant_id:
                return parsed
    except Exception as e:
        logger.warning("Revenue cache read failed for key %s: %s", cache_key, e)

    # Revenue calculation is delegated to the reservation service.
    from app.services.reservations import calculate_total_revenue

    # Calculate revenue
    result = await calculate_total_revenue(property_id, tenant_id)

    # Cache the result for 5 minutes (only the tenant-scoped key).
    try:
        await redis_client.setex(cache_key, 300, json.dumps(result))
    except Exception as e:
        logger.warning("Revenue cache write failed for key %s: %s", cache_key, e)

    return result


async def invalidate_revenue_cache(property_id: str, tenant_id: str) -> None:
    """Invalidate the cached revenue summary for a tenant/property pair."""
    cache_key = build_revenue_cache_key(tenant_id, property_id)
    try:
        await redis_client.delete(cache_key)
    except Exception as e:
        logger.warning("Revenue cache delete failed for key %s: %s", cache_key, e)
