<p align="center">
  <img src="docs/logo.svg" width="200" alt="Securo logo" />
</p>
<h1 align="center">Securo</h1>
<p align="center">
  <a href="https://www.buymeacoffee.com/usesecuro"><img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-support%20Securo-FFDD00?logo=buymeacoffee&logoColor=black" alt="Buy Me a Coffee" /></a>
  <br />
  <a href="https://github.com/securo-finance/securo/actions/workflows/ci.yml?query=branch%3Amain"><img src="https://github.com/securo-finance/securo/actions/workflows/ci.yml/badge.svg?branch=main&amp;event=push" alt="CI" /></a>
  <img src="https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/tassionoronha/ae627b744aaa2ba89d850ea541c311be/raw/coverage.json" alt="Coverage" />
  <a href="https://github.com/securo-finance/securo/pkgs/container/securo-frontend"><img src="https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/tassionoronha/ae627b744aaa2ba89d850ea541c311be/raw/downloads.json" alt="Downloads" /></a>
  <br />
  <a href="https://artifacthub.io/packages/search?repo=securo"><img src="https://img.shields.io/endpoint?url=https://artifacthub.io/badge/repository/securo" alt="Artifact Hub" /></a>
  <a href="https://www.gnu.org/licenses/agpl-3.0"><img src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg" alt="License: AGPL-3.0" /></a>
  <a href="https://discord.gg/rUqTKtQ9S4"><img src="https://img.shields.io/badge/Discord-Join%20the%20community-5865F2?logo=discord&logoColor=white" alt="Join our Discord" /></a>
  <br />
  <a href="https://usesecuro.com/">Website</a> · <a href="https://demo.usesecuro.com/">Demo</a> · <a href="https://www.usesecuro.com/roadmap">Roadmap</a> · <a href="https://docs.usesecuro.com/">Docs</a> · <a href="https://discord.gg/rUqTKtQ9S4">Discord</a> · <a href="https://cal.com/tassio/15min">Talk to the maintainer</a>
</p>

<h3 align="center">Finance apps want your data. This one doesn't.</h3>

<p align="center">
We believe personal finance should actually be <em>personal</em>. No corporation should sit between you and your financial data. Securo is an open-source finance manager that runs on your own infrastructure, giving you full visibility into your accounts, spending, and habits, without surrendering a single byte to third parties. Take back control.
</p>

## Quick Start

**Linux & macOS** (uses Docker or Podman; installs Docker if neither is present):

```bash
curl -fsSL https://usesecuro.com/install.sh | bash
```

Run the same command again from the same folder to update; it finds the folder it created before, keeps the environment file and the data, and pulls the new version.

**Windows:** Install [Docker Desktop](https://www.docker.com/products/docker-desktop/), then:

```bash
git clone https://github.com/securo-finance/securo.git && cd securo
docker compose up --build
```

Open [http://localhost:3000](http://localhost:3000) and create an account. That's it.

<p align="center">
  <img src="docs/screenshot.png" width="800" alt="Securo dashboard" />
</p>

## Features

- Multi-account management with running balances
- Transaction management with search, filters, and CSV export; the sidebar shows how many transactions have no category, and "Show pending" lists them in one click ([#4](https://github.com/caioamral/securo/pull/4))
- File import (OFX, QIF, CAMT, CSV); a card statement with an installment column (C6 format) imports each installment in its own month ([#9](https://github.com/caioamral/securo/pull/9))
- Auto-categorization rules engine; after a category is corrected, Securo offers to create the rule for that description ([#2](https://github.com/caioamral/securo/pull/2)). Each transaction keeps who filed its category: the transactions list shows the rule that did it, as a link that opens the rule for editing, or "Manual" ([ADR 0100](docs/adr/0100-transaction-category-origin.md); [#85](https://github.com/caioamral/securo/pull/85)). An optional script creates a Brazilian category pack, 21 groups and 119 categories in Portuguese ([#1](https://github.com/caioamral/securo/pull/1)). A new workspace starts with its country's rule packs, for Brazil the country pack and a merchants pack (restaurants, supermarkets, pharmacies, fuel, apps, streaming) ([#86](https://github.com/caioamral/securo/pull/86))
- Recurring transactions, with Subscriptions, Habits, Installments and Card bills tabs: card subscriptions with monthly and yearly cost and price rises, card habits (frequent spending at the same brand) in a tab of their own, shown from two months of purchases and confirmed from three, with the spend by category ([#64](https://github.com/caioamral/securo/pull/64)); card machines, platforms and alike spellings are grouped by the store, not the machine ([#65](https://github.com/caioamral/securo/pull/65)), each habit shows twelve months of spending and its trend over the last three months ([#66](https://github.com/caioamral/securo/pull/66)), and installment purchases with what they commit in the next six months, "8 of 10", end date and category, both renamable. Detection handles several plans of one merchant, purchases a bank describes differently, and purchases paid off early ([#3](https://github.com/caioamral/securo/pull/3), [#6](https://github.com/caioamral/securo/pull/6)–[#9](https://github.com/caioamral/securo/pull/9), [#11](https://github.com/caioamral/securo/pull/11), [#12](https://github.com/caioamral/securo/pull/12), [#14](https://github.com/caioamral/securo/pull/14), [#30](https://github.com/caioamral/securo/pull/30)). The Card bills tab opens each bill of each card, closed or open, split into installments and subscriptions charged and still to come, one-off purchases and refunds, by category ([#41](https://github.com/caioamral/securo/pull/41)); a purchase can be marked "from here on, move to the next bill", for the cut the bank does not report ([#49](https://github.com/caioamral/securo/pull/49))
- Budgets split between what is paid from the accounts and what goes on a card, beside each category's usual amount and the last six months, with up to 12 months side by side to edit at once; the suggestion adds the installments, the registered recurring transactions and the card subscriptions due in the month to the average of the rest, on the card ([ADR 0102](docs/adr/0102-budget-suggestions-count-scheduled-installments.md), [ADR 0105](docs/adr/0105-budget-suggestions-count-registered-recurring-transactions.md), [ADR 0108](docs/adr/0108-budget-suggestions-count-card-subscriptions.md); [#26](https://github.com/caioamral/securo/pull/26), [#27](https://github.com/caioamral/securo/pull/27), [#57](https://github.com/caioamral/securo/pull/57), [#88](https://github.com/caioamral/securo/pull/88), [#92](https://github.com/caioamral/securo/pull/92), [#95](https://github.com/caioamral/securo/pull/95). A category can show money in and money out apart, with a budget to receive and a budget to pay, such as someone else's purchases on your card and their payments back; on a transfer category the same option plans money invested and money back from investments, in an Investments section that counts as neither income nor spending ([ADR 0107](docs/adr/0107-category-with-separate-directions.md); [#91](https://github.com/caioamral/securo/pull/91))
- Loan/financing tracking
- Goals and savings targets with progress tracking
- Splits with people right from the transaction dialog, without a group, alongside shared expense groups, with who owes what in one screen ([#2](https://github.com/caioamral/securo/pull/2), [#13](https://github.com/caioamral/securo/pull/13), [#28](https://github.com/caioamral/securo/pull/28))
- Asset management with valuation tracking and growth rules, and net worth under Assets ([#28](https://github.com/caioamral/securo/pull/28)). Payments from the accounts can be linked to the asset they pay into, by hand or by a rule: they count as contributions, not spending, add to the asset's cost and invested capital, and value it under "total contributed"; consortium and pre-construction property types; a property shows its loan and takes the amount still owed ([ADR 0090](docs/adr/0090-payments-linked-to-an-asset.md); [#58](https://github.com/caioamral/securo/pull/58)). Recurring transactions can be linked to an asset too: their payments follow them into it, and the asset shows what was paid, what is left, the next installment and the last, against an optional contract total ([ADR 0091](docs/adr/0091-recurring-transactions-that-pay-into-an-asset.md); [#59](https://github.com/caioamral/securo/pull/59))
- Portfolio performance: time-weighted returns, compared against market indices from Yahoo Finance and the Índice DI from the Central Bank of Brazil (Ipeadata as a fallback). These are only contacted when you search for or compare against an index; `PERFORMANCE_BENCHMARKS_ENABLED=false` turns them off
- Reports:
  - **Income × Consumption**: whether you live within what you earn, looking back, a card purchase on the day it was made and a purchase in installments counted whole: the savings rate beside its 6- and 12-month averages, the month against your average with the categories that moved it, how many months in a row the net fell or rose, the months that weigh (once there is a year of history), and what the cards still owe from what was consumed ([ADR 0082](docs/adr/0082-income-against-consumption.md); [#44](https://github.com/caioamral/securo/pull/44))
  - **Cash plan**: how much money will be in the accounts to pay what is due, day by day and month by month, with card debt kept apart and each card arriving as its bill; bills estimated from installments, subscriptions and typical spending, budgeted categories planned by their budget, one-offs left out of the averages, and each month read as a cash sheet ([ADR 0079](docs/adr/0079-the-cash-plan-pays-cards-by-their-bills.md), [ADR 0080](docs/adr/0080-the-cash-plan-follows-the-budget.md); [#15](https://github.com/caioamral/securo/pull/15) and following)
  - **Free to spend**: a dashboard card that answers how much you can still spend until the end of the month, on a cash basis: the money in the liquid accounts today, less the card bills that fall due by month end, the recurring bills still to come from the accounts and the monthly reserve of your goals with a date; per day, how it was worked out, and what the cards already hold on bills due next month, apart ([ADR 0085](docs/adr/0085-free-to-spend-until-the-end-of-the-month.md); [#51](https://github.com/caioamral/securo/pull/51))
  - **Budget vs. actual**: each budgeted category against what was done, accounts and card apart; a category opens to explain the difference, including a guess at which transaction paid a recurring one; income and spending in their own tables (expected, received and still to receive; budget, actual and left), each category with what it usually comes to, income past what was expected told as above it and spending with no budget as over; six months shade the overruns and add the average ([ADR 0081](docs/adr/0081-budget-against-actual-by-accounts-and-cards.md), [ADR 0089](docs/adr/0089-budget-report-without-projection.md); [#27](https://github.com/caioamral/securo/pull/27), [#35](https://github.com/caioamral/securo/pull/35)–[#37](https://github.com/caioamral/securo/pull/37), [#50](https://github.com/caioamral/securo/pull/50), [#56](https://github.com/caioamral/securo/pull/56), [#63](https://github.com/caioamral/securo/pull/63))
  - **Closing the month**: once a month is over, a banner on the budgets page and the dashboard leads to four steps: the month against its budget and the savings rate, the categories furthest over and under it, subscriptions that got dearer or cheaper and installment purchases that ended (cancel, lower the budget, or keep an ended installment's money out of the budget), and the next month's budget in the accounts/card rows, pre-filled with those decisions and saved as that month's budget; the summary also shows the savings achieved by earlier closings' decisions and flags a cancelled subscription that still charges ([ADR 0086](docs/adr/0086-closing-the-month.md), [ADR 0087](docs/adr/0087-savings-achieved-in-the-month-close.md), [ADR 0088](docs/adr/0088-keeping-an-ended-installment-out-of-the-budget.md); [#52](https://github.com/caioamral/securo/pull/52), [#53](https://github.com/caioamral/securo/pull/53), [#54](https://github.com/caioamral/securo/pull/54))
- Dashboard with insight widgets: month summary, cash forecast, upcoming commitments, who owes you, and a six-month trend ([#5](https://github.com/caioamral/securo/pull/5))
- First use as a guided trail of five steps, after the welcome conversation: bring the transactions in, see what the rules categorized and turn what is left into rules with one click, create the suggested monthly budget with accounts and card apart, see the recurring charges, and add the assets to see the net worth; the dashboard picks it up at the step left open ([#87](https://github.com/caioamral/securo/pull/87))
- Sidebar organized in Accounts, Analysis, Planning and Setup; report tabs and sidebar links can be dragged into a new order ([#28](https://github.com/caioamral/securo/pull/28), [#34](https://github.com/caioamral/securo/pull/34))
- Notifications in the app for what needs you, each kind on or off per person; with `NOTIFICATION_EMAIL_ENABLED`, also by email, each kind turned on by email per person; among them, a bill or card bill coming due in 3 days, a large expense (among the largest 2% of the last 90 days), the month waiting to be closed and next month without a budget ([ADR 0110](docs/adr/0110-notifications-by-email.md), [ADR 0111](docs/adr/0111-notices-for-bills-large-expenses-and-the-month.md); [#107](https://github.com/caioamral/securo/pull/107), [#109](https://github.com/caioamral/securo/pull/109))
- Multi-currency support with automatic FX conversion
- Multi-user support with workspaces, roles, and an admin panel
- Passkeys, two-factor authentication (TOTP), and OIDC single sign-on
- Bank sync via providers (Pluggy, Enable Banking, SimpleFIN, extensible); with `WORKSPACE_BANK_CREDENTIALS`, a workspace's owner can give it its own Pluggy application, so its connections count on their own Pluggy plan ([ADR 0109](docs/adr/0109-a-workspace-can-bring-its-own-pluggy-application.md); [#105](https://github.com/caioamral/securo/pull/105))
- AI Agents (optional): self-hosted LLM chat with tool-use over your data. Through the MCP server, an assistant can also add assets bought in parts (a property under construction, a consortium, a fund) with their contract total, link the transactions and recurring bills that pay into them, and create loan accounts with their contract terms and the property or vehicle they are secured against, each as a proposal confirmed before it is applied ([#106](https://github.com/caioamral/securo/pull/106))
- Public demo (optional): `/demo` opens, with no sign-in, a throwaway account filled with the same fictional data for every visitor (accounts, a card with bills and installments, salary, subscriptions, six months of spending, budgets, goals, an investment); each visitor's changes stay with them and the demo is deleted after 24 hours. It reaches only the everyday pages: no bank connections, imports, backups, agents, account settings or administration ([ADR 0101](docs/adr/0101-public-demo.md), [#89](https://github.com/caioamral/securo/pull/89))

### Reporting dates and bank balances

Synchronized transactions can have a reporting-date override without changing
the bank's booking date. Clear the override to restore automatic attribution;
later bank syncs preserve the override.

Reporting periods and transaction-list dates follow the override. Account
running balances and posted cash-flow balance movements still follow the bank
date (or the effective movement date in accrual mode). A posted expense
attributed to a future period appears in that period's cash-flow outflow, but
is not deducted from the projected balance a second time. Pending card rows
retain their manually selected bill date for forecast outflow and projected
balance timing, including in cash mode.

The calendar offers separate reporting-date and bank-date views. Moved rows
retain their original bank date in the transaction list.

## This fork

This repository is a fork of [securo-finance/securo](https://github.com/securo-finance/securo). The feature list above includes what the fork adds, each with the pull requests that made it; the changelog below records every change, one paragraph per pull request. Upstream is merged in from time to time, so upstream features keep arriving here too.

### Changelog

One paragraph per merged pull request, newest first, dated by the day it merged (UTC). New entries are added on top; earlier ones are not rewritten.

**2026-12-12 · [#106](https://github.com/caioamral/securo/pull/106) · MCP: assets bought in parts, their payments and loans.** An assistant connected through MCP can now create and edit property-under-construction and consortium assets, value them by what was paid in, and record the contract's total and an end date. It can also link transactions and recurring bills to the asset they pay into, or unlink them, and write a rule that links future payments. A loan account can be created or edited with what is owed, its contract terms (amount, rate, term, first payment, Price or SAC) and the property or vehicle it is secured against. Everything goes through the same checks as the app's screens and is applied only after confirmation.

**2026-12-12 · [#109](https://github.com/caioamral/securo/pull/109) · New notices: bills coming due, large expenses and the month's budget.** Four new kinds of notification, in the app and by email: a recurring bill or a card bill due in the next 3 days; an expense just arrived that is among the largest 2% of the last 90 days; the month that ended with a budget and is waiting to be closed; and, in the last week of a month with a budget, the next month still without one. Each is told once, links to where it is dealt with, and can be turned off under **Notifications → Preferences**.

**2026-12-12 · [#107](https://github.com/caioamral/securo/pull/107) · Notifications by email.** With `NOTIFICATION_EMAIL_ENABLED=true` (and email set up, SMTP or Resend), the notifications tab **Preferences** shows an email switch beside the app's for each kind: a budget reaching or passing its limit, a bill not recorded, an overdue invoice, a connection that stopped syncing, a failed backup and the others. Turned on, each time the notification asks for attention an email goes out with what happened and a link to where it is fixed, in English or Portuguese. Nobody gets one they did not turn on. Off by default.

**2026-12-12 · [#105](https://github.com/caioamral/securo/pull/105) · A workspace's own Pluggy application.** With `WORKSPACE_BANK_CREDENTIALS=true`, a workspace's owner can save the client ID and secret of their own Pluggy application under **Workspace settings → Your own Pluggy application**. New bank connections in that workspace are then made on it and counted on their Pluggy plan instead of the instance's, and they no longer show up in the administrator's Pluggy dashboard. Connections made before keep running on the application they were made on; removing or replacing the credentials stops the connections made on them until they are saved again, and the section says how many those are. Off by default.
**2026-12-11 · [#98](https://github.com/caioamral/securo/pull/98) · MCP: type check clean again.** The assistant's planning tools now refuse an empty category id or a missing workspace with a clear message, instead of passing an empty value on, and the type check (`ty`) that CI runs passes on the whole backend. Nothing else changes in the app.

**2026-12-11 · [#100](https://github.com/caioamral/securo/pull/100) · Public demo: type check of its tests.** The demo's tests no longer trip the type checker; nothing changes in the app.

**2026-12-11 · [#95](https://github.com/caioamral/securo/pull/95) · Budget suggestions count card subscriptions.** A subscription billed to a card that Securo detected (Netflix, a streaming plan) used to weigh in the suggestion like any spending: one that began last month was diluted over three, one that ended kept weighing. Now the charges it was read from leave the average and its monthly price is added once, on the card (a R$ 44,90 plan charged only last month reads R$ 44,90, not R$ 14,97). It adds nothing, and takes nothing out, when an installment or a registered recurring transaction already claimed one of its charges, or an active registered schedule on the same card has the same brand; stopped subscriptions and habits stay in the average.

**2026-12-11 · [#96](https://github.com/caioamral/securo/pull/96) · Public demo: every new route gets a decision.** Every API route now has to be open to the demo, refused by name or in an area listed as closed, or the tests fail, so a new feature can't quietly answer "not available in the demo" to visitors. Nothing changes in what the demo reaches today.

**2026-12-11 · [#91](https://github.com/caioamral/securo/pull/91) · Money in and out apart, and investments in the budget.** A category can now show what came in and what went out separately: turn on "Show money in and out separately" and it gets a budget to receive and a budget to pay, and it appears in both the income and the spending tables of Budget vs. actual, each side whole, nothing taken off the other. Useful for someone else's purchases on your card that they pay back. On a transfer category, such as money invested or redeemed, the same option puts it in the budget, in an Investments section of Budget vs. actual and in the Cash plan, without counting as income or spending. Other categories are unchanged: a refund still lowers its category's spending.

**2026-12-11 · [#94](https://github.com/caioamral/securo/pull/94) · Budget suggestions: detected recurring transactions no longer count twice.** A recurring record that Securo creates from your transactions starts at the next charge and does not link the payments it came from, so the suggestion counted the bill twice (R$ 700 read as R$ 1.400) until newer payments linked to it. Now the unlinked payments that stand for a recurring transaction adding to the month (same account, same merchant, an amount in the same band) leave the average with the linked ones. A recurring transaction that adds nothing to the month takes nothing out, and a payment far from the amount, on another account or from another merchant stays in the average.

**2026-12-11 · [#92](https://github.com/caioamral/securo/pull/92) · Budget suggestions count the registered recurring transactions.** A category's suggestion now adds what its registered recurring transactions (rent, plans, fixed bills) put in the month, from their own schedule, to the installments and the average of the rest. What those bills paid in past months leaves the average, so each payment is counted once: a bill that ended stops weighing, a yearly one appears only in its month, and a transaction that only looks like a bill but is not linked to one stays in the average. What is on a card goes to the card's part of the budget, and the suggestion reads, for example, "R$ 500 = R$ 250 in installments + R$ 150 recurring + R$ 100 average". Subscriptions detected on the card, and Budget vs. actual, are unchanged.

**2026-12-11 · [#87](https://github.com/caioamral/securo/pull/87) · Guided first use: a trail of five steps.** After the welcome conversation, the dashboard offers a guided trail: bring the transactions in, see how much the rules categorized and turn what is left into rules with one click, create the suggested monthly budget with accounts and card apart, see the recurring charges and what is left of the income, and add a home, a car or other assets to see the net worth. Each step reads data already in the database; the trail can be skipped or picked up later at the step left open.

**2026-12-11 · [#86](https://github.com/caioamral/securo/pull/86) · Rule packs for new workspaces: a new workspace starts with its country's packs.** A workspace created in Portuguese now comes with the Brazil pack and a new Brazil: merchants pack (restaurants, supermarkets, pharmacies, fuel, ride apps, streaming and more), so the first imported statement arrives mostly categorized; one in US or UK English gets its country's pack. Existing workspaces are unchanged, and packs can still be installed or removed under Rules.

**2026-12-11 · [#89](https://github.com/caioamral/securo/pull/89) · Public demo: try Securo without an account.** With `DEMO_ENABLED=true`, the sign-in page links to `/demo`, which opens Securo with fictional data (accounts, a card with installments, salary, subscriptions, six months of spending, budgets, goals and an investment) and no sign-in. Each visitor gets their own copy: what they record stays with them, the next visitor starts from the same data, and the copy is deleted after 24 hours. Bank connections, imports, attachments, backups, agents, account settings and administration stay closed to it.

**2026-12-11 · [#90](https://github.com/caioamral/securo/pull/90) · Type check clean again.** `ty check` passes with no warnings (there were 41, all in tests), so a failure it reports now is a new one. Nothing changes in the app.

**2026-12-11 · [#88](https://github.com/caioamral/securo/pull/88) · Budget suggestions count the scheduled installments.** The suggestion for a category is now the installments that fall due in the month plus the average of the rest of its spending, and the installments already paid no longer weigh in that average: a purchase paid off last month stops raising the suggestion, and one made last week raises it at once. Installments on a card go to the card's part of the budget, and the suggestion dialog and the budgets page show what each number is made of ("R$ 370 = R$ 250 in installments + R$ 120 average"). Subscriptions, recurring transactions and Budget vs. actual are unchanged.

**2026-12-11 · [#85](https://github.com/caioamral/securo/pull/85) · Rule behind each category.** In the transactions list, under each category, Securo now shows who filed it: the name of the rule that categorized the transaction, as a link that opens that rule ready to edit, or "Manual" when the category was picked by hand (and "Agent" when the categorization agent filed it). Changing a category by hand turns it into Manual; transactions categorized before this show no origin until the rules are re-applied.

**2026-12-11 · [#84](https://github.com/caioamral/securo/pull/84) · Loading skeletons.** Screens that looked empty while loading now show a placeholder in the shape of their content: recurring (subscriptions, habits, installments, card bills, scheduled and its price history), goals, categories, rules (list, queue, history), import history, agents (list, connections, detail and its sections), backups and the reports (budget vs. actual, income × consumption, cash plan). A list no longer says "nothing here yet" before its data arrives.

**2026-12-11 · [#83](https://github.com/caioamral/securo/pull/83) · Deploy no Render depois do merge: instruções do agente.** Quando uma PR é mergeada, o agente passa a disparar o deploy do Securo no Render e confirmar que ficou no ar, em vez de esperar alguém fazer isso à mão. Nada muda no app.

**2026-12-11 · [#82](https://github.com/caioamral/securo/pull/82) · Faster heavy views, same numbers.** Reports, the recurring page (subscriptions, habits, installments, card bills), the budget report, income × consumption, free to spend, the cash plan and the dashboard take about half the time to work out, even on the first visit after a change: what a view asked the database many times in one request (exchange rates, budgets) is now read once, and view reads no longer load each transaction's raw bank payload. Every number on screen stays the same.

**2026-12-11 · [#81](https://github.com/caioamral/securo/pull/81) · Heavy views kept until the data changes.** With `VIEW_CACHE_ENABLED=true`, reports, the recurring page (subscriptions, habits, installments, card bills), the cash plan, the budget report and the dashboard keep their answer and only work it out again when some data changes: a sync, an edit, a new rule. A second visit opens at once, and after a change the views opened in the last few days are worked out again in the background. Every change invalidates every kept answer, so a view never shows old numbers. Off by default; on in the Render Blueprint.

**2026-12-11 · [#80](https://github.com/caioamral/securo/pull/80) · Single container: the worker can run in windows.** With `SINGLE_WORKER_EVERY_HOURS` set (e.g. 6), the worker no longer stays up all the time: every N hours it starts for a short window (`SINGLE_WORKER_WINDOW_MINUTES`, 15 by default), runs the scheduled jobs that are due, and stops, leaving the memory to the API. Automatic bank syncs then happen every N hours; syncing from the screen still works at any time. In both modes, when memory runs out the worker is the process taken first, not the API. Unset, nothing changes.

**2026-12-11 · [#79](https://github.com/caioamral/securo/pull/79) · Cash plan: its tests no longer depend on the day of the month.** Five cash plan tests built their dates a fixed number of days, or months, back from today, so they failed on some days of the month (after the 11th, after the 16th, and on the 30th and 31st). Their dates now count from the first of the month or from a fixed day, and the file passes on every day from 1 to 31. The app does not change.

**2026-12-11 · [#76](https://github.com/caioamral/securo/pull/76) · Installments: a purchase the bank renamed midway is not listed twice.** When a bank prints another description on a later installment (the venue on the first two, the merchant's company name on the third), the purchase used to split in two and its remaining installments were counted twice in the installments list, the cash plan and the bills. Pieces of one card with the same count, price and first charge date (within three days) and no repeated installment number are now one purchase.

**2026-12-11 · [#78](https://github.com/caioamral/securo/pull/78) · Guia dos tokens do MCP e da API REST: um documento novo explica que o MCP e a API usam tokens diferentes, qual serve para quê e como renovar o do MCP quando vence.** Só documentação, sem mudança no app.

**2026-12-11 · [#77](https://github.com/caioamral/securo/pull/77) · MCP do Securo online em toda sessão: o projeto traz um `.mcp.json` apontando para o servidor MCP, então as sessões na nuvem o carregam sozinhas, sem pedir o token a cada vez.** O token continua fora do repositório; quem o envia é o proxy do ambiente.

**2026-12-11 · [#75](https://github.com/caioamral/securo/pull/75) · Deploy guide: what the real migration taught.** The Render and Supabase guide now covers the 512 MB limit, switching the worker off while a backup is restored and the banks are connected one at a time, what to check when the instance runs out of memory or the health check times out at start, and what an MCP token is tied to. It also says plainly that a workspace can only be archived, not deleted.

**2026-12-11 · [#74](https://github.com/caioamral/securo/pull/74) · Bank connections: a restored row the bank sends again under the same id is not added twice.** Some banks keep their transaction ids between connections, so after a restore the first read of the bank added a second copy of every restored row. The first read now takes the row that already holds the same id (keeping its category, notes and splits) before it looks for one with the same date, amount and text.

**2026-12-11 · [#73](https://github.com/caioamral/securo/pull/73) · Bank connections: a sync that reads the first history of restored accounts reuses their rows.** After a restore, connecting the bank could add every restored transaction a second time when the first read of the bank was made by a sync (the first import timing out, or a retry) instead of the first import. The connection now remembers which restored accounts still wait for their first read, and that sync pairs the rows the same way the first import does, then forgets them.

**2026-12-11 · [#72](https://github.com/caioamral/securo/pull/72) · Bank connections: restored accounts that share their last digits are told apart by name.** A bank's checking and investment accounts often end in the same digits, so after a restore the bank's two accounts tied and neither took back its restored account, leaving both duplicated. Now, when the digits tie, an account with the same name takes its namesake. If the names are not equal or not unique, nothing is linked, as before.

**2026-12-11 · [#71](https://github.com/caioamral/securo/pull/71) · Bank connections: connecting again after a restore takes back the restored accounts.** A backup leaves bank connections out, so restored accounts came back unconnected, and connecting the bank again created every account a second time with its history twice. Now each account the bank reports takes back the restored account it is (same type, currency and last four digits, or the same name when neither has digits), and the entries the bank sends again under new ids take back their restored rows with their categories, notes and splits. Anything less than certain is created as before. The deploy guide explains the order: restore first, then connect the bank.

**2026-12-11 · [#70](https://github.com/caioamral/securo/pull/70) · Contributor rules: one rebuild command.** The pull request rules in `AGENTS.md` now give a single command to update and rebuild the local stack after any pull request, with no cases for migrations or the worker, since `docker compose up --build -d` already runs the migrations and recreates the worker. No change to the app.

**2026-12-10 · [#69](https://github.com/caioamral/securo/pull/69) · Free hosting: publish only what was tried locally.** A merge no longer deploys to Render. The guide now has an update flow: try the change on the local install, download a backup when it brings a migration, publish with Render's Manual Deploy, and roll back from Render if something goes wrong.

**2026-12-10 · [#68](https://github.com/caioamral/securo/pull/68) · Free hosting on Render + Supabase.** A `render.yaml` Blueprint puts Securo online on Render's free plan: one web service running the single-container image and a free Key Value as Redis, with the database and attachments in Supabase. A step-by-step guide in Portuguese, `docs/deploy-render-supabase.md`, covers what to click in each panel, the five values to paste, a Supabase schedule that keeps both awake, and the limits of the free plans. Open sign-up is off, and on Render the app takes its public address, and the MCP address shown to connect Claude, from the host.

**2026-12-10 · [#67](https://github.com/caioamral/securo/pull/67) · Contributor rules: clean up after a merge.** The pull request rules in `AGENTS.md` now ask contributors and their coding agents to remove the local worktrees and branches they created once a pull request is merged, and to hand the maintainer the command that pulls `main` and rebuilds the local stack. No change to the app.

**2026-12-10 · [#62](https://github.com/caioamral/securo/pull/62) · Single container: the whole app in one service.** A new image, `deploy/single/Dockerfile`, runs the API, the frontend it serves, and the Celery worker and beat in one container, so Securo can live on a host that runs a single service, with Postgres and Redis outside. It applies the migrations on start, runs tasks one at a time, and starts the worker and its beat again together if either stops, so a job is never scheduled twice. About 370 MiB at rest. The Compose setup is unchanged.

**2026-12-10 · [#63](https://github.com/caioamral/securo/pull/63) · Budget vs. actual: income and spending apart.** The month shows income and spending in separate tables, each with its own totals and colors. Income reads Expected, Received and To receive, and going past what was expected shows as "above expected" in blue instead of a negative balance; spending keeps Budgeted, Actual and Left, with "over" in red when it passes the budget or has none.

**2026-12-10 · [#61](https://github.com/caioamral/securo/pull/61) · MCP server in the API process: one service instead of two.** With agents on, `AGENTS_MCP_IN_PROCESS=true` serves the built-in MCP server (`POST /mcp`) from the API itself, so an assistant such as Claude can reach a workspace on a host that runs a single process. Off by default; with it off nothing changes. Access works as before: the same token, per-call checks of the user and role, and propose-then-apply writes.

**2026-12-10 · [#66](https://github.com/caioamral/securo/pull/66) · Card habits: evolution.** Each habit in the Habits tab now shows its spending over the last twelve months as a small line and how the last three complete months compare with the three before (up, down or stable), and a block lists the habits that grew the most. A habit that is too young to compare shows no trend.

**2026-12-10 · [#65](https://github.com/caioamral/securo/pull/65) · Card habits: card machines, platforms and alike spellings.** The prefix of a card machine (`JIM.COM*`, `CAPPTA*`, `ZIG*`, `S2P*`, `PICPAY*`, `PAYGO*`, `INFPAY*`) no longer becomes a brand, so a bakery, a salon and a market paid through the same machine are three habits and not one "Jim". A bare `MERCADO*SELLER` is Mercado Livre, `HTM*` is Hotmart and `NUV*` is Nuvemshop, and a platform's habit is named after the platform and lists the bank's lines behind it. Spellings of one store that are 85% alike ("padaria central", "padaria centrl") are one habit, and the name shown is the bank's most frequent line.

**2026-12-10 · [#64](https://github.com/caioamral/securo/pull/64) · Card habits: their own tab, emerging and confirmed.** Habits move out of the Subscriptions tab into a Habits tab of their own, with the average a month, what was spent in twelve months, the spend by category, the average ticket and the last purchase of each. A habit now shows from two months of purchases (emerging) and is confirmed from three, instead of waiting six; one seen for only a few months shows its monthly average and what was spent so far, not a projected year. Platforms (Mercado Livre, Shopee, iFood, Hotmart, Hubla, Nuvemshop) stay one brand but list every category of their purchases with the value of each.

**2026-12-10 · [#60](https://github.com/caioamral/securo/pull/60) · Card subscriptions: Google products, one insurer, reversed fees.** A payee that is only a company's legal name (every Google charge carried `GOOGLE BRASIL INTERNET LTDA.`) no longer merges its products into one brand and hides them: YouTube Premium, Google One and the rest are listed again. One insurer printed under three processor codes (`ASAASIP*`, `ASAAS*`, `ASA*`) is one subscription with its price change, not a stopped one and a new one. A card fee reversed by a credit of the same amount (the annual fee and its refund) is no subscription, leaves Budget vs. actual, and shows with its refund on the card bill.

**2026-12-10 · [#59](https://github.com/caioamral/securo/pull/59) · Assets: recurring transactions that pay into an asset.** The recurring transactions that already pay for an asset (a consortium's installments, a builder's, a fund's capital calls) can be linked to it: the payments they made come with them, and the ones they generate, or that a sync or an import matches to them, land in the asset on their own. The asset shows what was paid and, from the occurrences still scheduled, what is left, the next installment and the last; a recurring transaction with no end date is shown as open-ended. An optional contract total shows paid of total and any part not yet scheduled. The cash plan and free to spend do not change.

**2026-12-10 · [#58](https://github.com/caioamral/securo/pull/58) · Assets: payments linked to an asset.** A transaction can be linked to an asset, from the transaction, from the asset or by a rule's new "Link to asset" action: a payment out is a contribution to it and money back lowers it, and both leave income and expenses, the budget and the reports, like a transfer. A new valuation, "total contributed", values a consortium, a property bought off-plan or a fund at what was paid before plus the linked payments, a step on each one; a value typed by hand still holds from its date. Linked payments also count in the asset's cost and in the invested line, not as gains. New types: consortium and pre-construction property. A property or vehicle takes the amount still owed on its loan, creating or updating the loan account linked to it.

**2026-12-10 · [#57](https://github.com/caioamral/securo/pull/57) · Budgets: several months side by side.** The budget screen can show up to 12 months in one grid, picked from the month selector (current only, next 3, next 6, or any months from the calendar). Each change applies only to the month it is typed in, with no scope question, and a Repeat button copies a category's amounts into the months to its right. One month works as before.

**2026-12-10 · [#56](https://github.com/caioamral/securo/pull/56) · Budget vs. actual: no more projection.** The month under way and a closed month read alike, in one table with budget, actual, what is left and the share spent; the bar shows that share. The projected close, the per-day allowance and the "above the pace" bell notice are gone (the notice at 80% and 100% of the budget stays). A category with no budget that spent is told as over, and each category shows what it usually comes to, the average of the three closed months before.

**2026-12-10 · [#54](https://github.com/caioamral/securo/pull/54) · Closing the month: keeping an ended installment's money no longer needs a savings category.** "Send to savings" becomes "Keep it": it takes the installment out of the next month's budget of the category it fell on, on the side where it was paid, the way "I'll cancel" does for a subscription. The savings category picker is gone. Before, a workspace without a category named like savings could choose "Send to savings" and nothing happened: no budget changed and the savings achieved did not count it. A kept installment still counts its amount every month in the savings achieved.

**2026-12-10 · [#53](https://github.com/caioamral/securo/pull/53) · Closing the month: savings achieved and cheaper subscriptions.** The first step of the month close now shows what the decisions of earlier closings have saved so far: each cancelled subscription counts its price for every month it did not charge, each subscription that got cheaper counts the drop, and each ended installment sent to savings counts its amount, with the total per month and per year. A cancelled subscription that charged again in the month being closed is flagged "Still charged" and leaves the monthly total. Subscriptions that got cheaper are now listed in the recurring step next to the dearer ones, and lowering their category's budget by the difference is pre-selected.

**2026-12-10 · [#52](https://github.com/caioamral/securo/pull/52) · Closing the month: a short review that prepares the next budget.** When a month with a budget ends, the budgets page and the dashboard show that it has not been closed yet (on the dashboard it can be put off with "Not now"). Closing it takes four steps: how the month went against the budget and the savings rate, the three categories furthest over their budget and the two furthest under, the subscriptions that got dearer and the installment purchases that ended during the month, and the next month's budget. Marking a subscription "I'll cancel" takes its price out of its category, and sending an ended installment to savings moves its amount to the savings category you choose, so the next month opens pre-filled with those changes highlighted and the yearly savings they found. Saving writes the next month's budget for that month only, as copying a month does, and the banner goes away.

**2026-12-10 · [#51](https://github.com/caioamral/securo/pull/51) · Free to spend: the dashboard card for the rest of the month.** The dashboard has a new card, *Free to spend*, that says in one number how much you can still spend until the end of the month: what is in your accounts today, less the card bills that fall due by then, the recurring bills still to leave the accounts and what your goals with a date ask to set aside this month. It shows the amount per day, the calculation line by line and, apart, what is already on the cards for next month's bills, which does not reduce this month's figure. When the month owes more than the accounts hold it reads "short" in red. It is on the default dashboard; if you arranged yours before, add it from the library.

**2026-12-10 · [#50](https://github.com/caioamral/securo/pull/50) · Budget vs. actual: the pace of the month under way.** In the month under way each spending category shows where it will close (what was spent, plus what is scheduled, plus its usual daily spending over the last 90 days for the days left) and how much can still be spent a day to stay within the budget, with the categories at risk listed first and one-off purchases marked as having no projection; the category dialog shows the same reckoning. A new bell notice, "above the pace", tells from the 7th once a month per category when a variable-spending category is headed past its budget, again only if it gets worse. Closed months show the difference with the biggest overruns first, and the six-month view shades each overrun by size and adds the average of the closed months.

**2026-12-09 · [#49](https://github.com/caioamral/securo/pull/49) · Card bills: a reversed annual fee is no longer counted twice, and "from here on, move to the next bill".** When the bank lists the annual fee as a transaction, refunds it, and also reports it as an "OUTRO" charge of the bill, the sync no longer adds a second row for that charge, so the fee and its refund net to zero as in the bank's total. On a bill in the Card bills tab, each purchase already on the card has a new action: it moves that purchase, and the later ones of the same card on that bill that the bank has not linked to a bill, to the next bill. This fixes the cut the bank does not report, so "Charged so far" matches the "Bank's total". Each moved purchase keeps a manual bill override that can be cleared by editing the transaction.

**2026-12-09 · [#48](https://github.com/caioamral/securo/pull/48) · Card subscriptions: pending charges, empty months and price raises.** The card subscriptions list now counts charges a sync left as pending, and no longer drops a subscription because the bank sent almost nothing for one month (a month with under a quarter of the card's usual charges is read as a hole in the data, not a skipped bill). A card with its history marked pending and one empty month got a fraction of its subscriptions; they are back. A plan whose price was raised is also one subscription again, told apart from the card's other plans by its billing day, instead of an old price shown as stopped beside the new one.

**2026-12-09 · [#47](https://github.com/caioamral/securo/pull/47) · Installments: paid when the bill is due.** An installment now counts as paid only once the bill it lands in comes due, not on the day the card charged it. A last installment charged on Dec 7 that is due on the January bill keeps its purchase in Installments (as "11 of 12", ending in January) and counts towards what is already committed in January, instead of vanishing as finished.

**2026-12-09 · [#46](https://github.com/caioamral/securo/pull/46) · Categorization agent: minimum confidence and a "don't know" category.** In apply mode the agent now sets a category only when its confidence reaches a minimum you choose (say 90%); anything less sure, or unanswered, goes to a "don't know" category you pick, so a few hundred new card transactions are filed in one pass with the doubtful ones gathered in one place to review. "Categorize older ones" also keeps going by itself, 200 at a time, until the whole history is read. Off by default (minimum 0): nothing changes until you set it.

**2026-12-09 · [#45](https://github.com/caioamral/securo/pull/45) · Plugin tests pass when the suite runs as root.** Nothing changes in the app. Run as root (a cloud or dev container), the backend's plugin tests failed because each plugin ran as a user of its own that could not reach the test's files; the tests now run plugins as the test's own user, as CI already does.

**2026-12-09 · [#44](https://github.com/caioamral/securo/pull/44) · Income × Consumption: the Income vs Expenses report rethought.** The first Reports tab is now *Income × Consumption* and answers whether you live within what you earn and whether that is getting better or worse, one month at a time: the savings rate against its averages, the month's consumption against your 6-month average with the categories that moved it, the trend of the net, the months that weigh more (shown once 12 months are closed, waiting until then), and what was consumed on the cards but still has to leave the account. A card purchase counts on the day it was made and a purchase in installments counts whole; the projected bars and the category composition are gone, since looking ahead is the Cash plan's job.

**2026-12-09 · [#42](https://github.com/caioamral/securo/pull/42) · Orçamento: escolha do alcance ao editar.** Ao salvar uma linha do orçamento alterada, o app pergunta se a mudança vale só para o mês aberto ou também para os meses seguintes; "só este mês" grava uma exceção e os outros meses mantêm o valor anterior.

**2026-12-09 · [#43](https://github.com/caioamral/securo/pull/43) · Pull requests merged with squash.** `AGENTS.md` now says every pull request in this fork is merged with squash, one commit per pull request titled after it, and no longer asks to delete the merged branch, which GitHub does on its own. No change to the app.

**2026-12-09 · [#41](https://github.com/caioamral/securo/pull/41) · Card bills: each bill opened, card by card.** A new Bills tab on the recurring page lists each card's bills, the closed ones of the last year, the open one and the next ones, and opens one: installments and subscriptions already charged and still expected before it closes, one-off purchases and refunds, split by category, beside the bank's own total when the connection sends bills.

**2026-12-09 · [#40](https://github.com/caioamral/securo/pull/40) · Orçado × Realizado: month arrows beside the cards.** In the category detail window, the arrows that change the month now sit on both sides of the "previous months" cards instead of the header, where they were easy to miss.

**2026-12-09 · [#39](https://github.com/caioamral/securo/pull/39) · README: fork features and changelog.** Updates the Features list with what the fork adds, each with links to its pull requests, and adds this section with a changelog of one paragraph per merged pull request, reviewed back to the first one.

**2026-12-09 · [#38](https://github.com/caioamral/securo/pull/38) · Pull request conventions for the fork.** Records in `AGENTS.md` how pull requests in this fork are written (in Portuguese, business description before the technical one, before and after screenshots), that the README is updated with every feature, and that merged branches are deleted. No change to the app.

**2026-12-09 · [#37](https://github.com/caioamral/securo/pull/37) · Budget vs. actual: linked recurring folded away, past months, card bill.** In a category opened from Budget vs. actual, recurring occurrences that already came in fold into one "Already in" line; transactions are listed unexpected first, then guessed, then linked; card rows say which bill pays them; and past months open in the same window, with arrows to step through months.

**2026-12-09 · [#36](https://github.com/caioamral/securo/pull/36) · Budget vs. actual: guess which transaction paid a recurring one.** An expected recurring occurrence with no linked transaction is matched to the most likely transaction (same category and month, within 5% of the amount and 10 days of the date) and shown as "probably in", with buttons to confirm the link, dismiss the guess, or unlink.

**2026-12-09 · [#35](https://github.com/caioamral/securo/pull/35) · Budget vs. actual: open a category to trace the difference.** Clicking a category opens a dialog with budget against actual for the accounts and the card, where the budget came from, the recurring transactions expected and whether they came, and the transactions behind the actual.

**2026-12-09 · [#34](https://github.com/caioamral/securo/pull/34) · Drag to reorder report tabs and sidebar links.** Report tabs can be dragged into a new order, saved per workspace; sidebar links can be dragged within their section, saved per person. Works with the mouse, touch and the keyboard.

**2026-12-09 · [#33](https://github.com/caioamral/securo/pull/33) · Cash plan: sheet signs and mid-sized one-offs.** The `~` before estimated amounts, which read as a minus sign, is gone, and a negative opening balance shows in red. A category that did not repeat now leaves the averages from 0.5% of habitual spending, so a single car service no longer comes back every month.

**2026-12-09 · [#32](https://github.com/caioamral/securo/pull/32) · Cash plan: zeroed budgets, one-offs against habits, posted installments.** A budget set to zero plans nothing for that category; the one-off threshold is measured on habitual spending only; and a bill shows the installments already posted apart from those still to come.

**2026-12-09 · [#31](https://github.com/caioamral/securo/pull/31) · Cash plan: payee names, back-and-forth transfers, bills by bank name.** The day view shows payee names instead of tax ids; money that goes both ways with a person is no longer planned on a date; and a bill paid under the bank's name is matched to its card and broken down by category.

**2026-12-09 · [#30](https://github.com/caioamral/securo/pull/30) · Installments paid off early.** A card purchase whose installments stopped coming for two months, while the card kept charging other things, counts as paid off and leaves the installments overview and the cash plan's bills.

**2026-12-09 · [#29](https://github.com/caioamral/securo/pull/29) · Cash plan: the day view reads as the month.** The day view opens with the month's figures (money now, still to come in and to pay, lowest balance and its day, left at the month's end), then the chart, the coming days and what already happened.

**2026-12-09 · [#28](https://github.com/caioamral/securo/pull/28) · Planning section, splits in one screen, net worth under Assets.** Budgets and Goals move to a new Planning section; Recurring and Splits move under Analysis; splits with people and in groups become one screen with two tabs; net worth moves from Reports to Assets.

**2026-12-09 · [#27](https://github.com/caioamral/securo/pull/27) · Budget screen with accounts and card, and the Budget vs. actual report.** The Budgets page takes an accounts amount and a card amount per category, beside its usual amount, the last six months and how it was paid. A new Reports tab, Budget vs. actual, compares each category for a month or six months.

**2026-12-09 · [#26](https://github.com/caioamral/securo/pull/26) · Budgets split between accounts and card in the cash plan.** Each budget can say how much of it is paid on a card. The accounts plan only the rest, and the card part goes into the card bills as "From the budget", so a card purchase is never counted twice.

**2026-12-09 · [#25](https://github.com/caioamral/securo/pull/25) · Cash plan: the month under way day by day.** The day view replaces the agenda: each coming day with what is on it and the balance at its end, the undated part of the month spread over the days left, and what already happened this month.

**2026-12-09 · [#24](https://github.com/caioamral/securo/pull/24) · Cash plan: each month as a cash sheet.** Each month opens as a sheet, like a spreadsheet: start, still to come in and still to pay line by line (card bills, budgeted categories, dated flows, averages), and what is left at the end.

**2026-12-09 · [#22](https://github.com/caioamral/securo/pull/22) · Cash plan: estimates broken down by category.** Everyday spending and each card bill's estimated parts list their categories with how they are worked out; only large one-offs leave the average.

**2026-12-08 · [#21](https://github.com/caioamral/securo/pull/21) · Cash plan: spending that did not repeat leaves the averages.** A category spent on in only one of the last three months no longer comes back as a third of itself every month, so a loan paid off or a single repair stops inflating the forecast.

**2026-12-08 · [#20](https://github.com/caioamral/securo/pull/20) · Cash plan: income from the budget alone when income is budgeted.** In a month with budgeted income, the plan's income comes only from the budget, and dated income outside budgeted categories leaves that month.

**2026-12-08 · [#19](https://github.com/caioamral/securo/pull/19) · Cash plan: budgeted income replaces the income average.** Budgeted income no longer adds on top of the average of income without a fixed day; the average only counts what goes beyond the budget.

**2026-12-08 · [#18](https://github.com/caioamral/securo/pull/18) · Cash plan: budgeted categories planned by their budget.** A category with a budget is planned by it instead of its 90-day average, without counting recurring items in it twice, and discounting what already moved this month.

**2026-12-08 · [#17](https://github.com/caioamral/securo/pull/17) · Cash plan: income without a regular day.** Income that arrives every month on varying days is counted as a 90-day daily average, so the forecast no longer projects spending with no income.

**2026-12-08 · [#16](https://github.com/caioamral/securo/pull/16) · Upstream sync (6 updates).** Brings six upstream changes (rules suggestions queue, report tab scrolling, the assistant's first look, portfolio fixes) and renumbers the fork's migration and ADR to follow upstream's.

**2026-12-08 · [#15](https://github.com/caioamral/securo/pull/15) · Cash plan.** A new Cash tab in Reports, beside Cash Flow: liquid money with card debt kept apart, each card arriving as its bill on the due date, bills estimated from installments, subscriptions and typical spending, day by day and month by month.

**2026-12-08 · [#14](https://github.com/caioamral/securo/pull/14) · Installments that look alike stay apart.** Purchases from one shop with the same number of installments and first charge no longer collapse into one row when the list is sorted.

**2026-12-08 · [#13](https://github.com/caioamral/securo/pull/13) · Splits: "Received" creates no transaction.** Marking a split as received clears the balance without creating a settlement credit in the account.

**2026-12-08 · [#12](https://github.com/caioamral/securo/pull/12) · Each plan of a card brand at nearby prices is its own subscription.** A merchant billing several plans at close prices lists each plan instead of only one.

**2026-12-08 · [#11](https://github.com/caioamral/securo/pull/11) · Installment categories and renaming.** Each installment shows its category, installments can be viewed by category, and installments and card subscriptions can be renamed for the whole workspace.

**2026-12-08 · [#10](https://github.com/caioamral/securo/pull/10) · Upstream sync.** Merges upstream main into the fork, including its migrations.

**2026-12-08 · [#9](https://github.com/caioamral/securo/pull/9) · Card statement installments on import.** A CSV card statement with an installment column (C6) imports each installment in its own month, keeping the purchase date, instead of dropping later installments as duplicates.

**2026-12-08 · [#8](https://github.com/caioamral/securo/pull/8) · Each plan of a merchant is its own recurrence.** A merchant billing several plans at once is detected as several recurring items instead of one at the average price.

**2026-12-07 · [#7](https://github.com/caioamral/securo/pull/7) · Subscription detection.** Google products (YouTube Premium, Google One plans) are listed apart, iFood Club is its own subscription, a price that rose once still counts, and two consecutive months at the same price count as a subscription.

**2026-12-07 · [#6](https://github.com/caioamral/securo/pull/6) · One purchase stays together across installments.** Installments a bank describes with different dates or totals are grouped by card, merchant, installment count and first month, so a purchase is no longer split into several.

**2026-12-07 · [#5](https://github.com/caioamral/securo/pull/5) · Dashboard insight widgets.** Five widgets on the home page: month summary, cash forecast, upcoming commitments, who owes you, and a six-month trend.

**2026-12-07 · [#4](https://github.com/caioamral/securo/pull/4) · Pending count and "Show pending".** The Transactions link shows how many transactions have no category, and the filter bar gets a one-click toggle for them.

**2026-12-07 · [#3](https://github.com/caioamral/securo/pull/3) · Subscriptions and Installments tabs.** The Recurring page gets three tabs: Subscriptions (monthly and yearly cost, price rises), Installments (what is committed in the next six months, "8 of 10", end date) and Scheduled (the existing list).

**2026-12-07 · [#2](https://github.com/caioamral/securo/pull/2) · Quick splits with people, and rules from corrections.** Split an expense with people from the transaction dialog, with a Splits page for balances and payments; after correcting a category, offer to create a rule for that description.

**2026-12-07 · [#1](https://github.com/caioamral/securo/pull/1) · Brazilian category pack.** An optional script that creates 21 category groups and 119 categories in Portuguese, with transfers, card payments and investments kept out of income and expense.

## Optional capabilities

Everything beyond the core is off by default and costs nothing until you turn it on. Full setup guides live in the [documentation](https://docs.usesecuro.com/):

- **Bank sync**: Pluggy (Brazil) and Enable Banking (European PSD2 banks), with credentials in `.env` or under **Admin Settings → Bank connections**; SimpleFIN (US and international) with `SIMPLEFIN_ENABLED=true` and a setup token per connection. [Guides](https://docs.usesecuro.com/docs/features/bank-sync/)
- **A workspace's own Pluggy application**: `WORKSPACE_BANK_CREDENTIALS=true` lets each workspace's owner save the client ID and secret of a Pluggy application of their own in the workspace settings; new connections there are made on it and counted on its holder's Pluggy plan, while connections made before keep running on the application they were made on. Never on a managed instance. ([ADR 0109](docs/adr/0109-a-workspace-can-bring-its-own-pluggy-application.md), [#105](https://github.com/caioamral/securo/pull/105))
- **Notifications by email**: `NOTIFICATION_EMAIL_ENABLED=true`, with `EMAIL_ENABLED` and its provider (SMTP or Resend), sends notifications by email to whoever turned them on, kind by kind, under **Notifications → Preferences**. ([ADR 0110](docs/adr/0110-notifications-by-email.md), [#107](https://github.com/caioamral/securo/pull/107))
- **Login & security**: passkeys, TOTP two-factor and OIDC single sign-on; password recovery by email with `EMAIL_ENABLED`. [Guide](https://docs.usesecuro.com/docs/features/security/)
- **Exchange rates**: automatic currency conversion with an Open Exchange Rates app id in `OPENEXCHANGERATES_APP_ID`. [Details](https://docs.usesecuro.com/docs/deployment/docker/)
- **Timezone**: the day turns over at midnight in the application timezone, set in Admin Settings, with per-workspace overrides. [Details](https://docs.usesecuro.com/docs/features/workspaces/)
- **Attachment storage**: local disk by default, or a private S3-compatible bucket with `STORAGE_PROVIDER=s3`. [Guide](https://docs.usesecuro.com/docs/deployment/docker/#storing-attachments-in-s3)
- **Plugins**: community plugins from a catalog with `PLUGINS_ENABLED=true`; plugins with code also need the `plugins` Compose profile and `PLUGINS_RUNNER_URL`. [Guide](https://docs.usesecuro.com/docs/features/plugins/)
- **AI agents**: self-hosted assistants over your data, with tools, MCP servers, routines and memory, with `AGENTS_ENABLED=true`. [Guide](https://docs.usesecuro.com/docs/features/agents/)
- **Single container**: `deploy/single/Dockerfile` builds one image with the API, the frontend it serves, and the Celery worker and beat, for a host that runs one service; Redis and Postgres stay outside. About 370 MiB at rest. `SINGLE_WORKER_EVERY_HOURS` runs the worker in short windows every few hours instead of all the time, for a host with little memory. ([ADR 0093](docs/adr/0093-single-container-image.md), [ADR 0097](docs/adr/0097-worker-in-windows.md), [#62](https://github.com/caioamral/securo/pull/62), [#80](https://github.com/caioamral/securo/pull/80))
- **Heavy views kept until the data changes**: `VIEW_CACHE_ENABLED=true` keeps reports, the recurring page, the cash plan and the dashboard in Redis until any data changes, and works the recent ones out again in the background, for a host with little CPU. ([ADR 0098](docs/adr/0098-heavy-views-kept-until-the-data-changes.md), [#81](https://github.com/caioamral/securo/pull/81))
- **Free hosting on Render + Supabase**: `render.yaml` deploys the single-container image as a free Render web service with a free Key Value for Redis, the database and attachments in Supabase; a step-by-step guide in Portuguese is in [docs/deploy-render-supabase.md](docs/deploy-render-supabase.md). ([ADR 0095](docs/adr/0095-free-hosting-on-render-and-supabase.md))
- **MCP server in the API process**: with agents on, `AGENTS_MCP_IN_PROCESS=true` serves the built-in MCP server (`POST /mcp`) from the API itself, for hosts that run a single process, instead of the `mcp-server` container. ([ADR 0092](docs/adr/0092-built-in-mcp-server-in-the-api-process.md), [#61](https://github.com/caioamral/securo/pull/61))
- **Document reading**: PDF statements and receipt photos read by one of your AI providers, picked in the workspace settings. [Guide](https://docs.usesecuro.com/docs/features/agents/#document-reading)
- **Voice input**: dictate chat messages through a transcription model, turned on per workspace under **Voice input**. [Guide](https://docs.usesecuro.com/docs/features/agents/#voice-input)
- **Agent for what the rules miss**: with agents on, an agent can suggest or set the category no rule matched, chosen on the last line of the rules. In apply mode it sets a category only above a minimum confidence and files the unsure ones under a "don't know" category you pick. ([ADR 0076](docs/adr/0076-an-agent-for-what-the-rules-miss.md), [ADR 0083](docs/adr/0083-the-agent-applies-only-what-it-is-sure-of.md), [#46](https://github.com/caioamral/securo/pull/46))
- **Public demo**: `DEMO_ENABLED=true` opens `/demo`, linked from the sign-in page, where anyone tries Securo with fictional data and no account, each visitor in a throwaway workspace deleted after `DEMO_SESSION_HOURS`. Nothing that calls out or reaches the instance is open to it; `DEMO_MAX_SESSIONS`, `DEMO_SESSIONS_PER_IP_PER_HOUR` and `DEMO_WRITES_PER_HOUR` bound what visitors can grow. ([ADR 0101](docs/adr/0101-public-demo.md), [#89](https://github.com/caioamral/securo/pull/89))
- **Hosted instances**: `MANAGED_INSTANCE`, with `ACCOUNT_MANAGEMENT_URL` (account link), `MANAGED_ASSISTANT_*` (one assistant per workspace) and `MANAGED_CATEGORY_FALLBACK*`, is for operators running Securo as a service; see `.env.example`.

## AI-Assisted Development

Parts of this codebase were built with help of AI. All code is human-reviewed and no data leaves your environment.

Contributing with AI is welcome. We review the author, not the tool: whatever wrote the diff, you own its quality, its fit with where Securo is going, and everything that happens after it merges. See [Using AI](CONTRIBUTING.md#using-ai).

## Support Securo

Securo is free and open source, and it runs entirely on your own infrastructure. If it helps you, a coffee keeps development going:

<p align="center">
  <a href="https://www.buymeacoffee.com/usesecuro"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" width="160" alt="Buy Me a Coffee" /></a>
</p>

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and guidelines.

Not sure where to start, or want to talk something through first? [Book 15 minutes](https://cal.com/tassio/15min) — no agenda needed. Something broken, an idea, or just what you think of Securo, all welcome.

## License

This project is licensed under the [GNU Affero General Public License v3.0](LICENSE).

This means you can freely use, modify, and distribute this software, but any modifications — including when used as a network service (SaaS) — must also be released under the AGPL-3.0.
