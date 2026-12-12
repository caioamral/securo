# 0098. Heavy views kept until the data changes

- Status: Accepted
- Date: 2026-12-11
- Extends: [0004](0004-optional-capabilities.md), [0095](0095-free-hosting-on-render-and-supabase.md)

## Context

Reports, the recurring page (subscriptions, habits, installments, card bills), the cash plan, the budget report and the dashboard work their answer out from the transactions on every visit: they find which purchases are installments of one another, which spending repeats, averages by category. On a host with a tenth of a CPU (Render's free plan, ADR 0095) each of these takes seconds, every time, although the data behind them changes a few times a day: when a bank syncs, or when the person edits something.

## Decision

- `VIEW_CACHE_ENABLED`, off by default. With it on, a read route marked `@cached_view` (`backend/app/core/view_cache.py`) keeps its answer in Redis for at most 12 hours, under a key made of everything the answer depends on: the view, the person, the workspace, the role, whether an access token asked, the query parameters, the day and the timezone, and the **data version**.
- The data version is one random token for the instance. SQLAlchemy events on every session, in the API and in the worker, note a flush or a statement that writes a row, and the commit replaces the token; a rollback forgets the note. An answer kept before the change is filed under the old token and is never asked for again. One token, not one per workspace, because a view also reads what other workspaces share with its reader, and an instance serves a household: a change anywhere recalculates everything, which is still rare.
- The key also carries the **code version**, a hash of the backend's source and the data files it reads (the Python, TOML and JSON files under `app/`, the fiscal jurisdictions included) taken once per process. A deploy that changes the code changes it, so an answer kept by the previous code, which may lack a field the new screens read, is never served after the deploy, even when no data changed. Processes running the same code share the hash, so the API and the worker keep sharing answers. (Added after the *Free to spend* note of #137 did not show: the card kept getting the answer worked out before the deploy.)
- A token Redis loses is replaced by a new random one, never by an earlier value: a lost token costs a recalculation and can never bring back an old answer. Without Redis the views are worked out as before.
- Tables no view reads (notifications, access-token use, agent conversations and runs, the admin access log) are listed in `IGNORED_TABLES` and do not change the version; any other table does, a new one included, so forgetting to list a table costs speed, not correctness.
- In one process, a second request for a view being worked out waits for the first instead of working it out again.
- The views a person opened in the browser in the last seven days are remembered by view, person, workspace and parameters, with no credential. A loop in the API checks the version every minute and, when it changed, works those views out again one at a time, so after the worker's window (ADR 0097) or an edit the next visit finds them ready. Views asked with an access token are not remembered.

## Consequences

- With the setting on, a view opens at once when nothing changed since it was last worked out; the first visit after a change is as slow as before, unless the background pass got there first. Without the setting, nothing changes.
- A write that goes around SQLAlchemy's session (none in the app today, beyond the startup key rotation of `instance_secrets`) would not change the version; the 12-hour limit bounds how long such an answer could be served.
- The background pass spends CPU after every change; it runs one view at a time and gives way to requests in between.
- A new heavy read route takes `@cached_view` with its workspace as `ctx` and its session as `session`.

## Enforced by

`backend/tests/test_view_cache.py`: a view opened twice is worked out once; a commit that changes data works it out again, a rollback or a notification does not; other parameters and other people get their own answer; a lost version never brings back an old answer; an answer kept by other code is not served, and a data file the code reads counts as code; without Redis and with the setting off the views work as before; the background pass works out the recent views; a token's views are not remembered; every heavy view is kept, and opening any of them writes nothing (else it would never be served from the cache).
