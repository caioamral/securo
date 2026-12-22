import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import { CashPlanView } from '@/components/reports/cash-plan'
import { renderWithProviders, t } from '@/test/utils'
import type { CashPlan, CashPlanBill, CashPlanSheetLine } from '@/types'

const api = vi.hoisted(() => ({ recurring: { cashPlan: vi.fn(), cashPlanHistory: vi.fn() } }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))

const bill: CashPlanBill = {
  account_id: 'c6', account_name: 'C6', due_date: '2027-01-10', amount: '3200.00', posted: '1200.00',
  installments: '1500.00', subscriptions: '117.37', typical: '382.63', estimated: true, cycle_assumed: false,
  posted_lines: [{ category_id: 'food', category_name: 'Food', amount: '1200.00' }],
}

const sheet = (b: CashPlanBill = bill): CashPlanSheetLine[] => [
  {
    key: 'budget:work', kind: 'budget', name: 'Work income', direction: 'inflow', planned: '45000.00',
    done: '0.00', due: '45000.00', dated: [], bill: null,
  },
  {
    key: 'budget:loans', kind: 'budget', name: 'Loans', direction: 'outflow', planned: '5000.00', done: '0.00',
    due: '5000.00', dated: [{ date: '2027-01-20', name: 'Mortgage', amount: '2160.00' }], bill: null,
  },
  {
    key: 'bill:c6', kind: 'bill', name: 'C6', direction: 'outflow', planned: null, done: '0.00', due: '3200.00', dated: [], bill: b,
  },
  {
    key: 'outside:outflow', kind: 'outside', name: null, direction: 'outflow', planned: null, done: '0.00',
    due: '3720.00', dated: [], bill: null,
  },
  {
    key: 'unplanned:eat:outflow', kind: 'unplanned', name: 'Eating out', direction: 'outflow', planned: '0.00',
    done: '45.00', due: '0.00', dated: [], bill: null,
  },
]

const plan = (over: Partial<CashPlan> = {}): CashPlan => ({
  workspace_id: 'ws-1', currency: 'BRL', today: '2026-12-08',
  available_now: '18411.00', card_debt: '-20864.50', end_of_month: '9439.00',
  lowest_balance: '2100.00', lowest_date: '2026-12-10', first_negative_date: null,
  daily_typical_spending: '120.00',
  daily_typical_income: '0.00',
  days: [
    { date: '2026-12-07', balance: '15000.00', actual: true },
    { date: '2026-12-08', balance: '18411.00', actual: true },
    { date: '2026-12-09', balance: '18291.00', actual: false },
    { date: '2026-12-10', balance: '18095.41', actual: false },
  ],
  months: [
    { month: '2026-12-01', inflow: '6000.00', outflow: '15000.00', bills: '5673.17', typical_spending: '2760.00', typical_income: '0.00', balance: '9439.00', partial: true,
      start: '18411.00',
      sheet: [
        {
          key: 'budget:homes', kind: 'budget', name: 'Housing', direction: 'outflow', planned: '800.00', done: '0.00',
          due: '195.59', undated: '0.00', dated: [{ date: '2026-12-10', name: 'Conta de luz', amount: '195.59' }], bill: null,
        },
        {
          key: 'budget:food', kind: 'budget', name: 'Food', direction: 'outflow', planned: '600.00', done: '0.00',
          due: '600.00', undated: '600.00', dated: [], bill: null,
        },
      ],
    },
    { month: '2027-01-01', inflow: '54888.73', outflow: '29000.00', bills: '3200.00', typical_spending: '3720.00', typical_income: '0.00', balance: '35327.73', partial: false, start: '9439.00', sheet: sheet() },
  ],
  agenda: [
    { date: '2026-12-08', name: 'Recebido Shayana', kind: 'income', direction: 'inflow', amount: '2547.00', estimated: false, done: true, bill: null },
    { date: '2026-12-10', name: 'Conta de luz', kind: 'recurring', direction: 'outflow', amount: '195.59', estimated: false, done: false, bill: null, category_id: 'homes' },
  ],
  bills: [bill],
  cards_without_cycle: [],
  unconverted_currencies: [],
  ...over,
})

describe('CashPlanView', () => {
  beforeEach(() => api.recurring.cashPlan.mockResolvedValue(plan()))

  it('shows the money available without card debt, the end of the month and the coming days', async () => {
    renderWithProviders(<CashPlanView />)

    expect(await screen.findByTestId('cash-plan-available')).toHaveTextContent('R$18,411.00')
    expect(screen.getByText(t('cashPlan.cardDebt', { amount: 'R$20,864.50' }))).toBeInTheDocument()
    expect(screen.getByTestId('cash-plan-verdict')).toHaveTextContent(t('cashPlan.staysPositive', { count: 6 }))
    // A coming day: what it holds, the budget it belongs to, and the money left at its end.
    const [day] = screen.getAllByTestId('cash-plan-day')
    expect(within(day).getByText('Conta de luz')).toBeInTheDocument()
    expect(day).toHaveTextContent('Housing')
    expect(day).toHaveTextContent('R$18,095.41')
    expect(day).toHaveTextContent(t('cashPlan.lowestDay'))
    // What already happened is not a coming day.
    expect(screen.queryByText('Recebido Shayana')).not.toBeInTheDocument()
    // What the month holds with no day.
    const undated = screen.getByTestId('cash-plan-undated')
    expect(undated).toHaveTextContent('Food')
    expect(undated).toHaveTextContent('R$600.00')
  })

  it('lists what people with no day to pay owe apart from the projection, and nothing when none does', async () => {
    api.recurring.cashPlan.mockResolvedValue(plan({ receivables_without_date: [{ name: 'Avaaz', amount: '1240.00' }] }))
    renderWithProviders(<CashPlanView />)
    const block = await screen.findByTestId('cash-plan-awaiting')
    expect(block).toHaveTextContent(t('cashPlan.awaitingTitle'))
    expect(block).toHaveTextContent('Avaaz')
    expect(block).toHaveTextContent('R$1,240.00')
  })

  it('shows no awaiting block when nobody owes without a day', async () => {
    renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan-available')
    expect(screen.queryByTestId('cash-plan-awaiting')).not.toBeInTheDocument()
  })

  it('opens on the month under way: what is due in and out, its tightest day and what is left', async () => {
    renderWithProviders(<CashPlanView />)

    expect(await screen.findByTestId('cash-plan-available')).toHaveTextContent(t('cashPlan.inAccountsNow'))
    // Still due this month: nothing in, the two budget lines out.
    const due = screen.getByTestId('cash-plan-month-due')
    expect(due).toHaveTextContent(t('cashPlan.dueThisMonth'))
    expect(due).toHaveTextContent('R$0.00/R$795.59')
    // The tightest day from today on, not the lowest point months ahead.
    const lowest = screen.getByTestId('cash-plan-month-lowest')
    expect(lowest).toHaveTextContent('R$18,095.41')
    expect(lowest).toHaveTextContent(t('cashPlan.onDay', { date: 'Dec 10' }))
    expect(screen.getByText(t('cashPlan.leftAtMonthEnd')).nextSibling).toHaveTextContent('R$9,439.00')
    expect(screen.queryByText(t('cashPlan.lowest', { date: 'Dec 10' }))).not.toBeInTheDocument()
  })

  it('shows what already happened this month in a card of its own, moves between own accounts netted', async () => {
    const months = plan().months.map((m, i) =>
      i === 0
        ? {
            ...m,
            done_lines: [
              { kind: 'bill' as const, name: 'C6', direction: 'outflow' as const, amount: '1200.00' },
              { kind: 'transfer' as const, name: 'Investments', direction: 'outflow' as const, amount: '1000.00' },
            ],
          }
        : m,
    )
    api.recurring.cashPlan.mockResolvedValue(plan({ months }))
    renderWithProviders(<CashPlanView />)

    const done = await screen.findByTestId('cash-plan-done')
    expect(done).toHaveTextContent(t('cashPlan.soFar'))
    expect(done).toHaveTextContent(t('cashPlan.billPaid', { card: 'C6' }))
    expect(within(done).getByText('Investments')).toBeInTheDocument()
    // Its own card, not inside the coming days.
    expect(within(screen.getByTestId('cash-plan-days')).queryByTestId('cash-plan-done')).not.toBeInTheDocument()
  })

  it('warns on the day the money runs out', async () => {
    api.recurring.cashPlan.mockResolvedValue(plan({ first_negative_date: '2027-01-31' }))
    renderWithProviders(<CashPlanView />)

    expect(await screen.findByTestId('cash-plan-verdict')).toHaveTextContent(t('cashPlan.goesNegative', { date: 'Jan 31' }))
  })

  it('says how much of a month\'s money in is what people owe, on the months that have it', async () => {
    const base = plan()
    api.recurring.cashPlan.mockResolvedValue(
      plan({ months: base.months.map((m, i) => (i === 1 ? { ...m, from_people: '1240.00' } : m)) }),
    )
    const { user } = renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan')
    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))

    const shown = screen.getAllByTestId('cash-plan-from-people')
    expect(shown).toHaveLength(1)
    expect(shown[0]).toHaveTextContent(t('cashPlan.includesPeople', { amount: 'R$1,240.00' }))
  })

  it('opens a month with what people owe as one block, a line per person and their total', async () => {
    const base = plan()
    const person = (name: string, date: string, amount: string): CashPlanSheetLine => ({
      key: `person:${name}`, kind: 'person', name, direction: 'inflow', planned: null, done: '0.00',
      due: amount, dated: [{ date, name, amount }], bill: null,
    })
    api.recurring.cashPlan.mockResolvedValue(
      plan({
        months: base.months.map((m, i) =>
          i === 1 ? { ...m, sheet: [...(m.sheet ?? []), person('Shay', '2027-01-05', '1240.00'), person('Ana', '2027-01-29', '300.00')] } : m,
        ),
      }),
    )
    const { user } = renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan')
    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))
    await user.click(screen.getByRole('button', { name: /Jan/ }))

    const block = screen.getByTestId('cash-plan-people')
    expect(block).toHaveTextContent(t('cashPlan.fromPeopleTitle'))
    expect(block).toHaveTextContent('R$1,540.00')
    const rows = within(block).getAllByTestId('cash-plan-person')
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('Shay')
    expect(rows[0]).toHaveTextContent('R$1,240.00')
    expect(rows[1]).toHaveTextContent('Ana')
  })

  it('opens a month into its card bills and what each one is made of', async () => {
    const { user } = renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan')

    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))
    await user.click(screen.getByRole('button', { name: /Jan/ }))

    const sheetShown = screen.getByTestId('cash-plan-sheet')
    expect(sheetShown).toHaveTextContent(t('cashPlan.billOf', { card: 'C6', date: 'Jan 10' }))
    expect(sheetShown).toHaveTextContent('R$3,200.00')
    const shown = screen.getByTestId('cash-plan-bill')
    expect(within(shown).getByText(t('cashPlan.billInstallments')).nextSibling).toHaveTextContent('R$1,500.00')
    expect(within(shown).getByText(t('cashPlan.billSubscriptions')).nextSibling).toHaveTextContent('R$117.37')
    expect(within(shown).getByText(t('cashPlan.billTypical')).nextSibling).toHaveTextContent('R$382.63')
    expect(within(shown).getByText('Food').nextSibling).toHaveTextContent('R$1,200.00')
  })

  it('reads a month as a cash sheet: what it starts from, what is still due and what is left', async () => {
    const { user } = renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan')

    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))
    await user.click(screen.getByRole('button', { name: /Jan/ }))

    const shown = screen.getByTestId('cash-plan-sheet')
    expect(shown).toHaveTextContent(t('cashPlan.startFrom'))
    expect(shown).toHaveTextContent('R$9,439.00')
    expect(shown).toHaveTextContent(t('cashPlan.dueInTitle'))
    expect(shown).toHaveTextContent('Work income')
    expect(shown).toHaveTextContent('Loans')
    const dated = screen.getByTestId('cash-plan-dated')
    expect(within(dated).getByText(t('cashPlan.datedItem', { name: 'Mortgage', date: 'Jan 20' })).nextSibling).toHaveTextContent('R$2,160.00')
    expect(shown).toHaveTextContent(t('cashPlan.tagUnplanned'))
    expect(shown).toHaveTextContent('Eating out')
    expect(shown).toHaveTextContent(t('cashPlan.outsideOut'))
    expect(screen.getByTestId('cash-plan-left')).toHaveTextContent('R$35,327.73')
  })

  it('names the categories left out of the average as one-offs', async () => {
    api.recurring.cashPlan.mockResolvedValue(
      plan({
        one_off_categories: ['Personal loan', 'Repair'],
        one_off_lines: [
          { category_id: 'loan', category_name: 'Personal loan', amount: '23500.00' },
          { category_id: 'repair', category_name: 'Repair', amount: '1700.00' },
        ],
      }),
    )
    const { user } = renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan')

    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))
    await user.click(screen.getByRole('button', { name: /Jan/ }))

    expect(screen.getByTestId('cash-plan-one-offs')).toHaveTextContent(
      t('cashPlan.oneOffs', { names: 'Personal loan (R$23,500.00), Repair (R$1,700.00)' }),
    )
  })

  it('breaks the everyday spending and a bill down by category', async () => {
    const months = plan().months.map((m) =>
      m.month === '2027-01-01'
        ? { ...m, typical_lines: [{ category_id: 'food', category_name: 'Food', amount: '900.00' }, { category_id: null, category_name: null, amount: '50.00' }] }
        : m,
    )
    const withLines = { ...bill, typical_lines: [{ category_id: 'fun', category_name: 'Fun', amount: '382.63' }] }
    api.recurring.cashPlan.mockResolvedValue(
      plan({ months: months.map((m) => (m.sheet ? { ...m, sheet: sheet(withLines) } : m)) }),
    )
    const { user } = renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan')

    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))
    await user.click(screen.getByRole('button', { name: /Jan/ }))

    const lines = screen.getByTestId('cash-plan-typical-lines')
    expect(lines).toHaveTextContent('Food')
    expect(lines).toHaveTextContent(t('cashPlan.uncategorized'))
    expect(within(screen.getByTestId('cash-plan-bill')).getByText('Fun')).toBeInTheDocument()
  })

  it('splits a budget between the accounts and the card, and puts the card part on the bill', async () => {
    const withBudget = {
      ...bill, budgeted: '600.00',
      budgeted_lines: [{ category_id: 'groceries', category_name: 'Groceries', amount: '600.00' }],
    }
    const split: CashPlanSheetLine = {
      key: 'budget:groceries', kind: 'budget', name: 'Groceries', direction: 'outflow', planned: '900.00',
      done: '0.00', due: '300.00', dated: [], bill: null, card_planned: '600.00', card_done: '0.00', card_due: '600.00',
    }
    api.recurring.cashPlan.mockResolvedValue(
      plan({ months: plan().months.map((m) => (m.sheet && m.month === '2027-01-01' ? { ...m, sheet: [split, ...sheet(withBudget)] } : m)) }),
    )
    const { user } = renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan')

    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))
    await user.click(screen.getByRole('button', { name: /Jan/ }))

    const shown = screen.getByTestId('cash-plan-split')
    expect(shown).toHaveTextContent(t('cashPlan.splitAccounts', { planned: 'R$300.00', done: 'R$0.00', due: 'R$300.00' }))
    expect(shown).toHaveTextContent(t('cashPlan.splitCard', { planned: 'R$600.00', done: 'R$0.00', due: 'R$600.00' }))
    const onBill = screen.getByTestId('cash-plan-bill')
    expect(within(onBill).getByText(t('cashPlan.billBudgeted')).nextSibling).toHaveTextContent('R$600.00')
    expect(within(onBill).getByText('Groceries')).toBeInTheDocument()
  })

  it('shows what already came and went in the month under way', async () => {
    const months = plan().months.map((m, i) =>
      i === 0
        ? {
            ...m,
            done_inflow: '8000.00',
            done_outflow: '1450.00',
            done_lines: [
              {
                kind: 'bill' as const, name: 'C6', direction: 'outflow' as const, amount: '1200.00',
                lines: [{ category_id: 'fun', category_name: 'Fun', amount: '1200.00' }],
              },
              {
                kind: 'category' as const, name: 'Food', direction: 'outflow' as const, amount: '1250.00',
                items: [{ date: '2026-12-03', name: 'MARKET', amount: '1250.00' }],
              },
            ],
          }
        : m,
    )
    api.recurring.cashPlan.mockResolvedValue(plan({ months }))
    const { user } = renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan')

    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))
    // Out in this month is what went plus what is still due, with each part below.
    expect(screen.getByText('~R$16,450.00')).toBeInTheDocument()
    expect(screen.getByText(t('cashPlan.doneAndDueOut', { done: 'R$1,450.00', due: 'R$15,000.00' }))).toBeInTheDocument()
    expect(screen.getByText(t('cashPlan.doneAndDueIn', { done: 'R$8,000.00', due: 'R$6,000.00' }))).toBeInTheDocument()
    await user.click(screen.getAllByRole('button', { expanded: false })[0])

    const done = screen.getByTestId('cash-plan-done')
    expect(done).toHaveTextContent(t('cashPlan.billPaid', { card: 'C6' }))
    expect(done).toHaveTextContent('Food')
    // A bill paid says what it held; a large category lists its transactions.
    expect(within(done).getByText('Fun').nextSibling).toHaveTextContent('R$1,200.00')
    expect(within(screen.getByTestId('cash-plan-done-items')).getByText(t('cashPlan.datedItem', { name: 'MARKET', date: 'Dec 3' }))).toBeInTheDocument()
  })

  it('asks for more months ahead', async () => {
    const { user } = renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan')

    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))
    // The second group is the months ahead (the first is the months back).
    await user.click(screen.getAllByRole('button', { name: t('cashPlan.monthsShort', { count: 12 }) }).at(-1)!)
    expect(api.recurring.cashPlan).toHaveBeenLastCalledWith(12)

    await user.click(screen.getByRole('button', { name: t('cashPlan.monthsShort', { count: 36 }) }))
    expect(api.recurring.cashPlan).toHaveBeenLastCalledWith(36)
    expect(api.recurring.cashPlanHistory).not.toHaveBeenCalled()
  })

  it('looks back at the months already over, asking for them only when chosen', async () => {
    api.recurring.cashPlanHistory.mockResolvedValue({
      currency: 'BRL',
      today: '2026-12-13',
      months: [
        { month: '2026-10-01', start: '1000.00', balance: '1500.00', inflow: '5000.00', outflow: '4500.00', spending: '4000.00', committed: '0.00', result: '500.00', lines: [] },
        { month: '2026-11-01', start: '1500.00', balance: '900.00', inflow: '4000.00', outflow: '4600.00', spending: '4600.00', committed: '0.00', result: '-600.00', lines: [] },
      ],
    })
    const { user } = renderWithProviders(<CashPlanView />)
    await screen.findByTestId('cash-plan')
    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))
    expect(api.recurring.cashPlanHistory).not.toHaveBeenCalled()

    await user.click(screen.getAllByRole('button', { name: t('cashPlan.monthsShort', { count: 6 }) })[0])

    expect(api.recurring.cashPlanHistory).toHaveBeenCalledWith(6)
    const rows = await screen.findAllByTestId('cash-plan-past-month')
    expect(rows).toHaveLength(2)
    expect(rows[1]).toHaveTextContent('R$900.00')
    expect(within(rows[0]).getByTestId('cash-plan-result')).toHaveTextContent('+R$500.00')
    expect(within(rows[1]).getByTestId('cash-plan-result')).toHaveTextContent('-R$600.00')
    expect(rows[0]).toHaveTextContent(t('cashPlan.doneMonth'))
  })

  it('shows the month\'s result, with what came out of or went into investments', async () => {
    const months = plan().months.map((m, i) => (i === 0 ? { ...m, result: '1234.50', moved: '800.00' } : m))
    api.recurring.cashPlan.mockResolvedValue(plan({ months }))
    renderWithProviders(<CashPlanView />)

    const card = await screen.findByTestId('cash-plan-month-result')
    expect(card).toHaveTextContent(t('cashPlan.monthResult'))
    expect(card).toHaveTextContent('+R$1,234.50')
    expect(card).toHaveTextContent(t('cashPlan.movedIn', { amount: 'R$800.00' }))
  })

  it('says a month lost money, and that part of it was invested', async () => {
    api.recurring.cashPlan.mockResolvedValue(
      plan({ months: plan().months.map((m) => ({ ...m, result: '-950.25', moved: '-300.00' })) }),
    )
    const { user } = renderWithProviders(<CashPlanView />)
    const card = await screen.findByTestId('cash-plan-month-result')
    expect(card).toHaveTextContent('-R$950.25')
    expect(card).toHaveTextContent(t('cashPlan.movedOut', { amount: 'R$300.00' }))

    await user.click(screen.getByRole('button', { name: t('cashPlan.monthly') }))

    const results = screen.getAllByTestId('cash-plan-result')
    expect(results).toHaveLength(2)
    expect(results[1]).toHaveTextContent('-R$950.25')
    expect(results[1]).toHaveTextContent(t('cashPlan.movedOut', { amount: 'R$300.00' }))
    // A phone has no room for the column: the result goes under what is left.
    expect(screen.getAllByTestId('cash-plan-result-phone').map((el) => el.textContent)).toEqual(['-R$950.25', '-R$950.25'])
    // Month by month, in and out and the balance over time each have a chart.
    expect(screen.getByTestId('cash-plan-in-out')).toBeInTheDocument()
    expect(screen.getByTestId('cash-plan-balance')).toBeInTheDocument()
  })

  it('names the cards whose bills sit on an assumed cycle', async () => {
    api.recurring.cashPlan.mockResolvedValue(plan({ cards_without_cycle: ['C6'] }))
    renderWithProviders(<CashPlanView />)

    expect(await screen.findByText(t('cashPlan.cardsWithoutCycle', { cards: 'C6' }))).toBeInTheDocument()
  })
})
