# 0231. A fill reads free shares as the bonus issue they are, and a ledger in today's units in its own units

- Status: Accepted
- Date: 2026-12-24
- Origin: fork (card i90, holdings imported from a B3 statement)
- Amends: [0211](0211-filled-in-holding-values.md)

## Context

ADR 0211 requires every split the market source reports while shares were held to be recorded in the ledger as a split. The B3 statement (ADR 0167) never records one, because a holding a bank syncs refuses split orders:

- a bonus issue ("bonificação em ativos"), which Yahoo reports as a split of 1.04 or 1.1, becomes a buy at no cost of the shares received;
- a split ("desdobro") or reverse split ("grupamento") restates the earlier trades in today's units.

So a holding whose shares went through either was refused, with `split_missing` or `adjusted_units`, and the advice it gave (record the split) could not be followed. Common Brazilian shares do one or the other almost every year.

## Decision

- **Free shares are the bonus issue.** A source split no recorded split matches is taken as recorded when the ledger has shares bought at a price of zero up to a week from it (`MAX_CLOSE_LAG`, the rule for splits) and in the quantity the ratio gives: shares held the day before × (ratio − 1), or that without its fraction, which a broker may leave out. Each day's free shares stand for one split. A buy with no known price is not free shares. The days between the ex-date and the credit are in two units and get no value, as with a split dated differently.
- **A ledger in today's units is filled in today's units.** When the trades agree with the closes divided by the splits the ledger lacks, each day is filled with that divided close, so shares × price is what the holding was worth. The other checks (first value, amount the bank reports, earlier fills, tolerance) then run on the same divided closes.
- **Only when the trades prove it.** For each missing split, the trades before it must agree with the closes divided by it and disagree with the closes not divided by it. A ratio within the tolerance (a 10% bonus nobody recorded) fits both readings: it is still refused with `adjusted_units`, as is a split no priced trade precedes. A ledger in the units of its day that lacks a split is still `split_missing`.
- The B3 import and the trades it already wrote do not change.

## Consequences

- For such a holding, `AssetValue.price` on a filled-in day before the split is the price of one of the ledger's shares, not the quote of that day. ADR 0211 left this out to keep one meaning for the column; the amount is what every reader needs right, and the readers value a filled-in day as the ledger's shares × that price.
- Filled-in days follow the ledger's units at the time of the fill. If the split is recorded later, or a later split restates the trades again, the values already filled in are in the old units: filling again answers `mismatch`, and removing the filled-in values and filling again repairs them. Values filled in as quoted already had this limit with a statement that restates trades.
- A position closed before a split, and so not held on its day, needs nothing recorded, as before.

## Enforced by

`backend/tests/test_price_history_backfill.py`: free shares of 4%, 10% and with a fraction, credited or left out; one share too many or too few, too far from the ex-date or with no price, refused; two bonuses each with its own shares; a restated split, alone, after a recorded one and with a bonus; a ratio too small to tell; and the return of a share that only split and gave a bonus, which is zero every day.
