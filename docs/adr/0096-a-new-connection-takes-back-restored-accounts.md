# 0096. A new connection takes back the accounts a backup restored

- Status: Accepted
- Date: 2026-12-11
- Extends: [0006](0006-bank-sync-providers.md)

## Context

A backup leaves bank connections out: they hold provider secrets and sessions (`EXCLUDED_WORKSPACE_TABLES` in `backend/app/services/backup_service.py`). A restore brings each synced account and its rows back with `connection_id` empty and the old connection's ids. Moving an install to another server (ADR 0095) is a backup and a restore, and then the bank has to be connected again. The new connection created every account a second time and imported its history beside the restored rows: an install with eleven synced accounts and some 2,400 synced rows would have ended with twenty-three accounts and the history twice, the restored copies holding the categories, notes and splits the person gave them.

The provider's new ids cannot be compared with the old ones: a Pluggy item connected again is a new item, with new ids for its accounts and transactions.

## Decision

- When a connection is created (`handle_oauth_callback`, not a reconnect), each account it reports takes a restored account instead of a new row when exactly one matches. Restored means in the workspace, open, with an `external_id` (it was synced once) and no connection. It matches on type, currency and the last four digits; when several accounts share those digits (a bank's checking and investment accounts often do) the same name, case and spacing aside, breaks the tie; by name (case and spacing aside) only when neither side has digits. A key that more than one incoming or more than one restored account holds matches nothing. The account keeps what the person set (name, card days, limit) and takes the new connection's identity. `backend/app/services/restored_account_service.py` (`restored_accounts_for`, `adopt`).
- The first import of a taken account reuses a restored row for an entry the provider sends again under a new id: a synced row with the same date, amount, type, status and provider text (its original description), each row taken by one entry at most, so two equal purchases on one day stay two. The row takes the new id (`find_restored_twin`, then `_merge_sync_metadata`) and keeps its category, notes and splits, so later syncs find it by id.
- A bank that keeps its transaction ids between connections sends a restored row again under the id it already has (the banks of a restored account's own history do, as Open Finance ones seem to). `find_restored_twin` first takes the row of the same account that already holds the entry's `external_id`, whatever its text says; only then does it look for the same date, amount, type, status and text under another id. Without that, the first import added a second row beside every restored one.
- Everything less than certain falls back to what happened before: the account or the row is created. A duplicate shows and can be deleted; a wrong merge would mix two histories without a trace.
- The first read of the bank can also be made by a sync (the first import failed, say on a timeout, and a retry or the scheduler runs the sync, or a sync wins the first-import lock). Connecting records the restored accounts in the connection's `settings` (`restored_account_ids`); until the first read ends, whichever path makes it pairs the rows the same way, and the key is removed when that read finishes. Without it that sync added every restored row a second time.
- The opening balance is rewritten as on any import, against the restored rows too, so it is not doubled.

## Consequences

- Restoring before connecting the bank is the order that works; a bank connected first makes its own accounts, and the restore then brings the old ones beside them (the restore goes into a new workspace, so nothing is lost).
- Entries whose text the bank changed between the two connections land a second time and are left for the person to delete. 
- Manual accounts, closed accounts and accounts another connection holds are never taken.

## Enforced by

`backend/tests/test_restored_accounts.py`: the whole path (synced rows, backup, restore into a new workspace, connect again) ends with each account and row once, the rows keeping their category and notes and the opening balance not doubled; equal entries are taken one for one; an entry with other text is not taken; two restored accounts with the same digits are left alone; manual, closed, otherwise connected and accounts of another type, currency or number are never taken; the name matches only where neither side has digits; the same name breaks a tie between accounts that share their digits; a bank that keeps its ids does not add the restored rows again; a sync that reads the history after a failed first import pairs the rows and leaves no `restored_account_ids` behind.
