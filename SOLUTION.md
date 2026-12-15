# Root-Cause Analysis and Fixes — Property Revenue Dashboard

## 1. Executive Summary

Three symptoms reported in `ASSIGNMENT.md` were investigated, reproduced, and fixed:

| Reported symptom | Root cause | Fix |
|---|---|---|
| **Client A (Sunset):** totals did not match internal records | Broken database pool (`Settings.supabase_db_user` did not exist and `get_session()` was used as a context manager without `await`) caused the system to fall back to hard-coded mock data; the monthly calculation also used naive UTC boundaries and returned a fixed `0` | `DatabasePool` fixed to use `DATABASE_URL` + `asyncpg`; fabricated fallback data removed; real monthly calculation using the property's timezone |
| **Client B (Ocean):** sometimes saw another company's numbers after refresh | Redis cache key `revenue:{property_id}` did not include `tenant_id`; `prop-001` exists for both tenants | Tenant-scoped key `revenue:{tenant_id}:{property_id}`, defensive validation of `tenant_id` in cached values, and mandatory tenant from the JWT |
| **Finance:** totals appeared "slightly off" by a few cents | `NUMERIC(10,3)` values aggregated and returned with `str`/`float` without explicit financial rounding | Aggregation in `Decimal` and quantization to 2 decimals with `ROUND_HALF_UP` **after** summing; `Decimal` preserved up to the API boundary |

### Changed Files

- `backend/app/core/database_pool.py`
- `backend/app/services/reservations.py`
- `backend/app/services/cache.py`
- `backend/app/api/v1/dashboard.py`
- `backend/pyproject.toml` and `backend/uv.lock` (`asyncpg` declared for the uv project)
- `backend/requirements.txt` (`sqlalchemy[asyncio]` and `greenlet` required in the Docker image)
- `backend/tests/test_revenue.py` (new automated tests)

Additional deliverables:

- `SOLUTION.md` (this document)
- `VIDEO_SCRIPT.md` (video transcript)
- `PropertyFlow_Walkthrough.mp4` (5m43s walkthrough video)

---

## 2. Environment Used for Investigation

- The initial investigation used a temporary local **PostgreSQL 18** instance on port `5544` (initialized with exactly `database/schema.sql` and `database/seed.sql`), a Python 3.12 backend virtual environment (`uv sync --python 3.12`), and real calls through `uvicorn` HTTP (`127.0.0.1:8012`) and `TestClient`. Local Redis was unavailable, so the cache's graceful degradation path was also exercised (a Redis failure does not break revenue calculation).
- Later, **Docker Desktop** was started and full end-to-end validation was executed in the official `docker-compose` environment (PostgreSQL 15, Redis, backend, frontend), as described in section 6.5.
- During the Docker build, an additional dependency issue was found: async `sqlalchemy` requires `greenlet` (`sqlalchemy[asyncio]`) in `requirements.txt`. `greenlet` and `sqlalchemy[asyncio]` were added so the backend starts correctly in the container.
- Schema and seed were applied unchanged. Reference totals in the database:

```text
 tenant_id | property_id |   sum    | count
-----------+-------------+----------+-------
 tenant-a  | prop-001    | 2250.000 |     4
 tenant-a  | prop-002    | 4975.500 |     4
 tenant-a  | prop-003    | 6100.500 |     2
 tenant-b  | prop-004    | 1776.500 |     4
 tenant-b  | prop-005    | 3256.000 |     3
```

Relevant seed observation: `res-tz-1` has `check_in_date = 2024-02-29 23:30:00+00` at a property in `Europe/Paris`. In Paris local time this is **2024-03-01 00:30**, so the reservation belongs to **March**.

---

## 3. Initial Quick Test (Before Fixes)

A diagnostic script logged in as both clients and called `GET /api/v1/dashboard/summary` against the original backend and PostgreSQL with the official seed.

### Observed Evidence

```text
ERROR: Database pool initialization failed: 'Settings' object has no attribute 'supabase_db_user'

A prop-001 200 {'total_revenue': 1000.0, 'reservations_count': 3}
B prop-001 200 {'total_revenue': 1000.0, 'reservations_count': 3}
A prop-002 200 {'total_revenue': 4975.5, 'reservations_count': 4}
B prop-002 200 {'total_revenue': 4975.5, 'reservations_count': 4}   <-- cross-tenant leak
B prop-004 200 {'total_revenue': 1776.5, 'reservations_count': 4}

cache keys: ['revenue:prop-001', 'revenue:prop-002', 'revenue:prop-004']
```

Confirmed problems:

1. **Client A:** `prop-001` returned `1000.00 / 3 reservations` (mock data missing the boundary reservation), while the database contains `2250.000 / 4 reservations`.
2. **Client B:** requesting `prop-002` (exclusive to `tenant-a`) returned `4975.50 / 4` — another tenant's data. The global cache keys confirm the collision: `revenue:prop-001`, etc.
3. **Database pool:** `settings.supabase_db_user` does not exist in `Settings`; additionally, `get_session()` was an `async def` returning an `AsyncSession` but was used as `async with db_pool.get_session()`.
4. **Monthly calculation/timezone:** `calculate_monthly_revenue` returned a hard-coded `Decimal('0')` and built month boundaries in naive UTC, excluding `res-tz-1` from March.
5. **Precision:** totals were converted to text/float without standardized quantization to cents.

---

## 4. Root Causes in Detail

### 4.1 Redis cache without tenant isolation (`backend/app/services/cache.py`)

```python
cache_key = f"revenue:{property_id}"   # before
```

`property_id` is not globally unique: in the seed, `prop-001` belongs to `tenant-a` **and** `tenant-b`. Once the first tenant populated the key, the second tenant received the cached value without recalculating. This is the direct mechanism behind the leak reported by Client B.

### 4.2 Database pool and hard-coded mock fallback (`backend/app/core/database_pool.py`, `backend/app/services/reservations.py`)

- `DatabasePool.initialize()` built its URL from `settings.supabase_db_user/password/host/...`, fields that do not exist in `Settings` (which only provides `database_url`, `redis_url`, and `secret_key`). Result: a silent `AttributeError` and `session_factory = None`.
- `calculate_total_revenue()` called `await db_pool.initialize()` on a new instance and used `async with db_pool.get_session()` (a coroutine, not a context manager), failing again.
- The exception was caught and a per-`property_id` `mock_data` dictionary was returned — **ignoring the tenant** and with values different from the database. This explained both Client A's wrong numbers and part of Client B's data leak.

### 4.3 Monthly calculation in UTC and placeholder (`backend/app/services/reservations.py`)

- `calculate_monthly_revenue()` returned `Decimal('0')`.
- The query compared `check_in_date` with a naive `datetime(year, month, 1)` (UTC), without reading the `properties.timezone` column. Reservation `res-tz-1` (check-in 29/02 23:30 UTC in Paris = 01/03 00:30 local) fell outside March.

### 4.4 Monetary precision (`backend/app/services/reservations.py`, `backend/app/api/v1/dashboard.py`)

- `total_amount` is `NUMERIC(10,3)` (e.g. `333.333`, `333.333`, `333.334`).
- The total must be summed in `Decimal` and the **aggregated total** rounded to 2 decimals with `ROUND_HALF_UP`; rounding each reservation individually (23.33 + 23.33 + 23.33) would lose cents.

---

## 5. Fixes Applied

### `backend/app/core/database_pool.py`

- Uses `settings.database_url` (already configured in `docker-compose.yml`) and normalizes it to `postgresql+asyncpg://`.
- Uses `AsyncAdaptedQueuePool` (appropriate for the async engine) with settings-driven pool configuration.
- `get_session()` is now a real `@asynccontextmanager`, compatible with `async with db_pool.get_session()`.
- `initialize()` is idempotent; `close()` clears engine/session factory.
- `asyncpg` was added to `pyproject.toml` and `uv.lock` (it already existed in `requirements.txt` used by Docker).

### `backend/app/services/cache.py`

- New function `build_revenue_cache_key(tenant_id, property_id)` -> `revenue:{tenant_id}:{property_id}`.
- `tenant_id` is mandatory.
- On cache read, validates `parsed.get("tenant_id") == tenant_id` (defense against legacy or incorrect entries).
- Redis failures (read/write) do not break the request: logs a warning and calculates/returns the real value, with `socket_connect_timeout=1` and `socket_timeout=1` to avoid delaying responses when Redis is down.
- `invalidate_revenue_cache(property_id, tenant_id)` added for tenant-scoped invalidation.

### `backend/app/services/reservations.py`

- `calculate_monthly_revenue()`:
  - resolves tenant from argument/context (mandatory);
  - reads `properties.timezone` for `(property_id, tenant_id)`;
  - builds month boundaries in the property's timezone using `pytz` and converts them to UTC;
  - executes `SUM(total_amount)` filtering by **both** `property_id` and `tenant_id`;
  - returns `Decimal` quantized to 2 decimals (`ROUND_HALF_UP`).
- `calculate_total_revenue()`:
  - uses the fixed global `db_pool`;
  - always filters by `tenant_id`;
  - sums in `Decimal`, quantizes after summing, and formats as `"2250.00"`;
  - **removes the mock/fictitious data fallback** — database errors now fail explicitly instead of showing incorrect revenue.
- Helpers `_round_money`, `_format_money`, `_month_utc_bounds`, and `_calculate_monthly_revenue_with_session`.

### `backend/app/api/v1/dashboard.py`

- Extracts `tenant_id` only from the authenticated principal (JWT/`AuthenticatedUser`); no longer uses `default_tenant` as a shared fallback. Missing tenant -> HTTP 403.
- Ignores any tenant header sent by the client (e.g. `X-Simulated-Tenant`).
- Keeps `Decimal` to the boundary, quantizes to 2 decimals, and returns the final number.

### `backend/requirements.txt` and `backend/pyproject.toml`

- Declared `asyncpg` and `sqlalchemy[asyncio]` / `greenlet` so the backend runs both in Docker and through the uv project.

### `backend/tests/test_revenue.py`

9 unit tests covering: tenant-scoped cache key, cache isolation between tenants, rejection of cached entries with the wrong tenant, financial rounding, March boundaries in `Europe/Paris`, mandatory tenant in monthly calculation, and dashboard 403/rounding behavior.

---

## 6. Post-Fix Validation

### 6.1 Automated Tests

```text
Ran 9 tests in 0.139s
OK
```

Command run in `backend/`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### 6.2 Real HTTP Integration (PostgreSQL 18 + official seed)

Real `uvicorn` server on port `8012`, logging in through `/api/v1/auth/login` with both client credentials:

| Request | Fixed result | Expected |
|---|---|---|
| `tenant-a` · `prop-001` | `2250.0` / 4 reservations | `2250.000` / 4 |
| `tenant-b` · `prop-001` | `0.0` / 0 reservations | no reservations for `tenant-b` |
| `tenant-a` · `prop-002` | `4975.5` / 4 | `4975.500` / 4 |
| `tenant-b` · `prop-002` | `0.0` / 0 | does not belong to the tenant |
| `tenant-b` · `prop-004` | `1776.5` / 4 | `1776.500` / 4 |
| `tenant-a` · `prop-004` | `0.0` / 0 | does not belong to the tenant |

Observed cache keys after calls from both tenants:

```text
revenue:tenant-a:prop-001
revenue:tenant-a:prop-002
revenue:tenant-a:prop-004
revenue:tenant-b:prop-001
revenue:tenant-b:prop-002
revenue:tenant-b:prop-004
```

No request from `tenant-b` returned `tenant-a` data (or vice versa), even with `prop-001` sharing the same `property_id`.

### 6.3 Monthly Calculation and Timezone

| Tenant | Property | Month | Result |
|---|---|---|---|
| `tenant-a` | `prop-001` | March/2024 | `2250.00` |
| `tenant-a` | `prop-001` | February/2024 | `0.00` |
| `tenant-b` | `prop-001` | March/2024 | `0.00` |
| `tenant-a` | `prop-002` | March/2024 | `4975.50` |

Calculated boundaries for `Europe/Paris`, March/2024:

- start: `2024-02-29 23:00 UTC` (01/03 00:00 in Paris, UTC+1);
- exclusive end: `2024-03-31 22:00 UTC` (01/04 00:00 in Paris, UTC+2 due to DST).

Therefore `res-tz-1` (`2024-02-29 23:30 UTC`) is correctly included in March.

### 6.4 Rounding

```text
_round_money(Decimal("10.005")) -> Decimal("10.01")
_round_money(Decimal("333.333")) -> Decimal("333.33")
```

### 6.5 End-to-End Validation in Docker (Playwright + API + Redis + PostgreSQL)

Official environment `docker compose up --build -d` with all 4 services `Up` (`backend:8000`, `frontend:3000`, `db:5433`, `redis:6380`) and the database initialized from the seed.

**UI flow executed in the browser through Playwright (MCP):**

1. Opened `http://localhost:3000/login`; logged in as `sunset@propertyflow.com / client_a_2024`.
2. Dashboard loaded at `/dashboard` with `prop-001`: showed **`USD 2,250.00`** and **`4 bookings`**.
3. Changed the selector to `prop-002`: showed **`USD 4,975.50`** and **`4 bookings`**.
4. Changed the selector to `prop-004` (belongs to the other tenant): showed **`USD 0.00`** and **`0 bookings`** (no leak).
5. Logged out and logged in as `ocean@propertyflow.com / client_b_2024`.
6. Dashboard loaded with `prop-001`: showed **`USD 0.00`** and **`0 bookings`** (same `property_id` as tenant A, no cache leak).
7. Changed the selector to `prop-004`: showed **`USD 1,776.50`** and **`4 bookings`**.
8. Changed the selector to `prop-002` (belongs to tenant A): showed **`USD 0.00`** (no leak).

Note: the browser console recorded 2 pre-existing JS errors from auth/session recovery (`SessionRecovery`/`Login error`), without blocking login, navigation, or data display; no API/revenue errors were observed.

**API inside the container** (`http://localhost:8000`, same tokens):

```text
A prop-001: {"property_id": "prop-001", "total_revenue": 2250.0, "currency": "USD", "reservations_count": 4}
B prop-001: {"property_id": "prop-001", "total_revenue": 0.0, "currency": "USD", "reservations_count": 0}
A prop-002: {"property_id": "prop-002", "total_revenue": 4975.5, "currency": "USD", "reservations_count": 4}
B prop-002: {"property_id": "prop-002", "total_revenue": 0.0, "currency": "USD", "reservations_count": 0}
B prop-004: {"property_id": "prop-004", "total_revenue": 1776.5, "currency": "USD", "reservations_count": 4}
A prop-004: {"property_id": "prop-004", "total_revenue": 0.0, "currency": "USD", "reservations_count": 0}
```

**Redis inside the container** (`docker compose exec redis redis-cli --scan --pattern "revenue:*"`):

```text
revenue:tenant-b:prop-002
revenue:tenant-a:prop-001
revenue:tenant-b:prop-004
revenue:tenant-a:prop-002
revenue:tenant-a:prop-004
revenue:tenant-b:prop-001
```

Value of `revenue:tenant-b:prop-001` (TTL ~124s):

```json
{"property_id": "prop-001", "tenant_id": "tenant-b", "total": "0.00", "currency": "USD", "count": 0}
```

**Monthly calculation inside the backend container:**

```text
MONTHLY tenant-a prop-001 3/2024 = 2250.00
MONTHLY tenant-a prop-001 2/2024 = 0.00
MONTHLY tenant-b prop-001 3/2024 = 0.00
MONTHLY tenant-a prop-002 3/2024 = 4975.50
```

**Unit tests inside the backend container:** `Ran 9 tests ... OK`.

---

## 7. How to Reproduce Validation

### With Docker (official assignment environment)

```bash
docker-compose up --build
# Frontend: http://localhost:3000
# API docs: http://localhost:8000/docs
```

Then log in with `sunset@propertyflow.com / client_a_2024` and `ocean@propertyflow.com / client_b_2024` and call `GET /api/v1/dashboard/summary?property_id=prop-001` with each token.

Expected result:

- Sunset (`tenant-a`): `2250.0` (4 reservations);
- Ocean (`tenant-b`): `0.0` (0 reservations) — no leak;
- Ocean on `prop-004`: `1776.5` (4 reservations);
- Sunset on `prop-004`: `0.0` (0 reservations).

### Unit Tests (without Docker)

```powershell
cd backend
uv sync --python 3.12
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

> Note: during the initial investigation, the Docker Desktop daemon was unavailable, so integration validation was performed against local PostgreSQL 18 with the same `schema.sql`/`seed.sql` and the real backend under `uvicorn`. The temporary PostgreSQL instance used during investigation ran at `127.0.0.1:5544`.

---

## 8. Limitations and Notes

- **Walkthrough video (5–10 min)** recorded in `PropertyFlow_Walkthrough.mp4` (5m43s, 1920x1080, English narration aligned with `ASSIGNMENT.md`); full transcript in `VIDEO_SCRIPT.md`.
- **Docker Compose** was started and validated end-to-end (section 6.5) with Playwright, API, Redis, and PostgreSQL; the containers remain running at `localhost:3000` / `localhost:8000`.
- **Redis** was unavailable locally during the initial investigation and was later validated in the `redis` container from `docker-compose`, with tenant-scoped keys and 300s TTL.
- The `X-Simulated-Tenant` header sent by the frontend (`RevenueSummary.tsx` -> `SecureAPI.getDashboardSummary`) is ignored by the backend; the tenant comes exclusively from the authenticated token.

---

## 9. Recorded Walkthrough Video

File: `PropertyFlow_Walkthrough.mp4` (5m43s, 1920x1080, H.264/AAC). Full transcript in `VIDEO_SCRIPT.md`.

Chapters:

1. **Introduction and reported symptoms** — Sunset (accuracy), Ocean (privacy), and Finance (cents).
2. **How the bugs were found** — reproduction with the official seed, API vs PostgreSQL comparison, and Redis key inspection.
3. **Fix 1 — tenant-scoped cache** (`cache.py`) with defensive validation and non-blocking fallback.
4. **Fix 2 — real DatabasePool** (`database_pool.py`/`reservations.py`) and removal of the hard-coded mock fallback; `asyncpg` and `greenlet` added for Docker.
5. **Fix 3 — monthly calculation timezone** (`Europe/Paris` for `res-tz-1`; correct UTC boundaries; March = `2250.00`).
6. **Fix 4 — monetary precision and tenant guard** (`Decimal` + `ROUND_HALF_UP`; 403 without tenant; simulated tenant header ignored).
7. **Automated validation** — 9 unit tests OK, monthly results in PostgreSQL.
8. **API and Redis validation** — response table for both tenants and tenant-scoped keys.
9. **End-to-end validation in Docker** — real Playwright screenshots with Sunset (`2,250.00`) and Ocean (`0.00` on `prop-001`; `1,776.50` on `prop-004`).
10. **Summary** — all fixes and validation evidence.
