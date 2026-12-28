# Architecture decision records

Each file here records one decision about how Securo is built: what we chose, why, and what it asks of the code that comes after. They are short on purpose. Read the ones that touch the area you are changing before you change it, and cite them (`ADR 0002`) in code comments and pull requests when the reason for a piece of code lives here.

## Rules

- **One decision per file**, numbered in order: `NNNN-short-title.md`. Copy `0000-template.md`.
- **A merged ADR is not rewritten.** When a decision changes, add a new ADR that supersedes the old one and set the old one's status to `Superseded by NNNN`. Fixing a typo or a stale file path is fine.
- **A new architecture decision, or a change to one, comes with an ADR in the same pull request.** That covers a new table that breaks a pattern below, a new external call, a new background job family, a new optional service, a change to how money, time, access or storage work.
- **Name the code.** An ADR points at the files and functions that carry it, and at the tests that keep it true. A decision no test enforces says so under "Enforced by".
- Cited paths are checked in CI (`.github/ci/check_doc_paths.py`): a renamed file fails the build until the ADR names its new place.
- ADRs 0001 to 0018 were written after the fact, from decisions already in the code. Their date is when the decision landed; the pull request that brought it is listed as its origin.

## Index

By area: the map files in `docs/map/` and the index in `AGENTS.md` ("Where things live") list the ADRs each area follows.

| ADR | Decision |
|-----|----------|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions |
| [0002](0002-workspace-is-the-data-boundary.md) | The workspace is the data boundary |
| [0003](0003-workspace-roles-and-write-gates.md) | Workspace roles, and a gate on every write route |
| [0004](0004-optional-capabilities.md) | Optional capabilities: one switch, off by default, free when off |
| [0005](0005-modules-per-workspace.md) | Modules are resolved per workspace |
| [0006](0006-bank-sync-providers.md) | Bank sync providers behind one interface, available when configured |
| [0007](0007-background-work-on-celery.md) | Background work on Celery and Redis |
| [0008](0008-money-and-currencies.md) | Money is exact, every row keeps its own currency |
| [0009](0009-time-and-today.md) | Timestamps in UTC, "today" in the workspace's timezone |
| [0010](0010-linear-numbered-migrations.md) | One linear chain of numbered migrations, applied before anything starts |
| [0011](0011-logic-lives-in-services.md) | Logic lives in services, routers stay thin |
| [0012](0012-authentication.md) | Authentication: sessions, OIDC, passkeys, TOTP and scoped access tokens |
| [0013](0013-file-storage.md) | Files go through a storage provider (superseded by 0019) |
| [0014](0014-ai-agents-module.md) | AI agents are an optional module |
| [0015](0015-plugins.md) | Plugins: data, sandboxed code and themes |
| [0016](0016-outbound-calls-and-no-telemetry.md) | Every outbound call is gated, and there is no telemetry |
| [0017](0017-category-lines.md) | Category lines split a transaction's category, the row stays as the bank reports it |
| [0018](0018-transfers-and-card-accounting.md) | Transfers are matched by a visible policy; card accounting mode moves reports, never balances |
| [0019](0019-s3-storage.md) | Files can live in an S3-compatible bucket, from the regular image |
| [0020](0020-instance-secrets-in-the-database.md) | An install with no secret of its own gets one, kept in the database |
| [0021](0021-plugin-icons.md) | Plugin icons come from the catalog by checksum, served by Securo |
| [0022](0022-provider-reserved-balances.md) | Provider reserved balances are shown, never summed into a total (amended by 0151) |
| [0023](0023-new-bank-providers-are-plugins.md) | New bank sync providers are plugins; the core keeps the pipeline |
| [0024](0024-client-ip-behind-trusted-proxies.md) | The client IP is read through trusted proxies only |
| [0025](0025-performance-benchmark-sources.md) | Performance benchmarks come from Yahoo Finance, the Central Bank of Brazil and Ipeadata |
| [0026](0026-plugin-icons-outside-the-catalog.md) | Installed plugins show their catalog icon, read from the catalog only while one is on screen |
| [0027](0027-amount-in-account-currency.md) | A row's value in its account's currency has its own column |
| [0028](0028-plugin-reports.md) | Plugins add reports: a query Securo runs, or their own code in the runner, drawn by Securo |
| [0029](0029-plugin-report-total-chart-points.md) | A plugin report view is bounded in its total chart points |
| [0030](0030-plugin-report-period-window.md) | A plugin report reads at most 731 days, and the tab trims its window to that |
| [0031](0031-typed-primary-amount.md) | A converted amount the user typed is kept apart from the display-currency cache |
| [0032](0032-viewer-display-currency.md) | Members of a shared workspace read stamps in their own display currency |
| [0033](0033-reimbursement-allocations.md) | Reimbursements net user P&L through allocations; the rows stay as the bank reports them |
| [0034](0034-plugin-dashboard-widgets.md) | Plugins add dashboard widgets: a report sized for a card, over the month on screen |
| [0035](0035-plugin-file-fields-and-routines.md) | Plugin integrations take files in their form and run routines on schedules of their own |
| [0036](0036-xml-attachments.md) | XML files can be attached, and anything that isn't an image or a PDF is served as a download |
| [0037](0037-document-reading.md) | Documents are read into transactions by an LLM, reviewed before anything is saved |
| [0038](0038-plugin-connection-recovers-with-new-values.md) | A plugin connection is fixed in place with new values, and a routine-only one proves them at once |
| [0039](0039-date-move-keeps-typed-stamp.md) | A move of the date alone keeps the amount the owner typed |
| [0040](0040-viewer-currency-reads-own-amount.md) | A row already in the viewer's currency reads as its own amount |
| [0041](0041-in-app-notifications.md) | Notifications live inside the app, one row per person, and the first kinds are read from stored state |
| [0042](0042-admin-actions-on-accounts-leave-a-record.md) | An administrator manages accounts, never becomes one, and every action leaves a record the affected side can read |
| [0043](0043-row-security.md) | Postgres can hold the workspace boundary too |
| [0044](0044-email-password-recovery.md) | Password recovery goes out over the instance's own SMTP server, behind one switch |
| [0045](0045-managed-instance.md) | A managed instance keeps its own settings read-only for the customer's admin |
| [0046](0046-email-provider-and-templates.md) | The mail path is SMTP or a hosted API, and an admin may rewrite the recovery message |
| [0047](0047-deleting-a-user-keeps-workspace-data.md) | Deleting a user keeps what they added to other people's workspaces |
| [0048](0048-required-secret-key.md) | An operator can require a secret key of their own |
| [0049](0049-hosted-usage-quotas.md) | A managed instance can limit each account with four neutral counters |
| [0050](0050-instance-settings-leave-a-record.md) | Instance settings an administrator changes leave a record, with no account as its target |
| [0051](0051-the-operator-opens-accounts.md) | The operator of a managed instance opens an account in one call, with no password |
| [0052](0052-suspended-workspaces.md) | A suspended workspace is read and exported, never written |
| [0053](0053-assistant-message-quota.md) | A managed instance can limit each account's assistant messages per month, counting only the instance's model |
| [0054](0054-account-module-limits.md) | A managed instance can keep modules off for an account's workspaces |
| [0055](0055-quota-excess-pauses-sync.md) | An excess over the limits pauses sync, only after a date the operator sets |
| [0056](0056-operator-quota-defaults.md) | An account with no limits of its own follows the operator's defaults |
| [0057](0057-account-reads-its-usage-limits.md) | An account can read its own usage limits |
| [0058](0058-workspace-provider-credentials.md) | A workspace can use its own provider account, set by an instance admin |
| [0059](0059-the-operator-closes-accounts.md) | The operator closes an account in two steps: a date, then the deletion |
| [0060](0060-the-operator-suspends-accounts.md) | The operator suspends an account across the workspaces it created |
| [0061](0061-fractional-asset-quantities.md) | Asset quantities keep eight decimal places |
| [0062](0062-workspace-invitations.md) | Joining a workspace takes an invitation the person accepts |
| [0063](0063-a-new-password-ends-older-sessions.md) | A new password ends the sessions issued under the old one |
| [0064](0064-managed-instance-one-assistant-per-workspace.md) | A managed instance gives each workspace one assistant, with no agent builder |
| [0065](0065-portfolio-risk-metrics.md) | Portfolio risk metrics come from the same flow-adjusted returns as the Performance chart |
| [0066](0066-voice-input-in-the-chat.md) | Voice input in the chat is transcribed by a connection the workspace owner picks, and the text is reviewed before sending |
| [0067](0067-files-in-the-agent-chat.md) | Files attached in the agent chat are read for one request and never kept |
| [0068](0068-agent-runs-outlive-the-connection.md) | An agent's answer runs on its own, and any browser follows it |
| [0069](0069-mcp-servers-for-the-agents.md) | A workspace adds MCP servers for its agents, by hand or through a plugin |
| [0070](0070-agent-routines.md) | Routines: an agent works on its own, on a schedule, and reports |
| [0071](0071-agent-memory.md) | Agent memory: what an agent learns, about each person and in general |
| [0072](0072-first-run-conversation.md) | The first sign-in is a short conversation; the assistant is a layer over a fixed tree |
| [0073](0073-agents-open-pages.md) | The assistant opens Securo's pages for the person |
| [0074](0074-plugin-readme-images-from-the-pinned-commit.md) | Plugin README images load only from the plugin's repository at the pinned commit |
| [0075](0075-interface-conventions-guide.md) | Interface conventions live in a guide that changes with the code |
| [0076](0076-an-agent-for-what-the-rules-miss.md) | An agent for what the categorization rules miss |
| [0077](0077-detected-recurring-records-when-transactions-land.md) | Detected recurring records are created when transactions land |
| [0078](0078-the-assistants-first-look-at-the-first-data.md) | The assistant comes back with a first look when the first data lands |
| [0079](0079-the-cash-plan-pays-cards-by-their-bills.md) | The cash plan pays cards by their bills |
| [0080](0080-the-cash-plan-follows-the-budget.md) | The cash plan follows the budget |
| [0081](0081-budget-against-actual-by-accounts-and-cards.md) | Budget against actual, accounts and cards apart |
| [0082](0082-income-against-consumption.md) | Income against consumption, looking back |
| [0083](0083-the-agent-applies-only-what-it-is-sure-of.md) | The agent applies only what it is sure of |
| [0084](0084-the-pace-of-the-month-under-way.md) | The pace of the month under way |
| [0085](0085-free-to-spend-until-the-end-of-the-month.md) | Free to spend until the end of the month |
| [0086](0086-closing-the-month.md) | Closing the month |
| [0087](0087-savings-achieved-in-the-month-close.md) | Savings achieved, in the month close |
| [0088](0088-keeping-an-ended-installment-out-of-the-budget.md) | Keeping an ended installment out of the budget |
| [0089](0089-budget-report-without-projection.md) | The budget report says what was done, not where it is headed |
| [0090](0090-payments-linked-to-an-asset.md) | A transaction linked to an asset is a payment into it, not spending |
| [0091](0091-recurring-transactions-that-pay-into-an-asset.md) | A recurring transaction linked to an asset passes the link to its payments, and its occurrences to come are what is left to pay |
| [0092](0092-built-in-mcp-server-in-the-api-process.md) | The built-in MCP server can run inside the API process |
| [0093](0093-single-container-image.md) | An optional single-container image: API, frontend, worker and beat together |
| [0094](0094-income-and-spending-apart-in-the-budget-report.md) | Income and spending apart in the budget report |
| [0095](0095-free-hosting-on-render-and-supabase.md) | A free hosting recipe: Render for the container, Supabase for the data |
| [0096](0096-a-new-connection-takes-back-restored-accounts.md) | A new connection takes back the accounts a backup restored |
| [0097](0097-worker-in-windows.md) | The single-container worker can run in windows |
| [0098](0098-heavy-views-kept-until-the-data-changes.md) | Heavy views kept until the data changes |
| [0099](0099-view-reads-answered-once-per-request.md) | View reads answered once per request |
| [0100](0100-transaction-category-origin.md) | Each transaction keeps who filed its category |
| [0101](0101-public-demo.md) | A public demo with a throwaway account per visitor |
| [0102](0102-budget-suggestions-count-scheduled-installments.md) | Budget suggestions count the installments that are scheduled |
| [0103](0103-new-workspaces-start-with-their-countrys-rule-packs.md) | New workspaces start with their country's rule packs |
| [0104](0104-the-first-use-is-a-guided-trail.md) | The first use is a guided trail of five steps |
| [0105](0105-budget-suggestions-count-registered-recurring-transactions.md) | Budget suggestions count registered recurring transactions |
| [0106](0106-the-past-of-a-detected-schedule-leaves-the-budget-average.md) | The past of a detected schedule leaves the budget average |
| [0107](0107-category-with-separate-directions.md) | A category can show what came in and what went out apart, with a budget per side |
| [0108](0108-budget-suggestions-count-card-subscriptions.md) | Budget suggestions count card subscriptions |
| [0109](0109-a-workspace-can-bring-its-own-pluggy-application.md) | A workspace can bring its own Pluggy application |
| [0110](0110-notifications-by-email.md) | Notifications by email |
| [0111](0111-notices-for-bills-large-expenses-and-the-month.md) | Notices for bills coming due, large expenses and the month's budget |
| [0112](0112-a-recurring-amount-can-follow-its-last-payment.md) | A recurring amount can follow its last payment |
| [0113](0113-the-demo-pretends-a-first-run.md) | The public demo pretends a first run |
| [0114](0114-a-debit-the-bank-scheduled-counts-as-the-last-payment.md) | A debit the bank scheduled counts as the last payment |
| [0115](0115-a-recurring-transaction-can-pay-a-loan.md) | A recurring transaction can pay a loan, and its payments are split into principal and interest by the schedule |
| [0116](0116-numbers-are-compared-before-and-after-a-calculation-changes.md) | Numbers are compared before and after a calculation changes |
| [0117](0117-detected-card-subscriptions-count-in-the-month-close-and-the-opened-category.md) | Detected card subscriptions count in the month close and the opened category |
| [0118](0118-the-month-close-plans-each-side-of-a-category.md) | The month close plans each side of a category with money in and out apart |
| [0119](0119-spending-type-is-a-category-flexibility-scale.md) | A category's spending type is one scale of flexibility |
| [0120](0120-access-tokens-read-every-screen-that-is-not-administration.md) | Access tokens read every screen that is not administration |
| [0121](0121-access-tokens-write-the-screens-that-keep-what-the-person-typed.md) | Access tokens write the screens that keep what the person typed |
| [0122](0122-essential-cost-and-money-set-aside-in-income-consumption.md) | Essential cost and money set aside in Income × Consumption |
| [0123](0123-budgets-by-spending-type-and-a-tighter-suggestion.md) | Budgets by spending type and a tighter suggestion |
| [0124](0124-spending-type-override-per-transaction.md) | A transaction's own spending type over its category's |
| [0125](0125-income-consumption-counts-installments-month-by-month.md) | Income × Consumption counts installments month by month |
| [0126](0126-debts-in-one-view.md) | Everything owed in one view, with interest apart from bills |
| [0127](0127-a-loan-declares-its-correction-index.md) | A loan declares its correction index, and the schedule does not compute it (superseded by the contract readjustments) |
| [0128](0128-loan-principal-counts-as-saved.md) | The principal paid down on a loan counts as saved |
| [0129](0129-rule-action-sets-the-spending-type.md) | A rule can set a transaction's spending type |
| [0130](0130-saved-share-counts-the-loan-principal-on-both-sides.md) | The share of what was left counts the loan principal on both sides |
| [0131](0131-a-card-purchase-already-made-counts-while-pending.md) | A card purchase already made counts as done while the bank still reports it pending |
| [0132](0132-what-a-holding-is-derived-and-overridden.md) | What a holding is: derived from what is known, set by the person over it |
| [0133](0133-the-portfolio-read-as-a-whole.md) | The portfolio read as a whole: allocation and the return month by month |
| [0134](0134-commitments-against-the-liquid-reserve.md) | What the assets being paid off ask for, against the liquid reserve |
| [0135](0135-target-allocation-and-the-line-between-informing-and-advising.md) | A target allocation by asset class, and the line between informing and advising |
| [0136](0136-import-a-statement-through-the-assistant.md) | Importing a statement through the assistant |
| [0137](0137-one-projection-of-the-money-ahead.md) | One projection of the money ahead: the cash flow report reads the cash plan |
| [0138](0138-cash-plan-looking-back-and-further-ahead.md) | The cash plan looks back and further ahead, without storing anything |
| [0139](0139-payouts-read-from-the-account-they-were-paid-into.md) | Payouts read from the account they were paid into, and counted in the return |
| [0140](0140-contracts-being-paid-off-are-debt.md) | Contracts being paid off are debt |
| [0141](0141-exposure-values-what-is-being-paid-off-in-full.md) | Exposure values what is being paid off in full |
| [0142](0142-the-monthly-return-against-the-ipca-and-only-what-has-a-price.md) | The monthly return against the IPCA, and only what has a price |
| [0143](0143-the-return-of-each-illiquid-asset.md) | The return of each illiquid asset, against the same money in an index |
| [0144](0144-the-monthly-return-starts-at-the-first-reported-value.md) | The monthly return starts at the first reported value |
| [0145](0145-the-cost-of-a-synced-holding-the-bank-reports-without-one.md) | The cost of a synced holding the bank reports without one |
| [0146](0146-a-reserve-the-person-marks-counts-in-net-worth.md) | A provider reserve the person marks counts in net worth, and nowhere else |
| [0147](0147-the-dashboard-cash-forecast-reads-the-cash-plan.md) | The dashboard's cash forecast reads the cash plan |
| [0148](0148-an-imported-line-and-a-stepped-price-do-not-end-a-card-subscription.md) | An imported line and a stepped price do not end a card subscription |
| [0149](0149-a-property-being-paid-off-shows-its-contract-beside-net-worth.md) | A property being paid off shows its contract beside net worth, and is a property once paid |
| [0150](0150-fixed-rate-and-long-fixed-income-is-held-to-its-date.md) | Fixed-rate and long fixed income is held to its date |
| [0151](0151-a-provider-reserve-is-an-asset.md) | A provider reserve is an asset, kept by the sync |
| [0152](0152-any-fixed-income-with-a-date-is-held-to-it.md) | Any fixed income with a date is held to it |
| [0153](0153-installed-rule-packs-follow-their-updates.md) | Installed built-in rule packs follow their updates, never the user's edits |
| [0154](0154-synced-holdings-priced-by-a-market-ticker.md) | A synced holding can be priced by a market ticker; the provider keeps its position |
| [0155](0155-card-credits-by-the-banks-word.md) | A card credit is a refund or a payment by the bank's word first |
| [0156](0156-every-agent-replies-in-the-account-language.md) | Every agent replies in the language of the person's account |
| [0157](0157-card-bill-settlement.md) | A card bill is settled by the payments made after it closes |
| [0158](0158-plugin-pie-and-donut-drawn-as-bars.md) | A plugin's pie or donut is drawn as ranked bars; both stay in the contract |
| [0159](0159-plugin-catalog-offers-the-newest-release-that-runs.md) | The plugin catalog offers the newest release this Securo can run |
| [0160](0160-a-synced-holding-keeps-its-plain-ticker-until-the-market-confirms-it.md) | A synced holding keeps its plain ticker until the market confirms it |
| [0161](0161-a-proposal-card-can-apply-by-running-the-tool-again.md) | A proposal card can apply by running the tool again |
| [0162](0162-money-an-asset-paid-back-that-no-ticker-names.md) | Money an asset paid back that no ticker names |
| [0163](0163-the-analysis-return-by-period-holdings-and-method.md) | The Analysis return by period, by holdings and by method |
| [0164](0164-the-return-over-time-in-the-analysis-tab.md) | The return over time in the Analysis tab |
| [0165](0165-other-indices-on-the-analysis-return-chart.md) | Other indices on the Analysis return chart |
| [0166](0166-the-performance-tab-folded-into-analysis.md) | The Performance tab folded into Analysis |
| [0167](0167-the-b3-statement-as-a-source-of-orders.md) | The B3 statement as a source of orders |
| [0168](0168-first-worker-window-after-the-api-starts.md) | The first worker window waits for the API to start |
| [0169](0169-heavy-steps-shared-between-views.md) | Heavy steps shared between views |
| [0170](0170-request-timing.md) | Request timing |
| [0171](0171-warm-the-recent-views-after-a-deploy.md) | Warm the recent views after a deploy |
| [0172](0172-windowed-worker-state-in-redis.md) | The windowed worker keeps its state in Redis |
| [0173](0173-planning-screens-read-the-persons-own-part.md) | The planning screens read the person's own part |
| [0174](0174-rule-actions-put-a-row-with-a-person.md) | Rule actions put a row's money with a person |
| [0175](0175-what-people-owe-you-in-the-cash-plan.md) | What people owe you, in the cash plan |
| [0176](0176-each-pay-day-ahead-in-the-cash-plan.md) | Each pay day ahead, in the cash plan |
| [0177](0177-settlements-with-people-in-budget-vs-actual.md) | Settlements with people, in Budget vs. actual |
| [0178](0178-whose-part-a-report-reads.md) | Whose part a report reads: mine, all or the others' |
| [0179](0179-whose-part-the-recurring-screens-read.md) | Whose part the Recorrentes screens read |
| [0180](0180-whose-part-debts-read.md) | Whose part Debts reads |
| [0181](0181-the-assistant-puts-money-with-people.md) | The assistant puts money with the people you split with |
| [0182](0182-a-rule-gives-a-person-part-of-a-row.md) | A rule gives a person a part of a row |
| [0183](0183-settle-the-past-with-a-person.md) | Settle the past with a person |
| [0184](0184-one-balance-per-person.md) | One balance per person on the People page |
| [0185](0185-installments-late-stay-and-follow-the-bill.md) | A late installment stays, and each one follows the bill of the one before |
| [0186](0186-warm-only-the-current-month-dashboard-first.md) | Warm only the current month, the dashboard first |
| [0187](0187-future-installments-owed-by-people-in-the-cash-plan.md) | Future installments owed by people, in the cash plan |
| [0188](0188-warm-the-dashboards-month-before.md) | Warm the dashboard's month before |
| [0189](0189-time-spent-getting-a-connection.md) | The time a request spends getting a connection |
| [0190](0190-warm-what-the-dashboard-page-asks-for.md) | Warm what the dashboard page asks for |
| [0191](0191-keep-the-accounts-and-the-transaction-list.md) | Keep the accounts and the transaction list until the data changes |
| [0192](0192-list-the-statements-a-request-repeated.md) | List the statements a request ran again and again |
| [0193](0193-warm-the-dashboards-pages-reads-on-top-of-its-questions.md) | Warm the dashboard page's reads on top of the dashboard's questions |
| [0194](0194-read-the-accounts-currency-and-the-two-sided-categories-once.md) | Read an account's currency and the two-sided categories once per request |
| [0195](0195-navigating-asks-less-of-the-host.md) | Navigating the app asks less of the host |
| [0196](0196-the-plan-of-a-slow-statement.md) | The plan of a slow statement |
| [0197](0197-measure-the-rows-each-origin-reads.md) | Measure the rows each origin reads from the database |
| [0198](0198-history-of-each-screens-top-figures.md) | History of each screen's top figures |
| [0199](0199-still-missing-is-the-last-months-account.md) | "Still missing" is the account of the period's last month |
| [0200](0200-person-balances-convert-each-row-at-its-own-date.md) | A person's balance converts each row at the rate of its own date |
| [0201](0201-payments-to-a-person-in-the-settlements-block.md) | The settlements block shows what you paid a person |
| [0202](0202-a-reserve-is-measured-by-the-rows-that-name-it.md) | A reserve is measured by the rows that name it |
| [0203](0203-card-habits-joined-by-hand.md) | Card habits can be joined by hand |
| [0199](0199-reading-the-history-of-top-figures.md) | Reading the history of top figures |
| [0204](0204-history-button-and-variation-notice.md) | The History button and the notice of a big variation |
| [0205](0205-renamed-card-subscriptions-joined-by-hand.md) | A card subscription that changed its name can be joined with the new one |
| [0206](0206-the-return-over-time-can-read-the-illiquid-holdings.md) | The return over time can read the illiquid holdings |
| [0207](0207-notifications-evaluated-at-most-twice-a-day.md) | The notifications are evaluated at a minimum interval |
| [0208](0208-views-left-out-of-the-background-pass.md) | Views can be left out of the background pass |
| [0209](0209-what-counts-in-a-persons-balance.md) | What counts in a person's balance, and what is still to come |
| [0210](0210-not-this-on-card-habits-is-kept-on-the-server-and-listed.md) | "Not this" on card habits and subscriptions is kept on the server and stays listed |
| [0211](0211-filled-in-holding-values.md) | A holding's days before it was added are filled in from market closes, on request, as values of their own |
| [0212](0212-the-category-decides-what-a-credit-means.md) | The category decides whether a credit is income or money back |
| [0213](0213-a-removed-payee-is-recorded-on-the-synced-row.md) | A removed payee is recorded on the synced row, so a newer parser links only rows nobody emptied |
| [0214](0214-closes-trusted-from-the-trades-that-agree.md) | A fill trusts a source's closes back to the trades that agree with them, in date order |
| [0215](0215-the-dashboard-coming-up-card-reads-the-cash-plan.md) | The dashboard's "coming up" card reads the cash plan and shows the first dated flows |
| [0216](0216-the-month-result-compares-up-to-the-same-day.md) | The month's result compares this month so far with the previous month up to the same day |
| [0217](0217-a-person-can-owe-by-the-card-bill.md) | A person can owe by the card bill instead of by a fixed day: each purchase on its own card, following a move to the next bill |
| [0218](0218-the-dashboard-sets-categories-against-their-average.md) | The dashboard sets each category against its average of the six closed months |
| [0219](0219-the-cash-screen-is-the-only-projection.md) | The Cash screen is the only screen of the money ahead, and shows each month's result |
| [0220](0220-the-mirror-of-a-reserve-move-is-ignored.md) | The mirror of a reserve move is ignored: the row the bank writes beside each cofrinho move leaves the account's balance |
| [0221](0221-a-reserve-move-is-dated-by-the-balance-that-shows-it.md) | A reserve move is dated by the balance that shows it: money taken out on the day of the first balance is not a loss |
| [0222](0222-each-month-measures-the-holdings-with-a-value-in-it.md) | Each month measures the holdings with a value in it, and says how much of the portfolio they are |
| [0223](0223-the-money-map-reads-income-and-consumption.md) | The Money Map reads what Income × Consumption reads: only what happened, investing apart from the result, round trips out, and every node opens |
| [0224](0224-a-card-refund-undoes-the-charge-it-names.md) | A card refund undoes the charge it names, and only without one the oldest charge of its amount |
| [0225](0225-treasury-bonds-are-filled-from-the-official-price.md) | A synced Treasury bond is filled in from the Treasury's official prices, when they confirm what was paid |
| [0226](0226-the-money-map-groups-spending-by-type-and-nature.md) | The Money Map groups spending by category, spending type or nature: one selector, each expense in one nature, the same totals |
| [0227](0227-a-loan-owes-its-contract-before-its-opening-balance.md) | Before its opening balance, a loan owes what its contract says, in the net worth only |
| [0228](0228-the-money-map-goes-to-the-end-of-the-month.md) | The Money Map goes to the end of the month under way with the cash plan's forecast, and shows line by line why its result differs from Cash |
| [0229](0229-net-worth-is-broken-down-by-class-with-the-own-part.md) | The net worth is broken down in bars by class, a financed asset by the person's own part |
| [0230](0230-the-money-map-shows-the-people-as-nodes.md) | The Money Map with everything in it shows each person as a node, what was paid for them and what they paid back, and keeps the person's own side as it is |
| [0231](0231-a-fill-reads-a-b3-statement-ledger.md) | A fill reads free shares as the bonus issue they are, and a ledger in today's units in its own units |
| [0232](0232-the-history-of-the-other-screens-is-a-series-per-period.md) | The other screens keep their head figures as a series per month or bill, and a figure still adding up raises no notice |
| [0233](0233-an-asset-row-is-money-invested-whatever-its-category.md) | In the Money Map a row linked to an asset is money invested or withdrawn whatever its category, as Income × Consumption counts it |
| [0234](0234-a-habit-or-subscription-is-shared-purchase-by-purchase.md) | A habit or subscription is shared purchase by purchase, by value, and `WEQ*` is not part of a shop's name |
| [0235](0235-what-was-marked-not-this-is-out-of-the-number-history.md) | What was marked "not this" is out of the number history of Recorrentes, and marking raises no notice |
| [0236](0236-holding-period-returns.md) | Holding period returns come from the portfolio performance engine |
| [0237](0237-provider-name-and-user-display-name-are-separate.md) | Provider names keep syncing; a separate user display name survives syncs |
| [0238](0238-recurring-payee-and-followed-amount.md) | Recurring bills can require a payee and follow confirmed amounts |
| [0239](0239-a-read-can-ask-for-the-other-card-accounting-mode.md) | A read can ask for the other card accounting mode |
