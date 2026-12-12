## What

Brief description of the changes.

## Why

Why are these changes needed?

## How to Test

Steps to verify the changes work:

1. ...
2. ...

## Related Issue

Closes #___ (or link the issue this addresses).

## Checklist

- [ ] Backend tests pass (`pytest`)
- [ ] Frontend lints clean (`npm run lint`)
- [ ] Frontend builds (`npm run build`)
- [ ] MCP updated (`backend/mcp_server/`) if the change adds or alters data, tables, routes, screens or features the assistant should see or do — see the rule in AGENTS.md — or this PR says why not
- [ ] If the change can move a number the app shows or stores: before/after comparison done with `backend/scripts/qa_snapshot.py` and `qa_diff.py` (skill `qa-numeros`, ADR 0116) and every difference explained in the PR
- [ ] Translations updated (if user-facing strings changed)
- [ ] For a large or core change, I discussed it first (issue or Discord) so we could align before the code (see [CONTRIBUTING](../CONTRIBUTING.md#before-large-or-core-changes))
