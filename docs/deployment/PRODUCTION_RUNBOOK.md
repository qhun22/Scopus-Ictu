# Production runbook - Linux/VPS, prepared configuration

Status: configuration prepared in an isolated branch. This document is not proof of
VPS deployment. Integrate and validate Claude's UI/UX PR before choosing the final
release SHA. Internal Hun12/Hun1/Hun2 archives are not application dependencies.

## Deployment layout and prerequisites

Use one stable Compose project `scopus-ictu`, the base compose.yaml plus
compose.prod.yaml, and an operator-owned env file outside the checkout. Never add
the local overlay in production. Pin RELEASE_TAG to the reviewed commit SHA; retain
previous images. Back-end dependency ranges are currently not locked; pin actual
image digests in the release record after a successful build instead of claiming
fully reproducible Python installs.

Selected architecture: browser HTTPS -> Cloudflare edge -> Cloudflare Tunnel ->
host cloudflared -> http://127.0.0.1:8080 -> frontend Nginx -> backend:8000 for
/api/. SPA deep links use index.html; missing assets return404. PostgreSQL17 and
backend have no published ports. The frontend port binding is fixed to
127.0.0.1:8080:80; do not expose it on0.0.0.0 or publish database/backend ports.
Cloudflared must run on the VPS host for this loopback origin; container-local
127.0.0.1 would refer to that container instead of the host.

Cloudflare supplies the public request scheme in X-Forwarded-Proto. Frontend
Nginx retains https when forwarding the HTTP origin hop to Uvicorn; it must not
replace that value with its own HTTP $scheme. Existing ENVIRONMENT=prod cookie
policy remains HttpOnly/Secure/SameSite=Lax. Use exact hostname tunnel ingress
with a final404 catch-all; enable the Cloudflare edge HTTPS redirect for the
public hostname. Do not expose backend or place untrusted containers on its
network. No application authentication/RBAC policy is changed.

Infrastructure reported ready by the project owner (not independently inspected
by this Codex task): VPS103.211.207.57, Ubuntu24.04, Docker/Compose installed,
SSH key-only, GitHub read-only deploy key authenticated; cloudflared installed
but not activated. Retain those facilities and the existing firewall policy.
Host TCP80/443 listeners, a host Nginx install and origin TLS certificates are
NOT prerequisites for the selected Tunnel architecture. Cloudflared needs its
approved outbound connectivity; do not open inbound app/database ports just to
make a tunnel work. Real VPS images, data transfer and public HTTPS acceptance
remain operator steps, not outcomes of publishing this branch.

- Persist db_data and ingestion_data; confirm space for data/WAL/logs/backups and
  a separate restore verification database. Keep one stable Compose project name.
- Keep SSH access restricted and verify Docker's effective firewall rules too.
- Place actual tunnel UUID/credential JSON or remotely-managed token outside Git,
  readable only by the connector service account. Do not pass tunnel credentials
  into a frontend build, application container, PR description or log.
- deploy/cloudflared/config.yml.example is the local-management example. A
  remotely-managed tunnel uses the same hostname and HTTP origin in Cloudflare's
  dashboard; choose one management mode and do not start duplicate connectors.
- deploy/nginx/scopus-ictu.conf is retained only as an OPTIONAL direct-TLS
  alternative. Do not install it or request host certificates for this Tunnel
  deployment. No DNS/tunnel/service/firewall changes are performed by this task.

## Environment and first start (operator-executed after approval)

Copy .env.prod.example to /etc/scopus-ictu/production.env outside Git, set mode0600
and replace ALL placeholders. Generate independent random DB admin/app passwords
and a long SECRET_KEY. DB_USER must differ from DB_ADMIN_USER. Use only
https://scopus-ictu.xyz for the intended CORS origin. Never put secrets in VITE_*
variables or build arguments. Optional Google OAuth requires the exact HTTPS
/api/v1/auth/google/callback URI registered with the provider. Chatbot defaults off;
configure provider keys only after approving external data handling.

Examples below assume an authorized POSIX shell in a clean release checkout:

```sh
set -eu
ENV_FILE=/etc/scopus-ictu/production.env
# Use a shell function so every operation keeps the same project, overlay and env.
dc() { docker compose --project-name scopus-ictu --env-file "$ENV_FILE" \
  -f compose.yaml -f compose.prod.yaml "$@"; }
dc config --quiet                     # do not print rendered secrets to logs
dc build backend frontend             # tag both images using reviewed RELEASE_TAG
dc up -d db                           # no backend startup/recovery before DB approval
```

Postgres initializes only a fresh named volume. Existing volumes retain their
credentials/schema; never try to "fix" a mismatch by removing/reinitializing them.
The image's DB_ADMIN_USER is administrative. Provision DB_USER separately as a
non-superuser login owning the application database/schema (for migrations), not a
Postgres superuser. Example interactive psql session, substitute operator-selected
identifiers matching the env file; use `\password` to avoid a password in SQL logs:

```sql
CREATE ROLE scopus_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
\password scopus_app
ALTER DATABASE scopus_ictu OWNER TO scopus_app;
\connect scopus_ictu
GRANT USAGE, CREATE ON SCHEMA public TO scopus_app;
```

For an approved new empty application DB only, review Alembic history/heads and run
`dc run --rm --no-deps backend python -m alembic upgrade head` before starting the
backend. This is a manual, explicitly authorized deployment step, never an automatic
entrypoint. Existing real data requires a separate reviewed migration plan and
verified backup. The code currently has head b3d9e1f7a2c4; verify the final UI release
rather than assuming that value remains current. Do not seed/reset demo accounts.

To transfer real ICTU data, obtain separate permission for the exact local dump,
VPS destination and secure transport. The accepted local source uses PostgreSQL17:
restore only to an equal/newer compatible major version, not the old16 reference.
Never copy synthetic fixtures or seed test accounts into production. Restoring a
real dump is not part of this cleanup task and is not implied by these commands.

After schema/data checks and no interrupted import/enrichment jobs, start
`dc up -d backend frontend`. Startup recovers interrupted jobs by design, so quiesce
writers and inspect job state before each restart. Keep one backend worker/replica;
in-process import/recovery is not designed for parallel startup recovery.

## Cloudflare Tunnel activation (Claude/operator, only after approval)

1. Review/integrate this branch and the UI release; record the exact combinedSHA.
   Build/start the app locally on the VPS with the dc function, then confirm:
   `curl --fail http://127.0.0.1:8080/healthz` and the public publication API through
   `http://127.0.0.1:8080/api/v1/publications`. A health response alone does not
   establish correct DB/schema/data; perform the read-only checks above too.
2. Select the approved tunnel management mode. For local management, substitute
   the real UUID/credential path into a copy of deploy/cloudflared/config.yml.example
   under /etc/cloudflared, then validate the ingress with the installed cloudflared
   CLI before installing/enabling its host service. For remote management, configure
   hostname scopus-ictu.xyz -> HTTP127.0.0.1:8080 in the dashboard and keep the token
   in the operator's protected service configuration. No token belongs in Compose.
3. Route the public hostname and activate/repoint the connector only with explicit
   permission. If the local demo already serves the same hostname, coordinate a
   maintenance cutover: do not attach the VPS and local-demo connectors to the same
   tunnel and unintentionally balance requests across different databases.
4. Require HTTPS at Cloudflare edge. Confirm through the public hostname that
   /publications/<eid> loads directly, /api/v1 paths stay intact, actual login/logout
   produces Secure/HttpOnly/SameSite=Lax cookies, and OAuth callback URLs (if enabled)
   remain HTTPS. Inspect request scheme propagation without printing session tokens.
   Confirm unknown hostnames hit the tunnel catch-all and no app ports are public.
5. Verify four-role RBAC, CSV-size/timeouts, backup/restore, restart and rollback on
   the authorized target snapshot. No default admin password or account reset is
   provided here; account/data provisioning remains the approved operator workflow.

Cloudflare's edge upload/timeout limits are separate from Nginx/backend limits.
Test the actual plan/network before a public demonstration; increasing600s on the
origin cannot override an edge timeout. Keep a reviewed local/offline fallback.

## Uploads, persistence, health and logs

The backend accepts20MiB CSV by default. The frontend Nginx accepts21MiB for multipart
overhead and uses600s client/proxy timeouts. Larger uploads require coordinated
backend/proxy limits and resource checks; increasing a proxy timeout does not
speed up or guarantee import completion. Keep automatic POST retries disabled.
Raw/provenance persistence is database-backed; /app/data uses ingestion_data for
configured filesystem inputs/online bundles. Do not reference a workstation path
or Hun12. Optional offline source bundles must be explicitly mounted/configured
read-only by the operator; their absence should not be disguised as populated data.

Backend health probes /health (process liveness, not proof of schema/readiness).
Database uses pg_isready. Frontend probes /healthz. Perform explicit schema/job/API
checks too; restart:unless-stopped does not restart merely unhealthy containers.
Docker stdout logs rotate at10MiB x5 for each service. Use journald retention/monitoring for the host cloudflared service; do not print
its credentials or delete existing logs during cleanup. Record monitoring, alerting,
disk pressure and backup schedules in the operator's deployment record.

## Backup and restore verification

The existing scripts.db_backup/demo_launcher are Windows-local tools and pin the
local55432 runtime. Do not use them as if they backed up a Linux container. Keep the
accepted local backup/evidence; use native PostgreSQL tools inside the VPS db service
for production. Do not build a second application backup module.

After quiescing writers under an approved maintenance window, an operator can run:

```sh
# Existing dc function and ENV_FILE from above; directory owner/mode already set.
# noclobber prevents a coinciding timestamp from replacing an existing backup.
set -C
BACKUP=/srv/scopus-backups/scopus_ictu_$(date -u +%Y%m%dT%H%M%SZ).dump
dc exec -T db sh -c 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$BACKUP"
sha256sum "$BACKUP" > "$BACKUP.sha256"
dc exec -T db pg_restore --list < "$BACKUP" > "$BACKUP.contents"
```

A dump/list/checksum alone is not proof of recoverability. Record time, sourceSHA,
PG version, DB identity/revision, per-table counts and selected business row hashes
while quiesced. Restore into a newly named, confirmed-absent verification database
with native createdb/pg_restore --exit-on-error --no-owner --no-privileges. Never use
the app DB as the destination, never --clean against existing data, and never change
the app env to the verification DB. Compare table counts, business hashes, revision,
sequences and constraints at the agreed verification level. Preserve a manifest and
verification evidence; retain the owned verification DB until the operator authorizes
its lifecycle. Backups contain accounts/password hashes: encrypted/restricted storage,
no Git/public downloads and no external copy without explicit authorization.

Document retention and restore drills rather than deleting existing backups. The
02/12 local acceptance proved same-cluster restore47table counts+12business MD5;
synthetic proof also compared all row hashes/sequences/constraints. Neither result
certifies cross-host disaster recovery or ACL/role ownership on the future VPS.

## Release rollback and Claude integration

Keep the current main checkout/runtime untouched during preparation. The cleanup
branch changes infra/agent docs, not Claude's publication components or matching/
review/import semantics. Integrate the reviewed UI/UX PR and this branch through a
normal reviewed merge. Publication requires authorization; never auto-merge or
deploy from this preparation procedure.
Rebuild/typecheck/test the combined revision and tag immutable images before release.

Before a release record old/new sourceSHA, image IDs/digests, env checksum (not values),
schema head, volume identity, DB snapshot/backup verification and source bundles.
If only application code changes and schema is compatible, select the previous
reviewed RELEASE_TAG in the external env file and recreate only backend/frontend;
keep db_data/ingestion_data. Do not rebuild the old tag from new source, do not run
`down -v`, reset-hard, delete containers' data or restore over the DB automatically.
If schema/data compatibility is uncertain, stop rollout and request the reviewed
recovery plan; an older code image is not an automatic database rollback.

## Primary references and validation limits

- Cloudflare local tunnel ingress: https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/configuration-file/
- Cloudflare forwarded scheme: https://developers.cloudflare.com/fundamentals/reference/http-headers/#x-forwarded-proto


- Docker context exclusions: https://docs.docker.com/build/concepts/context/
- Compose health/dependency ordering: https://docs.docker.com/compose/how-tos/startup-order/
- Nginx URI forwarding: https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_pass
- Nginx SPA fallback: https://nginx.org/en/docs/http/ngx_http_core_module.html#try_files

The task handover outside the source records actual checks and anything NOT_RUN.
Static config checks and a native Windows Nginx smoke test are not a Linux Docker
image build or a VPS/TLS/browser acceptance. Complete those on the target with
synthetic data before any approved real-data transfer or public cutover.
