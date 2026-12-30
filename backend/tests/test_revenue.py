"""Run from backend with python -m unittest discover -s tests -v.

Integration cases use the assignment's seeded PostgreSQL on localhost:5433
(or TEST_DATABASE_URL) in read-only mode. Redis is replaced per test.
"""

import asyncio
import os
import unittest
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1 import dashboard, login
from app.core import auth, database_pool
from app.services import cache, reservations


class RevenueRules(unittest.TestCase):
    def test_decimal_ties_round_away_from_zero(self):
        self.assertEqual(reservations.format_total(Decimal("10.075")), "10.08")
        self.assertEqual(reservations.format_total(Decimal("-10.075")), "-10.08")
        self.assertEqual(reservations.format_total(Decimal("1000.000")), "1000.00")

    def test_march_boundaries_follow_local_dst(self):
        self.assertEqual(
            reservations.month_bounds(2024, 3, "Europe/Paris"),
            (datetime(2024, 2, 29, 23, tzinfo=UTC), datetime(2024, 3, 31, 22, tzinfo=UTC)),
        )
        self.assertEqual(
            reservations.month_bounds(2024, 3, "America/New_York"),
            (datetime(2024, 3, 1, 5, tzinfo=UTC), datetime(2024, 4, 1, 4, tzinfo=UTC)),
        )

    def test_december_rolls_over_to_next_year(self):
        self.assertEqual(
            reservations.month_bounds(2024, 12, "UTC"),
            (datetime(2024, 12, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC)),
        )


class DashboardFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(login.router)
        app.include_router(dashboard.router)
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.enterContext(patch.object(auth, "supabase", None))
        self.enterContext(patch.object(auth, "auth_cache", {}))

        # Exercise the real cache key and serialization without touching live keys.
        self.values = {}
        self.redis = AsyncMock()
        self.redis.get.side_effect = self.values.get

        async def save(key, ttl, value):
            self.values[key] = value
            return True

        self.redis.setex.side_effect = save
        self.enterContext(patch.object(cache.redis_client, "redis_client", self.redis))
        self.headers = {}
        for account, letter in (("sunset", "a"), ("ocean", "b")):
            response = await self.client.post(
                "/auth/login",
                json={"email": f"{account}@propertyflow.com", "password": f"client_{letter}_2024"},
            )
            self.assertEqual(response.status_code, 200)
            self.headers[account] = {"Authorization": "Bearer " + response.json()["access_token"]}

    async def summary(self, account, property_id="prop-001", month=3, year=2024):
        return await self.client.get(
            "/dashboard/summary",
            headers=self.headers[account],
            params={"property_id": property_id, "month": month, "year": year},
        )


class DashboardResponses(DashboardFixture):
    async def test_decimal_tie_is_returned_as_a_fixed_precision_string(self):
        result = Mock()
        result.all.return_value = [("USD", Decimal("10.075"), 1)]
        with (
            patch.object(AsyncSession, "scalar", return_value="Europe/Paris"),
            patch.object(AsyncSession, "execute", return_value=result),
        ):
            response = await self.summary("sunset")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total_revenue"], "10.08")
        self.assertIn("no-store", response.headers["cache-control"])

    async def test_outage_returns_503_without_caching_financial_data(self):
        error = OperationalError("query", {}, OSError("database unavailable"))
        with (
            patch.object(AsyncSession, "scalar", return_value="Europe/Paris"),
            patch.object(AsyncSession, "execute", side_effect=error),
            self.assertLogs(database_pool.logger, level="ERROR"),
        ):
            response = await self.summary("sunset")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("total_revenue", response.json())
        self.redis.setex.assert_not_awaited()

    async def test_mixed_currencies_are_not_added_or_cached(self):
        result = Mock()
        result.all.return_value = [("USD", Decimal("12"), 1), ("EUR", Decimal("15"), 1)]
        with (
            patch.object(AsyncSession, "scalar", return_value="Europe/Paris"),
            patch.object(AsyncSession, "execute", return_value=result),
        ):
            response = await self.summary("sunset")
        self.assertEqual(response.status_code, 409)
        self.redis.setex.assert_not_awaited()

    async def test_invalid_month_is_rejected(self):
        for month in (0, 13):
            self.assertEqual((await self.summary("sunset", month=month)).status_code, 422)
        self.redis.get.assert_not_awaited()


class SeededDashboard(DashboardFixture):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        default = "postgresql://postgres:postgres@127.0.0.1:5433/propertyflow"
        url = make_url(os.environ.get("TEST_DATABASE_URL", default))
        engine = create_async_engine(
            url.set(drivername="postgresql+asyncpg"),
            connect_args={"server_settings": {"default_transaction_read_only": "on"}},
        )
        self.addAsyncCleanup(engine.dispose)
        try:
            async with engine.connect():
                pass
        except OSError:
            if "TEST_DATABASE_URL" in os.environ:
                raise
            self.skipTest("Start the seeded PostgreSQL container or set TEST_DATABASE_URL")

        self.enterContext(patch.object(database_pool, "session_factory", async_sessionmaker(engine)))

    async def test_property_list_is_scoped_to_the_signed_in_company(self):
        for account, names in (
            ("sunset", {"Beach House Alpha", "City Apartment Downtown", "Country Villa Estate"}),
            ("ocean", {"Mountain Lodge Beta", "Lakeside Cottage", "Urban Loft Modern"}),
        ):
            response = await self.client.get("/dashboard/properties", headers=self.headers[account])
            self.assertEqual(response.status_code, 200)
            self.assertEqual({p["name"] for p in response.json()}, names)

    async def test_foreign_property_denied_before_cache_lookup(self):
        self.assertEqual((await self.summary("ocean", "prop-004")).status_code, 200)
        self.redis.get.reset_mock()
        self.headers["sunset"]["X-Simulated-Tenant"] = "tenant-b"
        self.assertEqual((await self.summary("sunset", "prop-004")).status_code, 404)
        self.redis.get.assert_not_awaited()

    async def test_shared_property_id_in_both_request_orders(self):
        expected = {"sunset": ("2250.00", 4), "ocean": ("0.00", 0)}
        for order in (("sunset", "ocean"), ("ocean", "sunset")):
            self.values.clear()
            self.redis.setex.reset_mock()
            for account in order * 2:
                response = await self.summary(account)
                self.assertEqual(response.status_code, 200)
                body = response.json()
                self.assertEqual((body["total_revenue"], body["reservations_count"]), expected[account])
            self.assertEqual(len(self.values), 2)
            self.assertEqual(self.redis.setex.await_count, 2)

    async def test_cached_value_with_wrong_tenant_is_ignored(self):
        await self.summary("sunset")
        (key,) = self.values
        old = await cache.redis_client.get(key)
        await cache.redis_client.set(key, {**old, "tenant_id": "tenant-b", "total_revenue": "99.00"})
        response = await self.summary("sunset")
        self.assertEqual(response.json()["total_revenue"], "2250.00")

    async def test_concurrent_requests_do_not_mix_companies(self):
        responses = await asyncio.gather(self.summary("sunset"), self.summary("ocean"))
        self.assertEqual([r.json()["total_revenue"] for r in responses], ["2250.00", "0.00"])

    async def test_march_includes_paris_check_in_and_excludes_adjacent_months(self):
        for year, month, total in (
            (2024, 3, "2250.00"),
            (2024, 2, "0.00"),
            (2024, 4, "0.00"),
            (2025, 3, "0.00"),
        ):
            response = await self.summary("sunset", year=year, month=month)
            self.assertEqual(response.status_code, 200)
            body = response.json()
            self.assertEqual((body["year"], body["month"], body["total_revenue"]), (year, month, total))
