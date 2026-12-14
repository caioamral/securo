# 0148. An imported line and a stepped price do not end a card subscription

- Status: Accepted
- Date: 2026-12-14
- Amends: ADR 0108, ADR 0117

## Context

After old card bills were imported from a file, three plans left the Subscriptions list and showed as habits: a life insurance (Azos), a digital subscription (EFI) and three pet-care plans (Petlove, billed on the 10th, 11th and 21st).

The detector reads the seller after the "*" of a card line and refuses a monthly plan whose lines carry more than one seller, so a marketplace's different sellers at one price are not one subscription. A statement file prints the line cut short ("AZOS SEGUROS*AZOS SEGU"); the bank's sync prints it with the city and country ("... RECIFE BRA"). The two spellings were read as two sellers.

Separately, a plan whose price stepped twice (EFI: 29, then 65, then 38) needed six months to be told from a bill that varies, though four monthly charges with prices that never came back to an earlier one are a plan.

## Decision

- A seller whose name is the start of another's, word by word, is that seller (`_sellers` in `app/services/card_recurring_service.py`). Names that only share letters stay two.
- A monthly brand from one seller whose prices only stepped, each in one stretch and none coming back, is a subscription from four months (`STEPPED_PLAN_MIN_MONTHS`, `_months_to_tell_a_plan`), at its current price. A bill whose prices come back still needs half a year, and one step still needs three months.

## Consequences

- The three plans return to Subscriptions, and their cost returns to the planning screens that read them (budget suggestions, month close, the cash plan's card estimates).
- A charge that changes its billing processor and its name (Azos then `VINDI *AZOSSEGUROS`) is still another brand; naming one payee for both joins them.
- The QA snapshot (`demo`, `edge`) does not move.
