# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project overview

Undergraduate thesis project (đồ án tốt nghiệp) at ICTU. A web application to manage and normalize author profiles and scientific publications from Scopus, serving the Information and Communication Technology University (ICTU). Core challenge: reconcile Scopus author identities with ICTU lecturer records using evidence-based matching — never auto-confirm a link without sufficient evidence.

Stack: **FastAPI + PostgreSQL + SQLAlchemy/Alembic** (backend) · **React + TypeScript + Vite + Tailwind + Ant Design** (frontend).

## Development commands

### Backend (run from `backend/`)

```bash
python -m pip install -e ".[dev]"       # install with dev extras
python -m alembic upgrade head          # apply migrations
uvicorn app.main:app --host 0.0.0.0 --port 8000  # dev server
python -m pytest -q                     # all tests
python -m pytest tests/unit/test_candidate_generator.py -q   # single test file
python -m ruff check app/               # lint
```

### Frontend (run from `frontend/`)

```bash
npm ci
npm run dev     # Vite dev server at :5173
npm run build   # type-check + Vite build
```

### Environment setup

```bash
cp backend/.env.example backend/.env   # fill DB_*, SECRET_KEY, ENVIRONMENT, BACKEND_CORS_ORIGINS
```

Frontend reads `VITE_API_BASE_URL` (defaults to empty string = same origin).

### Docker

```bash
docker compose -f compose.yaml -f compose.local.yaml up --build
```

### Utility scripts (run from `backend/`)

```bash
python -m scripts.seed_demo_users          # create demo admin/lecturer accounts
python -m scripts.generate_matching_candidates  # run candidate generation pipeline
python -m scripts.import_author_affiliations    # import offline affiliation bundles
python -m scripts.demo_launcher                 # interactive dev launcher
python scripts/run_m2_6a_acceptance.py --dataset ../data/scopus/local.csv
```

## Architecture

### Backend layers

```
app/
  api/v1/endpoints/   — FastAPI route handlers (thin: validate → call service → return schema)
  services/           — business logic, organized by domain; services query SQLAlchemy directly (there is no separate repositories layer)
  models/             — SQLAlchemy ORM models
  schemas/            — Pydantic v2 request/response schemas
  core/               — config, database, security, exceptions
```

**Auth:** HttpOnly cookie JWT. `app/api/dependencies.py` provides `get_current_user` and `require_role(*roles)` as FastAPI `Depends` factories. `auth_version` on the User model invalidates all sessions on password reset. Session auto-renews within the last 25% of its lifetime.

**Error contract:** All errors raise `APIError` (from `app/core/exceptions.py`) with `status_code`, `detail`, and `code`. The frontend keys on `code` for typed error handling.

**Roles:** `ADMIN` · `REVIEWER` · `LECTURER`. LECTURER is read-only for publications and identities, and may update allowlisted personal, academic and research fields through `PATCH /lecturers/me/profile`. Identity keys, account roles, faculty/department and verified Scopus links remain staff-managed. ADMIN drives all pipeline operations.

**System Reset** (`GET /api/v1/system/reset/status`, `POST /api/v1/system/reset`; logic in `services/system_reset_service.py`): ADMIN-only, requires `{"confirmation": "RESET"}`. Gated only by `SYSTEM_RESET_ENABLED` (default false on every environment; blank = false) → 410 `SYSTEM_RESET_DISABLED`, and the Dashboard button is hidden. One transaction: advisory lock (409 `SYSTEM_RESET_IN_PROGRESS`), refuse while any import, publication/author normalization (`normalization_summary` status `NORMALIZING`, even on a STAGED/APPLIED import), candidate generation or enrichment is still marked in progress — fail-closed, a stalled (6h+) job still blocks and is only labelled stale (409 `SYSTEM_RESET_JOBS_RUNNING`), then a mandatory verified backup (zip of per-table CSV + manifest with SHA-256) into `SYSTEM_RESET_BACKUP_DIR` (503 `SYSTEM_RESET_BACKUP_FAILED` if missing/unwritable — nothing deleted), then explicit `TRUNCATE` (no CASCADE) of business tables. ADMIN and REVIEWER accounts are kept with their ids; LECTURER accounts (re-created by lecturer import/Google login) and their feedback are deleted; `SYSTEM_RESET` and staff account audit events are kept. `TRUNCATE_TABLES`/`PRESERVED_TABLES` must cover every table — a new table makes the reset refuse (500 `SYSTEM_RESET_SCHEMA_MISMATCH`) until it is classified. The caller keeps a fresh cookie; all other sessions are revoked. Restore: `python -m scripts.restore_reset_backup` (see `docs/deployment/SYSTEM_RESET_RUNBOOK.md`). There is no password self-registration endpoint — password accounts are created by ADMIN only.

**Google Sign-In** (`GET /api/v1/auth/google/login`, `GET /api/v1/auth/google/callback`): OAuth 2.0 authorization-code flow, gated by `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` (unset = feature disabled, 503 `GOOGLE_OAUTH_NOT_CONFIGURED`). Only `GOOGLE_ALLOWED_EMAIL_DOMAIN` (default `ictu.edu.vn`) emails are accepted — but the domain alone is not enough: ICTU students and lecturers share it, so an email with no existing `User` row is auto-provisioned (`role=LECTURER`, audited as `USER_PROVISIONED_GOOGLE`) only when it matches exactly one not-yet-linked `Lecturer.email` in the ADMIN-imported dataset; everything else (a student's address, or any other @ictu.edu.vn email outside that dataset) is rejected with `google_error=not_lecturer`. An email that already has a `User` row (password-based or prior Google login) just logs in — this is the one deliberate exception to "ADMIN creates accounts," scoped to the trusted email domain AND an existing lecturer record. `GOOGLE_OAUTH_ALLOWED_ORIGINS` is the front-end origin allow-list used to build the redirect URI (must exactly match the Authorized redirect URIs on the Google OAuth client, path `/api/v1/auth/google/callback`); the front end also passes its own origin explicitly (`?origin=`) since `Referer` isn't reliably sent by every browser.

### Core domain services

| Service | Location | Purpose |
|---|---|---|
| Scopus CSV import | `services/scopus_import_service.py`, `services/parser/scopus_csv_parser.py` | Upload → parse/validate → immutable raw records, with import lifecycle, provenance and file SHA-256 deduplication. |
| Normalization | `services/normalization/scopus_normalizer.py` | Maps valid raw records to canonical publications, deduplicated by EID (raw rows never overwritten). |
| Matching | `services/matching/` | Read-only candidate generation (name rules, publication evidence, manual and source-claim candidates) |
| Candidate review | `services/candidate_review_service.py` | ACCEPT / REJECT / REVOKE identity / REOPEN decisions with `review_reason_policy.py` enforcement |
| Affiliation workflow | `services/affiliation_workflow.py` | ADMIN-driven online affiliation collection + enrichment |
| Lecturer dataset | `services/lecturer_dataset/` | ICTU lecturer import, parser, rollback, export |

### Matching pipeline (key concept)

`services/matching/` implements a **read-only candidate generation** phase (no auto-confirm). The name-matching rules (the `RuleId` values in `candidate_types.py`, run in order by `candidate_generator.py`) each emit `CandidateEvidence` with a `RuleId` tag. `RULE_TOKEN_SET` (same words, any order) is the weakest rule: `CandidateGenerator` keeps such a pair only when the Scopus author has at least one paper whose affiliation names ICTU, so collect affiliations before generating candidates. `candidate_persistence.py` saves to DB. The review workflow in `candidate_review_service.py` is the only path that changes candidate state. The `review_reason_policy.py` enforces D-2 policy: ACCEPT decisions require an explicit reason when evidence is name-only, the Scopus author is shared, or there are multiple candidates for one lecturer.

### Frontend architecture

**Context providers** (wrap the whole app in `App.tsx`):
- `I18nProvider` — vi/en translations via `useI18n()` → `t.key` access
- `AuthProvider` — user state, login/logout, force-logout on session errors
- `ToastProvider` / `NotificationProvider`

**Routing** (`App.tsx`): role-gated via `RoleRoute`. LECTURER sees `/my-publications`, `/identity`, `/profile`. REVIEWER/ADMIN see `/reviews`, `/review-history`. ADMIN-only: `/dashboard`, `/imports`, `/normalization`, `/lecturers`, `/users`, `/audit-logs`.

**API layer** (`src/api/`): All calls go through `src/api/client.ts` which uses `credentials: "include"` for cookie auth. Auth errors with codes `ACCOUNT_LOCKED | PASSWORD_RESET_BY_ADMIN | SESSION_REVOKED` are broadcast to `AuthProvider` for automatic logout via `subscribeToSessionAuthErrors`.

**UI components:** `src/components/ui/` — shared `Button`, `Badge`, `PageHeader` with 5px border-radius convention. Ant Design is available but new components prefer the shared primitives.

**i18n:** All user-facing strings go through `useI18n()`. Add keys to both `src/i18n/locales/vi.ts` and `src/i18n/locales/en.ts` and to `src/i18n/types.ts`.

## Database and migrations

Migrations live in `backend/alembic/versions/`. **Append-only — never rewrite a published migration.** Current head: `b3d9e1f7a2c4` (scopus_imports.confirmed_at, server-side "Xác nhận nhập"; single head; confirm with `python -m alembic heads`).

```bash
cd backend
python -m alembic heads
python -m alembic revision --autogenerate -m "describe change"
python -m alembic upgrade head
```

## Testing

Tests require `TEST_DATABASE_URL` pointing to an isolated test database (never the dev DB). The `db_safety_guard.py` module enforces this — there is no bypass flag.

```bash
# Unit tests (no DB needed):
python -m pytest tests/unit/ -q

# Integration tests require TEST_DATABASE_URL:
TEST_DATABASE_URL=postgresql+psycopg2://user:pass@localhost/testdb python -m pytest tests/integration/ -q

# Single test:
python -m pytest tests/unit/test_candidate_generator.py::test_name_normalization -q
```

## Data policy

**No real Scopus/lecturer data is committed.** Only `data/lecturers/schema/` (schema spec) and synthetic fixtures with `example.invalid` email domains are versioned. Real ICTU records and Scopus CSVs are gitignored local-only files. The import pipeline reads from paths configured in `.env` (`SCOPUS_RAW_DIR`, `AFFILIATION_SOURCE_DIR`, `CRAW_SOURCE_DIR`), never from user-supplied paths in requests.

## Agent logs and shared workspace (updated 02/12/2026)

- Product source stays in the main repository; internal agent history lives in the sibling `../Hun12` of the **main checkout**, outside Git. Do not create Hun12/Hun1/Hun2 in a source checkout or a nested worktree.
- Read the external `Hun12/AGENT_WORKSPACE_GUIDE.md`, `README.md` and `STATUS.md` before work. Nested/sibling worktrees must resolve the main checkout via `git worktree list` or use a local operator-supplied path; do not infer the archive from the nested worktree's parent. No absolute workstation path may become a runtime/production dependency.
- Append your own task/status entries only. Use a unique agent/date/task filename; preserve other agents' history, active files and worktrees. Coordinate before moving shared resources.
- Source cleanup means move/organize/preserve/verify, never delete/overwrite/deduplicate. Before moving: confirm stable files and no lock, validate absolute source/target boundaries, preserve origin and SHA-256 manifest. If destination exists, keep both under distinct provenance paths; never force a locked move.
- Legacy agent roots are preserved as external `Hun12/Hun1` and `Hun12/Hun2`. Historical evidence keeps original bytes and old path references; consult the relocation manifest instead of rewriting archival reports.
- Test artifacts/cache/temp belong in the external `_ScopusIctu_Test/<agent>/<DDMM>/<timestamp-task>` area, with controlled output paths and the unchanged DB safety guard. Internal logs/screenshots/prompts go to the external Hun12; product setup/architecture/deployment/test documentation remains in the repository.
- Never package archives, real data, secrets, dumps or account records into Git/Docker releases. Agent logs are not runtime dependencies. Do not commit/push unless separately requested.

See the external AGENT_WORKSPACE_GUIDE for canonical local locations and relocation manifest. Previous guidance is preserved in SourceCleanup/TrackedBefore; archives are not runtime dependencies.
