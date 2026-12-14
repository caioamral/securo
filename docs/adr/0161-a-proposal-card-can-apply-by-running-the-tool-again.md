# 0161. A proposal card can apply by running the tool again

- Status: Accepted
- Date: 2026-12-14
- Extends: [0014](0014-ai-agents-module.md)

## Context

Inside Securo a `propose_*` tool only previews; the person applies it from a card in the chat, and the card calls the REST route of the same change. 21 proposal kinds (closing a month, splitting loan payments, linking bills and payments to an asset, importing a statement, category and loan edits, allocation targets and others) had no card, because each writes through several services and a hand-written REST call per kind would have copied what the tool already does. An external MCP client applies the same proposals with `apply=true`.

## Decision

- `POST /api/agents/proposals/apply` takes `{tool, arguments}` and runs that proposal tool with `apply=true` through `call_tool`, as an external client does: the module gate, the role check and the workspace binding are the MCP's own. Only the tools in `APPLIED_BY_THE_TOOL` (`backend/app/agents/api/proposals.py`) are accepted, and the route needs `current_writable_workspace`.
- The 21 kinds' cards send back the tool and the arguments the assistant used (`frontend/src/lib/proposal-replay.ts`, the card in `frontend/src/components/agents/proposal-card.tsx`), and show the preview's summary and first rows. A tool that answers with `error` or `applied: false` is a failed apply, not a success.
- The card and the MCP therefore write exactly the same thing, and a new proposal kind can use this path with no new REST call. Kinds that already had a REST card keep it.

## Consequences

- What is applied is what the tool computes at apply time, as for an external client; if the data moved since the preview, the tool's own checks answer.
- `NO_CARD_YET` in `tests/test_proposal_kinds_frontend.py` is empty and stays so: a new kind gets a card, by this route or by REST.
