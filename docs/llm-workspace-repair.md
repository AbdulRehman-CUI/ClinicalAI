# LLM and guest workspace repair — 20 November 2026

**Current status: see "Runtime identity diagnostic prepared — 3 December 2026"
at the end of this report**, together with the 1 December verified-backup entry.
These supersede earlier deployment identity, backup blockers and release ordering.
The reviewed migration head is `20261127_0001`.
Earlier sections are dated historical evidence, not current
authorization or proof of repair. Production migration, commit, push, deployment
and Vercel settings changes remain prohibited. The authorized read-only backup
and isolated restore completed on 1 December. The 3 December work prepares only
a local diagnostic patch; it made no production database connection.

## Deployment evidence and root causes

Checkout and latest Vercel production deployment both used commit `6dc21a8d70a3b205f0222aa7923966ab4429755f` when inspected. Project `clinicalai` uses the Services framework. Deployment `dpl_GRPTVTiuXbfjHSwP7S71z2N3QPjh` remained the latest production deployment. Current runtime logs confirmed `GET /api/v1/llm/providers` and `POST /api/v1/workspace` failed during import because `STORAGE_BUCKET`, `STORAGE_ACCESS_KEY_ID`, and `STORAGE_SECRET_ACCESS_KEY` were missing.

S3 readiness was coupled to global settings construction. It now runs before S3 client initialization. Missing storage returns a sanitized 503 for report operations, while provider metadata, workspace bootstrap and other unrelated routes can start. Production still requires S3; no local disk or memory fallback was added. `/api/v1/health` is liveness; `/api/v1/readiness` checks storage configuration and database migration version. Readiness does not certify bucket permissions or perform an upload.

The existing Vercel multi-service configuration was checked against official routing documentation and retained. Backend dependencies already declare boto3 and psycopg. PostgreSQL schema installation remains an explicit deployment operation. Local startup now runs migrations through head instead of stopping as soon as workspace columns exist.

## Implementation

- `backend/app/core/config.py`, `services/report_storage.py`, `api/routes/health.py`, `main.py`: separate storage readiness, safe storage failure, schema readiness and local migration execution.
- `backend/app/ai/providers.py`, new `ai/endpoints.py`: OpenAI Responses, Gemini generateContent, Anthropic Messages, OpenRouter/Groq/Custom Chat Completions; credential discovery, text-model filtering, sanitized errors and bounded tests. Custom requests require HTTPS port 443, reject URL credentials/query/fragment, check every resolved IP, pin connections to a checked public IP while retaining TLS hostname verification, disable proxies and redirects.
- `backend/app/services/llm.py`, `api/routes/llm.py`, `api/workspace.py`, `db/models.py`: encrypted multiple entries, list/edit/test/remove/activate, exact active-provider execution, stable session cookie, endpoint-bound custom ciphertext, compatible model IDs up to 255 characters. Removing/expiring the active entry does not choose another entry. The first saved entry becomes active; later additions require explicit activation.
- `frontend/src/api/{client,llm}.ts`, `pages/LLMSettingsPage.tsx`: six provider choices, endpoint and manual model controls, key-first discovery, fallback/discovered/tested distinctions, saved entries and active display, cancellation of stale responses, bounded workspace-expiry retry. Keys remain in component memory only until saved or changed.
- Tests cover synthetic clinical flows, adapters, discovery, safe failures, SSRF, migration preservation, session restrictions, workspace isolation, browser recovery and discovery races.

## Migration

`backend/alembic/versions/20261120_0001_multiple_llm.py`, after `20261112_0002`, copies the old table into the new schema. Existing workspace IDs become stable configuration IDs. Existing ciphertext, provider, model, session hash and expiry are copied unchanged; existing entries remain active. New rows use UUIDs; a partial unique index allows one active entry per workspace. Custom endpoint binding is added only to newly saved custom entries. Downgrade deliberately refuses a lossy conversion to one entry per workspace; restore a verified backup if rollback is required.

Back up the database, then from `backend` run `python -m alembic -c alembic.ini upgrade head`. Use a trusted environment with the direct Neon URL. Do not run schema creation against production from request handlers.

## Required Vercel operations (not performed)

Set these on the **backend service**, for each intended deployment environment:

| Variable | Required value/purpose |
|---|---|
| `ENVIRONMENT` | `production` |
| `DEBUG` | `false` |
| `DATABASE_URL` | PostgreSQL/Neon connection URL with TLS (`sslmode=require` or stronger); runtime pooled URL is supported |
| `DIRECT_DATABASE_URL` | Direct TLS PostgreSQL/Neon URL for the migration job; optional if DATABASE_URL is suitable for migrations |
| `WORKSPACE_SIGNING_SECRET` | Existing generated secret, at least 32 bytes; retain existing value |
| `LLM_ENCRYPTION_KEY` | Existing valid Fernet key; retain it to preserve saved credentials |
| `FRONTEND_URL` | `https://clinicalai-kappa.vercel.app` |
| `ALLOWED_CORS_ORIGINS` | Optional additional exact HTTPS origins; no wildcard. Production origin must be included through this or FRONTEND_URL |
| `STORAGE_PROVIDER` | `s3` |
| `STORAGE_BUCKET` | Real private report bucket — confirmed missing |
| `STORAGE_ACCESS_KEY_ID` | Real bucket-scoped credential — confirmed missing |
| `STORAGE_SECRET_ACCESS_KEY` | Matching secret — confirmed missing |
| `STORAGE_REGION` | Bucket region (default `us-east-1`; set the correct actual region) |
| `STORAGE_ENDPOINT` | HTTPS service endpoint for S3-compatible storage; omit for standard AWS S3 |

The frontend keeps the same-origin `/api/v1` default; no provider key belongs in VITE variables. Optional `OPENAI_MODELS` and `GEMINI_MODELS` configure fallback suggestions only. Visitors supply provider-specific keys through the settings page.

Configure private bucket permissions for read/write/delete of `reports/` and `pending-reports/`, browser POST CORS for the exact production origin, and lifecycle cleanup for abandoned staged uploads. Keep existing encrypted report storage controls. Verify real bucket policy and permissions with synthetic content after deployment authorization.

After separately authorized migration and deployment: check health, readiness, OpenAPI, all provider metadata, new and returning browser workspace cookies, two-browser isolation, configuration routes, and a synthetic report upload/download/delete. Production cookies must remain Secure, HttpOnly, SameSite=Lax, Path=/ with the `__Host-` prefix and no Domain. Do not rotate the encryption key as a routine configuration fix.

## Verification scope

Automated provider tests use mocks and synthetic credentials/data. No paid live connection or clinical generation was requested. Live account entitlements, custom endpoint TLS networking, bucket permissions and Neon migrations require operational verification. No push, deployment, environment mutation or real patient data was used.

Official contracts consulted: [OpenAI model listing](https://developers.openai.com/api/reference/resources/models/methods/list), [Gemini models](https://ai.google.dev/api/models), [Anthropic API](https://platform.claude.com/docs/en/api/overview), [Anthropic models](https://platform.claude.com/docs/en/api/models/list), [OpenRouter chat](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request), [OpenRouter models](https://openrouter.ai/docs/api/api-reference/models/get-models), [Groq API](https://console.groq.com/docs/api-reference), and [Vercel Services routing](https://vercel.com/docs/services/routing). Model listings are candidates, not a guarantee of generation access; a successful request is required before persistence marks an entry tested.

Anthropic uses API version `2026-10-21` without the removed sampling parameters, following the [current migration guide](https://platform.claude.com/docs/en/api/migration-2026-10-21). Groq uses `max_completion_tokens`; OpenRouter and Custom use the Chat Completions `max_tokens` contract.

For the frontend service set `VITE_DIRECT_REPORT_UPLOADS=true` to enable the existing direct S3 browser upload flow (verified separately with intercepted synthetic requests). Keep `VITE_API_BASE_URL` unset for the existing same-origin `/api/v1` routing.

## Recorded test results

- `python -m pytest tests/backend -o addopts='' -q`: **81 passed, 3 failed, 1 skipped**. The failures are the two production-startup variants (missing local `psycopg`) and S3 policy test (missing local `boto3`). Both packages are already declared in `backend/requirements.txt`. Installation attempts from PyPI stalled or timed out; the stalled download was stopped. These failures are not suppressed.
- Additional fresh-process startup regression: **1 passed**, using a disposable SQLite database with S3 selected and all three storage credentials absent. Verifies health, degraded readiness, OpenAPI, six providers and metadata entries, workspace creation/restoration, and configuration routes. This is local verification, not hosted PostgreSQL verification.
- SQLite migration preservation test passed, including decrypting the pre-migration Fernet ciphertext after migration. PostgreSQL migration integration test skipped because `TEST_POSTGRES_URL` is unavailable; Docker's daemon is not running. No real Neon database was modified.
- `npm run build --prefix frontend`: **passed**, including TypeScript checks and Vite build.
- Playwright suite using installed Microsoft Edge: **23 passed, 1 skipped**. The skipped direct-upload test then passed separately with `VITE_DIRECT_REPORT_UPLOADS=true`. The subsequently added multi-configuration activation/removal browser test also passed separately. Browser API responses were intercepted synthetic fixtures.
- `git diff --check`: passed.

Production remains the inspected pre-fix deployment. Its current import failure is confirmed by Vercel logs, not resolved by these local changes. Production startup with PostgreSQL, real storage access, custom endpoint TLS connections, live model entitlements, and live provider generation remain unverified. No paid provider tests were run.

## Pre-deployment verification and cutover plan — 21 November 2026

This section supersedes the earlier verification blockers where explicitly stated. The deployed application and production database were not modified. The source under review is commit `9445b0d` plus the new PostgreSQL verification tests and this report update.

### Dependency provenance

The project uses pip and `backend/requirements.txt`; there is no Python dependency lockfile. That production file already declares `psycopg[binary]>=3.2,<4.0` and `boto3>=1.40,<2.0`. The root `vercel.json` selects service `backend` with root `backend`, framework FastAPI and entrypoint `app.main:app`; `backend/.python-version` selects Python 3.12. Neither Vercel ignore file excludes requirements.txt. The root pyproject.toml contains pytest configuration, not an alternative dependency declaration. Vercel supports requirements.txt for Python runtime dependencies: [official runtime documentation](https://vercel.com/docs/functions/runtimes/python).

For verification, pip accepted the complete requirements file in the existing local Python 3.12.16 Linux image, with psycopg/psycopg-binary 3.3.8 and boto3 1.44.1 already installed. This matches the deployment Python major/minor and avoids confusing missing Windows packages with application failures. The Windows environment was then successfully installed from the same requirements file: psycopg/psycopg-binary 3.3.9 and boto3/botocore 1.44.9. `python -m pip check` reported no broken requirements. No production dependency-file changes were necessary.

### Compatibility and required order

This migration is **not compatible with simultaneous old and new backend traffic**. The old backend upserts with `ON CONFLICT (workspace_id)`, but that unique key is removed by the new schema. A PostgreSQL regression now confirms the old upsert fails after migration. Old reads also do not filter `active`, and old deletes remove all entries in a workspace. Conversely, the new backend requires the new columns and cannot serve LLM configuration routes before migration. A Vercel alias/code rollback alone is therefore unsafe after this schema change.

Use a maintenance cutover, in this order, only after separate authorization:

1. Confirm the exact release commit, test results and Vercel build inputs. Install with `python -m pip install -r backend/requirements.txt`; check imports and `python -m pip check`. Prepare the release against an isolated staging database. Do not point an old preview deployment at the migrated production database.
2. Obtain the real bucket settings and configure the backend environment variables listed above for the intended production deployment. Preserve the existing `LLM_ENCRYPTION_KEY` and `WORKSPACE_SIGNING_SECRET`. `STORAGE_BUCKET` and `STORAGE_REGION` must identify the existing private bucket; `STORAGE_ACCESS_KEY_ID` and `STORAGE_SECRET_ACCESS_KEY` must be an existing usable pair authorized for that bucket. `STORAGE_ENDPOINT` must come from the S3-compatible provider, or be omitted for standard AWS S3. Do not invent these values. Confirm bucket CORS and permissions before cutover. Set frontend `VITE_DIRECT_REPORT_UPLOADS=true` and retain same-origin `/api/v1`.
3. Block application access to **all old deployment aliases**, including previews that share production credentials. Stop background cleanup/jobs and drain in-flight requests. Do not rely only on a frontend maintenance page: old API URLs must not remain usable. Confirm there are no application writers before copying the credential table. Keep the maintenance gate closed until the new release passes checks.
4. Capture a restorable database backup at this quiescent point, plus a secure record of the exact old release, environment configuration, encryption key and Alembic revision. Record row counts and expiry values without logging credentials. Preserve the report bucket and its recovery/versioning arrangements separately; a database dump does not contain S3 report objects. Verify restore into a separate empty database before proceeding.
5. From the new checkout's `backend` directory, in a trusted process with the **direct** production TLS URL loaded into `DIRECT_DATABASE_URL`, run `python -m alembic -c alembic.ini current`, then `python -m alembic -c alembic.ini upgrade head`, then `python -m alembic -c alembic.ini current`. Expect `20261120_0001`. All required core production settings must also be loaded because Alembic imports Settings. The runtime `DATABASE_URL` may be pooled; migrations should use the direct Neon endpoint. Run once, outside request handlers and deployment build hooks.
6. Confirm schema revision, preserved row count, encrypted-key bytes, expiry/session hashes and one active entry per existing workspace. PostgreSQL executes the migration transactionally: a failed migration must leave the old revision intact. If it fails, keep maintenance enabled, inspect the schema/revision, and fix or restore; do not use `alembic stamp head` to conceal a failure.
7. Deploy/promote the new backend and frontend together using the retained Vercel Services configuration. Keep old deployments and jobs blocked from the new database. Run the checks below while public traffic remains gated. Only reopen traffic once the checks pass.

### Backup and recovery procedure

Use the PostgreSQL client tools compatible with the server major version. Load credentials through secure libpq service/password configuration, not literal secrets in commands or logs. For example, with a preconfigured `clinicalai-production-direct` service and an approved secure backup destination:

```text
pg_dump --dbname=service=clinicalai-production-direct --format=custom --file=clinicalai-pre-migration.dump
pg_restore --list clinicalai-pre-migration.dump
pg_restore --dbname=service=clinicalai-restore-check --exit-on-error --single-transaction --no-owner --no-privileges clinicalai-pre-migration.dump
```

The restore service must point to a separate empty database. Verify ownership/grants required by the application explicitly when using `--no-owner --no-privileges`; verify the old release can read restored workspaces and decrypt credentials with the retained key. A dump listing alone is not a restore test. See [pg_dump](https://www.postgresql.org/docs/current/app-pgdump.html) and [pg_restore](https://www.postgresql.org/docs/18/app-pgrestore.html).

If the release fails before traffic reopens, keep the gate closed and restore the verified pre-migration snapshot into a separate database, then configure the old release to use that restored database and its matching encryption key. Recheck it before reopening. The migration deliberately refuses downgrade because multiple configurations cannot be collapsed without data loss. If traffic has already reopened, restoring the earlier snapshot would lose subsequent patient/configuration changes: stop writes and prefer a forward fix or explicitly reconcile those changes before any restore. Never blindly roll back only the code or run a lossy schema downgrade.

### Post-deployment smoke checks

- `GET /api/v1/health` returns 200; `GET /api/v1/readiness` returns 200 with database schema current and storage configured. Readiness checks configuration, not actual bucket permissions.
- `/openapi.json` and metadata/catalog routes load without creating a workspace. Six providers appear; fallback suggestions remain labeled unverified.
- A fresh browser can create a workspace, with Secure/HttpOnly/SameSite=Lax/Path=/, `__Host-` cookie and no Domain. Refresh restores it. Disallowed Origin or missing `x-clinicalai-request: 1` is rejected. Two browsers cannot retrieve each other's patient IDs or configuration entries.
- Existing migrated remembered/session entries retain the original active provider. Correct session credentials remain usable; expired or wrong-session credentials cannot be used. No automatic provider fallback occurs after active removal/expiry.
- With synthetic content only, verify direct report upload intent, upload, completion, download and deletion in the real private bucket. Confirm no false database persistence on a failed storage operation, no public bucket access, and no workspace cookies forwarded to storage.
- Connection tests, saves and clinical generation can incur provider charges. Run them only after explicit authorization, with synthetic data and approved test keys. Verify explicit activation controls the actual provider, structured-output validation still rejects malformed output, and secrets are absent from responses/logs.
- Review Vercel backend runtime logs for import failures, schema errors and sanitized storage/provider errors. Recheck readiness after the first cold start. Confirm old deployment URLs cannot continue using the new schema.

The preceding commands are an exact future deployment/recovery sequence, not actions performed during this verification.

### Final results from this verification

- Windows: `.venv/Scripts/python.exe -m pip install -r backend/requirements.txt` completed successfully; psycopg/psycopg-binary **3.3.9**, boto3/botocore **1.44.9**. `pip check`: **no broken requirements**. These were dependency/environment failures in the earlier run, not unresolved application defects.
- Windows full backend run with both isolated PostgreSQL test URLs set: **88 passed, 0 failed, 0 skipped** in 53.45 seconds.
- Python **3.12.16 Linux** full backend run with both PostgreSQL test URLs set: **88 passed, 0 failed, 0 skipped** in 43.35 seconds. All three originally failed tests passed. Seven warnings are existing FastAPI/Starlette/Alembic deprecations; no assertions were weakened or tests suppressed.
- The first Linux attempt had two test-harness failures because `scripts/check_environment.py` was not mounted into the container. Adding the source mount resolved both without changing application code or assertions.
- Database verification used a **real PostgreSQL 17.11** server in a disposable local Docker container, with `sslmode=require`. TLS was enabled with a synthetic one-day certificate. This verifies encrypted PostgreSQL transport, not Neon's infrastructure or production certificate policy. No remote database was accessed.
- Live PostgreSQL tests upgraded `20261112_0002` containing four synthetic configurations to `20261120_0001`, preserving ciphertext byte-for-byte, Fernet decryption, expiry, session hashes, and prior active selection. Correct sessions remained usable; wrong sessions and expired credentials/workspaces were rejected at the relevant service boundary. Adding, activating, switching back, and deleting another configuration worked on the migrated database. The database rejected two simultaneous active rows. The regression also proved the old upsert is incompatible with the new schema.
- A fresh isolated PostgreSQL database upgraded to head successfully. A new process then imported and ran the real ASGI app with `ENVIRONMENT=production`, `VERCEL=1`, TLS PostgreSQL, and missing S3 credentials. Health/OpenAPI/provider metadata, guest creation/restoration, production cookie attributes, origin checks, configuration reads, patient creation and cross-browser isolation passed. Readiness returned 503 with **database ready** and the three missing storage-variable names. Both ordinary upload and direct-upload intent returned the exact sanitized storage 503; the report table remained empty.
- The existing PostgreSQL patient/report lifecycle integration test also ran rather than skipping. Provider network calls are mocked; the missing-storage tests do not call S3. The S3 policy test uses local SDK signing with synthetic credentials. The production-style test uses local FastAPI TestClient requests, not a deployed Vercel instance.
- Added `tests/backend/test_predeployment_postgres.py`; application source and production dependency declarations needed no change in this follow-up. `git diff --check` passed. The frontend was not rerun because only backend verification tests and documentation changed.

Reproduce the complete backend run with `python -m pytest tests/backend -o addopts='' -q` after installing requirements and setting `TEST_POSTGRES_URL` to an empty disposable database and `TEST_POSTGRES_ADMIN_URL` to a localhost-only disposable PostgreSQL server with database-creation permission. Use TLS URLs. The new tests create UUID-named databases and remove those databases afterward. Never set either variable to production. The existing lifecycle test consumes its supplied empty database; discard it after the run.

Remaining external release prerequisites: obtain/confirm the existing bucket and real credentials, review bucket permissions/CORS and actual Neon configuration, authorize the backup/maintenance/migration/deployment sequence, then perform the deployed smoke checks. Real S3 permissions, live provider entitlements/generation and Vercel-hosted behavior remain unverified. No paid infrastructure, push, deployment or production migration was performed. All task-created verification containers and their disposable PostgreSQL volume were removed after testing.

## Local repair proposal — 27 November 2026

### Scope and local evidence

The starting tracked checkout was clean. No repository AGENTS.md instructions
were found. Read all five original revisions, ORM models, workspace creation,
configuration/session handling, and this operations report. The original graph
was linear, ending at `20261120_0001`; this proposal adds `20261127_0001` as the
single new head. Readiness now expects that revision.

`DIRECT_DATABASE_URL` was located in the repository-root `.env`. A value-free
format check found a nonempty PostgreSQL URL with an explicit TLS mode and a
direct (not `-pooler`) endpoint format, not a literal placeholder. Git confirms
the file is ignored and untracked. The file was not edited, printed, mounted
into Docker, or used for a connection. Syntax alone does not authenticate a
database or establish its identity. No Vercel or production access occurred in
this task. Production schema, missing objects, revision, and data remain unknown.

### Independent migration configuration

`backend/app/db/migration_config.py` loads only a database target. Alembic imports
that module and ORM metadata, not runtime Settings, routers, providers, or the
application. Runtime production validation in `app/core/config.py` is unchanged;
no dummy runtime credentials were introduced. Encryption/signing/storage/provider
secrets are unnecessary for copying ciphertext during migrations.

Target selection is explicit:

- CLI defaults to `DIRECT_DATABASE_URL`; `-x database=runtime` selects
  `DATABASE_URL` instead. There is **no fallback between these keys**, nor a
  default SQLite file for an unspecified migration target.
- The selected process environment variable overrides the same key in the
  repository-root `.env`. An explicitly empty variable masks the file and fails
  rather than selecting another database. Dotenv interpolation is disabled.
- The `.env` path is computed from the module location, so launching from
  `backend` reads the same root file. `backend/.env` is not loaded. Relative
  SQLite filenames resolve against the repository root, independent of cwd.
- Programmatic `Config.attributes['database_url']` is an explicit override for
  local startup and tests. It is subject to the same URL checks.
- Remote PostgreSQL is rejected before connecting unless the operator explicitly
  passes `-x allow_remote=true`; explicit TLS is then required. Neon pooler URLs
  and alternate libpq targets via query parameters (`host`, `hostaddr`, `service`,
  etc.) are rejected. Only sslmode, channel_binding, connect_timeout, and
  application_name query options are supported. Non-default schemas require a
  reviewed role/database search_path, checked separately; do not guess a schema.
- SQLite uses explicit transactional DDL so a failure rolls back both data and
  schema. PostgreSQL remains transactional. The preservation revision requires
  online inspection; full-chain `upgrade --sql` is intentionally unsupported.

Local example, using an explicitly supplied disposable SQLite target:

```powershell
$env:DATABASE_URL = 'sqlite:///temporary-local-migration.db'
python -m alembic -c backend/alembic.ini -x database=runtime upgrade head
# Equivalent from backend:
python -m alembic -c alembic.ini -x database=runtime upgrade head
```

Do not run these with a real database substituted until separately authorized.
`heads` and `history` inspect only the local graph and need no database connection.

### Preservation strategy and revision history

An additive revision alone cannot prevent the old revision from dropping a table
on the way to the new head. Therefore this proposal makes a **deliberate, narrow
safety amendment** to the pending execution of `20261120_0001`, retaining its ID,
parent, and resulting live schema. This is a migration-history change requiring
release review, not an assertion that it will rerun on already-upgraded databases.
The exact original source from starting commit `582e7c5` is retained as a test
fixture at `tests/fixtures/migrations/20261120_0001_original.py`.

For fresh databases and databases at/before `20261112_0002`, the amended revision:

1. Refuses a preexisting archive, unexpected legacy columns/primary key, or incoming
   credential foreign keys. These require drift investigation, never stamping.
2. Renames the original table to
   `workspace_llm_configurations_legacy_20261120`. On PostgreSQL its table OID and
   rows are retained; no credential table is dropped. The legacy primary key
   remains on workspace_id, separate from the new table's generated primary-key
   index. The expiry index is replaced with an archive-specific name, freeing the
   original global index name for the live table.
3. Detaches the archived workspace FK so later CASCADE cleanup cannot erase it.
   SQLite cannot remove an FK in place: its local workflow uses Alembic batch
   reconstruction of the renamed archive, preserving its columns, PK and rows.
   SQLite does not preserve physical table identity; PostgreSQL does, as tested.
4. Copies into the new multi-configuration table entirely within the transaction.
   Old workspace IDs become configuration IDs; encrypted bytes, provider, model,
   session hash and expiry are copied unchanged. Existing entries are active;
   base_url is null. The new live FK retains CASCADE; the partial unique active
   index permits one active configuration per workspace. The original inactive/
   expired/session-restricted behavior in the service remains unchanged.

For databases **already at `20261120_0001`**, never rerun, downgrade, or stamp that
revision. The additive `20261127_0001` snapshots all current rows and fields into
`workspace_llm_configurations_snapshot_20261127`, with an independent PK and no
cascading FK. This snapshot also runs on fresh/pending upgrades. Existing
multi-entry IDs, inactive selections, endpoints, expiry and session bindings are
retained. A naming collision fails rather than overwriting an archive. The new
revision cannot reconstruct an original table previously dropped by old code;
that requires the external pre-migration backup, if one exists. Re-running
`upgrade head` does not refresh or overwrite snapshots.

These retained tables contain sensitive encrypted credentials. They are recovery
artifacts, excluded from ORM metadata and normal cleanup. An operator must restrict
runtime access and approve a retention policy; do not expose them through APIs or
autogenerate a migration that drops them as unmanaged tables. They are **not** a
replacement for an external verified backup, nor are they synchronized replicas.
Check views, triggers, RLS policies, grants, and nonstandard dependencies during
production inspection; automated tests cover the repository-defined schema only.

Old backends still cannot coexist with the new schema: their workspace_id upsert
has no unique conflict target, old reads ignore active selection, and old deletes
remove multiple entries. Retaining the archive does not make a code-only rollback
safe. Keep every old writer fenced during and after cutover.

### Local verification

Windows Python 3.11.9 and the existing requirements were available outside the
sandbox (`pip check`: no broken requirements). Initial SQLite/provider regressions:
**50 passed**, using `tests/backend/test_alembic_migrations.py` and
`tests/backend/test_multi_provider.py` with production targeting masked.

A disposable cached `postgres:17` container was created with localhost-only port
publication. Windows port forwarding timed out, so PostgreSQL tests ran in the
cached `clinicalai-vercel-check-29442ba8e529-backend` Python 3.12.16 image sharing
only the disposable server's network namespace. A synthetic one-day certificate
enabled PostgreSQL TLS; URLs used sslmode=require. No Neon access was involved.
Only backend/tests/scripts/pyproject source was mounted read-only, never `.env`.

The first full run had **104 passed, 1 failed**: an existing default-path test
depended on the runner's DATABASE_URL. A file-backed runner target still failed
its fixed-default-path assertion. The test now explicitly inspects default
Settings with DATABASE_URL unset and dotenv disabled; its assertion is unchanged.
Final full run: **105 passed, 0 failed, 0 skipped in 35.93 seconds** on Python
3.12.16, with 26 existing FastAPI/Starlette/Alembic deprecation warnings. Both
SQLite and PostgreSQL variants ran; no PostgreSQL tests were skipped. `git diff
--check` passed. No frontend files changed. All task-created database containers
and their disposable volumes were removed after verification.

The full local command (test URLs contain no password and target only the container):

```powershell
docker run --rm --name clinicalai-repair-tests-20261127 `
  --network container:clinicalai-repair-local-20261127 --entrypoint python --workdir /workspace `
  --mount type=bind,source=D:/ClinicalAI/backend,target=/workspace/backend,readonly `
  --mount type=bind,source=D:/ClinicalAI/tests,target=/workspace/tests,readonly `
  --mount type=bind,source=D:/ClinicalAI/scripts,target=/workspace/scripts,readonly `
  --mount type=bind,source=D:/ClinicalAI/pyproject.toml,target=/workspace/pyproject.toml,readonly `
  --env DATABASE_URL=sqlite:////tmp/clinicalai-runtime-tests.db --env DIRECT_DATABASE_URL= `
  --env ENVIRONMENT=development --env VERCEL=0 `
  --env TEST_POSTGRES_ADMIN_URL=postgresql://postgres@127.0.0.1:5432/postgres?sslmode=require `
  --env TEST_POSTGRES_URL=postgresql://postgres@127.0.0.1:5432/clinicalai_test_verified?sslmode=require `
  clinicalai-vercel-check-29442ba8e529-backend `
  -m pytest tests/backend -o addopts= -p no:cacheprovider -q
```

Each lifecycle run requires a new empty disposable database. New tests cover both
SQLite and PostgreSQL: fresh and legacy upgrade, the actual historical copy/drop
path followed by the successor, byte equality and field preservation, archive
survival after workspace deletion, PostgreSQL original table identity, unique/FK
constraints, an injected failure after the copy with full rollback and retry,
secret-free CLI migration from root and backend, unsafe target rejection, and a
single migration head. Existing PostgreSQL tests exercise synthetic decryption,
session/expiry rejection, adding/activating/removing configurations, guest
creation/restoration, cookies, isolation, and database readiness after migration.
Provider calls are mocked. Production-key decryption was **not** verified.
Frontend code was unchanged, so no frontend checks were run.

### Future production inspection — not executed

Requires a new authorization for production reads. Configure secure libpq service
and password files outside the checkout; never put passwords or DSNs in commands.
The runtime service must use the exact deployed backend connection; the direct
service must refer to the same authenticated Neon project, branch, database, role
semantics, and schema. Compare the privately inspected normalized hosts (pooler
suffix only), Neon branch IDs, database names, role settings and search_path.
Matching database names/OIDs alone does not prove matching Neon branches.

```text
psql --dbname=service=clinicalai-production-runtime --file=scripts/inspect_database.sql
psql --dbname=service=clinicalai-production-direct --file=scripts/inspect_database.sql
python -m alembic -c backend/alembic.ini heads
python -m alembic -c backend/alembic.ini history --verbose
```

The SQL file runs BEGIN READ ONLY with a timeout and ROLLBACK, reporting identity,
TLS, visible revision (or its absence), tables, columns, indexes and constraints,
never clinical rows or credential values. Compare it with the schema generated
locally at the reported revision. Missing objects at/below an older valid revision
can indicate unapplied migrations; absent objects despite a claimed revision,
extra columns/archives, multiple revision rows, or wrong search_path indicate
drift or mistargeting. Do not infer the missing object from the generic 503.
Inspect all schemas if the expected tables are not on the effective search_path.

### Future backup, maintenance and migration — not executed

Requires separate production-write authorization and successful read-only
identity/schema checks. Retain the original encryption/signing secrets in the
secure Vercel environment; migrations do not need them. Restore/decryption and
deployed application tests still require an authorized runtime with those secrets.

1. Prepare/test the reviewed release on an isolated restored database. Inventory
   all deployment aliases, previews sharing production access, background jobs,
   connections, and writer roles. Arrange a tested maintenance gate and separate
   migration/new-runtime identities. Gate every old API URL, stop jobs, drain
   requests, and disable the old writer identities so old URLs stay unable to
   write after traffic reopens. A frontend page or alias switch alone is inadequate.
   If old code and the migration operator share a role, resolve that before fencing.

   Example database fence, only after verifying role names/privileges and ensuring
   the operator/new runtime use separate identities (values are placeholders):

   ```sql
   -- In an authorized psql maintenance session, for EACH verified old writer role:
   ALTER ROLE :"old_runtime_role" NOLOGIN;
   SELECT pg_terminate_backend(pid) FROM pg_stat_activity
   WHERE usename = :'old_runtime_role' AND pid <> pg_backend_pid();
   SELECT count(*) FROM pg_stat_activity WHERE usename = :'old_runtime_role';
   ```

   Confirm old APIs cannot write, including pooler connections. Do not revoke the
   fence after cutover or re-enable an old automatic rollback. Login control alone
   is insufficient if another role can SET ROLE into the writer; audit memberships.

2. At quiescence, create and test an external backup. Use server-compatible client
   tools, approved encrypted storage, and secure service references:

   ```text
   pg_dump --dbname=service=clinicalai-production-direct --format=custom --file=<secure-backup-path>
   pg_restore --list <secure-backup-path>
   pg_restore --dbname=service=clinicalai-restore-check --exit-on-error --single-transaction --no-owner --no-privileges <secure-backup-path>
   psql --dbname=service=clinicalai-restore-check --file=scripts/inspect_database.sql
   ```

   The restore target must be a separately confirmed empty database. Verify counts,
   expiry/session fields and encrypted bytes privately, then read/decrypt through
   the matching old release with its retained key. Listing the dump is insufficient.
   Record hashes of the backup, exact release, environment configuration, revision,
   roles/grants and ownership. Preserve report object-store recovery separately.

3. Only after restore verification, keep maintenance closed and execute once using
   the securely loaded direct TLS target from this reviewed checkout:

   ```text
   python -m alembic -c backend/alembic.ini -x database=direct -x allow_remote=true current
   python -m alembic -c backend/alembic.ini -x database=direct -x allow_remote=true upgrade head
   python -m alembic -c backend/alembic.ini -x database=direct -x allow_remote=true current
   ```

   Expected after revision: `20261127_0001`. The same commands from backend use
   `-c alembic.ini`. The opt-in flag is an execution guard, not authorization.
   Never reset, stamp, or use create_all. On failure keep maintenance closed and
   inspect revision/schema; transaction tests do not replace production inspection.

4. Verify zero differences before reopening. For a pending legacy conversion,
   run both directions of this comparison and count results, never print rows:

   ```sql
   WITH expected AS (
     SELECT workspace_id AS id, workspace_id, true AS active, NULL::varchar AS base_url,
            provider, model, encrypted_api_key, session_hash, expires_at
     FROM workspace_llm_configurations_legacy_20261120
   ), actual AS (
     SELECT id, workspace_id, active, base_url, provider, model, encrypted_api_key,
            session_hash, expires_at FROM workspace_llm_configurations
   )
   SELECT count(*) AS differences FROM (
     (SELECT * FROM expected EXCEPT SELECT * FROM actual)
     UNION ALL
     (SELECT * FROM actual EXCEPT SELECT * FROM expected)
   ) AS differences;
   SELECT count(*) FROM (
     (SELECT * FROM workspace_llm_configurations_snapshot_20261127
      EXCEPT SELECT * FROM workspace_llm_configurations)
     UNION ALL
     (SELECT * FROM workspace_llm_configurations
      EXCEPT SELECT * FROM workspace_llm_configurations_snapshot_20261127)
   ) AS differences;
   SELECT count(*) FROM (
     SELECT workspace_id FROM workspace_llm_configurations
     WHERE active GROUP BY workspace_id HAVING count(*) > 1
   ) AS duplicate_active;
   ```

   Compare clinical table counts and expiry values against the restored backup too.
   Ensure only authorized operators can read/write archives; review grants and
   ownership on newly created live tables before switching the runtime role.

5. Under a **separate release authorization**, deploy/promote the reviewed backend
   with retained keys and the new runtime identity while every old writer remains
   disabled. With public traffic gated, use an authorized smoke-test runner:

   ```text
   curl --fail-with-body https://<verified-origin>/api/v1/health
   curl --fail-with-body https://<verified-origin>/api/v1/readiness
   curl --fail-with-body -X POST -H "Origin: https://<verified-origin>" -H "x-clinicalai-request: 1" --cookie-jar <private-cookie-file> https://<verified-origin>/api/v1/workspace
   curl --fail-with-body -X POST -H "Origin: https://<verified-origin>" -H "x-clinicalai-request: 1" --cookie <private-cookie-file> https://<verified-origin>/api/v1/workspace
   curl --fail-with-body --cookie <private-cookie-file> https://<verified-origin>/api/v1/llm/config
   curl --fail-with-body --cookie <private-cookie-file> https://<verified-origin>/api/v1/llm/configs
   ```

   Protect cookie files, do not log their contents or response Set-Cookie headers,
   and record only statuses/validation booleans. Verify 204 create/restore, unchanged
   workspace cookie, configuration route success, existing remembered/session
   behavior and isolated browsers. Readiness only checks revision/configuration;
   it does not certify all schema objects or storage access. S3 configuration may
   independently keep overall readiness at 503. Review runtime logs and cold-start
   behavior before reopening. No paid provider generation is part of this repair.

If release verification fails, keep all writes fenced. Restore the verified backup
to a separate database with its matching release/keys and verify it before routing
traffic. Never roll back code alone against the multi-configuration schema. After
traffic resumes, prefer a forward repair or reconcile intervening writes before
restoring an earlier snapshot.

Remaining access: exact deployed runtime target/Neon identity and schema, authorized
migration role with required DDL privileges, secure backup destination and separate
restore target, platform controls for every old writer, and a trusted runtime that
can use the retained Vercel encryption/signing secrets for verification. None of
these future production commands were executed by this local task.

## Direct database inspection — 27 November 2026

### Authorization, execution and observed identity

This follow-up authorized read-only production inspection using the ignored local
DIRECT_DATABASE_URL, not migrations, backups containing application data, releases,
or remote configuration changes. Reviewed every statement of
`scripts/inspect_database.sql`: catalog SELECTs and the migration-version SELECT,
BEGIN READ ONLY, SET LOCAL statement_timeout, ROLLBACK, plus psql-only control
directives. None changes persistent data/schema. Executed its SQL through psycopg;
handled the conditional revision lookup in Python instead of psql meta-commands.

Enabled `allow_remote=true` only in the inspection process's URL validation.
Connection startup enforced default_transaction_read_only=on, statement_timeout=10s,
lock_timeout=3s and idle_in_transaction_session_timeout=30s; connect_timeout was 10s.
Each transaction explicitly used BEGIN READ ONLY, checked transaction_read_only=on,
and ended with ROLLBACK. No application/router startup or Alembic migration ran.

Observed database `neondb`, role `neondb_owner`, effective schema `public`,
search_path `"$user", public`, PostgreSQL `18.7 (3190d2f)`. The direct endpoint
fingerprint (SHA-256 prefix, not a hostname or connection string) is
`8668acfd061a76d1`. The URL selected sslmode=require and the client's libpq
ssl_in_use was true. Server pg_stat_ssl reported ssl=false/version=null; that
server-side observation does not certify the internal network leg. The initial
inspection stopped at that server-side TLS check; a subsequent read-only check
confirmed active TLS on the actual client connection. No certificate hostname
verification beyond the configured require mode is claimed.

The local DATABASE_URL and DIRECT_DATABASE_URL have matching normalized endpoint
(ignoring the pooler suffix), database name and role, and both specify TLS. This
does **not** prove that the immutable deployed backend's concealed DATABASE_URL
matches either value, nor independently confirm the Neon project/branch identity.
No Vercel settings or secrets were fetched or changed in this follow-up.

### Exact schema findings

Catalog inspection found only the user schemas `public` and `neon_auth`.
The connected role has USAGE and CREATE on public. There are no relations,
columns, indexes or constraints in public. Catalog checks across all namespaces,
independent of information_schema privilege filtering, found no matches for any
ClinicalAI model table, alembic_version, or the known archive/intermediate names.

**Observed revision: none recorded; the `alembic_version` table itself is absent.**
This is not a verified historical revision of "base" and is not evidence that
tables were never dropped. The current state is compatible with an uninitialized
application schema.

All eleven model tables are missing:

```text
guest_workspaces              workspace_llm_configurations
patients                      medical_histories
medications                   allergies
symptoms                      medical_reports
ai_analyses                   users
report_storage_deletions
```

The immediate workspace blocker is missing `public.guest_workspaces` (not merely
a column). It has none of the required id, credential_hash, created_at, expires_at,
llm_rate_bucket or llm_rate_count columns. Fresh workspace initialization inserts
into this table; restoration selects from it. On this database either operation
cannot work. If the deployed backend uses this same target/schema, this explains
the earlier logged missing-schema 503 without involving storage or provider keys.

`workspace_llm_configurations` is also absent, including id, workspace_id, active,
base_url, provider, model, encrypted_api_key, session_hash and expires_at. Therefore
its PK on id, workspace FK, workspace/expiry indexes and unique partial
`uq_workspace_active_llm` index do not exist. The patient and storage-deletion
workspace ownership columns/FKs/indexes are absent with their parent tables.

None of these exist anywhere in the inspected catalogs:

```text
workspace_llm_configurations_legacy_20261120
workspace_llm_configurations_snapshot_20261127
workspace_llm_configurations_new
```

The only nine user tables belong to neon_auth: account, invitation, jwks, member,
organization, project_config, session, user, verification, with 20 indexes.
These are **object counts**, not row counts. No authentication records, patient
records, decrypted keys, credential ciphertext, or application table rows were
retrieved. This is not an empty whole database: preserve managed authentication
state and do not reset or recreate the database.

### Classification and safety of the amendment

The local graph remains a single chain:

```text
base -> 20260728_0001 -> 20260803_0001 -> 20261112_0001
     -> 20261112_0002 -> 20261120_0001 -> 20261127_0001
```

On the inspected state, the candidate is a **full-chain installation from base**.
It is neither a populated legacy-only upgrade nor a database needing only the
new snapshot revision. There is no claimed Alembic revision contradicted by the
actual schema, so inspection does not establish revision/schema drift. If prior
ClinicalAI data is expected, absence of all objects is instead a stop condition:
confirm the deployed Neon branch and investigate deletion/restore history before
installing anything. Schema inspection alone cannot resolve that history.

The amended 20261120_0001 is structurally applicable after preceding migrations:
20261112_0002 would create the legacy credential table, then the amendment would
retain that original PostgreSQL table under its archive name and construct the
new live table. With all application writers gated, it would be empty. The
20261127_0001 snapshot would also be empty. This preserves objects created during
the upgrade; it recovers **no previously dropped original table or credentials**.
No archive-name/index/constraint collisions were found in the current public
schema. Recheck immediately before a future cutover.

This is conditional structural suitability, not production approval or a verified
production migration. Prior local PostgreSQL tests used version 17; production is
18.7. Rehearse this exact full chain and restore on a compatible isolated target
before production changes. Verify grants, managed neon_auth preservation and the
exact release's behavior; retain the existing encryption/signing secrets.

### Exact next repair sequence — prepared only, NOT EXECUTED

1. **Resolve identity/history first.** Through authorized deployment/Neon access,
   privately compare the deployed runtime URL, direct endpoint, Neon project and
   branch, database, role and effective search_path. Confirm whether historical
   ClinicalAI data should exist. If it should, investigate wrong branch or lost
   schema and choose a separately reviewed recovery instead of installing over
   the discrepancy. Do not infer identity solely from the common name neondb.

2. **Prepare recovery and release.** Inventory all old production/preview aliases
   and background writers. Prepare an isolated restore target compatible with
   PostgreSQL 18 and an approved secure backup destination. Verify a reviewed
   release containing the amendment, successor and readiness update; do not push
   this uncommitted checkout or point a preview at production as a test. Keep the
   real encryption/signing secrets in the trusted runtime. Establish a migration
   identity separate from any old runtime identity if database login fencing is
   needed; this inspected connection uses neondb_owner, so do not disable that
   role while relying on it as the migration connection.

3. **After separate write/release authorization, close maintenance and drain.**
   Gate every old backend alias/API, stop scheduled jobs, drain requests, and
   prove old versions cannot write during or after migration. Use the reviewed
   writer-role fence described above when appropriate. Do not rely on a frontend
   page, promotion, or ordinary alias switch as the fence. Keep public traffic
   closed through backup, migration, deployment and smoke verification.

4. **At the quiescent point, back up and prove restoration.** Configure secure
   libpq services (including TLS) outside Git. With PostgreSQL 18-compatible tools:

   ```text
   psql --dbname=service=clinicalai-production-direct --file=scripts/inspect_database.sql
   pg_dump --dbname=service=clinicalai-production-direct --format=custom --file=<secure-backup-path>
   pg_restore --list <secure-backup-path>
   pg_restore --dbname=service=clinicalai-restore-check --exit-on-error --single-transaction --no-owner --no-privileges <secure-backup-path>
   psql --dbname=service=clinicalai-restore-check --file=scripts/inspect_database.sql
   ```

   Confirm the restore target is separate and empty before restore. Record backup
   integrity hash, old release/revision, counts, schema and grants securely.
   The dump/restore must preserve managed neon_auth state too. If managed-schema
   permissions or restore restrictions prevent that, stop and obtain a verified
   provider-supported backup/PITR/restore workflow; do not silently exclude it.
   Rehearse the migration and compatible release on the isolated restored state.
   A dump listing is not restore verification. Application data/key validation
   requires separate authorization beyond this metadata-only inspection.

5. **Reconfirm the unchanged target, then migrate once under maintenance.** Set
   only the migration process's direct TLS target through secure environment
   loading. Pin the inspected public schema and reviewed target revision:

   ```powershell
   # FUTURE AUTHORIZED MIGRATION PROCESS ONLY; not run during inspection.
   $env:PGOPTIONS = '-c search_path=public -c lock_timeout=5s -c statement_timeout=120s'
   python -m alembic -c backend/alembic.ini -x database=direct -x allow_remote=true current
   python -m alembic -c backend/alembic.ini -x database=direct -x allow_remote=true upgrade 20261127_0001
   python -m alembic -c backend/alembic.ini -x database=direct -x allow_remote=true current
   psql --dbname=service=clinicalai-production-direct --file=scripts/inspect_database.sql
   ```

   Expected starting state is no version table and no public application tables;
   any changed state requires fresh review. Expected final revision is
   20261127_0001 with all eleven live model tables, both empty archives, and the
   required indexes/FKs/constraints. Verify metadata and necessary aggregate
   counts, and verify neon_auth schema/state against the restored backup. Do not
   use create_all, stamp, manual table drops or resets. On error keep maintenance
   closed and inspect rollback state rather than retrying blindly.

6. **Release the matching code before reopening traffic.** The previously
   deployed source expects readiness at 20261120_0001; the proposed source expects
   20261127_0001. Deploy/promote only the reviewed matching release with retained
   secrets and the correct runtime target while old writers remain blocked.
   Execute the smoke commands in the earlier procedure under the gate: health,
   readiness database=true, 204 guest creation/restoration with stable secure
   cookie, configuration reads, session/isolation checks and post-cold-start logs.
   Record storage readiness separately if overall readiness still reports 503;
   schema repair does not fix unrelated missing S3 configuration. Reopen traffic
   only after the agreed acceptance checks pass. No paid provider calls required.

7. **Recovery:** if migration or release verification fails, retain the writer
   fence. Inspect revision/schema and choose a reviewed forward fix or restore
   the verified pre-cutover state to a separate database with matching release,
   secrets and grants. Because the observed pre-cutover public schema cannot serve
   workspaces, restoring it alone would restore the outage; keep maintenance up
   until a compatible repaired release/schema passes verification. Never roll
   back only the code against the new schema. After reopening, reconcile any new
   writes before restoring an earlier backup.

No production writes, migrations, backup extraction, deployment actions, Vercel
changes, commits or pushes occurred. All production transactions in this inspection
were read-only and rolled back. Only this local report was updated; the existing
uncommitted implementation changes were preserved.

## Deployment identity and PostgreSQL 18 rehearsal — 27 November 2026

### Deployment/integration identity: still not fully confirmed

Read-only Vercel metadata confirms the production alias resolves to
`dpl_EKAkMeRcu5krX92KbcyFYBs8v1j5`, commit
`582e7c596944aad2b30d231a8d08df12ac5eb730`, created 22 November 2026
(19:32 Asia/Karachi). The project is `prj_5tTXuMBzPzlcaya4NYYrPhO9og27`,
team `team_WtrStJVeH7mt5V5DzA27Yfhh` (ar-e7f9).

The DATABASE_URL environment metadata references store
`store_lvjRUdKxUZXAATVm` and integration installation
`icfg_puJPGejiNR4CqyGOHTbxjkP0`. The store identifies its external Neon project
resource as **`summer-union-67261810`**, region iad1, with auth enabled. Its project
connection lists the ClinicalAI project and both production/preview environments.
DATABASE_URL, DATABASE_URL_UNPOOLED, PGHOST, PGHOST_UNPOOLED and NEON_PROJECT_ID
remain sensitive. Store secret metadata lists names and lengths, not values;
deployment metadata exposes no resolved connection URL or branch ID.

This proves the Vercel project-to-Neon-resource association, not the exact
endpoint/branch/database used by the deployed backend. The accessible tools expose
no authenticated Neon branch/endpoint inventory or restore history, and no
NEON_API_KEY is available in the process or local environment file. Integration
capabilities advertising MCP support do not themselves supply a callable Neon
metadata session. No new integration, grant, or remote resource was created.

**Compare these exact non-secret fields privately in Neon and Vercel before any
production installation:**

| Field | Expected / evidence |
|---|---|
| Vercel project and deployment | clinicalai / dpl_EKAkMeRcu5krX92KbcyFYBs8v1j5 |
| Linked Neon project resource | summer-union-67261810, from Vercel store metadata |
| Inspected direct hostname | ep-ancient-wind-bboumvn1.c-15.us-east-1.aws.neon.tech |
| Endpoint ID | ep-ancient-wind-bboumvn1 |
| Corresponding pooled hostname | ep-ancient-wind-bboumvn1-pooler.c-15.us-east-1.aws.neon.tech |
| Database / port | neondb / 5432 |
| Region | AWS us-east-1; linked store reports iad1 |
| Effective SQL schema | public; observed search_path was `"$user", public` |
| Branch ID/name | **Unknown**, not encoded by the endpoint hostname; obtain from Neon |

In Neon project summer-union-67261810, locate compute endpoint
ep-ancient-wind-bboumvn1 and record its exact branch ID/name, parent branch, creation
time, database neondb and available restore/history metadata. Verify this endpoint
actually belongs to that project; that link has not been proved by the SQL URL.
In Vercel inspect the **deployed backend's** DATABASE_URL hostname and database
path, not only today's project settings. The hostname must match the direct or
corresponding pooled value above, and the database path must be neondb. Compare
the integration's production branch mapping with Neon's endpoint-to-branch mapping.
Do not share or screenshot the username/password or complete connection string.
If Vercel cannot display the deployment-time identity, use an already-authorized
runtime inspection facility that emits only these fields, or retain the blocker;
do not deploy diagnostic code just to discover the target.

### Available history and uncertainty

The deployment listing returned ten deployments, all production/main, with no
additional page. The project event listing returned 65 events spanning project
creation on 12 November through the latest returned event on 27 November. It
records DATABASE_URL and the other Neon variables being added on 12 November
2026 at 11:50 Asia/Karachi. Their current created/updated timestamps match that
addition. No database-variable edit/removal was present in the returned events;
environment-edit events concern STORAGE_PROVIDER, DEBUG, ENVIRONMENT and
FRONTEND_URL instead. This is absence of evidence within the available history,
not proof that no branch restore/reassignment ever occurred at Neon.

The first listed deployment predates the Neon variable addition by roughly four
minutes. That alone does not establish a functioning alternative database. Local
Git contains main/origin-main history, and historical database settings retain a
SQLite development default with no hardcoded Neon endpoint. The existing
`docs/authentication-fix.md` explicitly documents an earlier **local SQLite**
database at revision 20260803_0001. Its records were not reopened or retrieved.
That is evidence of previous local storage, not evidence of production data in a
different Neon branch. No accessible metadata establishes production data loss
or identifies an older production database. Resolve expected historical data
with the operator and inspect Neon branch/restore history before installation.

### Complete upgrade-chain review

Reviewed the upgrade path, not downgrade handlers:

| Revision | Effect on the inspected fresh application-schema state |
|---|---|
| 20260728_0001 | Creates seven public clinical tables, their indexes, PKs/FKs/checks |
| 20260803_0001 | Creates public.users; this is distinct from neon_auth.user |
| 20261112_0001 | Updates the public report file-type check and adds deletion tracking/unique filename index |
| 20261112_0002 | Creates public workspace/configuration tables and ownership links |
| 20261120_0001 (amended) | Retains the newly created legacy credential table, installs multi-configuration schema |
| 20261127_0001 | Creates the current-state credential snapshot; empty when writers remain fenced |

With search_path pinned to public, none of these upgrade functions creates,
resets, drops or alters a schema, references neon_auth, or changes its objects.
The PostgreSQL upgrade path does not drop credential tables. Its constraint/index
replacements concern newly created public application tables only. Historical
downgrade code includes table drops but is never called by this installation.
Do not change search_path to neon_auth: migrations use unqualified application
names and require the confirmed public scope. The archive does not reconstruct
any previously deleted original table or historical data.

### Local PostgreSQL 18 test design

Added `tests/backend/test_postgres18_installation.py`. It requires PostgreSQL 18
and the existing fixture enforces a localhost-only test URL and creates a UUID-named
disposable database. Production .env and remote access flags are never supplied.

The new test creates nine **synthetic representative** neon_auth tables with the
same names as those observed, 20 indexes, synthetic sentinel rows, foreign keys,
checks, unique constraints, an RLS policy, a trigger/function and a sequence.
This is not a copy of Neon's private schema or any authentication records. A
separate non-superuser role can create objects in public but has only USAGE on
neon_auth, with no table SELECT or write/ownership privileges there.

It executes the pinned real Alembic chain through 20261127_0001 from empty public
schema, without create_all/stamp. It compares auth object OIDs, definitions,
ownership, grants, row values, RLS, triggers and sequence state before and after
the migration and application smoke checks. It verifies all eleven application
tables against model column names/types/nullability/lengths, PKs and FKs, checks
the active unique partial index and expiry/workspace indexes, and tests rejection
of duplicate active configurations and orphan workspace references. Both retained
credential tables must exist and initially be empty.

In a fresh local production-mode application process using synthetic secrets,
it checks health and readiness 200, database ready, 204 guest creation/restoration
with unchanged secure cookie, exactly one workspace, provider metadata and LLM
configuration reads 200. S3 values are synthetic configuration only; readiness
does not test bucket access, and no storage/provider network calls are performed.

### Actual PostgreSQL 18 results and reproducibility

The standard postgres:18 image finished downloading; the fallback Alpine download
was stopped and was not used. The tested image digest was
`sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328`.
The server reported **PostgreSQL 18.7 (Debian 18.7-1.pgdg13+5)**, matching the
production major/minor observed earlier. Python in the cached test image was
3.12.16. The test database used synthetic TLS with sslmode=require, had no
published host ports and used Docker `--network none`; the test runner shared
only its network namespace. External network access was unavailable. Only source
directories/pyproject were mounted read-only; the production .env was not mounted.

- Focused pinned-installation rehearsal: **1 passed**, 1 deprecation warning,
  6.57 seconds.
- Full backend suite on PostgreSQL 18.7 and disposable SQLite: **106 passed,
  0 failed, 0 skipped**, 27 FastAPI/Starlette/Alembic deprecation warnings,
  40.26 seconds.
- All synthetic auth data, schema/table identities, ownership/grants, constraints,
  policies, trigger/function and sequence state were unchanged.
- All model tables/columns/PKs/FKs and the tested unique/check constraints passed;
  the partial active index rejected duplicates and the workspace FK rejected an
  orphan. Both recovery tables were initially empty as expected.
- Local application health/readiness were 200 with database ready; creation and
  restoration were 204 with the same secure cookie and one persisted workspace;
  both LLM configuration reads and provider metadata were 200.
- `git diff --check` passed and local `alembic heads` returned only 20261127_0001.
  No frontend changes or frontend tests. Test container and anonymous database
  volume were removed after the run; downloaded image cache was retained.

Local setup used the following commands (only synthetic/local targets):

```powershell
docker run --detach --name clinicalai-pg18-rehearsal-20261127 --network none `
  --env POSTGRES_HOST_AUTH_METHOD=trust --env POSTGRES_DB=clinicalai_test postgres:18
docker exec --user postgres clinicalai-pg18-rehearsal-20261127 sh -c 'openssl req -new -x509 -nodes -days 1 -subj /CN=localhost -keyout "$PGDATA/server.key" -out "$PGDATA/server.crt" >/dev/null 2>&1 && chmod 600 "$PGDATA/server.key" && printf "\nssl=on\n" >> "$PGDATA/postgresql.conf"'
docker restart clinicalai-pg18-rehearsal-20261127
# Wait for pg_isready to pass before testing.
docker exec clinicalai-pg18-rehearsal-20261127 pg_isready -U postgres
docker run --rm --name clinicalai-pg18-tests-20261127 `
  --network container:clinicalai-pg18-rehearsal-20261127 --entrypoint python --workdir /workspace `
  --mount type=bind,source=D:/ClinicalAI/backend,target=/workspace/backend,readonly `
  --mount type=bind,source=D:/ClinicalAI/tests,target=/workspace/tests,readonly `
  --mount type=bind,source=D:/ClinicalAI/scripts,target=/workspace/scripts,readonly `
  --mount type=bind,source=D:/ClinicalAI/pyproject.toml,target=/workspace/pyproject.toml,readonly `
  --env DATABASE_URL=sqlite:////tmp/clinicalai-runtime-tests.db --env DIRECT_DATABASE_URL= `
  --env ENVIRONMENT=development --env VERCEL=0 `
  --env TEST_POSTGRES_ADMIN_URL=postgresql://postgres@127.0.0.1:5432/postgres?sslmode=require `
  --env TEST_POSTGRES_URL=postgresql://postgres@127.0.0.1:5432/clinicalai_test?sslmode=require `
  clinicalai-vercel-check-29442ba8e529-backend `
  -m pytest tests/backend -o addopts= -p no:cacheprovider -q
docker rm --force --volumes clinicalai-pg18-rehearsal-20261127
```

The focused run used the identical test command with
`tests/backend/test_postgres18_installation.py` instead of `tests/backend`.
For repeat full-suite runs, recreate this disposable container/database; the
existing lifecycle test requires its supplied database to be empty.

### Remaining prerequisites before any production installation

1. Prove deployed runtime endpoint/branch/database identity using the comparison
   fields above. A matching project/resource name or local URL is insufficient.
2. Resolve whether historical clinical data is expected, including any intended
   migration from the old local SQLite database. Obtain Neon branch ancestry and
   restore/history information; do not treat unavailable history as proof of loss
   or absence. Do not retrieve records for this metadata-only decision.
3. Obtain an approved secure backup destination and separate restore target;
   successfully back up and restore the **actual** database including managed
   neon_auth state. The synthetic preservation test is not a real backup/restore
   verification and cannot validate Neon's proprietary managed components.
4. Review the local historical migration amendment, successor and exact release;
   confirm public search_path, migration DDL permissions, runtime grants and
   access controls/retention for archives. Have a trusted runtime with the existing
   Vercel-only encryption/signing secrets for future deployed validation. No key
   replacements or rotations are needed.
5. Prepare a verifiable maintenance gate for every old API alias, preview sharing
   credentials, and background writer, with a continuing fence after release.
   Recheck the current schema immediately before installation. Apply the pinned
   full chain only under separate authorization, then release the matching code
   while traffic remains gated, run deployed smoke checks, and reopen only after
   acceptance. Resolve independent storage readiness before an overall-ready
   claim. Keep the verified restore/forward-repair procedure ready throughout.

This follow-up made only local test/report additions. Existing uncommitted changes
were retained. No production SQL connection, migration, record retrieval, Vercel
setting/secret change, commit, push or deployment occurred. Production is **not
reported repaired** by these local results.

## Confirmed target and verified backup — 1 December 2026

### Confirmed direct target; deployed runtime identity still blocked

The user confirmed these Neon details, without claiming that historical
application data never existed:

| Field | Confirmed value |
|---|---|
| Project display name / resource ID | clinicalai / summer-union-67261810 |
| Branch name | main (user-confirmed; immutable branch ID remains unavailable) |
| Endpoint ID | ep-ancient-wind-bboumvn1 |
| Direct hostname | ep-ancient-wind-bboumvn1.c-15.us-east-1.aws.neon.tech |
| Corresponding pooled hostname | ep-ancient-wind-bboumvn1-pooler.c-15.us-east-1.aws.neon.tech |
| Database / schema | neondb / public |

The repository-root `.env` remains Git-ignored and untracked. Its real
DIRECT_DATABASE_URL matches the direct hostname and neondb, is not a pooler URL,
and specifies sslmode=require. No connection string or secret was printed or
written into a command line. Branch/project identifiers are not encoded in that
URL; their association is user-confirmed. A TLS read-only SQL connection confirmed
neondb/public, search_path `"$user", public`, and PostgreSQL 18.7 (3190d2f).
Public still contains **no application tables or alembic_version**. There is no
observed applied application revision; this is a full-chain installation, not
just applying the final successor. All nine previously recorded neon_auth tables
remain present. These observations say nothing about previously stored data,
other branches, deleted objects or older backups.

Fresh read-only Vercel metadata now maps clinicalai-kappa.vercel.app to
**dpl_EDHcpVthB5Cvzy24k5DiN5XEMoaz**, URL
clinicalai-6mjc26d12-ar-e7f9.vercel.app, production/READY, commit
**d5c74e6a85754d9d3ee2743f33e8dbffc22f2571**. This was already deployed when this
task began; no deployment was performed here. Local HEAD is that same commit and
the starting working tree was clean. This commit includes the previously tested
migration changes and readiness expectation of 20261127_0001. This supersedes
the prior report's assumption that the current deployed source expects 20261120.
Platform READY is build/deployment status, not database/application readiness.

The integration-managed DATABASE_URL metadata still references store
store_lvjRUdKxUZXAATVm and installation icfg_puJPGejiNR4CqyGOHTbxjkP0, with
production and preview targets. The store's externalResourceId is
summer-union-67261810. Thus **the project association matches**. However,
DATABASE_URL remains sensitive and `decrypted: false`; available deployment/store
metadata does not expose its resolved hostname, database path, search_path or
branch mapping. **Exact deployed database identity remains unconfirmed.**

The specific missing evidence is the deployed backend's connection hostname and
database, plus the integration's production-branch mapping. Privately compare
those against the table above: direct or corresponding pooled hostname,
neondb, public, branch main in summer-union-67261810. Inspect the deployed
environment, not only a current editable project setting. Obtain the immutable
branch ID from Neon if possible. An authorized existing runtime diagnostic may
emit only these non-secret identity fields; no diagnostic deployment was made.
Do not replace an integration-managed URL to force a match. Vercel settings and
existing encryption/signing secrets were left untouched.

Historical data remains **unknown**, as explicitly confirmed by the user. The
previously inspected integration/event history did not establish another
production database. Available access still lacks Neon branch ancestry,
restore-point/PITR history and deleted-branch history. Review that metadata with
the operator before treating this as the intended new application installation;
an empty current public schema neither proves previous absence nor proves loss.
Neither this backup nor a future archive can recover data missing before capture.

### Actual encrypted backup and isolated restore verification

An actual full-database logical backup was captured from the confirmed direct
endpoint on **1 December 2026 at 12:09:02 UTC / 17:09:02 Asia/Karachi**. It includes
neon_auth; no schema/table exclusions were used. This is a consistent inspection
snapshot, **not a final maintenance-cutover backup**: no production writer gate
or managed-auth service change was made. Refresh and reverify at cutover.

The backup preflight confirmed SELECT on all nine auth tables and BYPASSRLS on
the backup connection role, without querying password catalogs. Production
connections enforced TLS, default_transaction_read_only=on and an explicit
REPEATABLE READ READ ONLY transaction. The exported snapshot was shared with
pg_dump and the aggregate verification queries. Dump connections also enforced
read-only transactions, statement_timeout=120s, lock_timeout=10s and a 10-second
connection timeout. The snapshot-holder idle timeout was 600 seconds. The
transaction was rolled back and connections closed after capture.

Secure backup directory, **outside the repository**:

```text
C:\Users\J A\AppData\Local\ClinicalAI\secure-backups\20261201-inspection-120910
```

The parent directory disables inherited access and grants access only to the
current Windows user and SYSTEM. Child file ACLs were checked. The custom-format
dump was encrypted as it streamed from pg_dump; plaintext was not saved to disk
or printed. The 21,850-byte dump produced `database.pgdump.aesgcm` (21,885 bytes),
using AES-256-GCM with a random key. `recovery-key.dpapi` protects that key with
Windows user-scoped DPAPI. Connection fields passed through a private stdin pipe,
not command arguments, Docker configuration, files or logs.

Encrypted archive SHA-256:
`b28d2f4d09a50eea58f6390c8cd6e3c91c99895ab770c75791777cd92ddb1446`.

The directory also contains manifest.json (identity, aggregate fingerprints,
password-free role definitions/memberships and checksums), verification.json,
toc-summary.json, relation-catalog-comparison.json and recover.py. The manifest
and comparison files contain metadata/digests only, not record fields. Keep the
entire directory protected; never add it to Git or attach its contents to logs.

**Actual restore results:**

- PostgreSQL client and isolated restore server: **18.7**, the same pinned image
  digest used in the completed rehearsal. Both attempts restored the actual dump
  successfully with `--exit-on-error --single-transaction`; ownership and ACLs
  were retained, without `--no-owner` or `--no-privileges`.
- Destination: separate Docker container, `--network none`, no published ports,
  PostgreSQL data on a 512 MiB tmpfs. Owner/grantee role names were precreated as
  NOLOGIN; production role passwords were neither exported nor recreated.
- **All nine table row-count/content fingerprints match** the exported source
  snapshot. No patient/authentication rows, decrypted keys or credential bytes
  were displayed. AES-GCM authentication and both archive/plain-dump SHA-256
  checks passed. Aggregate row fingerprints use ordered per-row JSON MD5 values;
  the whole archive additionally has cryptographic SHA-256 integrity checks.
- **All nine catalog categories match**: schemas, relations/ownership/grants/RLS,
  columns/defaults, constraints, indexes, policies, functions, triggers and
  extensions. The first comparison flagged relation ACL text because PostgreSQL
  reordered two equivalent grant entries on every auth table. A second
  catalog-only source read proved that source metadata still matched the original
  snapshot. Comparing ACL entries without order resolved that discrepancy; no
  missing privilege, ownership change or data discrepancy was found.
- The first comparison failure is retained in failure.json as an audit record;
  the final verification.json records `verified: true`, no mismatches, nine
  tables and nine metadata categories. Both temporary restore containers and
  their volumes were removed, and no backup-client container remains.

Actual commands used (private helpers are Git-ignored, no secrets in source):

```powershell
.venv/Scripts/python.exe -m py_compile backend/data/backup-verify-20261201.py
.venv/Scripts/python.exe backend/data/backup-verify-20261201.py
# Dump/restore succeeded; first comparator exited 1 for ACL entry ordering.
.venv/Scripts/python.exe backend/data/verify-existing-backup-20261201.py
# Re-restored the SAME archive; final comparison passed, exit 0.
$backupDir = Join-Path $env:LOCALAPPDATA 'ClinicalAI\secure-backups\20261201-inspection-120910'
.venv/Scripts/python.exe (Join-Path $backupDir 'recover.py')
# Standalone key recovery, AES-GCM and both checksum checks passed, exit 0.
```

**Recovery limits:** preserve this Windows profile and its DPAPI recovery material
as well as both encrypted files. Copying these files to an unrelated account or
machine alone is insufficient. Independently protected off-device key/archive
escrow or a verified provider recovery path remains a prerequisite for resilience
to loss of this workstation. The local restore verifies database objects/data,
not Neon's hosted authentication service, external secrets, database-global
settings, login credentials, S3 report objects or provider PITR. Password-free role
metadata is retained for operator review; production role attributes/memberships
must be provisioned through the approved managed recovery process. No production
LLM decryption was tested, and no original credential table exists in this source
snapshot. Existing Vercel keys remain necessary if historical credentials are
later located.

`recover.py` defaults to decrypt-and-check only and never connects to a remote
database. For a future **local-only** recovery rehearsal, create an empty network-
isolated PostgreSQL 18.7 container with the tmpfs settings above, wait for readiness,
then pass `--restore-container <that-container-name>`. The utility checks isolation,
requires neondb not to exist, recreates owner/grantee names as NOLOGIN, and streams
the decrypted dump directly to pg_restore. Compare metadata/fingerprints before
acceptance and remove that disposable container afterward. Do not use this local
helper to reconfigure or overwrite the hosted managed authentication service.

### Exact remaining installation and release sequence — NOT EXECUTED

1. **Resolve identity and history first.** Obtain the deployed runtime identity
   comparison and Neon branch/history evidence above. If another intended target
   or historical dataset is found, stop this fresh-install plan and review a
   separate recovery/data-migration procedure. Do not switch URLs or stamp a
   revision to bypass uncertainty.
2. **Pin the compatible release before any schema change.** Reconfirm the current
   alias/deployment/commit is dpl_EDHcpVthB5Cvzy24k5DiN5XEMoaz / d5c74e6..., with
   the tested chain and 20261127_0001 readiness code. The compatible source is
   already deployed according to metadata; this task did not deploy it. If it
   remains the intended release and runtime identity/configuration is confirmed,
   a redundant deployment is unnecessary. If any code/environment correction is
   needed, prepare and authorize that matching release **before migration**;
   the present no-push/no-deploy restriction must first be lifted explicitly.
   Keep existing LLM_ENCRYPTION_KEY and WORKSPACE_SIGNING_SECRET unchanged.
3. **Authorize and establish maintenance for every writer.** Gate backend API
   access on production, immutable deployment URLs, old aliases and previews
   sharing credentials; stop/drain jobs and in-flight requests. A frontend page
   alone is insufficient. Use verified platform controls and keep old releases
   fenced after reopening. Do not disable a shared database role used by the
   migration/managed auth/current release. No role/secret rotation is part of
   this plan. If a lasting fence cannot be demonstrated, do not migrate.
4. **Capture the final recoverable cutover state.** Under the authorized gate,
   rerun read-only identity/schema/revision checks. Confirm empty public/no
   alembic_version still holds; changed state requires fresh review. Repeat the
   encrypted whole-database snapshot and isolated restore procedure above,
   retaining neon_auth, ownership and grants. Use a shared exported snapshot for
   dump/aggregate comparison if managed auth continues writing. Verify independent
   key/archive recovery and the managed-auth provider recovery path. Record the
   exact release, schema/grants, secure secret references, backup hashes and
   separate report-storage recovery arrangements. Do not overwrite the inspection
   backup or use `--clean`, schema resets, table drops or an auth-excluding dump.
5. **Only after new migration authorization, execute the pinned chain once.**
   Use the reviewed checkout and a trusted process with the confirmed direct TLS
   URL securely loaded; never put it in argv/logs. The root ignored .env is loaded
   equally from root or backend. A process DIRECT_DATABASE_URL overrides the file,
   so verify its non-secret identity too. Alembic needs no LLM/signing/storage key.
   Use a separately configured secure libpq service for psql inspection; its
   target must be independently checked against the direct connection.

   ```powershell
   # FUTURE AUTHORIZED MAINTENANCE ONLY — NONE OF THESE COMMANDS RAN HERE.
   # Start a fresh, dedicated process; keep these settings scoped to it.
   $env:PGOPTIONS = '-c search_path=public -c lock_timeout=5s -c statement_timeout=120s'
   psql --dbname=service=clinicalai-production-direct --file=scripts/inspect_database.sql
   if ($LASTEXITCODE -ne 0) { throw 'Inspection failed; keep maintenance closed.' }
   python -m alembic -c backend/alembic.ini -x database=direct -x allow_remote=true current
   if ($LASTEXITCODE -ne 0) { throw 'Revision check failed; keep maintenance closed.' }
   python -m alembic -c backend/alembic.ini -x database=direct -x allow_remote=true upgrade 20261127_0001
   if ($LASTEXITCODE -ne 0) { throw 'Migration failed; inspect rollback state before any retry.' }
   python -m alembic -c backend/alembic.ini -x database=direct -x allow_remote=true current
   if ($LASTEXITCODE -ne 0) { throw 'Final revision check failed; keep maintenance closed.' }
   psql --dbname=service=clinicalai-production-direct --file=scripts/inspect_database.sql
   if ($LASTEXITCODE -ne 0) { throw 'Final schema inspection failed; keep maintenance closed.' }
   # From backend, use -c alembic.ini instead; expected final revision 20261127_0001.
   ```

   The full chain is base -> 20260728_0001 -> 20260803_0001 -> 20261112_0001 ->
   20261112_0002 -> 20261120_0001 (reviewed preservation amendment) ->
   20261127_0001. It was tested on fresh public alongside separate synthetic
   neon_auth. With public pinned, it does not reset schemas or alter managed-auth
   objects. Expected result: eleven live model tables, alembic_version and two
   initially empty credential archives, plus reviewed indexes/PKs/FKs/checks.
   The amendment preserves the just-created legacy table on this fresh state;
   no historical credentials are recovered by it. Do not execute only the final
   revision, use create_all/stamp, or assume the revision proves schema correctness.
6. **Verify schema and the matched release under the gate.** Compare actual model
   columns/constraints/indexes and neon_auth metadata with the cutover baseline;
   compare snapshot-consistent aggregate data where applicable. Restrict archive
   access. Confirm the matching deployment is the only usable writer and retains
   its original runtime secrets. If a new release was separately authorized,
   promote it only while still gated; never reopen with an old incompatible
   release or rely on a code-only rollback. Run the earlier protected-cookie smoke
   commands: health, database readiness, 204 guest creation/restoration with a
   stable cookie, 200 configuration reads/provider metadata, session/isolation
   checks and cold-start logs. Record storage readiness separately. These deployed
   write checks remain future actions, not part of this backup task.
7. **Recover without destroying the source.** On migration/verification failure,
   keep all writers fenced, inspect the rolled-back revision/schema and choose a
   reviewed forward fix or restore into a separate target through the approved
   Neon/auth-aware recovery path. Preserve the original database and both backups.
   Validate managed auth, ownership/grants, retained keys, application and storage
   before any later authorized routing change. Restoring today's empty public
   state alone restores the workspace outage. After reopening, reconcile new
   writes before any earlier-state recovery; never blindly downgrade or roll back
   only code against the multi-configuration schema.

The completed **106-test PostgreSQL 18.7/backend rehearsal was not rerun**:
application/migration/frontend code did not change in this task. Only this tracked
report and ignored local operational helpers were added/updated. Backup/restore,
recovery-key and checksum verification are new operational results, not a claim
that production endpoints work. `git diff --check` passed; the only tracked
working-tree change is this report. No production data/schema writes or migrations,
Vercel settings/secret changes, commits, pushes or deployments occurred.
Production is **not claimed repaired**; runtime identity and the gated authorized
installation/verification remain outstanding.

## Runtime identity diagnostic prepared — 3 December 2026

### Available evidence and the specific remaining blocker

Continued from the 1 December report, preserving its uncommitted changes. Local
HEAD remains d5c74e6a85754d9d3ee2743f33e8dbffc22f2571. No secret/environment
download, repeated decryption request, repeated store-secret lookup or database
connection was made. The previous project/store association remains evidence of
the linked resource, not the actual deployed connection target.

Read-only Vercel runtime-log inspection for the last-observed deployment
dpl_EDHcpVthB5Cvzy24k5DiN5XEMoaz found no records in the available 50-minute window
(03:56–04:46 UTC / 08:56–09:46 Asia/Karachi on 3 December). An initial seven-day
query was rejected because this account's Hobby runtime-log retention is one
hour; that rejection is not evidence of no historical logs. No request was sent
to production to generate new activity. Source review confirms the existing
startup/error logs do not emit hostname, database or effective schema identity.

The available integration-configuration listing exposes installation
icfg_puJPGejiNR4CqyGOHTbxjkP0, integration ID, capabilities/scopes and billing
metadata, but no resource endpoint, branch mapping or database name. It supplies
no additional proof of the runtime target. Previously concealed DATABASE_URL
lookups were not repeated. **Deployed database identity remains unconfirmed**;
the missing evidence is a connection-derived identity from that backend's actual
runtime, correlated with its deployment metadata and the user-confirmed Neon
endpoint/main branch.

### Minimal diagnostic-only release diff

Prepared `docs/patches/runtime-database-identity.patch`, based on the exact local
and last-observed deployed commit d5c74e6.... The release diff contains only:

- `backend/app/main.py`: one import and a two-line PostgreSQL lifespan hook.
- `backend/app/db/runtime_identity.py`: the standalone diagnostic (76 lines).

The patch excludes the operations report, tests, migration files, readiness route,
runtime settings, database engine configuration and Vercel configuration. It
passed `git apply --check` against a disposable copy of the pinned original
main.py, plus `git apply --check --reverse` against the working source. Nothing
was staged or committed. The focused tests are separately reviewable in
`tests/backend/test_runtime_identity.py`. Do not deploy the whole working tree
as a substitute for reviewing this precise release diff.

Behavior:

- After normal runtime settings validation, the PostgreSQL lifespan hook uses
  `session.engine`, hence the actual runtime DATABASE_URL, never DIRECT_DATABASE_URL.
  It obtains the selected hostname from psycopg connection info, not a rendered URL.
- Starts a READ ONLY transaction, sets local statement_timeout=3s and
  lock_timeout=1s, reads current_database(), current_schema() and search_path,
  checks transaction_read_only, then explicitly rolls back. Current/session role
  names are used only to suppress username-bearing output and are never logged.
  No application/authentication tables, Alembic revision or row data are read.
- Emits one INFO message with only hostname, database, schema, search_path and
  a validated 40-hex VERCEL_GIT_COMMIT_SHA when available. There is no guessed
  commit fallback, whole URL, username/password, query string or settings dump.
  Output is JSON-escaped and character/length constrained; known credential,
  signing/encryption and query-secret values are suppressed even if they occur
  in returned metadata. An unsafe/unavailable field is null, never inferred.
- Explicit hostaddr/service overrides suppress the hostname instead of falsely
  establishing a DNS target. Ordinary psycopg DNS resolution is supported.
- A failed connection/query/rollback emits only a fixed warning, with no exception
  text or traceback, and startup continues. The existing engine's 10-second
  connection timeout remains unchanged; this adds a bounded startup read, not a
  readiness gate. A failed diagnostic cannot confirm database identity.
- Attempts once per Python process, including repeated lifespan entries. Each
  serverless cold start/worker may emit its own line; globally exactly once would
  require persistent coordination, which this patch deliberately does not write.
  SQLite initialization is untouched. No public endpoint is introduced.

This diagnostic **can run against the current empty application schema**. It
depends only on PostgreSQL connection/catalog functions and does not require any
application migration, create_all, stamp or change to readiness. The pinned d5c74e6
baseline already contains the previously reviewed migration/readiness changes,
according to the last deployment metadata; this patch adds none of them and
executes no PostgreSQL migration. If backporting to a different deployed baseline,
review the two-file hook against that exact baseline first. Do not claim an
untested older release was verified. Existing production validation/keys must
still pass before the lifespan hook runs; the diagnostic does not bypass them.
Workspace creation remains unavailable until the separate schema repair.

### Focused local verification; no full rehearsal repeated

Tests ran with synthetic secrets on a separate PostgreSQL 18.7 container with
`--network none`, no published ports, RAM-backed PGDATA, synthetic TLS, and an
empty identity_test database. The test runner shared only that network namespace;
the real root .env was not mounted. Production URLs were not supplied. No database
migrations ran even on this disposable database.

- **16 diagnostic tests passed** (4.61 seconds in the final focused run): selected
  connection hostname, username/password/query/key redaction, malformed metadata
  and newline injection, missing commit/explicit hostaddr handling, once-per-process
  behavior, SQLite skip, and sanitized nonfatal connection/query/rollback failures.
- The real ASGI startup check passed in production mode against empty PostgreSQL:
  one diagnostic over two lifespan entries, exact hostname/database/public/search_path
  and synthetic commit, health/provider metadata 200, database readiness false,
  no diagnostic endpoint, and zero tables both before and after. Recorded SQL was
  limited to SELECT/SET/SHOW; the diagnostic transaction was read-only/rolled back.
- **Eight existing security-validation cases passed** in the initial focused run:
  seven insecure-production-settings cases and the sanitized missing-settings
  startup failure. Settings/security checks were not relaxed.
- Initial test attempts exposed disposable-container TLS setup loss after restart,
  a test assertion incompatible with the installed FastAPI route wrapper, and
  overly conservative suppression of psycopg's normally resolved host address.
  Reloading TLS without discarding tmpfs, inspecting OpenAPI route paths, and
  distinguishing explicit overrides from normal resolution resolved those issues.
  No failed test was skipped or assertion weakened to accept an unknown hostname.
- `git diff --check` and both release-patch applicability checks passed. No frontend
  changes/checks or repeat of the completed 106-test migration rehearsal. Test
  containers and the disposable database were removed afterward.

Exact focused test invocation (with the described isolated TLS container already
running; local synthetic URL only):

```powershell
docker run --rm --name clinicalai-identity-tests-20261203 `
  --network container:clinicalai-identity-pg-20261203 --entrypoint python --workdir /workspace `
  --mount type=bind,source=D:/ClinicalAI/backend,target=/workspace/backend,readonly `
  --mount type=bind,source=D:/ClinicalAI/tests,target=/workspace/tests,readonly `
  --mount type=bind,source=D:/ClinicalAI/pyproject.toml,target=/workspace/pyproject.toml,readonly `
  --env DATABASE_URL=sqlite:////tmp/clinicalai-identity-unit.db --env DIRECT_DATABASE_URL= `
  --env ENVIRONMENT=development --env VERCEL=0 --env PYTHONDONTWRITEBYTECODE=1 `
  --env TEST_IDENTITY_POSTGRES_URL=postgresql+psycopg://postgres@127.0.0.1:5432/identity_test?sslmode=require `
  clinicalai-vercel-check-29442ba8e529-backend `
  -m pytest tests/backend/test_runtime_identity.py -o addopts= -p no:cacheprovider -q
```

The initial focused command additionally selected
`tests/backend/test_vercel_deployment.py::test_rejects_insecure_production_settings`
and `tests/backend/test_vercel_deployment.py::test_hosted_startup_reports_missing_settings_without_values`.
Those eight cases passed; only the changed diagnostic tests were rerun afterward.

### Smallest next action and retained backup

Under the present no-deployment restriction, available evidence cannot establish
runtime identity. The next concrete action is **separate authorization to release
only the reviewed two-file diagnostic patch with the existing production
environment unchanged**, then capture its first backend startup log. No new
database, migration, key, integration URL override or public diagnostic endpoint
is needed. This release is not authorized or performed by preparing the diff.

After that authorization/release, one GET to `/api/v1/health` on the verified
deployment is sufficient to trigger startup if needed. Retrieve the log promptly
within the account's one-hour retention, scoped to the actual diagnostic deployment:

```text
get_runtime_logs(projectId="prj_5tTXuMBzPzlcaya4NYYrPhO9og27",
                 teamId="team_WtrStJVeH7mt5V5DzA27Yfhh",
                 deploymentId="<reviewed-diagnostic-deployment-id>",
                 since="10m", query="Database runtime identity")
```

The existing log configuration must permit INFO records. Compare the actual
hostname with ep-ancient-wind-bboumvn1.c-15.us-east-1.aws.neon.tech or its
corresponding `-pooler` hostname, database with neondb, schema with public and
search_path with the intended scope. Cross-check the commit against that release's
deployment metadata. Correlate the hostname to the user's Neon project/main branch;
the diagnostic itself does not invent a Neon immutable branch ID. A warning,
missing line, null field, mismatched commit or different target is not confirmation.
Remove the temporary hook/module in a later separately authorized release once
identity has been captured; do not retain it as an ongoing configuration endpoint.

The existing encrypted backup and recovery-key file are retained in the same
secure directory recorded on 1 December. Its encrypted archive SHA-256 was checked
and is unchanged. No backup contents were decrypted or restore suite repeated.
Its **Windows user-profile/DPAPI dependency and unverified hosted Neon authentication
recovery remain limitations**; this diagnostic does not address historical-data
uncertainty or replace the future maintenance-cutover backup.

All changes are local and uncommitted. No commit, push, deployment, Vercel
configuration/secret change, production database connection/write or migration
occurred in this task. Production is not claimed fixed.
