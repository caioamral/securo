"""Deterministic worlds for the before/after number comparison (qa_snapshot.py).

`demo` is the public demo's fictional life (fixed seed, six months of history,
cards, installments, recurring bills, budgets, goals, an asset). `edge` is a
small hand-made world aimed at what moves numbers: other currency, transfers,
refunds, the first and last day of a month, a card bill's closing day, a
category with money in and out apart, money set aside (to savings and back,
into investments, a loan installment's principal) next to a card bill paid.

Both only write rows; the reads happen in runner.py. Ids are random, so the
snapshot never keeps them (see runner.normalize).
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.models.budget import Budget
from app.models.category import Category
from app.models.group import Group, GroupMember
from app.models.group_settlement import GroupSettlement
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.models.user import User
from app.models.workspace import Workspace
from app.schemas.transaction_category_line import (
    TransactionCategoryLineInput as CategoryLine,
    TransactionCategoryLinesInput as CategoryLines,
)
from app.services import category_line_service, demo_service, mortgage_service
from app.services.category_defaults import default_category_key_for_name
from app.services.category_service import create_default_categories
from app.services.credit_card_service import apply_effective_date

SCENARIOS = ("demo", "edge")


async def _categories(session: AsyncSession, workspace: Workspace) -> dict[str, Category]:
    found: dict[str, Category] = {}
    for category in (await session.scalars(select(Category).where(Category.workspace_id == workspace.id))).all():
        key = default_category_key_for_name(category.name)
        if key:
            found.setdefault(key, category)
    return found


async def build_demo(session: AsyncSession, user: User, workspace: Workspace) -> None:
    await create_default_categories(session, user.id, "pt-BR", workspace_id=workspace.id, commit=False)
    await demo_service._seed(session, user, workspace, demo_service._TEXTS["pt"], "BRL", Decimal("1"))
    await session.commit()


async def build_edge(session: AsyncSession, user: User, workspace: Workspace) -> None:
    ids = (user.id, workspace.id)  # read now: the commits below expire these rows
    await create_default_categories(session, user.id, "pt-BR", workspace_id=workspace.id, commit=False)
    await session.flush()
    cats = await _categories(session, workspace)

    def account(name: str, kind: str, currency: str, **extra) -> Account:
        row = Account(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type=kind,
            balance=Decimal("0"), currency=currency, **extra,
        )
        session.add(row)
        return row

    checking = account("Corrente", "checking", "BRL")
    savings = account("Poupança", "savings", "BRL")
    dollars = account("Conta em dólar", "checking", "USD")
    card = account("Cartão", "credit_card", "BRL", credit_limit=Decimal("5000"), statement_close_day=3, payment_due_day=10)
    loan = account("Financiamento", "loan", "BRL")
    await session.flush()

    rows: list[Transaction] = []

    def tx(acct: Account, when: str, description: str, amount: str, kind: str, category: str | None = None,
           *, rate: str = "1", **extra) -> Transaction:
        value = Decimal(amount)
        row = Transaction(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=acct.id,
            category_id=cats[category].id if category else None,
            category_source="manual" if category else None,
            description=description, amount=value, currency=acct.currency, date=date.fromisoformat(when),
            type=kind, source=extra.pop("source", "manual"),
            status=extra.pop("status", "posted" if when <= "2026-04-28" else "pending"),
            amount_primary=(value * Decimal(rate)).quantize(Decimal("0.01")), fx_rate_used=Decimal(rate),
            is_read=True, **extra,
        )
        apply_effective_date(row, acct)
        rows.append(row)
        return row

    tx(checking, "2026-01-01", "Saldo inicial", "1000.00", "credit", source="opening_balance")
    tx(checking, "2026-03-31", "Mercado fim de março", "180.00", "debit", "groceries")
    tx(checking, "2026-04-01", "Mercado início de abril", "220.50", "debit", "groceries")
    tx(checking, "2026-04-05", "Salário", "5000.00", "credit", "salary")
    # Already in and already out, with a competence date next month: the balance has them,
    # May counts them toward its budgets and the cash plan never moves them again.
    tx(checking, "2026-04-27", "Pix adiantado de maio", "2000.00", "credit", "salary",
       reporting_date_override=date(2026, 5, 5))
    tx(checking, "2026-04-27", "Mercado pago adiantado", "60.00", "debit", "groceries",
       reporting_date_override=date(2026, 5, 6))
    # A type of its own over the category's (ADR 0124): reducible food, this one cuttable.
    tx(checking, "2026-04-12", "Restaurante", "90.00", "debit", "food", spending_type_override="cuttable")
    tx(checking, "2026-04-13", "Estorno restaurante", "40.00", "credit", "food")
    tx(checking, "2026-04-30", "Aluguel (agendado)", "1800.00", "debit", "housing")
    pair = uuid.uuid4()
    tx(checking, "2026-04-10", "Para poupança", "300.00", "debit", "transfers", source="transfer", transfer_pair_id=pair)
    tx(savings, "2026-04-10", "Da corrente", "300.00", "credit", "transfers", source="transfer", transfer_pair_id=pair)
    # No category: only the pair tells these two legs apart from income and expense.
    loose = uuid.uuid4()
    tx(checking, "2026-04-15", "Transferência sem categoria", "120.00", "debit", source="transfer", transfer_pair_id=loose)
    tx(savings, "2026-04-15", "Transferência sem categoria", "120.00", "credit", source="transfer", transfer_pair_id=loose)
    # Back from savings (subtracts from what was saved), into investments (counts as
    # saved, ADR 0119), and a card bill paid (never saved, never consumption).
    back = uuid.uuid4()
    tx(savings, "2026-04-22", "Resgate da poupança", "100.00", "debit", "transfers", source="transfer", transfer_pair_id=back)
    tx(checking, "2026-04-22", "Resgate da poupança", "100.00", "credit", "transfers", source="transfer", transfer_pair_id=back)
    tx(checking, "2026-04-06", "Aplicação no CDB", "500.00", "debit", "investments")
    bill = uuid.uuid4()
    tx(checking, "2026-04-10", "Pagamento da fatura", "225.30", "debit", "transfers", source="transfer", transfer_pair_id=bill)
    tx(card, "2026-04-10", "Pagamento recebido", "225.30", "credit", "transfers", source="transfer", transfer_pair_id=bill)
    tx(dollars, "2026-04-02", "Assinatura em dólar", "100.00", "debit", "subscriptions", rate="5.10")
    tx(dollars, "2026-04-20", "Freela em dólar", "250.00", "credit", "salary", rate="5.20")
    # Money put into an investment and a consortium's installment linked to its
    # asset (ADR 0090): both leave the account, neither is spending.
    consortium = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Consórcio", type="consortium",
        currency="BRL", valuation_method="contributions", purchase_price=Decimal("10000.00"),
        purchase_date=date(2026, 1, 1), position=0,
    )
    # Two properties bought off-plan from the builder (ADR 0149): one with its
    # contract open (worth what was paid, 100 000 still owed) and one paid off,
    # which counts as a property from then on.
    open_plan = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Planta em obra", type="pre_construction",
        currency="BRL", valuation_method="contributions", purchase_price=Decimal("20000.00"),
        committed_amount=Decimal("120000.00"), purchase_date=date(2026, 1, 1), position=1,
    )
    paid_plan = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Planta quitada", type="pre_construction",
        currency="BRL", valuation_method="contributions", purchase_price=Decimal("50000.00"),
        committed_amount=Decimal("50000.00"), purchase_date=date(2026, 1, 1), position=2,
    )
    session.add_all([consortium, open_plan, paid_plan])
    # Fixed income and when it can be sold (ADR 0152): any one with a date still
    # ahead is held to it, a post-fixed CDB a few months away included.
    for position, (name, matures) in enumerate((
        ("Tesouro Prefixado 2026 (LTN)", date(2026, 7, 1)),
        ("Tesouro IPCA+ 2029 (NTNB Princ)", date(2029, 5, 15)),
        ("CDB liquidez diária", date(2026, 9, 1)),
    ), start=3):
        bond = Asset(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type="investment",
            currency="BRL", valuation_method="manual", purchase_price=Decimal("9000.00"),
            purchase_date=date(2026, 1, 1), maturity_date=matures, position=position,
            indexer="cdi" if name.startswith("CDB") else None,
        )
        bond.values = [AssetValue(asset_id=bond.id, workspace_id=workspace.id, amount=Decimal("10000.00"),
                                  date=date(2026, 4, 1), source="manual")]
        session.add(bond)
    await session.flush()
    tx(checking, "2026-04-20", "Aplicação CDB", "500.00", "debit", "investments")
    tx(checking, "2026-04-22", "Parcela consórcio", "350.00", "debit", "investments", asset_id=consortium.id)
    # Taken back from an investment, and money that went in and came back the same
    # day: the Money Map keeps the first and leaves the pair out (ADR 0223).
    tx(checking, "2026-04-23", "Resgate do CDB", "170.00", "credit", "investments")
    tx(checking, "2026-04-24", "Aplicação automática", "640.00", "debit", "investments")
    tx(checking, "2026-04-24", "Resgate automático", "640.00", "credit", "investments")
    tx(card, "2026-04-02", "Compra antes do fechamento", "150.00", "debit", "shopping")
    tx(card, "2026-04-04", "Compra depois do fechamento", "75.30", "debit", "shopping")
    tx(card, "2026-04-15", "Compra uncategorized", "33.33", "debit")
    # Two purchases of the same amount, only the second given back (ADR 0224): the
    # refund names the app, so the fuel stays spent.
    tx(card, "2026-04-07", "POSTO ESQUINA", "50.00", "debit", "food")
    tx(card, "2026-04-12", "APP LIVROS SAO PAULO BRA", "50.00", "debit", "subscriptions")
    tx(card, "2026-04-12", "APP LIVROS SAO PAULO BRA", "50.00", "credit")
    # Two card habits (more than 3 purchases a month) that are one seller in two machines.
    # The merge (ADR 0203) joins them in the habits; the main branch has no such table.
    for month in ("2026-01", "2026-02", "2026-03", "2026-04"):
        for day in ("03", "09", "15", "21"):
            tx(card, f"{month}-{day}", "PADARIA ALFA", "12.00", "debit", "shopping")
            tx(card, f"{month}-{day}", "CONFEITARIA BETA", "8.00", "debit", "shopping")
    # Bought abroad: dollars on a card in reais, with no dollar rate stored. The bill holds
    # what the bank charged in reais (`amount_account`, ADR 0027).
    abroad = tx(card, "2026-04-18", "Compra no exterior", "20.00", "debit", "shopping", rate="5.52",
                source="sync", amount_account=Decimal("110.40"), amount_account_source="bank")
    abroad.currency = "USD"
    # A purchase in six installments made in April (ADR 0125): one installment counts
    # in April, the rest in the months after, listed apart as the month's new purchase.
    tx(card, "2026-04-08", "Geladeira 01/06", "300.00", "debit", "shopping",
       installment_number=1, total_installments=6, installment_purchase_date=date(2026, 4, 8))
    # Installments the card projects (ADR 0185). A purchase whose 4th installment
    # was due on a bill already closed and did not come: still owed, it waits on the
    # open bill. And one whose latest row the bank put on the 10/05 bill although it
    # was bought on the 1st: the next installment goes on the bill after it, not on it.
    tx(card, "2026-02-20", "Notebook 03/04", "800.00", "debit", "shopping", source="sync",
       installment_number=3, total_installments=4, installment_purchase_date=date(2025, 12, 20))
    curso = tx(card, "2026-04-01", "Curso 03/10", "150.00", "debit", "shopping", source="sync",
       installment_number=3, total_installments=10, installment_purchase_date=date(2026, 2, 1),
       effective_bill_date=date(2026, 5, 10))
    # A subscription on the card, never registered as recurring, dearer from March.
    for when, price in (("2025-10-17", "39.90"), ("2025-11-17", "39.90"), ("2025-12-17", "39.90"),
                        ("2026-01-17", "39.90"), ("2026-02-17", "39.90"), ("2026-03-17", "44.90"),
                        ("2026-04-17", "44.90")):
        netflix = tx(card, when, "NETFLIX.COM", price, "debit", "subscriptions", source="sync")
    # A subscription that changed the name it is charged under in February: the old name
    # looks stopped and the new one started, until the merge (ADR 0205) joins them.
    for when in ("2025-11-05", "2025-12-05", "2026-01-05"):
        tx(card, when, "DISNEYPLUS BR", "27.90", "debit", "subscriptions", source="sync")
    for when in ("2026-02-05", "2026-03-05", "2026-04-05"):
        tx(card, when, "STARZ PLAY", "27.90", "debit", "subscriptions", source="sync")
    # A plan cancelled after two months, and a brand billing two plans on different days at
    # the same price: stopped subscriptions, not habits (card recurring).
    for when in ("2026-01-16", "2026-02-16"):
        tx(card, when, "EC *MP*STREAMTV OSASCO BRA", "15.33", "debit", "subscriptions", source="sync")
    for when, day_price in (("2026-01-02", "44.89"), ("2026-01-10", "44.90"),
                            ("2026-02-02", "44.89"), ("2026-02-10", "44.90")):
        tx(card, when, "ACADEMIA CLUBE SAO PAULO BRA", day_price, "debit", "subscriptions", source="sync")
    # One brand, two people: a plan still running and another cancelled after two charges.
    for when in ("2026-01-05", "2026-02-05", "2026-03-05", "2026-04-05"):
        tx(card, when, "GINASIO ALFA CAIO SAO PAULO BRA", "54.90", "debit", "subscriptions", source="sync")
    for when in ("2026-01-12", "2026-02-12"):
        tx(card, when, "GINASIO ALFA MARIA SAO PAULO BRA", "44.90", "debit", "subscriptions", source="sync")
    # A loan installment from checking, split into principal and interest (ADR 0115):
    # all of it consumption, the principal also set aside (ADR 0128).
    installment = tx(checking, "2026-04-15", "Prestação financiamento", "1200.00", "debit", "housing")
    # A loan added with what is owed today and its whole contract, of two years ago: before
    # its opening balance the net worth reads the contract (ADR 0227).
    contract = account("Empréstimo com contrato", "loan", "BRL", loan_kind="personal",
                       loan_original_amount=Decimal("24000"), loan_interest_rate=Decimal("1"),
                       loan_rate_period="monthly", loan_term_months=48,
                       loan_first_payment_date=date(2024, 6, 10), loan_amortization="price")
    await session.flush()
    tx(contract, "2026-04-12", "Saldo inicial", "14500.00", "debit", source="opening_balance")
    # A loan corrected by an index once, which the debts read as its own screen does.
    indexed = account("Empréstimo com reajuste", "loan", "BRL", loan_kind="personal",
                      loan_original_amount=Decimal("12000"), loan_interest_rate=Decimal("1"),
                      loan_rate_period="monthly", loan_term_months=36,
                      loan_first_payment_date=date(2025, 11, 10), loan_amortization="price",
                      loan_readjustments=[{"date": "2026-02-10", "percent": "10"}])
    await session.flush()
    tx(indexed, "2026-04-12", "Saldo inicial", "11000.00", "debit", source="opening_balance")
    # Split across categories (ADR 0017): the row has no category, its lines do.
    split = tx(checking, "2026-04-08", "Mercado e casa", "200.00", "debit")
    # Rent received on a recurring record, in a category the budget does not list, while the
    # month budgets its salary: the April row was generated today and is still pending, May's
    # comes by the record. Both stay on their day and come off the budgeted income.
    rent_category = Category(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Aluguel recebido", is_income=True,
    )
    session.add(rent_category)
    await session.flush()
    rent = RecurringTransaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=checking.id,
        category_id=rent_category.id, description="Aluguel Maisjlle", amount=Decimal("3720.00"), currency="BRL",
        type="credit", frequency="monthly", day_of_month=28, start_date=date(2026, 4, 28),
        next_occurrence=date(2026, 5, 28), is_active=True,
    )
    session.add(rent)
    tx(checking, "2026-04-28", "Aluguel Maisjlle", "3720.00", "credit", status="pending",
       source="recurring", recurring_transaction_id=rent.id)
    # Money advanced for a person (ADR 0173): half of a market run is Shay's, and
    # her Pix pays 200 of it back, the other 100 being the person's own income.
    shared_market = tx(checking, "2026-04-18", "Mercado com a Shay", "100.00", "debit", "groceries")
    shay_pix = tx(checking, "2026-04-20", "Pix da Shay", "300.00", "credit", "salary")
    session.add_all(rows)
    session.add(Budget(
        user_id=user.id, workspace_id=workspace.id, category_id=cats["salary"].id, amount=Decimal("5000.00"),
        card_amount=Decimal("0"), month=date(2026, 4, 1), currency="BRL", amount_primary=Decimal("5000.00"),
    ))

    for key, amount in (("groceries", "500.00"), ("food", "300.00")):
        session.add(Budget(
            user_id=user.id, workspace_id=workspace.id, category_id=cats[key].id, amount=Decimal(amount),
            card_amount=Decimal("0"), month=date(2026, 4, 1), currency="BRL", amount_primary=Decimal(amount),
        ))
    account_id, housing_id = checking.id, cats["housing"].id
    cats["food"].separate_directions = True
    # Its money out budgeted on its own side (ADR 0107), next to the older budget of the whole category.
    session.add(Budget(
        user_id=user.id, workspace_id=workspace.id, category_id=cats["food"].id, amount=Decimal("250.00"),
        card_amount=Decimal("0"), month=date(2026, 4, 1), currency="BRL", amount_primary=Decimal("250.00"),
        direction="outflow",
    ))
    await session.commit()
    people = Group(id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Pessoas")
    session.add(people)
    await session.flush()
    me = GroupMember(id=uuid.uuid4(), group_id=people.id, workspace_id=workspace.id, name="Eu", is_self=True)
    shay = GroupMember(id=uuid.uuid4(), group_id=people.id, workspace_id=workspace.id, name="Shay")
    session.add_all([me, shay])
    await session.flush()
    session.add_all([
        TransactionSplit(id=uuid.uuid4(), transaction_id=shared_market.id, workspace_id=workspace.id,
                         group_member_id=me.id, share_amount=Decimal("50.00")),
        TransactionSplit(id=uuid.uuid4(), transaction_id=shared_market.id, workspace_id=workspace.id,
                         group_member_id=shay.id, share_amount=Decimal("50.00")),
        GroupSettlement(id=uuid.uuid4(), group_id=people.id, workspace_id=workspace.id, from_member_id=shay.id,
                        to_member_id=me.id, amount=Decimal("200.00"), currency="BRL", date=date(2026, 4, 20),
                        receiver_transaction_id=shay_pix.id),
    ])
    await session.commit()

    # A card purchase already made that the bank still reports as pending (ADR 0131), split
    # equally with Shay: it counts as done, so only the owner's half is spent (the
    # share-only rule reaches it as it reaches a posted row).
    card_split = Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=card.id,
        category_id=cats["shopping"].id, category_source="manual", description="Compra no cartão dividida (pendente)",
        amount=Decimal("100.00"), currency="BRL", date=date(2026, 4, 20), type="debit", source="manual",
        status="pending", amount_primary=Decimal("100.00"), fx_rate_used=Decimal("1"), is_read=True,
    )
    apply_effective_date(card_split, card)
    session.add(card_split)
    await session.flush()
    session.add_all([
        TransactionSplit(id=uuid.uuid4(), transaction_id=card_split.id, workspace_id=workspace.id,
                         group_member_id=me.id, share_amount=Decimal("50.00")),
        TransactionSplit(id=uuid.uuid4(), transaction_id=card_split.id, workspace_id=workspace.id,
                         group_member_id=shay.id, share_amount=Decimal("50.00")),
    ])
    await session.commit()

    # What people owe you in the cash plan (ADR 0175): Ana pays all she owes on the 29th,
    # Bruno has no day so what he owes is listed apart. The main branch has no such
    # column, so the day is set only where the model knows it.
    from app.services.rule_people_service import PEOPLE_GROUP_NOTE

    debtors = Group(id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Quem me deve",
                    notes=PEOPLE_GROUP_NOTE)
    session.add(debtors)
    await session.flush()
    my_self = GroupMember(id=uuid.uuid4(), group_id=debtors.id, workspace_id=workspace.id, name="Eu", is_self=True)
    ana = GroupMember(id=uuid.uuid4(), group_id=debtors.id, workspace_id=workspace.id, name="Ana")
    bruno = GroupMember(id=uuid.uuid4(), group_id=debtors.id, workspace_id=workspace.id, name="Bruno")
    if hasattr(GroupMember, "pays_on_day"):
        ana.pays_on_day = 29
        ana.charges_until_day = 25
    session.add_all([my_self, ana, bruno])
    await session.flush()
    # Ana also has an installment dated in June: after her cutoff, not owed yet.
    for who, amount, when in ((ana, "120.00", "2026-04-22"), (bruno, "80.00", "2026-04-22"), (ana, "60.00", "2026-06-10")):
        owed = Transaction(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=checking.id,
            description=f"Compra da {who.name}", amount=Decimal(amount), currency="BRL",
            date=date.fromisoformat(when), type="debit", source="manual", status="posted" if when <= "2026-04-28" else "pending",
            amount_primary=Decimal(amount), fx_rate_used=Decimal("1"), is_read=True,
        )
        session.add(owed)
        await session.flush()
        session.add(TransactionSplit(id=uuid.uuid4(), transaction_id=owed.id, workspace_id=workspace.id,
                                     group_member_id=who.id, share_amount=Decimal(amount)))
    # Clara pays on the 1st and owes by the card bill (ADR 0217). The card closes on the 3rd:
    # the 2nd of April is on the bill already closed, the 20th on the one closing 3 May, and
    # the 1st of April moved to the next bill waits with it. All but the first are paid on 1 June.
    clara = GroupMember(id=uuid.uuid4(), group_id=debtors.id, workspace_id=workspace.id, name="Clara",
                        pays_on_day=1)
    if hasattr(GroupMember, "charges_by_card_bill"):
        clara.charges_by_card_bill = True
    session.add(clara)
    await session.flush()
    for when, amount, moved_to in (("2026-04-02", "30.00", None), ("2026-04-20", "50.00", None),
                                   ("2026-04-01", "7.00", date(2026, 5, 10))):
        bought = Transaction(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=card.id,
            description="Compra da Clara", amount=Decimal(amount), currency="BRL",
            date=date.fromisoformat(when), type="debit", source="manual", status="posted",
            amount_primary=Decimal(amount), fx_rate_used=Decimal("1"), is_read=True, effective_bill_date=moved_to,
        )
        apply_effective_date(bought, card)
        session.add(bought)
        await session.flush()
        session.add(TransactionSplit(id=uuid.uuid4(), transaction_id=bought.id, workspace_id=workspace.id,
                                     group_member_id=clara.id, share_amount=Decimal(amount)))
    # A card habit split unevenly (ADR 0234): the small purchase is all Clara's, the big one
    # all the user's, so hers is 40 of 200 and not half of it.
    for when, amount, clara_share in (("2026-03-20", "40.00", "40.00"), ("2026-04-18", "160.00", None)):
        meal = Transaction(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=card.id,
            description="Cantina Aurora", amount=Decimal(amount), currency="BRL",
            date=date.fromisoformat(when), type="debit", source="manual", status="posted",
            amount_primary=Decimal(amount), fx_rate_used=Decimal("1"), is_read=True,
        )
        apply_effective_date(meal, card)
        session.add(meal)
        await session.flush()
        if clara_share:
            session.add(TransactionSplit(id=uuid.uuid4(), transaction_id=meal.id, workspace_id=workspace.id,
                                         group_member_id=clara.id, share_amount=Decimal(clara_share)))
    # The user paid Bruno 40 in April, the other direction (ADR 0201): it shows as `paid`
    # in the settlements block and moves nothing else.
    session.add(GroupSettlement(
        id=uuid.uuid4(), group_id=debtors.id, workspace_id=workspace.id, from_member_id=my_self.id,
        to_member_id=bruno.id, amount=Decimal("40.00"), currency="BRL", date=date(2026, 4, 15),
    ))
    try:
        from app.models.card_recurring_merge import CardRecurringMerge
    except ImportError:  # the main branch has no merge of habits
        CardRecurringMerge = None
    if CardRecurringMerge is not None:
        session.add(CardRecurringMerge(workspace_id=workspace.id, brand="confeitaria", into_brand="padaria alfa"))
        if hasattr(CardRecurringMerge, "kind"):
            session.add(CardRecurringMerge(workspace_id=workspace.id, kind="subscription",
                                           brand="disneyplus", into_brand="starz"))
    await session.commit()
    # A trip paid in dollars, settled in reais (ADR 0200): Carla owes USD 50 charged on a day
    # when the dollar was R$ 5, and has paid R$ 100 back in reais on a day when it was R$ 6.
    from app.models.fx_rate import FxRate

    session.add_all([
        FxRate(base_currency="USD", quote_currency="BRL", date=date(2026, 3, 10), rate=Decimal("5.00"), source="qa"),
        FxRate(base_currency="USD", quote_currency="BRL", date=date(2026, 4, 20), rate=Decimal("6.00"), source="qa"),
    ])
    trip = Group(id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Viagem", default_currency="BRL")
    session.add(trip)
    await session.flush()
    trip_me = GroupMember(id=uuid.uuid4(), group_id=trip.id, workspace_id=workspace.id, name="Eu", is_self=True)
    carla = GroupMember(id=uuid.uuid4(), group_id=trip.id, workspace_id=workspace.id, name="Carla")
    session.add_all([trip_me, carla])
    await session.flush()
    hotel = Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=dollars.id, description="Hotel da viagem",
        amount=Decimal("100.00"), currency="USD", date=date(2026, 3, 10), type="debit", source="manual",
        status="posted", amount_primary=Decimal("500.00"), fx_rate_used=Decimal("5"), is_read=True,
    )
    session.add(hotel)
    await session.flush()
    session.add_all([
        TransactionSplit(id=uuid.uuid4(), transaction_id=hotel.id, workspace_id=workspace.id,
                         group_member_id=trip_me.id, share_amount=Decimal("50.00")),
        TransactionSplit(id=uuid.uuid4(), transaction_id=hotel.id, workspace_id=workspace.id,
                         group_member_id=carla.id, share_amount=Decimal("50.00")),
        GroupSettlement(id=uuid.uuid4(), group_id=trip.id, workspace_id=workspace.id, from_member_id=carla.id,
                        to_member_id=trip_me.id, amount=Decimal("100.00"), currency="BRL", date=date(2026, 4, 20)),
    ])
    await session.commit()
    # The course's installments still to come have no row: they are Ana's too (the fix of
    # the cash plan's later pay days), so the rest of her installments is owed from May on.
    session.add(TransactionSplit(id=uuid.uuid4(), transaction_id=curso.id, workspace_id=workspace.id,
                                 group_member_id=ana.id, share_amount=Decimal("150.00")))
    await session.commit()
    await category_line_service.replace_lines(session, split, CategoryLines(share_type="exact", lines=[
        CategoryLine(category_id=cats["groceries"].id, amount=Decimal("120.00")),
        CategoryLine(category_id=cats["shopping"].id, amount=Decimal("80.00")),
    ]))
    # April's subscription charge split 70/30 (ADR 0117 expects it part by part).
    netflix.category_id = None
    # Still pending on the open bill, already made: done all the same (ADR 0131).
    netflix.status = "pending"
    await category_line_service.replace_lines(session, netflix, CategoryLines(share_type="exact", lines=[
        CategoryLine(category_id=cats["subscriptions"].id, amount=Decimal("31.43")),
        CategoryLine(category_id=cats["shopping"].id, amount=Decimal("13.47")),
    ]))
    await session.commit()
    await mortgage_service.replace_allocations(
        session, workspace_id=workspace.id, user_id=user.id, primary_currency="BRL", payment_id=installment.id,
        parts=[mortgage_service.AllocationPart(
            loan_account_id=loan.id, principal_amount=Decimal("400.00"), interest_amount=Decimal("800.00"),
        )],
    )
    await _linked_recurring_bills(session, ids, account_id, housing_id)
    await _mercado_pago_reserve(session, ids)


async def _mercado_pago_reserve(session, ids) -> None:
    """A Mercado Pago reserve and its statement pairs (ADR 0202).

    Each move is a pair: the row that names the reserve and its mirror. The
    deposit is in a category that already counts as saved, the withdrawal in
    a transfer one, as the person's own rows are. Once the named rows are
    linked to the reserve, the reserve has a gain and the withdrawal comes
    off what was saved. The mirrors are ignored (ADR 0220), so the account held
    1,500 before Casamento's deposit and 300 between its two moves, not today's
    500.

    The second reserve, Viagem, had 1,000 taken out on the day of its first
    balance, which the bank read before the move (ADR 0221): the money out shows
    a day later and is not a loss.
    """
    from app.models.account_reserved_balance import AccountReservedBalance
    from app.models.bank_connection import BankConnection

    user_id, workspace_id = ids
    workspace = await session.get(Workspace, workspace_id)
    cats = await _categories(session, workspace)
    connection = BankConnection(
        id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, provider="pluggy",
        external_id="edge-mp", institution_name="Mercado Pago", credentials={}, status="active",
    )
    session.add(connection)
    await session.flush()
    wallet = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, name="Mercado Pago",
        type="checking", balance=Decimal("500.00"), currency="BRL", connection_id=connection.id,
        external_id="edge-mp-acc",
    )
    session.add(wallet)
    await session.flush()
    session.add(AccountReservedBalance(
        id=uuid.uuid4(), workspace_id=workspace_id, account_id=wallet.id, external_id="wedding",
        name="Casamento", currency="BRL", amount=Decimal("1003.00"),
    ))
    session.add(AccountReservedBalance(
        id=uuid.uuid4(), workspace_id=workspace_id, account_id=wallet.id, external_id="trip",
        name="Viagem", currency="BRL", amount=Decimal("5015.00"),
    ))
    trip = Asset(
        id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, name="Viagem",
        type="investment", currency="BRL", valuation_method="manual", source="pluggy",
        connection_id=connection.id, external_id="reserve:edge-mp-acc:trip:BRL",
        external_metadata={"type": "FIXED_INCOME", "subtype": "RESERVE"}, position=91,
    )
    session.add(trip)
    await session.flush()
    for when, amount in (("2026-04-14", "6000.00"), ("2026-04-15", "5002.00"), ("2026-04-28", "5015.00")):
        session.add(AssetValue(asset_id=trip.id, workspace_id=workspace_id, amount=Decimal(amount),
                               date=date.fromisoformat(when), source="pluggy"))
    reserve = Asset(
        id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, name="Casamento",
        type="investment", currency="BRL", valuation_method="manual", source="pluggy",
        connection_id=connection.id, external_id="reserve:edge-mp-acc:wedding:BRL",
        external_metadata={"type": "FIXED_INCOME", "subtype": "RESERVE"}, position=90,
    )
    session.add(reserve)
    await session.flush()
    session.add(AssetValue(asset_id=reserve.id, workspace_id=workspace_id, amount=Decimal("1003.00"),
                           date=date(2026, 4, 28), source="pluggy"))
    for when, description, amount, kind, category in (
        # Older history, as a connected account has, so the opening balance is
        # dated before the month the dashboard shows.
        ("2026-02-10", "Rendimentos", "10.00", "credit", None),
        ("2026-03-10", "Dinheiro reservado Viagem", "5990.00", "debit", "investments"),
        ("2026-03-10", "Dinheiro reservado", "5990.00", "credit", "transfers"),
        ("2026-04-14", "Dinheiro retirado Viagem", "1000.00", "credit", "transfers"),
        ("2026-04-14", "Dinheiro retirado", "1000.00", "debit", "transfers"),
        ("2026-04-08", "Dinheiro reservado Casamento", "1200.00", "debit", "investments"),
        ("2026-04-08", "Dinheiro reservado", "1200.00", "credit", "transfers"),
        ("2026-04-20", "Dinheiro retirado Casamento", "200.00", "credit", "transfers"),
        ("2026-04-20", "Dinheiro retirado", "200.00", "debit", "transfers"),
    ):
        value = Decimal(amount)
        row = Transaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, account_id=wallet.id,
            category_id=cats[category].id if category else None, category_source="manual", description=description,
            amount=value, currency="BRL", date=date.fromisoformat(when), type=kind, source="sync",
            status="posted", amount_primary=value, fx_rate_used=Decimal("1"), is_read=True,
        )
        apply_effective_date(row, wallet)
        session.add(row)
    await session.commit()
    try:  # the code before ADR 0202 has no such step: nothing is linked there
        from app.services import reserve_contribution_service
    except ImportError:
        return
    await reserve_contribution_service.match(session, connection)
    await session.commit()


async def _linked_recurring_bills(session, ids, account_id, housing_id) -> None:
    """Charges linked to a recurring bill on a day other than the bill's own.

    Each is linked the way a person (or the assistant) does it, so the bill's
    pointer moves, or not, by the code under test (link_transaction):
    - early: the 27th for a bill due the 30th, already posted: pointer advances;
    - ahead: pending, dated the 29th (today is the 28th): pointer stays;
    - late rent: the 1st paid on the 17th of the month before: it pays the old
      bill, so May's projection must stay;
    - on day: dated the bill's own day, the case that already worked.
    """
    from app.models.recurring_transaction import RecurringTransaction
    from app.services.recurring_transaction_service import link_transaction

    user_id, workspace_id = ids

    def bill(name: str, amount: str, due: str) -> RecurringTransaction:
        row = RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, account_id=account_id,
            category_id=housing_id, description=name, amount=Decimal(amount), currency="BRL",
            type="debit", frequency="monthly", start_date=date.fromisoformat(due),
            next_occurrence=date.fromisoformat(due), is_active=True,
        )
        session.add(row)
        return row

    def charge(when: str, description: str, amount: str, status: str) -> Transaction:
        row = Transaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, account_id=account_id,
            category_id=housing_id, description=description, amount=Decimal(amount),
            currency="BRL", date=date.fromisoformat(when), effective_date=date.fromisoformat(when),
            type="debit", source="sync", status=status, amount_primary=Decimal(amount),
            fx_rate_used=Decimal("1"), is_read=True,
        )
        session.add(row)
        return row

    pairs = (
        (bill("Internet", "150.00", "2026-04-30"), charge("2026-04-27", "Internet fibra", "150.00", "posted")),
        (bill("Seguro", "90.00", "2026-04-30"), charge("2026-04-29", "Seguro auto", "90.00", "pending")),
        (bill("Condomínio", "400.00", "2026-05-01"), charge("2026-04-17", "Condomínio abril", "400.00", "posted")),
        (bill("Academia", "110.00", "2026-04-30"), charge("2026-04-30", "Academia", "110.00", "pending")),
    )
    ids = [(recurring.id, row.id) for recurring, row in pairs]
    await session.commit()
    for recurring_id, row_id in ids:
        await link_transaction(session, recurring_id, workspace_id, row_id)


BUILDERS = {"demo": build_demo, "edge": build_edge}
