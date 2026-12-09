# 0083. The agent applies only what it is sure of

- Status: Proposed
- Date: 2026-12-09
- Extends: [0076](0076-an-agent-for-what-the-rules-miss.md)

## Context

ADR 0076's apply mode sets whatever category the model answers, however unsure it is, and leaves unanswered transactions uncategorized. A person who connects a card and gets hundreds of transactions at once cannot review them one by one, and cannot trust every guess either: "MP *AUVPESCOLA" or a bare person's name is a coin toss. They want the clear ones filed and the doubtful ones kept apart. The history also went 200 at a time, each batch started by hand.

## Decision

- **A minimum confidence, in apply mode.** `category_fallback_settings.min_confidence` (0 to 100, default 0: every answer counts, as before). The model already answers a 0-100 confidence per transaction; an answer at or above the minimum is set as before, one below it, or with none, is not. The system prompt asks for an honest confidence and says when to answer less than 90. The number is the model's own estimate, not a measured probability.
- **A "don't know" category.** `unknown_category_id` names one of the workspace's assignable categories (not hidden, not ignored, not treated as a transfer: the same rule as for the model). In apply mode, a transaction the agent is unsure of or has no answer for is filed there, with an `applied` record that keeps the agent's category guess out of it and its confidence in `confidence`, so the work is finished and the doubtful ones are one category to review. That category is never offered to the model, which only answers or leaves it to this rule. With none chosen and a minimum set, an unsure answer waits as a suggestion in Waiting for you, as in suggest mode.
- **Suggest mode is unchanged**: every answer waits for a person, whatever its confidence; neither setting applies.
- **"Categorize older ones" carries on by itself.** A run still reads at most 200 transactions (25 per request); when a run reaches that and wrote something, the task queues the next one, until the history is read. A run that wrote nothing stops, so a failure never loops. One run per workspace at a time still holds.
- **Learning.** Rows filed under the "don't know" category are not decisions of the person, so they are not read back as past decisions; a person who recategorizes one teaches nothing through this feature until a suggestion flow exists for them.

## Consequences

- Two columns on `category_fallback_settings` (migration 164); no new route, no new outbound data (ADR 0016 unchanged).
- The "don't know" rows stay filed until a person changes them; there is no queue for them yet.

## Enforced by

`backend/tests/test_category_fallback.py`: a sure answer is applied and exactly the minimum counts, an unsure or unanswered one goes to the "don't know" category with its confidence recorded, the model is never offered that category, a missing confidence is unsure once a minimum is set, without that category an unsure answer waits for a person, suggest mode ignores both settings, the settings validate (0-100, assignable category only), and the older ones requeue until read without looping.
