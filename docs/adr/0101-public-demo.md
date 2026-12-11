# 0101. A public demo with a throwaway account per visitor

- Status: Accepted
- Date: 2026-12-11

## Context

People who might use Securo (friends, family, someone deciding whether to self-host) want to see how it works before creating an account, and with data that looks like a real month rather than an empty app. A shared demo account would let one visitor's changes reach the next, and would hand everyone the account's settings, backups, connections and agents. Several of those spend money (bank aggregators, LLM providers, email relays, storage) or reach the whole instance (administration, invitations, account lookups).

## Decision

- One switch, `DEMO_ENABLED`, off by default (ADR 0004). Off, the demo's route, middleware and scheduled job are not mounted.
- `POST /api/demo/session` (no sign-in, a few per address per hour) opens a throwaway account for the visitor: `users.demo_expires_at` set, a password nobody knows, and its personal workspace marked `workspaces.is_demo`. `app/services/demo_service.py` fills it with the same fictional data for every visitor (accounts, a card with bills and an installment purchase, salary, subscriptions, six months of spending, budgets, goals, an investment), dated from today. The answer is a session token carrying a `demo` claim, valid as long as the demo.
- The browser keeps that token, so what the visitor changes is theirs alone and they come back to it; "Start over" opens a new demo from the same data.
- `app/core/demo_guard.py` stands in front of every route for a token with the claim: deny by default, letting through the everyday pages (transactions, accounts, categories, rules, budgets, goals, recurring, reports, forecast, assets, groups) and what the shell reads. Imports, attachments, connections, backups, exports, agents, document reading, plugins, market data lookups, notification channels, the account's own security, workspace management, invitations, account lookups, administration and the operator's routes answer 403. A demo makes at most `DEMO_WRITES_PER_HOUR` changes.
- The account keeps its address, password and currency (`UserManager.update` refuses a change), gets no recovery email, is left out of the first-run setup's count and of the administrator's user list. Group members in a demo workspace are never linked to Securo accounts, so a visitor cannot probe which addresses have one or send them notifications.
- A demo workspace shows no import or invoices module (`DemoWorkspaceProvider` in `module_service.py`), and the frontend reads the optional modules as off for the session.
- Demos are deleted when their time is up (`DEMO_SESSION_HOURS`), by the next demo that starts and by an hourly task. At most `DEMO_MAX_SESSIONS` are alive at once; past it a visitor is told to come back later.

## Consequences

- No new outbound call: the demo's data is written locally and the routes that call out are closed to it (ADR 0016).
- A route added later is closed to the demo until it is listed in `demo_guard.py`.
- Each live demo holds a few hundred rows; the database grows by at most `DEMO_MAX_SESSIONS` demos.
- A demo stays reachable to whoever holds its token until it expires; nothing in it is anyone's real data.

## Enforced by

`backend/tests/test_demo.py`: the seeded workspace and its modules, the same data for every visitor, refusing a demo before setup and when full, purging only expired demos, the guard letting the everyday pages through and refusing the rest, the write ceiling, the account's address, password and currency, group members never linked, the administrator's list. `backend/tests/test_demo_postgres.py`: an expired demo is deleted with everything in it. `frontend/src/pages/demo.test.tsx`, `frontend/src/components/demo-banner.test.tsx`, the demo cases in `frontend/src/components/workspace-switcher.test.tsx` and `frontend/src/hooks/use-feature-flags.test.tsx`.
