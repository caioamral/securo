# Map: frontend

Routes, shell, contexts, API client, queries, formatting, i18n, UI kit, charts, pages and the first sign-in. Part of the map [`AGENTS.md`](../../AGENTS.md) points to; the reasons are in `docs/adr/`.


Paths are under `frontend/src/`.

- **Routes**: all in `App.tsx`, pages lazy loaded. Guards in `components/`: `protected-route.tsx`, `admin-route.tsx`, `module-route.tsx`, `agents-route.tsx`, `plugins-route.tsx`.
- **Shell**: `components/app-layout.tsx` (sidebar, header, user menu, command palette, notification bell `components/notification-bell.tsx`, global chat, onboarding tour, update banner); sidebar items `lib/nav-items.ts` (`visibleNavItems`); `components/workspace-switcher.tsx`, `collection-selector.tsx`, `command-palette.tsx`.
- **Contexts** (`contexts/`): `useAuth()` (user, token, login, logout), `useWorkspace()` (current workspace, role, `canWrite`, `hasModule`, `switchWorkspace`), `useCollectionFilter()` (active collection's accounts).
- **API client**: `lib/api.ts`, one axios instance on `/api` with `Authorization` and `X-Workspace-Id` headers, grouped by resource (`api.transactions.*`, `api.budgets.*`, ...). DTO types in `types/index.ts`. Error messages in `lib/api-errors.ts`, `lib/api-error-translations.ts`.
- **Queries**: keys are inline arrays named after the resource (`['accounts']`, `['groups', id, 'balances']`); shared invalidation in `lib/invalidate-queries.ts` (`invalidateFinancialQueries`, `invalidateCategoryQueries`). A workspace switch resets the whole cache.
- **Formatting**: money and numbers `lib/format.ts` (`formatCurrency`, `parseAmountInput`); dates `lib/date-utils.ts`, `lib/report-period.ts`; privacy mode `hooks/use-privacy-mode.ts`.
- **i18n**: setup `lib/i18n.ts` (en and pt-BR bundled, others lazy); strings in `locales/*.json`, one `translation` namespace keyed by feature; parity test `locales/i18n.test.ts`.
- **UI kit**: `components/ui/` (shadcn style on Radix: button, dialog, select, popover, table, tabs, tooltip, sonner toasts, ...); shared pickers `category-select.tsx`, `currency-select.tsx`, `payee-select.tsx`, `icon-picker.tsx`. Theme `components/theme-provider.tsx`, tokens `index.css` and `lib/themes.ts`. Icon-only buttons need an accessible label (jsx-a11y rule is an error). How controls behave (hints instead of `title`, contrast, hover) is in `docs/DESIGN.md` (ADR 0075); update it when you change a convention.
- **Charts**: Recharts in the pages that use them and `components/dashboard-widgets.tsx`; Sankey `components/reports/CashflowSankey.tsx`. Widget catalog and layouts `lib/library.ts`, `hooks/use-layout.ts`.
- **Pages** (`pages/`), each with its components in `components/`:
  - Dashboard `dashboard.tsx` (`widget-grid.tsx`, `dashboard-widgets.tsx`, `transaction-drill-down.tsx`).
  - Transactions `transactions.tsx` (`transaction-dialog.tsx`, `transactions-filter-bar.tsx`, `transfer-dialog.tsx`, `transaction-category-lines-section.tsx`, `transaction-attachments.tsx`).
  - Accounts `accounts.tsx`, `account-detail.tsx` (`bank-connect-dialog.tsx`, `loan-schedule-card.tsx`; the reserves of every account listed apart, never in a balance, `components/account-reserves-card.tsx`, ADR 0022); bank OAuth return `oauth-callback.tsx`.
  - Import `import.tsx` (`import-review-table.tsx`, `import-history.tsx`, `asset-import-panel.tsx`, `document-statement-summary.tsx`); document reading hook `hooks/use-document-extraction.ts`, receipts `receipt-scan-dialog.tsx`, workspace connection `document-ai-settings-section.tsx` (also set from `agent-connections.tsx`).
  - Rules and reconciliation `rules.tsx` (`rule-dialog.tsx`, `components/reconciliation-*.tsx`); the rules' last line `category-fallback-row.tsx` and its suggestions in the waiting list `category-suggestions-queue.tsx` (ADR 0076).
  - Debts `debts.tsx` (`/dividas`, everything owed, ADR 0126; tabs Visão geral, Faturas `card-bills-overview.tsx` and Parcelamentos `installments-overview.tsx`, the last two only with the recurring module).
  - Categories `categories.tsx`; payees `payees.tsx`; collections `collections.tsx`; budgets `budgets.tsx`; goals `goals.tsx`; month close `month-close.tsx` (`month-close-banner.tsx`); recurring `recurring.tsx` (an old `?tab=installments` or `?tab=bills` link goes to Debts).
  - Assets `assets.tsx` (the Analysis tab `portfolio-analysis.tsx` with its target allocation `allocation-targets.tsx`, the illiquid assets' return `illiquid-returns.tsx`, commitments `investment-commitments.tsx` and payouts `asset-incomes.tsx`, `custom-benchmark-dialog.tsx`, payments linked to an asset `asset-contributions.tsx`, a property's loans and the amount owed `property-equity-summary.tsx`); reports `reports.tsx` (`components/reports/`, the budget against what happened in `components/reports/budget-report.tsx`, one category opened in `components/reports/budget-category-detail.tsx`, income against consumption in `components/reports/income-consumption.tsx`).
  - Shared expense groups `groups.tsx`, `group-detail.tsx`.
  - Invoices `invoices.tsx`, `invoice-detail.tsx`, `invoice-schedules.tsx`, `invoice-schedule-detail.tsx`, `products.tsx` (`invoice-ui.tsx`, `invoice-line-editor.tsx`, `invoice-document.tsx`); public shared invoice `shared-invoice.tsx` (`/i/:token`, no auth).
  - Notifications `notifications.tsx` (`notification-item.tsx`, `notification-preferences.tsx`, texts `lib/notification-text.ts`).
  - Workspace settings `workspace-settings.tsx`; admin `pages/admin/settings.tsx` (`components/provider-settings*.tsx`).
  - Plugins `plugins.tsx`, `plugin-detail.tsx` (`components/plugin-*.tsx`); agents `agents-list.tsx`, `agent-detail.tsx`, `agent-connections.tsx` (`components/agents/`, streaming `lib/agents-stream.ts`).
  - Auth `login.tsx`, `register.tsx`, `setup.tsx` (first run), `oidc-callback.tsx`.
- **First sign-in** (ADR 0072): the conversation `components/onboarding-conversation.tsx`, then the first steps on the dashboard `components/getting-started-card.tsx` (order in `lib/getting-started.ts`). The guided trail of five steps (ADR 0104): page `pages/onboarding-trail.tsx` at `/comecar/:step`, order and progress in `lib/onboarding-trail.ts`, offered by the same card while it is open. The older sidebar tour `components/onboarding-tour.tsx` (targets marked with `data-tour="..."`) still runs for accounts that confirmed their first access before the conversation existed.
