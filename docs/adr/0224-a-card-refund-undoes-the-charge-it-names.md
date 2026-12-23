# 0224. A card refund undoes the charge it names

- Status: Accepted
- Date: 2026-12-23

## Context

A card charge and the credit that undid it leave the reports together (`refund_pairs` in `backend/app/services/card_recurring_service.py`, read by the budget report, Income × Consumption, the card bills and the detection of subscriptions and habits). The credit was given to the oldest charge of the same card and amount from ten days before to three days after it, whatever either one said.

Two purchases of the same round amount in those days are common. The refund of the second then took out the first: a real expense vanished from its category, and the purchase given back stayed as spent.

## Decision

- **A credit goes first to a charge of its own name**: same card, amount and window as before, and the same brand on the bank's line (`brand_key`), read without the words a bank adds to a refund ("Estorno Tarifa Anuidade" is "Tarifa Anuidade").
- **A credit that finds no charge of its name keeps the old rule**, the oldest charge of its amount. Banks also write a bare "Refund".
- **The bank's line is what is compared**, not the payee, which a person may have renamed on one of the two rows.

## Alternatives considered

- **Require the name.** Every refund the bank writes without one would stop pairing, and its purchase would come back as spent.
- **Prefer the closest day.** It fixes the common case by luck, and fails when a refund takes a few days and another purchase falls between.

## Consequences

- Months with such a coincidence change: the expense wrongly taken out comes back and the one given back leaves. Nothing stored changes.
- A refund with no name, or with a name no charge has, can still take the wrong charge.
