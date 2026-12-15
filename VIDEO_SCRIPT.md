# Video Walkthrough — Transcript

- **File:** `PropertyFlow_Walkthrough.mp4`
- **Duration:** 5m43s (assignment limit: 10 minutes)
- **Resolution:** 1920x1080 · H.264 + AAC
- **Language:** English (matching `ASSIGNMENT.md`), slides + TTS narration

## Scenes

### 01. Title
_Property Revenue Dashboard — Root-Cause Analysis, Fixes & E2E Validation_

> Welcome. In this walkthrough I will show the three revenue issues reported by the clients, how I reproduced each one, the root causes in the code, the fixes I applied, and the end-to-end validation in Docker with both client accounts.

### 02. The Three Reported Symptoms
_Client A accuracy, Client B privacy, Finance cents drift_

> The assignment described three concerning symptoms. First, Sunset Properties said their revenue numbers did not match internal records, especially for March. Second, Ocean Rentals reported a privacy issue: after refreshing the page, they sometimes saw revenue that looked like another company's data. Third, the finance team noticed revenue totals that seemed slightly off by a few cents. The goal was to find the underlying bugs without rebuilding the system.

### 03. How I Found the Bugs
_Reproduction workflow and pre-fix evidence_

> My first step was a fast reproduction test against the official seed data. The database says tenant A's property prop-001 has two thousand two hundred fifty dollars across four reservations. But the API returned one thousand dollars and three reservations. The database pool was silently failing because the settings class has no supabase database user attribute, so the code fell back to hard-coded mock data shared by both tenants. I also logged in as Ocean Rentals and requested prop-002, which belongs to Sunset. It returned Sunset's four thousand nine hundred seventy-five dollars. Redis confirmed why: the cache keys were global, only revenue colon property ID, with no tenant identifier.

### 04. Fix 1 — Tenant-Isolated Revenue Cache
_cache.py_

> The privacy leak came from one missing dimension in the cache key. Property IDs are only unique inside a tenant: prop-001 exists for both Sunset and Ocean. I changed the key to revenue, tenant ID, property ID. I also added a defensive check that the cached payload belongs to the requesting tenant, made tenant ID mandatory, added tenant-scoped invalidation, and made Redis failures non-blocking with short timeouts.

### 05. Fix 2 — Real Database Pool, No Fake Fallback
_database_pool.py, reservations.py, requirements_

> The accuracy problem had two layers. The database pool built its URL from non-existent settings fields, and get_session was an async function returning a session, not a context manager. Every request failed and fell into a hard-coded mock dictionary keyed only by property ID. I fixed the pool to use the configured database URL through asyncpg, made get_session a real async context manager, and removed the fabricated financial fallback. If the database fails, the API now fails honestly instead of showing invented revenue. While validating in Docker I also found that SQLAlchemy's async mode needed greenlet, so I added SQLAlchemy asyncio and greenlet to the requirements.

### 06. Fix 3 — Monthly Revenue in the Property's Timezone
_reservations.py_

> The month mismatch was a timezone bug. One seed reservation, res-tz-1, checks in at twenty-three thirty UTC on February twenty-ninth at a property in Paris. That is zero thirty on March first local time, so it belongs to March. The original monthly function used naive UTC boundaries and returned zero as a placeholder. I fixed it to look up the property timezone, build the local month boundaries, convert them to UTC, and query with both property and tenant filters. For March twenty twenty-four in Paris, the boundaries are February twenty-ninth at twenty-three hundred UTC and March thirty-first at twenty-two hundred UTC. March revenue for Sunset prop-001 is now exactly two thousand two hundred fifty.

### 07. Fix 4 — Cent Precision and Strict Tenant Context
_reservations.py, dashboard.py_

> For the cents discrepancy, total amount is stored as numeric with three decimals. The correct approach is to sum in decimal and round only the aggregated total to two decimals using half-up rounding. Rounding each reservation first would lose a cent. The API now keeps decimal precision until the response edge. I also hardened the dashboard endpoint so tenant ID comes only from the authenticated principal. A missing tenant returns four hundred three, and client supplied tenant headers are ignored.

### 08. Validation — Unit Tests & Database Results
_9 tests OK, monthly results_

> I added nine automated tests covering cache key isolation, rejection of stale cross-tenant cache entries, financial rounding, timezone month boundaries, tenant requirements, and the dashboard guard. All nine pass. I also verified the monthly calculation against PostgreSQL: Sunset prop-001 in March is two thousand two hundred fifty, February is zero, and Ocean prop-001 in March is zero. The rounding test confirms ten point zero zero five becomes ten point zero one.

### 09. Validation — API Isolation and Redis Keys
_Dashboard API and Redis key isolation_

> Next I validated the running API with both client credentials. Sunset sees two thousand two hundred fifty on prop-001 and four thousand nine hundred seventy-five point fifty on prop-002, and zero for Ocean's property. Ocean sees zero on Sunset's properties and one thousand seven hundred seventy-six point fifty on its own prop-004. In Redis, each entry now has a tenant-scoped key. For example, revenue tenant B prop-001 stores zero dollars with tenant B and a three hundred second time to live, even though tenant A's prop-001 is already cached.

### 10. End-to-End Validation in Docker
_Playwright UI flow with both clients_

> Finally, I ran the full end-to-end flow in Docker with Playwright against the real frontend. Logged in as Sunset, prop-001 shows two thousand two hundred fifty dollars with four bookings. Properties belonging to Ocean show zero. After logging out and signing in as Ocean, prop-001 shows zero, even though Sunset's cache is warm, and Ocean's prop-004 shows one thousand seven hundred seventy-six point fifty with four bookings. No cross-tenant data appears in either direction.

### 11. Summary of Fixes and Validation
_Wrap-up_

> In summary, the fixes cover tenant-isolated caching, a working database pool with no fake fallback, timezone-aware monthly calculations, cent-accurate decimal rounding, and strict tenant context. All nine unit tests, API checks, Redis verification, and the Playwright end-to-end flow pass in Docker. Full details are documented in SOLUTION dot M D. Thank you.
