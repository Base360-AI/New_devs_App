# Worklog — Property Revenue Dashboard Investigation

## Reported symptoms

| # | Reporter | Symptom |
|---|----------|---------|
| 1 | Sunset Properties (tenant-a) | March revenue totals don't match their internal records |
| 2 | Ocean Rentals (tenant-b) | On refresh, sometimes sees revenue that looks like another company's |
| 3 | Finance | Totals occasionally "slightly off by a few cents" |

## How I investigated

1. Traced the request path end to end:
   `Dashboard.tsx → RevenueSummary.tsx → SecureAPI.getDashboardSummary → GET /api/v1/dashboard/summary → services/cache.py → services/reservations.py → core/database_pool.py → Postgres`
2. Read `database/schema.sql` and `database/seed.sql` and computed the expected totals by hand.
3. Compared the expected numbers with what the API actually returned.

Seed data details that matter:
- `prop-001` exists for **both** tenants (Sunset's "Beach House Alpha" and Ocean's "Mountain Lodge Beta"). Property IDs are only unique per tenant (`PRIMARY KEY (id, tenant_id)`).
- `res-tz-1` checks in at `2024-02-29 23:30 UTC`, which is `2024-03-01 00:30` in Europe/Paris, the property's timezone.
- `total_amount` is `NUMERIC(10,3)`, so sub-cent values exist (333.333 + 333.333 + 333.334).

---

## Bug 1: The dashboard never read the database and showed hardcoded mock numbers

**Symptom:** Sunset's March totals were wrong (#1). For example, Beach House Alpha showed `1000.00 / 3 bookings` when the real figure is `2250.00 / 4 bookings`.

**Root cause:** `core/database_pool.py`
- It built the connection URL from `settings.supabase_db_user/host/...`, and none of those fields exist in `config.py`. That raised an `AttributeError`.
- It passed `poolclass=QueuePool` to `create_async_engine`. QueuePool is sync-only and is rejected by async engines.
- `get_session()` was `async def`, so `async with db_pool.get_session()` got a coroutine instead of a session.

`services/reservations.py` wrapped all of this in `try/except` and **silently returned hardcoded mock data** keyed only by property ID. Every request was served invented numbers, and tenants that share a property ID got the same figures.

**Fix:**
- Build the URL from `settings.database_url`, switched to the `postgresql+asyncpg://` driver.
- Removed `QueuePool`; the async engine's default pool is used.
- Made `get_session()` a plain method that returns the session context manager.
- Added `greenlet` (via `sqlalchemy[asyncio]` in `requirements.txt`). SQLAlchemy's async engine needs it, and it was never installed. The old code imported SQLAlchemy lazily inside the same `try`, so this ImportError was also hidden by the mock fallback. Once the fallback was removed, the backend failed loudly on startup, which is exactly why silent fallbacks are dangerous.
- Removed the mock fallback. A financial dashboard should show an error, never made-up numbers.
- Reused the module-level `db_pool` singleton instead of creating a new engine and pool on every request.

## Bug 2: Revenue cache leaked data across tenants (privacy)

**Symptom:** Ocean Rentals sometimes saw another company's revenue after a refresh (#2).

**Root cause:** `services/cache.py` used the cache key `revenue:{property_id}`, with no tenant. `prop-001` exists for both tenants. Whichever tenant loaded it first had their result cached for 5 minutes, and the other tenant was served that cached result. It only happened "sometimes" because it depended on who hit the cache first and on the TTL.

**Fix:** Changed the key to `revenue:{tenant_id}:{property_id}`.

**Related hardening:**
- `dashboard.py` fell back to a shared `"default_tenant"` when the user had no tenant. It now returns `403` instead.
- The frontend hardcoded all 5 properties for every client, so Ocean could see Sunset's property names. I added `GET /api/v1/dashboard/properties`, which is tenant-scoped, and the dropdown now loads from it.

## Bug 3: Month boundaries were computed in UTC instead of the property's timezone

**Symptom:** The March totals still disagree with the client's records (#1).

**Root cause:** `calculate_monthly_revenue` built naive UTC month boundaries (`datetime(year, month, 1)`). It was also an unfinished placeholder that always returned `0`, and its SQL filtered on `tenant_id` even though the function never took a tenant parameter. `res-tz-1` is in February in UTC but in March in Paris, where the property is and where the client keeps its books.

**Fix:** I fixed the existing function in place and added no new UI or API:
- It takes `tenant_id` and runs the real query against the database.
- It joins `properties` and compares `check_in_date AT TIME ZONE p.timezone` against the month range, so each property is bucketed in its own local time.
- It returns a `Decimal` rounded to cents.

## Bug 4: Precision and rounding ("off by a few cents")

**Symptom:** Small cent-level differences (#3).

**Root cause:** Money went `NUMERIC → Decimal → str → float`, and the frontend then re-rounded the float with `Math.round(x * 100) / 100`. Binary floats can't represent most decimal cents, so rounding a float can drift (the classic `1.005 → 1.00`). Rounding was also never defined on the backend.

**Fix:**
- The sum stays at full `NUMERIC` precision in Postgres.
- The total is rounded **once** on the backend with `Decimal.quantize(Decimal("0.01"), ROUND_HALF_UP)`.
- The frontend displays that value and no longer re-rounds it.

## Build issue: frontend Docker build failed

**Symptom:** `docker-compose up --build` failed in `npm install` with `ECONNRESET` from the `supabase` package's postinstall.

**Root cause:** `frontend/package.json` listed `supabase` (the Supabase **CLI**) as a devDependency. Its postinstall downloads a binary from GitHub releases, which is slow and flaky, and the frontend build doesn't use it. The app uses `@supabase/supabase-js`, which is a different package.

**Fix:** Removed the unused `supabase` CLI devDependency and updated `package-lock.json`.

---

## Expected values after the fix (from the seed data)

| Tenant | Property | All time | March 2024 |
|--------|----------|---------:|-----------:|
| Sunset (tenant-a) | prop-001 Beach House Alpha | 2,250.00 (4) | 2,250.00 (4) (includes the Mar 1 Paris check-in) |
| Sunset (tenant-a) | prop-002 City Apartment | 4,975.50 (4) | 4,975.50 (4) |
| Sunset (tenant-a) | prop-003 Country Villa | 6,100.50 (2) | 6,100.50 (2) |
| Ocean (tenant-b) | prop-001 Mountain Lodge Beta | 0.00 (0) | 0.00 (0) |
| Ocean (tenant-b) | prop-004 Lakeside Cottage | 1,776.50 (4) | 1,776.50 (4) |
| Ocean (tenant-b) | prop-005 Urban Loft | 3,256.00 (3) | 3,256.00 (3) |

With UTC month boundaries, Beach House Alpha's March would have been `1,000.00 (3)` and February `1,250.00`. That is the mismatch Sunset reported.

## Verification

Checked against the running Docker stack with curl, logging in as each client:

- [x] `docker-compose up --build` succeeds (frontend on :3000, backend on :8000)
- [x] Sunset: `/dashboard/properties` returns only prop-001/002/003, and totals are 2250.00 / 4975.50 / 6100.50
- [x] Ocean: `/dashboard/properties` returns only prop-001/004/005, and totals are 0.00 / 1776.50 / 3256.00
- [x] Cache isolation: right after Sunset's `prop-001` (2250.00) was cached, Ocean's `prop-001` returned 0.00
- [x] Ocean querying Sunset's `prop-002` returns 0.00 (no data leak)
- [x] Timezone: `calculate_monthly_revenue('prop-001', 'tenant-a', 3, 2024)` = 2250.00 and February = 0.00. With UTC boundaries these would be 1000.00 and 1250.00.

## Files changed

- `backend/app/core/database_pool.py`: connection URL, async pool, `get_session`
- `backend/requirements.txt`: `sqlalchemy[asyncio]`, which pulls in greenlet
- `backend/app/services/reservations.py`: real queries, timezone-aware `calculate_monthly_revenue`, Decimal rounding, no mock fallback
- `backend/app/services/cache.py`: tenant-scoped cache key
- `backend/app/api/v1/dashboard.py`: no default tenant, and a tenant-scoped `/dashboard/properties`
- `frontend/src/components/Dashboard.tsx`: loads the tenant's own properties from the API
- `frontend/src/components/RevenueSummary.tsx`: no float re-rounding
- `frontend/src/lib/secureApi.ts`: `getDashboardProperties`
- `frontend/package.json`, `package-lock.json`: removed the unused `supabase` CLI

## Not changed (noted for follow-up)

- `frontend/node_modules` is committed to git and should be ignored.
- `X-Simulated-Tenant` is sent by the frontend but ignored by the backend. It should be removed so nobody wires it up later.
- `currency` is hardcoded to `"USD"` even though reservations have a `currency` column. Multi-currency totals need conversion before they can be summed.
- RLS is enabled on the tables but has no policies. Tenant isolation currently relies on the application `WHERE tenant_id` clause only.
