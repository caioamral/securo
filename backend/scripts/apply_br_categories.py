#!/usr/bin/env python3
"""Add a Brazilian category pack (21 groups, 119 categories) to one workspace.

Must run inside the backend container (needs app module access):
    docker compose exec backend python scripts/apply_br_categories.py --email you@example.com

Options:
    --email TEXT   Owner of the workspace to fill (required)
    --dry-run      Show what would be created without writing anything

Safe to run more than once: a group is matched by name (ignoring case) and a
category by exact name inside its group, so nothing is duplicated and nothing
that already exists is changed or deleted. The groups for transfers, card
payments and investments mark their categories ``treat_as_transfer`` so they
never count as income or expense.
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

# Allow running from repo root or backend root
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import func, select

from app.core.database import async_session_maker
from app.models.category import Category
from app.models.category_group import CategoryGroup
from app.models.user import User
from app.models.workspace import WorkspaceMember

DATA_FILE = Path(__file__).parent / "data" / "br_categories.json"


async def apply(email: str, dry_run: bool) -> int:
    pack = json.loads(DATA_FILE.read_text(encoding="utf-8"))["groups"]

    async with async_session_maker() as session:
        user = (
            await session.execute(select(User).where(func.lower(User.email) == email.lower()))
        ).scalar_one_or_none()
        if user is None:
            print(f"No user with email {email!r}.", file=sys.stderr)
            return 1

        # The user's own workspace: the first one they own.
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

        groups = {
            g.name.casefold(): g
            for g in (
                await session.execute(
                    select(CategoryGroup).where(CategoryGroup.workspace_id == workspace_id)
                )
            ).scalars()
        }
        existing = {
            (c.group_id, c.name)
            for c in (
                await session.execute(
                    select(Category).where(Category.workspace_id == workspace_id)
                )
            ).scalars()
        }
        position = max((g.position for g in groups.values()), default=-1) + 1

        new_groups = new_categories = 0
        for spec in pack:
            group = groups.get(spec["name"].casefold())
            if group is None:
                group = CategoryGroup(
                    user_id=user.id,
                    workspace_id=workspace_id,
                    name=spec["name"],
                    icon=spec["icon"],
                    color=spec["color"],
                    position=position,
                )
                position += 1
                session.add(group)
                await session.flush()
                groups[spec["name"].casefold()] = group
                new_groups += 1

            for name in spec["categories"]:
                if (group.id, name) in existing:
                    continue
                session.add(
                    Category(
                        user_id=user.id,
                        workspace_id=workspace_id,
                        group_id=group.id,
                        name=name,
                        icon=spec["icon"],
                        color=spec["color"],
                        treat_as_transfer=spec["treat_as_transfer"],
                    )
                )
                new_categories += 1

        if dry_run:
            await session.rollback()
            print(f"[dry-run] would create {new_groups} groups and {new_categories} categories.")
        else:
            await session.commit()
            print(f"Created {new_groups} groups and {new_categories} categories.")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--email", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    sys.exit(asyncio.run(apply(args.email, args.dry_run)))


if __name__ == "__main__":
    main()
