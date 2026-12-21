"""Import a bank statement through the assistant (ADR 0136).

Does what the Import screen does (`POST /api/transactions/import/preview` and
`/import`), through the same parsers and the same `import_service`: OFX/QFX,
QIF, CAMT and CSV, the same duplicate detection against the account's rows, the
same rules, and an import log the person can undo from the import history.

Like every `propose_*` tool it only previews, unless an external client confirms
with `apply=true` (see `proposals.py`). The preview is a real dry run: the
import runs up to its commit and is rolled back, so the counts of rows that
would land and rows skipped as duplicates are exactly what `apply=true` writes.
"""
from __future__ import annotations

import base64
import binascii
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import MoneyOutOfRange
from app.models.import_log import ImportLog
from app.services import account_service, import_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_MAX_BYTES = 1_500_000
_SAMPLE = 10


class _DryRunDone(Exception):
    """Raised from the import's last hook, before its commit."""


def _decode(content: str | None, content_base64: str | None) -> bytes | str:
    """The file's bytes, or an error message."""
    if content and content_base64:
        return "send either content or content_base64, not both"
    if content_base64:
        try:
            raw = base64.b64decode(content_base64, validate=False)
        except (binascii.Error, ValueError):
            return "content_base64 is not valid base64"
    elif content:
        raw = content.encode("utf-8")
    else:
        return "content or content_base64 is required"
    if not raw.strip():
        return "the file is empty"
    if len(raw) > _MAX_BYTES:
        return f"the file is larger than {_MAX_BYTES // 1000} KB; import it in parts or use the Import screen"
    return raw


def _row(t: Any) -> dict[str, Any]:
    return {
        "date": t.date.isoformat(),
        "description": t.description,
        "amount": num(t.amount),
        "type": t.type,
        "currency": t.currency,
        "excluded": bool(t.excluded),
    }


@tool(
    name="propose_import_transactions",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for importing a bank or card statement file into an account, the "
        "way the Import screen does. Send the file's text as `content` (OFX/QFX, QIF, CAMT "
        "XML or CSV) or, for a file that is not UTF-8 text, as `content_base64`, with its "
        "`filename` (the extension picks the format; without a known one the formats are "
        "tried in turn). PDFs and images are not read here. The preview parses the file "
        "and runs the import up to its end without saving: `would_import` rows land, "
        "`would_skip_duplicates` match rows the account already has (same date, amount "
        "and text, or the same bank id) and are not written again, so a statement that "
        "overlaps what a sync already brought is safe. Rules and categorization run as "
        "they do on any import. For a CSV whose columns are not recognized the answer "
        "has `needs_column_mapping` with the file's `csv_columns`: call again with "
        "`column_mapping` (Securo field -> CSV header, e.g. {\"date\": \"Data\", "
        "\"description\": \"Histórico\", \"amount\": \"Valor\"}), or `inflow_column` and "
        "`outflow_column` when credits and debits are in separate columns. Use "
        "`date_format` (e.g. '%d/%m/%Y') when day and month are ambiguous and "
        "`flip_amount` when the file writes expenses as positive. Always show the user "
        "the period, counts and sample before applying. An applied import can be undone "
        "from the import history (`import_log_id`). Account ids come from list_accounts."
    ),
    parameters={
        "type": "object",
        "properties": {
            "account_id": {"type": "string", "format": "uuid"},
            "filename": {
                "type": "string",
                "description": "Name of the file with its extension, e.g. 'fatura-nov.ofx'.",
            },
            "content": {"type": "string", "description": "The file's text."},
            "content_base64": {
                "type": "string",
                "description": "The file's bytes in base64, instead of content.",
            },
            "date_format": {"type": "string"},
            "flip_amount": {"type": "boolean", "default": False},
            "inflow_column": {"type": "string"},
            "outflow_column": {"type": "string"},
            "column_mapping": {
                "type": "object",
                "additionalProperties": {"type": "string"},
                "description": "Securo field -> CSV header, for a CSV that is not mapped on its own.",
            },
            "detect_duplicates": {
                "type": "boolean",
                "default": True,
                "description": (
                    "Skip rows the account already has. Only a CSV can turn it off; "
                    "OFX, QIF and CAMT always check."
                ),
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["account_id", "filename"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "import"],
)
async def propose_import_transactions(
    *,
    session: AsyncSession,
    ctx: CallContext,
    account_id: str,
    filename: str,
    content: str | None = None,
    content_base64: str | None = None,
    date_format: str | None = None,
    flip_amount: bool = False,
    inflow_column: str | None = None,
    outflow_column: str | None = None,
    column_mapping: dict[str, str] | None = None,
    detect_duplicates: bool = True,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    try:
        acc_id = parse_uuid(account_id)
    except (ValueError, AttributeError, TypeError):
        acc_id = None
    if acc_id is None:
        return {"error": "invalid account_id"}
    account = await account_service.get_account(session, acc_id, ws_id)
    if account is None:
        return {"error": "account not found"}

    raw = _decode(content, content_base64)
    if isinstance(raw, str):
        return {"error": raw}
    filename = (filename or "").strip()
    if import_service.is_document_file(filename, raw):
        return {
            "error": (
                "PDF and image files are not statement formats. Ask the user for the "
                "statement as OFX, CSV, XLSX, QIF or CAMT."
            )
        }

    try:
        parsed = import_service.parse_import_file(
            raw, filename,
            date_format=date_format,
            flip_amount=flip_amount,
            inflow_column=inflow_column,
            outflow_column=outflow_column,
            column_mapping=column_mapping,
        )
    except Exception as exc:  # parsers raise many kinds of errors on a bad file
        return {"error": f"could not read the file: {exc}"}

    preview: dict[str, Any] = {
        "kind": "import_transactions",
        "account": {"id": str(account.id), "name": account.name, "type": account.type, "currency": account.currency},
        "filename": filename,
        "detected_format": parsed.detected_format,
        "apply_endpoint": "POST /api/transactions/import",
    }
    if parsed.parse_error:
        return {
            **preview,
            "needs_column_mapping": True,
            "parse_error": parsed.parse_error,
            "csv_columns": import_service.detect_csv_columns(raw),
        }

    rows = [t for t in parsed.transactions if not t.excluded]
    if not rows:
        return {**preview, "error": "the file has no transactions to import", "failed_rows": _failed(parsed)}
    dates = [t.date for t in rows]
    preview.update(
        {
            "parsed_count": len(rows),
            "period": {"from": min(dates).isoformat(), "to": max(dates).isoformat()},
            "total_credit": num(sum(t.amount for t in rows if t.type == "credit")),
            "total_debit": num(sum(t.amount for t in rows if t.type == "debit")),
            "sample": [_row(t) for t in rows[:_SAMPLE]],
            "failed_rows": _failed(parsed),
        }
    )

    if _can_apply(ctx, apply):
        try:
            imported, skipped, excluded, log_id = await import_service.import_transactions(
                session, ws_id, ctx.user_id, acc_id, parsed.transactions, "import",
                filename=filename, detected_format=parsed.detected_format,
                detect_duplicates=detect_duplicates,
            )
        except (import_service.ImportCategoryNotFound, MoneyOutOfRange) as exc:
            await session.rollback()
            return {**preview, "error": str(exc)}
        return {
            **preview,
            "applied": True,
            "imported": imported,
            "skipped_duplicates": skipped,
            "excluded": excluded,
            "import_log_id": str(log_id),
            "undo": "The import can be undone from the import history (Import screen).",
        }

    landed: dict[str, int] = {}

    async def _stop(import_log_id) -> None:
        count = (
            await session.execute(select(ImportLog.transaction_count).where(ImportLog.id == import_log_id))
        ).scalar_one()
        landed["n"] = int(count or 0)
        raise _DryRunDone

    try:
        await import_service.import_transactions(
            session, ws_id, ctx.user_id, acc_id, parsed.transactions, "import",
            filename=filename, detected_format=parsed.detected_format,
            detect_duplicates=detect_duplicates, before_commit=_stop,
        )
    except _DryRunDone:
        pass
    except (import_service.ImportCategoryNotFound, MoneyOutOfRange) as exc:
        await session.rollback()
        return {**preview, "error": str(exc)}
    finally:
        await session.rollback()

    would_import = landed.get("n", 0)
    preview["would_import"] = would_import
    preview["would_skip_duplicates"] = len(rows) - would_import
    return preview


def _failed(parsed: import_service.ParsedImportFile) -> list[dict[str, Any]]:
    return [
        {"line": f.line_number, "description": f.description, "reason": f.error_reason}
        for f in parsed.failed_rows[:_SAMPLE]
    ]
