"""Notifications by email (ADR 0110): the first channel outside the app.

Registered by `notification_channels._register_configured` only with
NOTIFICATION_EMAIL_ENABLED on, which needs EMAIL_ENABLED: it sends through the
same provider as password recovery (SMTP or Resend, ADR 0044, 0046). It reaches
a person at their account's email, and writes the text itself, in English or
Portuguese like the other messages, from the facts the notification keeps.
"""
from __future__ import annotations

import smtplib
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.user import User
from app.services import email_service
from app.services.notification_channels import Channel, Message, Refused

EMAIL = "email"

_Text = Callable[[dict[str, Any], str], tuple[str, str]]


def _money(amount: Any, currency: Any, language: str) -> str:
    try:
        value = Decimal(str(amount)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return f"{currency or ''} {amount}".strip()
    text = f"{abs(value):,.2f}"
    if language == "pt":
        text = text.replace(",", "_").replace(".", ",").replace("_", ".")
    sign = "-" if value < 0 else ""
    symbol = "R$" if currency == "BRL" else str(currency or "")
    return f"{sign}{symbol} {text}".strip()


def _date(value: Any, language: str) -> str:
    try:
        day = date.fromisoformat(str(value)[:10])
    except ValueError:
        return str(value)
    return day.strftime("%d/%m/%Y" if language == "pt" else "%Y-%m-%d")


def _month(value: Any, language: str) -> str:
    try:
        day = date.fromisoformat(str(value)[:10])
    except ValueError:
        return str(value)
    return day.strftime("%m/%Y" if language == "pt" else "%Y-%m")


def _pick(language: str, en: str, pt: str) -> str:
    return pt if language == "pt" else en


def _budget(data: dict[str, Any], lang: str) -> tuple[str, str]:
    name, threshold = data.get("name", ""), int(data.get("threshold", 0) or 0)
    actual = _money(data.get("actual"), data.get("currency"), lang)
    budget = _money(data.get("budget"), data.get("currency"), lang)
    month = _month(data.get("month"), lang)
    if threshold >= 100:
        subject = _pick(lang, f"Budget for {name} reached", f"Orçamento de {name} estourado")
    else:
        subject = _pick(lang, f"{name} is at {threshold}% of its budget", f"{name} chegou a {threshold}% do orçamento")
    body = _pick(
        lang,
        f"In {month}, {actual} were spent in {name}, against a budget of {budget}.",
        f"Em {month}, foram gastos {actual} em {name}, de um orçamento de {budget}.",
    )
    return subject, body


def _recurring(data: dict[str, Any], lang: str) -> tuple[str, str]:
    name, day = data.get("name", ""), _date(data.get("date"), lang)
    return (
        _pick(lang, f"Bill not recorded: {name}", f"Conta não lançada: {name}"),
        _pick(
            lang,
            f"{name} was due on {day} and has not been recorded yet. Check whether it was paid.",
            f"{name} vencia em {day} e ainda não foi lançada. Confira se foi paga.",
        ),
    )


def _invoice(data: dict[str, Any], lang: str) -> tuple[str, str]:
    name, day = data.get("name", ""), _date(data.get("date"), lang)
    amount = _money(data.get("amount"), data.get("currency"), lang)
    return (
        _pick(lang, f"Invoice overdue: {name}", f"Fatura vencida: {name}"),
        _pick(lang, f"{amount} was due on {day}.", f"{amount} venceu em {day}."),
    )


def _connection(data: dict[str, Any], lang: str) -> tuple[str, str]:
    name = data.get("name", "")
    return (
        _pick(lang, f"{name} stopped syncing", f"{name} parou de sincronizar"),
        _pick(
            lang,
            "New transactions from this connection are not coming in. Open it in the app to reconnect.",
            "As transações novas dessa conexão não estão chegando. Abra-a no app para reconectar.",
        ),
    )


def _backup(data: dict[str, Any], lang: str) -> tuple[str, str]:
    day = _date(data.get("failed_at"), lang)
    return (
        _pick(lang, "A scheduled backup failed", "Um backup agendado falhou"),
        _pick(lang, f"The backup of {day} did not finish.", f"O backup de {day} não terminou."),
    )


def _bill_due(data: dict[str, Any], lang: str) -> tuple[str, str]:
    name, day = data.get("name", ""), _date(data.get("date"), lang)
    amount = _money(data.get("amount"), data.get("currency"), lang)
    if data.get("source") == "card":
        return (
            _pick(lang, f"{name} bill due on {day}", f"Fatura do {name} vence em {day}"),
            _pick(lang, f"The {name} bill of {amount} is due on {day}.", f"A fatura do {name}, de {amount}, vence em {day}."),
        )
    return (
        _pick(lang, f"{name} due on {day}", f"{name} vence em {day}"),
        _pick(lang, f"{name}, {amount}, is due on {day}.", f"{name}, de {amount}, vence em {day}."),
    )


def _large(data: dict[str, Any], lang: str) -> tuple[str, str]:
    name, day = data.get("name", ""), _date(data.get("date"), lang)
    amount = _money(data.get("amount"), data.get("currency"), lang)
    return (
        _pick(lang, f"Large expense: {amount} at {name}", f"Gasto alto: {amount} em {name}"),
        _pick(
            lang,
            f"{amount} at {name} on {day}, among your largest expenses of the last 90 days.",
            f"{amount} em {name} no dia {day}, entre os seus maiores gastos dos últimos 90 dias.",
        ),
    )


def _month_close(data: dict[str, Any], lang: str) -> tuple[str, str]:
    month = _month(data.get("month"), lang)
    return (
        _pick(lang, f"Time to close {month}", f"Hora de fechar {month}"),
        _pick(
            lang,
            f"{month} is over. Close it to compare it with its budget and set up next month's.",
            f"{month} acabou. Feche o mês para comparar com o orçamento e montar o do próximo.",
        ),
    )


def _budget_missing(data: dict[str, Any], lang: str) -> tuple[str, str]:
    month = _month(data.get("month"), lang)
    return (
        _pick(lang, f"No budget for {month} yet", f"O orçamento de {month} ainda não foi definido"),
        _pick(
            lang,
            f"The month is ending and {month} has no budget. Set it up so the month starts with a plan.",
            f"O mês está acabando e {month} ainda não tem orçamento. Monte-o para o mês começar com um plano.",
        ),
    )


def _number_varied(data: dict[str, Any], lang: str) -> tuple[str, str]:
    figures = data.get("figures") or []
    first = figures[0] if figures else {}
    percent = first.get("percent", "")
    return (
        _pick(lang, "A figure on your screens moved a lot", "Um número das suas telas mudou bastante"),
        _pick(
            lang,
            f"One of the top figures changed by {percent}% since the last time it was kept. Open the screen's history to see when.",
            f"Um dos números do topo mudou {percent}% desde a última vez em que foi guardado. Abra o histórico da tela para ver quando.",
        ),
    )


def _count(en_subject: str, pt_subject: str, en_body: str, pt_body: str) -> _Text:
    def text(data: dict[str, Any], lang: str) -> tuple[str, str]:
        count = data.get("count", "")
        return (
            _pick(lang, en_subject, pt_subject).format(count=count),
            _pick(lang, en_body, pt_body).format(count=count),
        )

    return text


def _routine(data: dict[str, Any], lang: str) -> tuple[str, str]:
    # The title is the agent's own sentence, already in the person's language (ADR 0070).
    routine = data.get("routine", "")
    return str(data.get("title", "")), _pick(lang, f"Report of the routine {routine}.", f"Relatório da rotina {routine}.")


_TEXTS: dict[str, _Text] = {
    "budget_threshold": _budget,
    "recurring_failed": _recurring,
    "invoice_overdue": _invoice,
    "connection_error": _connection,
    "backup_failed": _backup,
    "agent_routine": _routine,
    "bill_due": _bill_due,
    "large_transaction": _large,
    "month_close_pending": _month_close,
    "budget_missing": _budget_missing,
    "number_varied": _number_varied,
    "flag_overdue": _count(
        "{count} flagged transactions are overdue",
        "{count} transações marcadas estão atrasadas",
        "They were flagged to be looked at again and the date has passed.",
        "Elas foram marcadas para rever e a data já passou.",
    ),
    "reconciliation_pending": _count(
        "{count} matches waiting for review",
        "{count} conciliações esperando revisão",
        "Transactions that may be the same are waiting for you to confirm.",
        "Transações que podem ser a mesma esperam sua confirmação.",
    ),
    "category_suggestions": _count(
        "{count} category suggestions waiting",
        "{count} sugestões de categoria esperando",
        "The assistant suggested categories for transactions no rule matched.",
        "O assistente sugeriu categorias para transações que nenhuma regra pegou.",
    ),
    "recurring_detected": _count(
        "{count} new recurring transactions found",
        "{count} novas recorrências encontradas",
        "They were created from patterns in your transactions. Remove any that is not really recurring.",
        "Foram criadas a partir de padrões nas suas transações. Remova as que não forem recorrentes de verdade.",
    ),
}

#: Where in the app each kind gets looked at, as the bell's own links.
_PATHS: dict[str, str] = {
    "budget_threshold": "/budgets",
    "recurring_failed": "/recurring",
    "connection_error": "/accounts",
    "flag_overdue": "/transactions?flagged=overdue",
    "reconciliation_pending": "/rules?tab=queue",
    "category_suggestions": "/rules?tab=queue",
    "backup_failed": "/backups",
    "account_closing": "/backups",
    "recurring_detected": "/recurring?source=detected",
    "bill_due": "/recurring",
    "large_transaction": "/transactions",
    "number_varied": "/recurring",
}


def _path(kind: str, data: dict[str, Any]) -> str:
    if kind == "invoice_overdue" and data.get("invoice_id"):
        return f"/invoices/{data['invoice_id']}"
    if kind in ("group_expense", "group_settlement") and data.get("group_id"):
        return f"/groups/{data['group_id']}"
    if kind == "bill_due" and data.get("source") == "card" and data.get("account_id"):
        return f"/accounts/{data['account_id']}"
    if kind == "month_close_pending" and data.get("month"):
        return f"/budgets/close/{str(data['month'])[:7]}"
    if kind == "budget_missing" and data.get("month"):
        return f"/budgets?month={str(data['month'])[:7]}"
    if kind == "number_varied":
        return "/debts" if data.get("screen") == "get_installments" else "/recurring"
    return _PATHS.get(kind, "/notifications")


def _one_line(text: str) -> str:
    """A line break in a header makes the send fail, or worse."""
    return " ".join(text.split())[:200]


def compose(message: Message) -> email_service.Email:
    settings = get_settings()
    lang = email_service.template_language(message.locale)
    text = _TEXTS.get(message.kind)
    if text is not None:
        subject, body = text(message.data, lang)
    else:
        subject = _pick(lang, "You have a new notification", "Você tem um novo aviso")
        body = _pick(lang, "Something in your finances needs a look.", "Algo nas suas finanças pede atenção.")
    base = settings.frontend_url.rstrip("/")
    link = f"{base}{_path(message.kind, message.data)}"
    stop = f"{base}/notifications?tab=preferences"
    footer = _pick(
        lang,
        f"You get this email because you turned it on in {settings.app_name}. To stop, change it here:\n{stop}",
        f"Você recebe este e-mail porque ativou este aviso no {settings.app_name}. Para parar, mude aqui:\n{stop}",
    )
    return email_service.Email(
        to=message.user.email,
        subject=_one_line(f"{settings.app_name}: {subject}"),
        text=f"{body}\n\n{_pick(lang, 'Open in the app', 'Abrir no app')}:\n{link}\n\n--\n{footer}\n",
    )


class EmailChannel(Channel):
    name = EMAIL

    async def reaches(self, session: AsyncSession, user: User) -> bool:
        return bool(user.email) and "@" in user.email

    async def send(self, session: AsyncSession, message: Message) -> None:
        try:
            await email_service.send_email(compose(message))
        except email_service.EmailDisabled as exc:
            raise Refused("email_disabled") from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            # A rate limit or a provider error passes; anything else the provider refused for good.
            if code == 429 or code >= 500:
                raise
            raise Refused(f"http_{code}") from exc
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused) as exc:
            raise Refused(type(exc).__name__) from exc

