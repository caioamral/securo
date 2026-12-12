"""Notifications by email (ADR 0110): the channel, its texts and its switch."""
import json
import smtplib
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models.bank_connection import BankConnection
from app.models.notification import Notification, NotificationDelivery
from app.models.user import User
from app.models.workspace import Workspace
from app.services import email_service, notification_service
from app.services import notification_channels as channels
from app.services.notification_email import EMAIL, EmailChannel, compose

pytestmark = pytest.mark.asyncio


@pytest.fixture
def resend_on():
    settings = get_settings()
    fields = ("email_enabled", "email_provider", "email_from", "resend_api_key", "resend_api_url", "frontend_url")
    previous = {name: getattr(settings, name) for name in fields}
    settings.email_enabled = True
    settings.email_provider = "resend"
    settings.email_from = "Securo <avisos@example.com>"
    settings.resend_api_key = SecretStr("test-key")
    settings.resend_api_url = "https://api.resend.example"
    settings.frontend_url = "https://app.example.com/"
    yield settings
    for name, value in previous.items():
        setattr(settings, name, value)


def _api(monkeypatch, response: httpx.Response) -> list[httpx.Request]:
    calls: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return response

    monkeypatch.setattr(
        email_service,
        "_httpx_client",
        lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(handle), timeout=timeout),
    )
    return calls


def _message(kind: str, data: dict, locale: str | None = "pt-BR") -> channels.Message:
    user = SimpleNamespace(email="ana@example.com")
    return channels.Message(user=user, workspace_id=uuid.uuid4(), kind=kind, data=data, locale=locale)  # ty: ignore[invalid-argument-type]


BUDGET = {
    "category_id": str(uuid.uuid4()),
    "name": "Mercado",
    "month": "2026-12-01",
    "threshold": 100,
    "actual": "1234.50",
    "budget": "1000.00",
    "currency": "BRL",
}


# --- Texts ------------------------------------------------------------------


async def test_a_budget_reached_is_written_in_portuguese(resend_on):
    email = compose(_message("budget_threshold", BUDGET))
    assert email.to == "ana@example.com"
    assert email.subject == "Securo: Orçamento de Mercado estourado"
    assert "R$ 1.234,50" in email.text and "R$ 1.000,00" in email.text and "12/2026" in email.text
    assert "https://app.example.com/budgets" in email.text
    assert "https://app.example.com/notifications?tab=preferences" in email.text


async def test_a_budget_close_to_the_limit_says_how_close_in_english(resend_on):
    email = compose(_message("budget_threshold", {**BUDGET, "threshold": 80, "currency": "USD"}, locale="en"))
    assert email.subject == "Securo: Mercado is at 80% of its budget"
    assert "USD 1,234.50" in email.text


async def test_a_late_bill_and_an_overdue_invoice_link_where_they_are_fixed(resend_on):
    bill = compose(_message("recurring_failed", {"recurring_id": "x", "name": "Aluguel", "date": "2026-12-05"}))
    assert bill.subject == "Securo: Conta não lançada: Aluguel" and "05/12/2026" in bill.text
    assert "https://app.example.com/recurring" in bill.text
    invoice_id = str(uuid.uuid4())
    invoice = compose(
        _message(
            "invoice_overdue",
            {"invoice_id": invoice_id, "name": "Cliente", "date": "2026-12-01", "amount": "50", "currency": "BRL"},
        )
    )
    assert f"https://app.example.com/invoices/{invoice_id}" in invoice.text


async def test_the_notices_of_adr_0111_have_their_own_texts_and_links(resend_on):
    card = compose(
        _message(
            "bill_due",
            {"source": "card", "account_id": "a1", "name": "Nubank", "date": "2026-12-14", "amount": "1800", "currency": "BRL"},
        )
    )
    assert card.subject == "Securo: Fatura do Nubank vence em 14/12/2026"
    assert "R$ 1.800,00" in card.text and "https://app.example.com/accounts/a1" in card.text
    bill = compose(
        _message(
            "bill_due",
            {"source": "recurring", "recurring_id": "r", "name": "Aluguel", "date": "2026-12-15", "amount": "2500", "currency": "BRL"},
        )
    )
    assert bill.subject == "Securo: Aluguel vence em 15/12/2026" and "https://app.example.com/recurring" in bill.text
    large = compose(
        _message(
            "large_transaction",
            {"transaction_id": "t", "name": "Loja", "date": "2026-12-11", "amount": "3200", "currency": "BRL"},
        )
    )
    assert large.subject == "Securo: Gasto alto: R$ 3.200,00 em Loja"
    close = compose(_message("month_close_pending", {"month": "2026-11-01"}))
    assert close.subject == "Securo: Hora de fechar 11/2026"
    assert "https://app.example.com/budgets/close/2026-11" in close.text
    missing = compose(_message("budget_missing", {"month": "2027-01-01"}, locale="en"))
    assert missing.subject == "Securo: No budget for 2027-01 yet"
    assert "https://app.example.com/budgets?month=2027-01" in missing.text


async def test_a_kind_without_its_own_text_still_says_something(resend_on):
    email = compose(_message("quota_excess", {"counters": []}, locale=None))
    assert email.subject == "Securo: You have a new notification"
    assert "https://app.example.com/notifications" in email.text


async def test_a_line_break_in_a_name_never_reaches_the_subject(resend_on):
    email = compose(_message("budget_threshold", {**BUDGET, "name": "Mer\r\nBcc: x@evil.example"}))
    assert "\n" not in email.subject and "\r" not in email.subject


# --- Sending ----------------------------------------------------------------


async def test_the_message_goes_out_through_resend(monkeypatch, resend_on, session: AsyncSession):
    calls = _api(monkeypatch, httpx.Response(200, json={"id": "abc"}))
    await EmailChannel().send(session, _message("budget_threshold", BUDGET))
    assert len(calls) == 1
    body = json.loads(calls[0].content)
    assert body["to"] == ["ana@example.com"] and body["from"] == "Securo <avisos@example.com>"
    assert body["subject"] == "Securo: Orçamento de Mercado estourado"
    assert calls[0].headers["Authorization"] == "Bearer test-key"


async def test_a_refusal_gives_up_and_a_provider_error_tries_again(monkeypatch, resend_on, session: AsyncSession):
    _api(monkeypatch, httpx.Response(422, json={"message": "no"}))
    with pytest.raises(channels.Refused) as refused:
        await EmailChannel().send(session, _message("budget_threshold", BUDGET))
    assert refused.value.code == "http_422"
    for status in (429, 503):
        _api(monkeypatch, httpx.Response(status))
        with pytest.raises(httpx.HTTPStatusError):
            await EmailChannel().send(session, _message("budget_threshold", BUDGET))


async def test_a_refused_address_over_smtp_gives_up(monkeypatch, resend_on, session: AsyncSession):
    async def refuse(message, settings=None):
        raise smtplib.SMTPRecipientsRefused({"ana@example.com": (550, b"no")})

    monkeypatch.setattr(email_service, "send_email", refuse)
    with pytest.raises(channels.Refused):
        await EmailChannel().send(session, _message("budget_threshold", BUDGET))


async def test_it_reaches_whoever_has_an_address(session: AsyncSession, test_user: User):
    assert await EmailChannel().reaches(session, test_user)
    assert not await EmailChannel().reaches(session, SimpleNamespace(email=""))  # ty: ignore[invalid-argument-type]


async def test_a_notification_asked_for_by_email_is_sent(
    monkeypatch,
    resend_on,
    session: AsyncSession,
    test_workspace: Workspace,
    test_user: User,
    test_connection: BankConnection,
):
    address = test_user.email
    monkeypatch.setattr(channels, "_CHANNELS", {})
    channels.register(EmailChannel())
    calls = _api(monkeypatch, httpx.Response(200, json={"id": "abc"}))
    await channels.set_preference(session, test_workspace.id, test_user.id, "connection_error", EMAIL, enabled=True)
    test_connection.settings = {
        "last_sync_failure": {"code": "consent_expired", "at": datetime.now(timezone.utc).isoformat(), "detail": None}
    }
    await session.commit()
    await notification_service.evaluate_workspace(session, test_workspace.id)
    assert await session.scalar(select(Notification).where(Notification.kind == "connection_error")) is not None
    for row in (await session.execute(select(NotificationDelivery))).scalars():
        row.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await session.commit()

    assert await channels.deliver(session) == 1
    body = json.loads(calls[0].content)
    assert body["to"] == [address]
    assert "parou de sincronizar" in body["subject"] or "stopped syncing" in body["subject"]


# --- The switch -------------------------------------------------------------


def _settings(**values) -> Settings:
    return Settings(_env_file=None, _secrets_dir=None, **values)


def test_the_switch_needs_email_on():
    with pytest.raises(ValueError, match="NOTIFICATION_EMAIL_ENABLED needs EMAIL_ENABLED"):
        _settings(notification_email_enabled=True)


def test_the_switch_is_off_by_default():
    assert _settings().notification_email_enabled is False


def test_the_channel_is_registered_only_with_the_switch_on(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(channels, "_CHANNELS", {})
    monkeypatch.setattr(settings, "notification_email_enabled", False)
    channels._register_configured()
    assert channels.external() == []
    monkeypatch.setattr(settings, "notification_email_enabled", True)
    channels._register_configured()
    assert channels.external() == [EMAIL]

