# AGENTS.md

Guidance for coding agents working in this repository. `CLAUDE.md` is the Claude Code
twin of this file; if they disagree, trust the code and update both.

## What this project is

Undergraduate thesis (đồ án tốt nghiệp, ICTU): a web app that reconciles ICTU lecturer
master data with Scopus author identities and publications. The central rule is
evidence-based reconciliation — **no automatic confirmation of a lecturer ↔ Scopus author
link**. Candidates are generated read-only; only a human review decision changes state.

Stack: FastAPI + PostgreSQL + SQLAlchemy 2.x/Alembic (backend) · React 18 + TypeScript +
Vite + Tailwind + Ant Design (frontend).

## Layout

```
backend/app/
  api/v1/endpoints/   thin routes (validate → service → schema); aggregated in api/v1/router.py
  services/           business logic by domain; queries SQLAlchemy directly (no separate repositories layer)
  models/             ORM models
  schemas/            Pydantic v2
  core/               config, database, security, exceptions, logging
backend/alembic/versions/   migrations (append-only)
backend/scripts/            operational CLIs (python -m scripts.<name>)
backend/tests/{unit,integration,fixtures}
frontend/src/{api,components,contexts,i18n,layouts,pages,types,utils}
data/                 local-only datasets (gitignored except schemas/fixtures)
docs/deployment/      product deployment, backup and operating instructions
../Hun12/             internal agent history (main checkout sibling; never runtime)
```

## Commands

Backend — run from `backend/`:

```bash
python -m pip install -e ".[dev]"
python -m alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
python -m pytest -q
python -m pytest tests/unit/test_candidate_generator.py -q     # single file
python -m pytest tests/unit/test_x.py::test_y -q               # single test
python -m ruff check app/
```

Frontend — run from `frontend/`:

```bash
npm ci
npm run dev      # Vite at :5173
npm run build    # tsc --noEmit && vite build  (this is the only real check)
```

There is no frontend test runner; `npm run lint` is a stub.

Windows demo (from repo root; uses a sibling venv `..\_venv_backend_demo_py312`):

```bat
scopus-ictu-qhun22.bat        :: DB → backend → frontend → browser
scopus-ictu-qhun22.bat stop
```

It delegates to `backend/scripts/demo_launcher.py` and logs to
`..\_quan_ly_do_an\logs\demo`. Credentials live outside Git; never inline them.

Docker: `docker compose -f compose.yaml -f compose.local.yaml up --build`.

## Configuration

- Backend reads `backend/.env` (gitignored). Template: `backend/.env.example`.
  Required: `DB_USER/DB_PASSWORD/DB_HOST/DB_PORT/DB_NAME`, `SECRET_KEY`,
  `BACKEND_CORS_ORIGINS`, `ENVIRONMENT` (`local|dev|prod`).
  Optional: `AFFILIATION_SOURCE_DIR`, `CRAW_SOURCE_DIR`, `AFFILIATION_ONLINE_CACHE_DIR`.
  Settings are declared in `app/core/config.py`; never read `os.environ` elsewhere.
- Ingestion paths come from config only (`SCOPUS_RAW_DIR`, `DSPACE_SNAPSHOT_PATH`, …),
  never from request-supplied paths.
- Frontend reads `VITE_API_BASE_URL` (empty = same origin); dev proxy target via
  `VITE_API_PROXY_TARGET` (see `.claude/launch.json`, ports 8199/5199).

## Architecture rules

- Request flow: endpoint → service → repository → model. Keep endpoints thin; no SQL or
  business rules in routes.
- Auth: HttpOnly cookie JWT. Dependencies `get_current_user` and `require_role(*roles)`
  live in `app/api/dependencies.py`. `User.auth_version` revokes all sessions on password
  reset; sessions auto-renew in the last 25% of their lifetime.
- Errors: always raise `APIError` (`app/core/exceptions.py`) carrying `status_code`,
  `detail`, `code`. The frontend branches on `code`, so codes are part of the contract.
- Roles: `ADMIN` (all pipeline operations), `REVIEWER` (review queue), `LECTURER`
  (read-only publications/identities; self-service updates to allowlisted personal,
  academic and research fields through `PATCH /lecturers/me/profile`). Identity keys,
  account roles, faculty/department and verified Scopus links remain staff-managed.
- Startup recovers interrupted import/enrichment jobs (`app/main.py` lifespan).

## Domain services (backend/app/services/)

| Area | Path | Notes |
|---|---|---|
| Scopus CSV import | `scopus_import_service.py`, `parser/scopus_csv_parser.py` | upload → parse/validate → immutable raw records; import lifecycle, provenance, file SHA-256 dedupe |
| Normalization | `normalization/scopus_normalizer.py` | valid raw records → canonical publications, deduplicated by EID |
| Matching | `matching/` | read-only candidate generation; the name rules (`RuleId` in `candidate_types.py`, run by `candidate_generator.py`) emit `CandidateEvidence` |
| Candidate review | `candidate_review_service.py`, `review_reason_policy.py` | the only path that changes candidate state: ACCEPT / REJECT / REVOKE identity / REOPEN |
| Affiliation | `affiliation_workflow.py`, `affiliation_*.py`, `author_affiliation.py` | ADMIN-driven collection + enrichment |
| Lecturer dataset | `lecturer_dataset/` | import, parser, rollback, export |
| ICTU source claims (E3) | `source_claims/`, `source_staging/`, `source_claim_matching/` | contract/parser/canonical/provenance; append-only staging tables; bridge turning claims into evidence |

Matching policy: `review_reason_policy.py` enforces reason-required ACCEPT when evidence
is name-only, the Scopus author is shared, or one lecturer has several candidates.
In `source_claim_matching/bridge.py`, a source declaration is **evidence, never
approval**: subjects resolve only by profile URL or e-mail (never by name), and reviewer
decisions are echoed, never modified.

## Database and migrations

- Migrations are append-only. Never rewrite a published revision; add a new one.
- Current head: `b3d9e1f7a2c4` (current source graph; verify before operating), single head; verify with
  `python -m alembic heads`.
- `python -m alembic revision --autogenerate -m "describe change"`.

## Data and safety invariants

- No real lecturer or Scopus data is committed. Only `data/**/schema/` and synthetic
  fixtures (`example.invalid` emails) are versioned; everything else is gitignored.
- Never commit `.env`, credentials, `local_backups/`, or real CSV exports.
- Tests must never touch the dev database. `backend/tests/db_safety_guard.py` fails
  closed and has **no bypass flag**; it needs `TEST_DATABASE_URL` (and `ENVIRONMENT=test`).
  Do not work around it.
- Benchmarks/acceptance scripts refuse to run when `ENVIRONMENT=prod`.

## Testing

```bash
cd backend
python -m pytest tests/unit/ -q                              # no DB needed
TEST_DATABASE_URL=postgresql+psycopg2://u:p@localhost/testdb \
  python -m pytest tests/integration/ -q
```

~41 unit files, ~43 integration files. CI (`.github/workflows/ci.yml`) runs Alembic
upgrade + full pytest with a Postgres 16 service, then `npm run build`. Keep both green.

## Frontend conventions

- Providers wrap the app in `App.tsx`: `I18nProvider`, `AuthProvider`, `ToastProvider`,
  `NotificationProvider`. Routing and role gates are centralized in `App.tsx`
  (`RoleRoute`); `src/routes.tsx` only re-exports it.
- Admin routes: `/dashboard`, `/imports`, `/normalization`, `/lecturers`, `/users`,
  `/audit-logs`, `/tasks`. Shared routes: `/search`, `/publications[/:eid]`.
  Review: `/reviews`, `/approval-queue`, `/review-history`.
- All HTTP goes through `src/api/client.ts` (`credentials: "include"`). Session auth
  error codes (`ACCOUNT_LOCKED`, `PASSWORD_RESET_BY_ADMIN`, `SESSION_REVOKED`) are
  broadcast for automatic logout.
- Prefer shared primitives in `src/components/ui/` (`Button`, `Badge`, `PageHeader`);
  border-radius convention is 5px.
- Every user-facing string goes through `useI18n()`; add keys to
  `src/i18n/locales/vi.ts`, `src/i18n/locales/en.ts`, and `src/i18n/types.ts`.

## Work conventions

- New internal task/gate reports, test evidence, prompts and handoffs belong in the external Hun12 task folder, not source docs/qa. Keep date/status/changed-files/validation/evidence provenance explicit; do not open a new gate without request.
- Product architecture decisions belong in docs/adr; product installation/operation instructions belong in docs/deployment. Internal thesis planning/session reports remain in the archive.
- Commit messages are Vietnamese. Do not commit/push, migrate real data or change reviewer data unless explicitly authorized.

## Docs map

- README.md: project scope and local setup.
- docs/deployment/PRODUCTION_RUNBOOK.md: Linux/VPS preparation, backup verification and rollback.
- docs/adr/: product architecture decisions required by maintainers.
- External Hun12/AGENT_WORKSPACE_GUIDE.md: canonical archive location and coordination.
- Historical planning/design/QA reports remain retrievable through the archive relocation manifest.

## Agent logs and shared workspace (updated 02/12/2026)

- Product source stays in the main repository; internal agent history lives in the sibling `../Hun12` of the **main checkout**, outside Git. Do not create Hun12/Hun1/Hun2 in a source checkout or a nested worktree.
- Read the external `Hun12/AGENT_WORKSPACE_GUIDE.md`, `README.md` and `STATUS.md` before work. Nested/sibling worktrees must resolve the main checkout via `git worktree list` or use a local operator-supplied path; do not infer the archive from the nested worktree's parent. No absolute workstation path may become a runtime/production dependency.
- Append your own task/status entries only. Use a unique agent/date/task filename; preserve other agents' history, active files and worktrees. Coordinate before moving shared resources.
- Source cleanup means move/organize/preserve/verify, never delete/overwrite/deduplicate. Before moving: confirm stable files and no lock, validate absolute source/target boundaries, preserve origin and SHA-256 manifest. If destination exists, keep both under distinct provenance paths; never force a locked move.
- Legacy agent roots are preserved as external `Hun12/Hun1` and `Hun12/Hun2`. Historical evidence keeps original bytes and old path references; consult the relocation manifest instead of rewriting archival reports.
- Test artifacts/cache/temp belong in the external `_ScopusIctu_Test/<agent>/<DDMM>/<timestamp-task>` area, with controlled output paths and the unchanged DB safety guard. Internal logs/screenshots/prompts go to the external Hun12; product setup/architecture/deployment/test documentation remains in the repository.
- Never package archives, real data, secrets, dumps or account records into Git/Docker releases. Agent logs are not runtime dependencies. Do not commit/push unless separately requested.
