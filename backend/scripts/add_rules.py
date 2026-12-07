#!/usr/bin/env python3
"""Add categorization rules from a JSON file to one workspace, keeping the ones it has.

Must run inside the backend container (needs app module access):
    docker compose exec backend python scripts/add_rules.py --email you@example.com --file /tmp/rules.json

Options:
    --email TEXT        Owner of the workspace (required)
    --file PATH         Rules file (required): the format the Rules page exports,
                        {"format": "securo-categorization-rules", "rules": [...]}
                        with set_category values given by category name
    --apply-existing    Also categorize past transactions that have no category yet
    --dry-run           Show what would happen without writing anything

Unlike the Rules page import, which replaces every rule when the workspace
already has some, this only adds: a rule is skipped when one with the same name
(ignoring case) exists, or when its category is not found. Nothing is deleted,
and --apply-existing never changes a category that is already set.
"""
import argparse
import asyncio
import json
import os
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

# Allow running from repo root or backend root
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.rule import Rule
from app.schemas.rule import RuleExportPayload
from app.services import rule_service


@dataclass
class AddReport:
    created: list[str] = field(default_factory=list)
    existing: list[str] = field(default_factory=list)
    missing_category: list[tuple[str, str]] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)
    categorized: int = 0


async def add_rules(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: RuleExportPayload,
    apply_existing: bool = False,
    dry_run: bool = False,
) -> AddReport:
    """Add the payload's rules without touching the workspace's own.

    Commits only when applying them to past transactions (the service applying
    a rule commits); a dry run counts those through the read-only preview.
    """
    report = AddReport()
    taken = {
        name.casefold()
        for name in (
            await session.execute(select(Rule.name).where(Rule.workspace_id == workspace_id))
        ).scalars()
    }
    categories = {
        c.name.casefold(): str(c.id)
        for c in (
            await session.execute(select(Category).where(Category.workspace_id == workspace_id))
        ).scalars()
    }

    created: list[Rule] = []
    for incoming in payload.rules:
        if incoming.name.casefold() in taken:
            report.existing.append(incoming.name)
            continue
        actions = []
        missing = None
        for action in incoming.actions:
            data = action.model_dump()
            if data["op"] == "set_category":
                category_id = categories.get(str(data["value"]).casefold())
                if category_id is None:
                    missing = str(data["value"])
                    break
                data["value"] = category_id
            actions.append(data)
        if missing is not None:
            report.missing_category.append((incoming.name, missing))
            continue
        conditions = [c.model_dump() for c in incoming.conditions]
        try:
            await rule_service.validate_rule_definition(session, workspace_id, conditions, actions)
        except ValueError:
            report.invalid.append(incoming.name)
            continue
        rule = Rule(
            user_id=user_id,
            workspace_id=workspace_id,
            name=incoming.name,
            conditions_op=incoming.conditions_op,
            conditions=conditions,
            actions=actions,
            priority=incoming.priority,
            is_active=incoming.is_active,
        )
        session.add(rule)
        created.append(rule)
        taken.add(incoming.name.casefold())
        report.created.append(incoming.name)

    await session.flush()
    if apply_existing:
        for rule in created:
            # Only fills transactions with no category; never overwrites one.
            if dry_run:
                preview = await rule_service.preview_rule(
                    session, workspace_id, rule.conditions_op, rule.conditions, rule.actions,
                    is_active=rule.is_active, limit=1,
                )
                report.categorized += preview.will_change
            else:
                report.categorized += await rule_service.apply_single_rule(session, workspace_id, rule)
    return report


async def run(email: str, file: Path, apply_existing: bool, dry_run: bool) -> int:
    from app.core.database import async_session_maker
    from app.models.user import User
    from app.models.workspace import WorkspaceMember

    payload = RuleExportPayload.model_validate(json.loads(file.read_text(encoding="utf-8")))

    async with async_session_maker() as session:
        user = (
            await session.execute(select(User).where(func.lower(User.email) == email.lower()))
        ).scalar_one_or_none()
        if user is None:
            print(f"No user with email {email!r}.", file=sys.stderr)
            return 1
        workspace_id = (
            await session.execute(
                select(WorkspaceMember.workspace_id)
                .where(WorkspaceMember.user_id == user.id, WorkspaceMember.role == "owner")
                .order_by(WorkspaceMember.joined_at)
                .limit(1)
            )
        ).scalar_one_or_none()
        if workspace_id is None:
            print("This user does not own a workspace.", file=sys.stderr)
            return 1

        report = await add_rules(session, workspace_id, user.id, payload, apply_existing, dry_run)

        for name, category in report.missing_category:
            print(f"  category not found, skipped: {name} -> {category}")
        for name in report.invalid:
            print(f"  invalid rule, skipped: {name}")
        prefix = "[dry-run] would add" if dry_run else "Added"
        print(
            f"{prefix} {len(report.created)} rules; {len(report.existing)} already existed; "
            f"{len(report.missing_category)} without a category; {len(report.invalid)} invalid."
        )
        if apply_existing:
            print(f"{'[dry-run] would categorize' if dry_run else 'Categorized'} {report.categorized} past transactions.")
        if dry_run:
            await session.rollback()
        else:
            await session.commit()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--email", required=True)
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--apply-existing", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.email, args.file, args.apply_existing, args.dry_run)))


if __name__ == "__main__":
    main()
