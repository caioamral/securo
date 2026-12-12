# 0116. Numbers are compared before and after a calculation changes

- Status: Accepted
- Date: 2026-12-12

## Context

A change to what counts as income, to a balance, a bill, a budget or a rate can move numbers on screens nobody touched. The tests do not notice: each pins the case its author thought of, and a number a test expects is, by construction, the number the new code gives. Reviewers read code, not the figures it produces. A wrong figure in a personal finance app is worse than a crash, because it is believed.

## Decision

- **A change that can move a number is measured before and after.** The same fixed world (`demo`, the public demo's fictional life, and `edge`, a small world of edge cases: another currency, transfers with and without category, a refund, the turn of a month, a card's closing day, a category with money in and out apart) is read on the main branch and on the branch, with "today" frozen, through the real routes. `backend/scripts/qa_snapshot.py` writes the answers (ids replaced by names so runs compare); `backend/scripts/qa_diff.py` lists every difference with its delta and percent, rows that came in or went out, fields that appeared or went, and exits non-zero until each is explained.
- **Every difference is explained or fixed.** Expected ones are checked by an independent calculation; unexpected ones are investigated; a case the worlds do not cover is added to them. A snapshot is never edited to pass.
- **It looks past the numbers**: which rows enter a total, classification, the date or period a value falls in, currency, agreement between screens, the shape of the answer, counts and order, stored data after a migration, the rendered screen and the cost of the read.
- **Invariants run on every snapshot** (`backend/tests/qa_support/invariants.py`), and in the suite: net is income minus expense, cash on the dashboard is the sum of the accounts, transfers cancel out, spending by category adds up to 100%, and so on. A bug that showed two numbers disagreeing adds its invariant.
- **The pull request carries the result** in a "Verificação de números" section, and the `qa-numeros` skill (`.claude/skills/qa-numeros/SKILL.md`, versioned) tells an agent the routine.

## Consequences

- A pull request that touches calculations takes a few minutes more and says what moved and why; one that moves nothing says so with the worlds it ran.
- The worlds are small and run on SQLite: what they do not contain, and what depends on PostgreSQL, is checked by hand and said in the pull request.
- Lists of objects are sorted before they are saved, so a change of order alone is not reported.

## Enforced by

`tests/test_qa_snapshot.py`: the diff finding a changed number, a missing item and a removed field, matching by name and not position, failing until every difference is allowed, two runs of the same code writing the same file, and the invariants failing on a net or a cash balance that disagrees.
