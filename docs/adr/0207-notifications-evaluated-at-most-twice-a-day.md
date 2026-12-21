# 0207. The notifications are evaluated at a minimum interval

- Status: Accepted
- Date: 2026-12-21

## Context

`evaluate_notifications` reads about 5,200 rows (2.1 MB) from the database to make every workspace's notifications say what is true now. It is scheduled hourly, but on the single container the worker runs in windows and queues the task at the start of each one, so it ran 8 to 11 times a day. Measured with the row counts of ADR 0197 it is 16 to 23 MB a day of the Supabase egress that the Free plan limits (see the 80/20 plan of 2026-12-20).

## Decision

- A setting, `NOTIFICATION_EVALUATION_MIN_INTERVAL_HOURS`, off by default with 0: the task keeps running as before (ADR 0004).
- With a value above 0 the task takes a key in Redis (`securo:notifications-evaluated`, `SET NX EX`) before reading anything. When the key exists it returns at once. Redis is already used by the queue and a deploy does not clear it (ADR 0172), so a restart does not evaluate again.
- When Redis cannot be reached the task runs, as before: a notification is never lost to the gate.
- Nothing is added to the app's outward calls (ADR 0016).

## Consequences

- With 12, a notification that depends on the data (a budget limit passed, a bill coming due) can show up to 12 hours later than with the hourly run; one raised by an action in the app (a sync problem, a settlement) is not affected, since those are written when they happen.
- Saves about 12 MB a day at 12 hours.

## Enforced by

`backend/tests/test_notification_evaluation_interval.py`.
