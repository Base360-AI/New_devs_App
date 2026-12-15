import json
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.api.v1 import dashboard
from app.services import cache as cache_service
from app.services import reservations


class FakeRedis:
    def __init__(self):
        self.store = {}

    async def get(self, key):
        return self.store.get(key)

    async def setex(self, key, ttl, value):
        self.store[key] = value.encode() if isinstance(value, str) else value

    async def delete(self, key):
        self.store.pop(key, None)


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class FakeSession:
    """Minimal async session double for timezone/query assertions."""

    def __init__(self, timezone_name, total):
        self.timezone_name = timezone_name
        self.total = total
        self.calls = []

    async def execute(self, query, params):
        self.calls.append((str(query), params))
        if "FROM properties" in str(query):
            return FakeResult(self.timezone_name)
        return FakeResult(self.total)


class MoneyRoundingTests(unittest.TestCase):
    def test_rounds_to_cents_half_up_after_aggregation(self):
        self.assertEqual(reservations._round_money(Decimal("10.005")), Decimal("10.01"))
        self.assertEqual(reservations._round_money(Decimal("333.333")), Decimal("333.33"))
        self.assertEqual(reservations._round_money(None), Decimal("0.00"))

    def test_format_money(self):
        self.assertEqual(reservations._format_money(Decimal("2250.00")), "2250.00")


class CacheIsolationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self._old_redis = cache_service.redis_client
        cache_service.redis_client = self.redis

    def tearDown(self):
        cache_service.redis_client = self._old_redis

    def test_cache_key_includes_tenant(self):
        self.assertEqual(
            cache_service.build_revenue_cache_key("tenant-a", "prop-001"),
            "revenue:tenant-a:prop-001",
        )
        self.assertNotEqual(
            cache_service.build_revenue_cache_key("tenant-a", "prop-001"),
            cache_service.build_revenue_cache_key("tenant-b", "prop-001"),
        )

    async def test_cached_value_never_crosses_tenants(self):
        async def fake_calc(property_id, tenant_id):
            if tenant_id == "tenant-a":
                return {
                    "property_id": property_id,
                    "tenant_id": tenant_id,
                    "total": "2250.00",
                    "currency": "USD",
                    "count": 4,
                }
            return {
                "property_id": property_id,
                "tenant_id": tenant_id,
                "total": "0.00",
                "currency": "USD",
                "count": 0,
            }

        with patch.object(reservations, "calculate_total_revenue", side_effect=fake_calc):
            result_a = await cache_service.get_revenue_summary("prop-001", "tenant-a")
            result_b = await cache_service.get_revenue_summary("prop-001", "tenant-b")

        self.assertEqual(result_a["tenant_id"], "tenant-a")
        self.assertEqual(result_a["total"], "2250.00")
        self.assertEqual(result_b["tenant_id"], "tenant-b")
        self.assertEqual(result_b["total"], "0.00")
        self.assertEqual(
            sorted(self.redis.store.keys()),
            ["revenue:tenant-a:prop-001", "revenue:tenant-b:prop-001"],
        )

    async def test_rejects_stale_entry_with_wrong_tenant(self):
        self.redis.store["revenue:tenant-b:prop-001"] = json.dumps(
            {
                "property_id": "prop-001",
                "tenant_id": "tenant-a",
                "total": "2250.00",
                "currency": "USD",
                "count": 4,
            }
        )

        with patch.object(
            reservations,
            "calculate_total_revenue",
            new=AsyncMock(
                return_value={
                    "property_id": "prop-001",
                    "tenant_id": "tenant-b",
                    "total": "0.00",
                    "currency": "USD",
                    "count": 0,
                }
            ),
        ):
            result = await cache_service.get_revenue_summary("prop-001", "tenant-b")

        self.assertEqual(result["tenant_id"], "tenant-b")
        self.assertEqual(result["total"], "0.00")


class MonthlyRevenueTimezoneTests(unittest.IsolatedAsyncioTestCase):
    async def test_march_uses_property_local_timezone(self):
        session = FakeSession("Europe/Paris", Decimal("2250.000"))
        total = await reservations.calculate_monthly_revenue(
            "prop-001", 3, 2024, session, tenant_id="tenant-a"
        )

        self.assertEqual(total, Decimal("2250.00"))
        self.assertEqual(len(session.calls), 2)
        _, params = session.calls[1]
        self.assertEqual(params["tenant_id"], "tenant-a")
        # March 1st 00:00 in Paris (UTC+1) == Feb 29 23:00 UTC
        self.assertEqual(
            params["start_date"], datetime(2024, 2, 29, 23, 0, tzinfo=timezone.utc)
        )
        # April 1st 00:00 in Paris (UTC+2, DST) == March 31 22:00 UTC
        self.assertEqual(
            params["end_date"], datetime(2024, 3, 31, 22, 0, tzinfo=timezone.utc)
        )

    async def test_requires_tenant(self):
        session = FakeSession("UTC", Decimal("0"))
        with self.assertRaises(ValueError):
            await reservations.calculate_monthly_revenue(
                "prop-001", 3, 2024, session
            )


class DashboardTenantTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_tenant_is_forbidden(self):
        with self.assertRaises(HTTPException) as ctx:
            await dashboard.get_dashboard_summary("prop-001", current_user={"id": "u1"})
        self.assertEqual(ctx.exception.status_code, 403)

    async def test_returns_tenant_scoped_rounded_value(self):
        with patch.object(
            dashboard,
            "get_revenue_summary",
            new=AsyncMock(
                return_value={
                    "property_id": "prop-001",
                    "tenant_id": "tenant-a",
                    "total": "2250.005",
                    "currency": "USD",
                    "count": 4,
                }
            ),
        ) as mocked:
            response = await dashboard.get_dashboard_summary(
                "prop-001", current_user={"id": "u1", "tenant_id": "tenant-a"}
            )

        mocked.assert_awaited_once_with("prop-001", "tenant-a")
        self.assertEqual(response["total_revenue"], 2250.01)


if __name__ == "__main__":
    unittest.main()
