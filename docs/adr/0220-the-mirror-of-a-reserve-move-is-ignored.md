# 0220. The mirror of a reserve move is ignored

- Status: Accepted
- Date: 2026-12-23
- Amends: [0202](0202-a-reserve-is-measured-by-the-rows-that-name-it.md)

## Context

Mercado Pago writes each move into or out of a reserve (cofrinho) as two rows on the account, of the same amount on the same day: the one that names the reserve and its mirror, on the other side. ADR 0202 links the first to the reserve's asset and leaves the mirror alone.

The mirror is the reserve's side of the move. The balance the bank reports for the account leaves the reserves out, so only the named row moved it. With both rows counted they cancel out, and every balance walked back from today's (the dashboard's past balance, the net worth history, the Cash screen's past months and the current month's result) reads as if the money had never gone into the reserves: off by the net amount put in since that day, enough to turn an account's past negative.

## Decision

- **The sync marks the mirror ignored** (`reserve_contribution_service.match`, after each sync), on the accounts that have a reserve. An ignored row is in no balance and no total, and stays listed.
- **A mirror is narrowly told.** It has the move's words on the other side (a deposit's as a credit, a withdrawal's as a debit), with the reserve's name or without it, and a named row of the same day and amount beside it. Each named row takes one, the one with its name first. A row in a transfer pair or linked to an asset is never taken, and a row the person ignored does not claim one.
- **Each mirror is marked once** (`reserve_mirror` in `raw_data`). One the person brings back stays, and no other row is taken in its place.
- **The opening balance is rewritten** for an account whose mirrors were marked, since it was computed with them in.
- **The rows stored before this are covered by the same step**, which reads the whole history. There is no migration.

## Alternatives considered

- **Leave the mirror out inside each balance read.** Every read that sums rows (dashboard, net worth, cash plan, account history, MCP) would have to know a bank's wording.
- **Delete the mirror, or never import it.** The next sync would bring it back, and the person could not see or undo what was done.
- **Add the reserves back into past balances.** It needs each reserve's value on every past day, which the history of a reserve opened before the account's first row does not give.

## Consequences

- Past balances change after the first sync that runs this. Today's balance, income and expense do not: the mirrors were filed as transfers. One filed as income or spending stops counting as such.
- The month's done lines on the Cash screen no longer list the mirrors as money moving.
- Only Mercado Pago's wording is known, as in ADR 0202.
