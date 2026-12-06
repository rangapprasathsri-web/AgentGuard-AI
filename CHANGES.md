# Change Log

## Test Modifications
- **A2 / Invariant I10**: Updated `tests/test_invariants.py::test_invariant_i10_cumulative_limits_atomic_and_no_inflation`.
  - **Reason**: The test was demonstrably stale and contradicted Invariant I4. It expected a `REVIEW` for a 250,000 amount, but the hard cap is 200,000. Per I4, the most severe check (hard cap -> BLOCK) wins.
  - **Old Assertion**: `assert resp.decision == DecisionOutcome.REVIEW`
  - **New Assertion**: `assert resp.decision == DecisionOutcome.BLOCK`

## Authentication & Identity Integration (Firebase Auth)
- **Frontend Auth (F1)**: Integrated Firebase Web SDK in `landing/` and `dashboard/` with Google popup (with redirect fallback), email/password sign-up with verification notice, plain-English error mapping, `AuthProvider`, and `ProtectedRoute`.
- **Backend Verification (F2)**: Implemented `auth/firebase_auth.py` with injectable `current_owner` and `sensitive_owner` dependencies. Added `owners` table and `owner_uid` tenant migration.
- **Tenant Isolation & Key Management (F3)**: Tied tenant registration to owners (`POST /tenants/register`), added `GET /tenants/mine`, `POST /tenants/{id}/rotate-key` and `/revoke-key` enforcing owner isolation and emitting audit signals on unauthorized attempts. Added single-use 60s connect code exchange. Gateway strictly rejects Firebase ID tokens and enforces `X-API-Key`.
- **Dashboard Flow (F4)**: Updated `/app` dashboard with website connect onboarding, tenant selector, live key rotation display, separate human approver token authentication, and INR (₹) limits.
- **Safety and Hardening (F5)**: Added rate limiting per IP and per UID, sanitized logs to never expose tokens or credential paths, updated `.env.example`, `DECISIONS.md`, and test suites.

## Productionization Upgrade
### Phase 1: Repository Hygiene & Build Standardization
- Purged generated Cython `.c` files from git tracking (`sdk/agentguard_client/*.c`) and added `sdk/agentguard_client/*.c` and `*.so` to `.gitignore`.
- Consolidated extensionless `make` targets into `Makefile` and removed `make`.
- Moved generator scripts (`generate_control_room.py`, `generate_html.py`, `generate_simple_control_room.py`) to `scripts/generators/` and demo HTML files to `examples/demos/`.
- Generated version-pinned `requirements.txt` and `requirements-dev.txt`.

### Phase 2: Backend Modularization & Durable Persistence
- Decomposed `guard/main.py` into modular `APIRouter` modules under `guard/routes/` (`health.py`, `tenants.py`, `approvals.py`, `policies.py`, `audit.py`, `v2.py`) backed by `guard/state.py`.
- Added security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`), request body size limit (`MAX_REQUEST_BYTES`), and FastAPI lifespan management in `guard/main.py`.
- Added `common/db.py` (PostgreSQL async SQLAlchemy + `asyncpg` support with SQLite fallback) and `alembic.ini` + `migrations/` (`001_initial_schema`).
- Added `common/redis_client.py` with automatic in-memory fallback, wired into `guard/llm/semantic_cache.py`, `guard/llm/rate_limiter.py`, and `guard/jobs/queue.py`.
- Added `/healthz`, `/readyz` (to both `guard` and `gateway`), and Prometheus `/metrics` via `prometheus_client` in `guard/metrics.py`.

### Phase 3: Frontend Refactoring
- Extracted centralized `ApiClient` (`dashboard/src/services/apiClient.js`) with automatic Firebase ID token injection and 429/503 exponential backoff retries.
- Decomposed `ControlPlanePage.jsx` and `App.jsx` into focused components under `dashboard/src/components/control-plane/` (`ApprovalQueue.jsx`, `PolicyManager.jsx`, `TenantOverview.jsx`, `AuditTrail.jsx`, `CostMetrics.jsx`).
- Verified clean production builds (`npm run build`) in both `dashboard/` and `landing/`.

### Phase 4: Containerization & CI/CD Pipeline
- Added multi-stage, non-root production Dockerfiles under `deploy/` (`Dockerfile.guard`, `Dockerfile.gateway`, `Dockerfile.agents`, `Dockerfile.dashboard` + `nginx.dashboard.conf`).
- Updated `docker-compose.yml` to orchestrate `postgres:16-alpine`, `redis:7-alpine`, `guard`, `gateway`, `agents`, and `dashboard` with healthchecks and bridge networking.
- Hardened `.github/workflows/ci.yml` with secret scanning, `ruff check .`, `pytest -v`, `dashboard`/`landing` builds, and `docker compose build`.

