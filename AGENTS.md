# Securo

An open-source, self-hosted personal finance manager. This file is for contributors and their coding agents: the rules the code keeps and where each feature lives. Start with `README.md` and `CONTRIBUTING.md`.

## How to use this file

- **The reasons are in `docs/adr/`** (cited as ADR NNNN, listed in `docs/adr/README.md`). Before changing an area, read the ADRs cited in the rule or in the area's line below. Not cited? Search by topic: `grep -ril <topic> docs/adr/`. A change that alters or adds a decision comes with an ADR.
- **Where each feature lives** is in the index under "Where things live" and, in detail, in `docs/map/`. Open only the file of the area you are changing.
- **Long forms**: the MCP and number-check rules in full are in `docs/change-checks.md`.
- **Performance** has a short list below and the full rules in `docs/performance.md`: read it before touching a cache, the warm-up, an index, the worker or a screen's requests.
- **Pull requests** (text in Portuguese, template, README changelog, screenshots, labels, merge, deploy, backlog) are in `docs/pr-guide.md`: read it before opening, merging or recording one.

## Stack

FastAPI, SQLAlchemy (async), Alembic and Celery on Redis in `backend/`; React 19, TypeScript, Vite, Tailwind 4, TanStack Query and react-router in `frontend/`; PostgreSQL with the `vector` extension. Docker Compose runs everything: frontend on :3000, backend on :8000. For a host that runs one service, `deploy/single/Dockerfile` puts the API, the frontend, the worker and beat in one container (ADR 0093), its worker optionally run in windows every few hours by `backend/app/tasks/windowed_schedule.py` (ADR 0097, what ran when kept in Redis, ADR 0172); `render.yaml` deploys it on Render's free plan with the data in Supabase, step by step in `docs/deploy-render-supabase.md` (ADR 0095).

## Rules the code keeps

- **The workspace is the data boundary** (ADR 0002). Financial tables carry `workspace_id`; routes take `WorkspaceContext` from `current_workspace` or `current_writable_workspace`; services filter by `ctx.id`. Queries that read rows shared from other workspaces add `in_bound_workspace(...)`. New code never relies on `workspace_autostamp`. `tests/test_workspace_boundary_schema.py` fails on a table without `workspace_id` unless it is listed there with a reason.
- **Every mutating route has a write gate** (ADR 0003): it depends on `current_writable_workspace`, directly or through `require_module_write`, or sits in the test's `ALLOWLIST` with a reason. `tests/test_write_permission_coverage.py` fails otherwise. Roles are `owner`, `editor`, `viewer`, plus the virtual `manager`.
- **Optional means one switch, off by default, free when off** (ADR 0004): a setting in `backend/app/core/config.py`, no imports, routes, jobs or containers when off (Compose profiles for services), documented in `.env.example` and the README.
- **Feature areas are modules** (ADR 0005), listed in `module_service.py` and `frontend/src/lib/modules.ts`; their routes use `require_module` or `require_module_write`.
- **Logic lives in services** (ADR 0011). Routers parse, check access, call a service, return a schema. What counts as income or expense is defined once, in `backend/app/services/_query_filters.py`; what counts as done, posted rows and card purchases already made that are still pending, is `counts_as_done` there (ADR 0131).
- **Money is exact** (ADR 0008): `Numeric(15, 2)` and `Decimal`, never `float`. Every row keeps its `currency`; cross-currency sums use `amount_primary`, and balances use `amount_account` for a row in another currency than its account (ADR 0027).
- **"Today" comes from `app_today()`** (ADR 0009), never `date.today()`. Stored timestamps are UTC.
- **Migrations are one numbered line** (ADR 0010): next number after the head, `down_revision` the previous one; a merged migration is never edited. `tests/test_schema_matches_migrations_postgres.py` fails when the migrations and the models disagree; fix it with a migration, never by adding to `tests/schema_drift_baseline.txt`.
- **Every outbound call is gated, and there is no telemetry** (ADR 0016). A new external call needs a switch and a superseding ADR for the list.
- **Files go through `get_storage_provider()`** with keys that start with the workspace id (ADR 0019).
- **New routes are closed to access tokens** until mapped in `backend/app/core/access_token_scopes.py` (ADR 0012).
- **Every route has a decision for the public demo** (ADR 0101): open to it in `backend/app/core/demo_guard.py`, refused there by name, or in an area of `CLOSED_AREAS` in `tests/test_demo_route_coverage.py`, which fails otherwise. A new route in an area already open reaches the demo with no change; refuse it by name when it calls out, costs money or touches the whole instance. A feature whose screen would be empty in the demo gets its fictional rows in `backend/app/services/demo_service.py`.
- **Every interface change follows `docs/DESIGN.md`** (ADR 0075). Read the guide before editing frontend UI. Apply its rules to the screen and dialogs you touch: shared controls, dropdowns, hints, accessible labels, contrast in both themes, hover/disabled states and layout stability. Check them before calling the work done; record any changed convention in the guide in the same pull request.
- **An account shows the name the person gave it.** `Account.name` is the bank's and comes back on every sync; what the person sees (labels, reports, search, sorting, exports) is `Account.shown_name`, or `account_shown_name()` from `app/models/account.py` in a query, and `getAccountName` in the frontend. An empty `display_name` counts as none. `tests/test_account_shown_name.py` fails on a new `Account.name` in `app/` unless the line is listed there with a reason.
- **Every user-facing string is translated.** Add each key to `frontend/src/locales/en.json` and every other locale file; `src/locales/i18n.test.ts` fails on a missing or extra key or a placeholder mismatch.
- **The MCP server keeps up with the app** (`backend/mcp_server/`): a change that alters what the assistant can know or do (a new or changed table, column, route, response field, screen, report, setting, import source, rule, notification or write the person can do) updates the MCP tools in the same pull request, with a test in `backend/tests/test_mcp_*.py`, or says in the PR why not. A write is a `propose_*` tool, never a direct write, and its kind also needs its chat card. The triggers in full, where to register the tool and the card are in `docs/change-checks.md`.
- **A change that can move a number is measured before and after** (ADR 0116): `backend/scripts/qa_snapshot.py` on the main branch and on the branch, `backend/scripts/qa_diff.py` to compare, every difference explained or fixed, the result in the pull request. It applies to `_query_filters.py` (income, expense, balance), the report, dashboard, budget, balance, card bill, forecast and cash plan services, FX and the `amount*` fields, period and `app_today()`, categorization and rules, a migration that changes data, and MCP tools that return values; not to text, style or a route with no number. The routine is the `qa-numeros` skill (`.claude/skills/qa-numeros/SKILL.md`); what the fixed worlds do and do not prove, and the check on production after the deploy, are in `docs/change-checks.md`.
- **Performance is part of the change, not a later pass** (ADR 0098, 0099, 0169, 0170, 0171). The target is a single small container on a free plan. Every change that touches a screen, a route, a query or a task answers these in the pull request ("Detalhes técnicos"); the full rules and what the performance work taught are in `docs/performance.md`:
  - **Queries per screen**: count them and keep the count flat as the data grows; no query in a loop (N+1), aggregate in SQL, select only the columns a view needs (`without_payload()`), paginate, and back a new filter or sort with an index (plan first, ADR 0010).
  - **Response time**: a heavy read takes `@cached_view`, a heavy step several views repeat goes through `view_cache.shared_result`, a read repeated in a session through `session_memo`; read `Server-Timing` on the routes you touched.
  - **Cache and warm-up**: a kept answer is invalidated by the data version and never keyed by something a person can vary without bound; a view joins the warm-up only if people open it often; add no work to start-up or the worker's window.
  - **Memory, above all the worker's**: stream and batch, never load a whole table, file or response; keep process-wide caches bounded; a Celery task takes ids and reloads them; cap PDF, image and spreadsheet reading.
  - **Frontend**: one query key per resource, shared invalidation (`invalidateFinancialQueries`), `staleTime` where the data is slow, debounced searches, paginated or virtualized long lists.
  - **Proof**: a test that pins the number of queries (`tests/test_view_performance.py`) or the cache hit and its invalidation (`tests/test_view_cache.py`), and `backend/scripts/perf_probe.py --compare` against main for a change meant to make a screen faster or that could make it slower.
- **A new architecture decision, or a change to one, comes with an ADR** (`docs/adr/README.md`).
- **A pull request is never left red or with a warning that can hide a break.** From the first commit to the merge, no failing test (new or old, including ones the change did not touch but broke), no `ty` or `ruff` warning, no lint or build error, no skipped or quarantined test to get green, and nothing else relevant that could break without anyone noticing (a coverage drop below the floor, a failed CI shard, a console error in the frontend, a failing contract sweep). Fix the cause; if something really cannot be fixed in the pull request, say what and why in the description instead of leaving it silent.
- **Conventional commits** (`feat:`, `fix:`, `docs:`, `refactor:`), one feature or fix per pull request, backend tests for new behavior.

## Commands

```bash
docker compose up --build                 # full stack; migrations run in the one-shot `migrate` service
docker compose run --rm migrate           # apply a new migration to a running stack
docker compose restart celery-worker      # the worker does not hot reload

cd backend && uv sync --all-extras        # first time
uv run pytest                             # CI requires coverage >= 60%
uv run pytest tests/test_some_file.py     # one file while fixing
uv run pytest tests/api_contract -n auto  # route contract sweep
uv run ruff check . && uv run ty check .
./scripts/lock.sh                         # after changing dependencies; commit uv.lock

cd ../frontend && npm run lint && npm run build && npm test
```

Run lint, type check and the tests you touched, plus those that cover the same number or behavior another way (a report, the dashboard, the MCP), before calling work done. Do not run the whole suite per task; CI runs the rest.

## Tests

- **Backend** (`backend/tests/conftest.py`): in-memory SQLite by default, schema from `Base.metadata.create_all` (not from migrations), pgvector shimmed to JSON, Redis and external FX sync mocked, `AGENTS_ENABLED` forced on. Fixtures: `session`, `client`, `test_user`, `test_workspace`, `auth_headers`, `viewer_auth_headers`, `admin_auth_headers`, `test_account`, `test_transactions`, `test_categories`, `test_rules`. Files matching `tests/*_postgres.py` use `postgres_sessions` and need `POSTGRES_TEST_URL` (skipped locally without it, required in CI).
- **CI shards** (`.github/workflows/ci.yml`): the backend suite runs in four parallel jobs split by `pytest-split`, balanced by `backend/.test_durations`. New tests are given the average duration, so the balance drifts slowly; when one shard runs well past the others, refresh it from a CI run's own timings with `.github/ci/merge_test_durations.py` (usage in its docstring). The Backend Tests check combines the shards' coverage and enforces the 60% floor.
- **Contract sweep** (`backend/tests/api_contract/`): every OpenAPI route and method against the expected status in `baseline.json`, as owner and as viewer.
- **Frontend** (`frontend/vitest.config.ts`): a `node` project for `src/lib/*.test.ts` and a jsdom `dom` project for the rest, setup in `src/test/setup.ts`. Render with `renderWithProviders` from `src/test/utils.tsx` (real English strings). The API is stubbed with `vi.mock('@/lib/api', ...)`; there is no MSW. `src/pages/pages.contract.test.ts` and `src/components/components.contract.test.ts` import every page and component to catch modules that break on import.

## Where things live

Each line names the area, its first file, the ADRs that explain it and the map file with every router, service, model, task and test. Paths are under `backend/` unless noted. Every path cited here, in `docs/` and in `docs/adr/` is checked by `.github/ci/check_doc_paths.py` in CI: when you rename or move a file, update its entry in `docs/map/` (and this index, if the area's first file moved) in the same pull request.

### Backend, platform: `docs/map/backend-platform.md`

- **Wiring, settings, workspace context, auth, admin, search, storage, email, export, migrations**: `app/main.py`, `app/worker.py`, `app/core/config.py`, `app/core/workspace_context.py`, `app/core/auth.py`; ADR 0002, 0003, 0007, 0012, 0019, 0042, 0044, 0046.
- **Workspaces, members, modules, invitations**: `app/api/workspaces.py`, `app/services/workspace_service.py`, `app/services/module_service.py`; ADR 0005, 0052, 0054, 0060, 0062.
- **Operator and per-account limits of a managed instance**: `app/api/operator.py`, `app/services/quota_service.py`; ADR 0047, 0049, 0051, 0055, 0059.
- **First-run conversation and the guided trail**: `app/api/onboarding.py`, `app/services/onboarding_service.py`; ADR 0072, 0078, 0104.
- **Notifications**: `app/services/notification_service.py`; ADR 0041, 0110, 0111.
- **Plugins**: `app/plugins/`; ADR 0015. **AI agents and the MCP server**: `app/agents/`, `mcp_server/`; ADR 0014, 0064, 0092.
- **Public demo**: `app/services/demo_service.py`, `app/core/demo_guard.py`; ADR 0101, 0113.
- **Before/after number check**: `scripts/qa_snapshot.py`, `scripts/qa_diff.py`; ADR 0116.

### Backend, accounts, transactions and bank data: `docs/map/backend-money.md`

- **Accounts, balances, reserves**: `app/services/account_service.py`; ADR 0022, 0151, 0162, 0202. **Credit cards and bills**: `app/services/credit_card_service.py`; ADR 0018.
- **Loans and mortgages**: `app/services/loan_schedule.py`, `app/services/mortgage_service.py`; ADR 0115, 0127.
- **Transactions, splits, category lines, transfers, reimbursements**: `app/services/transaction_service.py`; ADR 0017, 0018, 0033.
- **Import and document reading**: `app/services/import_service.py`, `app/services/document_extraction_service.py`; ADR 0037, 0136, 0167.
- **Categories and payees**: `app/services/category_service.py`; ADR 0119, 0124, 0107.
- **Rules**: `app/services/rule_service.py`; ADR 0076, 0083, 0100, 0103, 0129, 0174, 0182.
- **Recurring transactions**: `app/services/recurring_transaction_service.py`; ADR 0077, 0112, 0114, 0115.
- **Groups and settlements, collections, invoices, reconciliation**: `app/services/group_service.py`, `app/services/invoice_service.py`, `app/services/reconciliation_engine.py`.
- **Bank connections and sync**: `app/services/connection_service.py`, `app/providers/`; ADR 0006, 0023, 0096, 0109. **FX rates**: `app/services/fx_rate_service.py`; ADR 0008.

### Backend, budgets, reports and planning: `docs/map/backend-planning.md`

- **Budgets and goals**: `app/services/budget_service.py`; ADR 0102, 0105, 0107, 0108, 0123. **Budget vs. actual**: `app/services/budget_report_service.py`; ADR 0081, 0089, 0117, 0177.
- **Income × Consumption**: `app/services/income_consumption_service.py`; ADR 0082, 0122, 0125, 0128, 0130. **The person's own part and scopes**: `app/services/own_share_service.py`; ADR 0173, 0178, 0179, 0180, 0230.
- **Debts**: `app/services/debt_overview_service.py`; ADR 0126, 0140, 0180. **Cash plan**: `app/services/cash_plan_service.py`; ADR 0079, 0080, 0137, 0138, 0147, 0175, 0176, 0185. **Free to spend**: `app/services/free_to_spend_service.py`; ADR 0085.
- **Closing the month**: `app/services/month_close_service.py`; ADR 0086, 0087, 0088, 0118. **Card bills**: `app/services/card_bill_report_service.py`; ADR 0148.
- **Reports, dashboard, forecast**: `app/services/report_service.py`, `app/services/dashboard_service.py`. **Money Map**: `app/services/money_map_service.py`; ADR 0223, 0226, 0228, 0230. **Heavy-view cache and request timing**: `app/core/view_cache.py`, `app/core/request_timing.py`, in `docs/performance.md`; ADR 0098, 0099, 0169 to 0171, 0186 to 0196.

### Backend, assets: `docs/map/backend-assets.md`

- **Assets, holdings, classification, portfolio analysis, contributions, payouts, commitments, illiquid returns**: `app/services/asset_service.py`, `app/services/portfolio_analysis_service.py`; ADR 0090, 0091, 0132 to 0135, 0139, 0141 to 0145, 0149, 0152, 0162 to 0166.

### Frontend: `docs/map/frontend.md`

- Routes in `frontend/src/App.tsx`; shell `components/app-layout.tsx`; API client `lib/api.ts`; queries and `lib/invalidate-queries.ts`; formatting `lib/format.ts`; i18n `lib/i18n.ts` and `locales/`; UI kit `components/ui/` and `docs/DESIGN.md` (ADR 0075); pages in `pages/`, each with its components in `components/`.

## Keeping this file small

This file is read in full at the start of every session, so everything in it has to matter to every change. Where new text goes:

- **Here**: only a rule that holds for every change (a line or two, with its ADR) and, for a new area, one line in "Where things live".
- **A feature's detail** (router, service, model, task, tests, ADRs): the entry of its area in `docs/map/`. No file for the area yet? Create one there and add its line to the index.
- **A performance lesson or cache rule**: `docs/performance.md`. **The long form of the MCP and number-check rules**: `docs/change-checks.md`. **A rule about pull requests, merge, labels, README or deploy**: `docs/pr-guide.md`. This file gets a line only when the rule changes what every contributor does.
- **The reason for a decision**: an ADR, never a paragraph here.
- The test for new text: if it is longer than a line or two, or only matters when someone works in one area, it belongs in `docs/`. Keep every moved path checked by `.github/ci/check_doc_paths.py`.

## Pull requests neste fork

Leia `docs/pr-guide.md` antes de abrir, mergear ou registrar uma PR. O essencial:

- Título e descrição em **português**, o título como commit convencional; a descrição começa pelo negócio (Resumo, Funcionalidade, Regras de negócio, Mudanças de UX/UI) e depois vem a parte técnica, com a verificação de números e de performance, os testes rodados (só os relevantes e os tangentes, nunca a suíte inteira) e o checklist.
- Toda PR ganha um parágrafo novo no Changelog do README (em inglês), no topo, com o número da PR; mudança de interface leva capturas antes e depois na branch `pr-assets`.
- Label `skip` na PR que mexe só em documentação; label `validada` posto por quem faz o merge, que é sempre por **squash** e só com o CI verde no último commit da PR.
- Depois do merge (nunca antes do CI verde): o deploy no Render **não é por PR**: sai 1x por dia, com todas as PRs do dia, pela rotina `/deploy-do-dia` chamada pelo mantenedor (não chame `trigger_deploy` ao mergear); limpar worktrees e branches locais, o que conferir em produção (o mantenedor não testa mais no local) e o card no Backlog.
