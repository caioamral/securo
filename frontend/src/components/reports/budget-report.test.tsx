import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import { BudgetReportView } from '@/components/reports/budget-report'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { renderWithProviders, t } from '@/test/utils'
import type { BudgetReport, BudgetReportCategoryDetail, BudgetReportMonth } from '@/types'

const api = vi.hoisted(() => ({
  recurring: { budgetReport: vi.fn(), budgetReportCategory: vi.fn(), linkTransaction: vi.fn() },
  transactions: { unlinkRecurring: vi.fn() },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))

const month = (m: string, over: Partial<BudgetReportMonth> = {}): BudgetReportMonth => ({
  month: m, partial: false, planned_inflow: '5000.00', planned_outflow: '900.00', actual_inflow: '5000.00',
  actual_outflow: '1050.00', unbudgeted_outflow: '80.00',
  lines: [
    {
      category_id: 'salary', category_name: 'Salary', direction: 'inflow', planned: '5000.00', card_planned: '0.00',
      actual_accounts: '5000.00', actual_card: '0.00', actual: '5000.00',
    },
    {
      category_id: 'food', category_name: 'Groceries', direction: 'outflow', planned: '900.00', card_planned: '600.00',
      actual_accounts: '350.00', actual_card: '700.00', actual: '1050.00', average: '820.00',
    },
    {
      category_id: 'dining', category_name: 'Dining', direction: 'outflow', planned: null, card_planned: '0.00',
      actual_accounts: '0.00', actual_card: '80.00', actual: '80.00',
    },
  ],
  ...over,
})

const report = (months: BudgetReportMonth[]): BudgetReport => ({
  workspace_id: 'ws-1', currency: 'USD', today: '2026-12-09', months, payment_mix: [],
})

const detail: BudgetReportCategoryDetail = {
  category_id: 'food', category_name: 'Groceries', currency: 'USD', today: '2026-12-09', month: '2026-12-01',
  partial: true, direction: 'outflow', planned: '900.00', card_planned: '600.00', budget_kind: 'recurring',
  budget_since: '2026-06-01', actual_accounts: '350.00', actual_card: '700.00', actual: '1050.00',
  expected: [
    { recurring_id: 'r1', description: 'Market club', date: '2026-12-02', amount: '300.00', on_card: false, status: 'done', transaction_ids: ['t1'], guess: null },
    { recurring_id: 'r2', description: 'Box delivery', date: '2026-12-20', amount: '120.00', on_card: true, status: 'upcoming', transaction_ids: [], guess: null },
  ],
  transactions: [
    {
      id: 't1', date: '2026-12-02', description: 'MARKET CLUB', payee: null, account_id: 'a1', account_name: 'Checking',
      on_card: false, amount: '350.00', original_amount: '350.00', original_currency: 'USD', recurring_transaction_id: 'r1',
      installment_number: null, total_installments: null, bill_date: null, reporting_date: '2026-12-01',
    },
    {
      id: 't2', date: '2026-12-05', description: 'BIG STORE', payee: null, account_id: 'a2', account_name: 'Visa',
      on_card: true, amount: '700.00', original_amount: '700.00', original_currency: 'USD', recurring_transaction_id: null,
      installment_number: 2, total_installments: 3, bill_date: '2027-01-10',
    },
  ],
  history: [{ month: '2026-11-01', planned: '900.00', actual: '800.00' }],
}

beforeEach(() => {
  api.recurring.budgetReportCategory.mockReset()
  api.recurring.budgetReportCategory.mockResolvedValue(detail)
  api.recurring.budgetReport.mockReset()
  api.recurring.budgetReport.mockImplementation(async (_month?: string, months = 1) =>
    report(Array.from({ length: months }, (_, i) => month(`2026-${String(12 - months + 1 + i).padStart(2, '0')}-01`, { partial: i === months - 1 }))),
  )
})

describe('Budget vs. actual', () => {
  it('compares each category with its budget, from the accounts and on a card', async () => {
    renderWithProviders(<BudgetReportView />)
    await screen.findAllByTestId('budget-report-table')

    expect(screen.getByText(t('budgetReport.usedShare', { percent: 117 }))).toBeInTheDocument()
    const food = screen.getByText('Groceries').closest('li') as HTMLElement
    expect(within(food).getByTestId('budget-report-sources')).toHaveTextContent(
      `${t('budgetReport.fromAccounts', { amount: '$350.00' })} · ${t('budgetReport.onCard', { amount: '$700.00' })}`,
    )
    expect(food).toHaveTextContent(t('budgetReport.plannedSplit', { accounts: '$300.00', card: '$600.00' }))
    expect(food).toHaveTextContent('117%')
    // What it usually comes to, next to where it was paid.
    expect(within(food).getByTestId('budget-report-sources')).toHaveTextContent(t('budgets.average', { amount: '$820.00' }))
    // One table for all of them, and spent with no budget reads as over it.
    // Income and spending each have their own table.
    expect(screen.getAllByTestId('budget-report-table')).toHaveLength(2)
    const dining = screen.getByText('Dining').closest('li') as HTMLElement
    expect(dining).toHaveTextContent('—')
    expect(dining).toHaveTextContent('-$80.00')
    expect(within(dining).getByTestId('budget-report-over')).toHaveTextContent(t('budgetReport.overBudget'))
  })

  it('steps back a month and shows six months side by side', async () => {
    const { user } = renderWithProviders(<BudgetReportView />)
    await screen.findAllByTestId('budget-report-table')

    await user.click(screen.getByRole('button', { name: t('budgets.previousMonth') }))
    expect(api.recurring.budgetReport).toHaveBeenLastCalledWith('2026-11-01', 1)

    await user.click(screen.getByRole('button', { name: t('budgetReport.viewMonths') }))
    const table = await screen.findByTestId('budget-report-months')
    expect(api.recurring.budgetReport).toHaveBeenLastCalledWith('2026-11-01', 6)
    expect(within(table).getAllByRole('columnheader')).toHaveLength(8)
    expect(within(table).getAllByText('Groceries')).toHaveLength(1)
    // Closed months over by 16.7% sit on the middle shade; the average leaves out the month under way.
    const groceries = within(table).getByText('Groceries').closest('tr') as HTMLElement
    expect(groceries.querySelectorAll('[data-heat="mid"]')).toHaveLength(5)
    expect(within(groceries).getByTestId('budget-report-average')).toHaveTextContent('$1,050.00')
  })

  it('adds the settlements with people after the categories, over the months the screen shows', async () => {
    api.recurring.budgetReport.mockResolvedValue({
      ...report([month('2026-12-01', { partial: true })]),
      settlements: [
        {
          member_id: 'm1', name: 'Shay', pays_on_day: 5, still_missing: '400.00',
          months: [{ month: '2026-12-01', pay_date: '2026-12-05', expected: '200.00', received: '0.00' }],
        },
      ],
    })
    renderWithProviders(<BudgetReportView />)
    const block = await screen.findByTestId('budget-report-settlements')
    expect(within(block).getByText('Shay')).toBeInTheDocument()
    expect(within(block).getByTestId('budget-report-settlement-missing')).toHaveTextContent('$400.00')
  })

  it('reads the month under way and a closed one alike, with no projection', async () => {
    for (const m of [month('2026-12-01', { partial: true }), month('2026-11-01')]) {
      api.recurring.budgetReport.mockResolvedValue(report([m]))
      const { unmount } = renderWithProviders(<BudgetReportView />)
      await screen.findByTestId('budget-report-expense')
      expect(screen.queryByTestId('budget-report-closes')).not.toBeInTheDocument()
      expect(screen.queryByTestId('budget-pace-legend')).not.toBeInTheDocument()
      expect(screen.getAllByText(t('budgetReport.colLeft'))).toHaveLength(1)
      unmount()
    }
  })

  it('keeps income and spending in their own tables, income past its expectation being good news', async () => {
    const mixed = month('2026-12-01', {
      partial: true,
      lines: [
        {
          category_id: 'pay', category_name: 'Salary', direction: 'inflow', planned: '1000.00', card_planned: '0.00',
          actual_accounts: '1200.00', actual_card: '0.00', actual: '1200.00',
        },
        {
          category_id: 'rent', category_name: 'Rental income', direction: 'inflow', planned: '500.00', card_planned: '0.00',
          actual_accounts: '0.00', actual_card: '0.00', actual: '0.00',
        },
        {
          category_id: 'food', category_name: 'Groceries', direction: 'outflow', planned: '900.00', card_planned: '0.00',
          actual_accounts: '300.00', actual_card: '0.00', actual: '300.00',
        },
      ],
    })
    api.recurring.budgetReport.mockResolvedValue(report([mixed]))
    renderWithProviders(<BudgetReportView />)

    const income = await screen.findByTestId('budget-report-income')
    const expense = screen.getByTestId('budget-report-expense')
    expect(within(income).getByText(t('budgetReport.incomeTitle'))).toBeInTheDocument()
    expect(within(income).getByText(t('budgetReport.colToReceive'))).toBeInTheDocument()
    expect(within(expense).getByText(t('budgetReport.colLeft'))).toBeInTheDocument()
    expect(within(income).queryByText('Groceries')).not.toBeInTheDocument()
    // Past what was expected is more, not a shortfall; what is not in yet is what is left to receive.
    const salary = within(income).getByText('Salary').closest('li') as HTMLElement
    expect(salary).toHaveTextContent(`+$200.00${t('budgetReport.aboveExpected')}`)
    expect(salary).toHaveTextContent('120%')
    expect(within(income).getByText('Rental income').closest('li')).toHaveTextContent('$500.00')
    expect(within(expense).getByText('Groceries').closest('li')).toHaveTextContent('$600.00')
    expect(screen.queryByText(t('budgetReport.overBudget'))).not.toBeInTheDocument()
  })

  it('shows a category with money in and out on both sides and investments in a section of their own (ADR 0107)', async () => {
    const both = month('2026-12-01', {
      lines: [
        {
          category_id: 'shay', category_name: 'Shay', direction: 'inflow', planned: '2547.00', card_planned: '0.00',
          actual_accounts: '2547.00', actual_card: '0.00', actual: '2547.00', separate_directions: true,
        },
        {
          category_id: 'shay', category_name: 'Shay', direction: 'outflow', planned: null, card_planned: '0.00',
          actual_accounts: '0.00', actual_card: '583.32', actual: '583.32', separate_directions: true,
        },
        {
          category_id: 'invest', category_name: 'Investing', direction: 'outflow', planned: '5000.00', card_planned: '0.00',
          actual_accounts: '6000.00', actual_card: '0.00', actual: '6000.00', separate_directions: true, investment: true,
        },
        {
          category_id: 'redeem', category_name: 'Redemptions', direction: 'inflow', planned: '20000.00', card_planned: '0.00',
          actual_accounts: '0.00', actual_card: '0.00', actual: '0.00', separate_directions: true, investment: true,
        },
      ],
    })
    api.recurring.budgetReport.mockResolvedValue(report([both]))
    api.recurring.budgetReportCategory.mockResolvedValue(detail)
    const { user } = renderWithProviders(<BudgetReportView />)

    const income = await screen.findByTestId('budget-report-income')
    const expense = screen.getByTestId('budget-report-expense')
    expect(within(income).getByText('Shay')).toBeInTheDocument()
    expect(within(expense).getByText('Shay')).toBeInTheDocument()
    expect(within(income).queryByText('Redemptions')).not.toBeInTheDocument()
    const invested = screen.getByTestId('budget-report-invested')
    expect(within(invested).getByText(t('budgetReport.investedTitle'))).toBeInTheDocument()
    // Investing more than planned is not over a budget.
    expect(within(invested).getByText('Investing').closest('li')).not.toHaveTextContent(t('budgetReport.overBudget'))
    expect(within(screen.getByTestId('budget-report-redeemed')).getByText('Redemptions')).toBeInTheDocument()

    await user.click(within(income).getByText('Shay'))
    expect(api.recurring.budgetReportCategory).toHaveBeenCalledWith('shay', '2026-12-01', 'inflow')
  })

  it('opens a category to the budget, the recurring it expected and the transactions behind the actual', async () => {
    const { user } = renderWithProviders(<BudgetReportView />)
    await screen.findAllByTestId('budget-report-table')

    await user.click(screen.getByText('Groceries'))
    const dialog = await screen.findByTestId('budget-category-detail')
    expect(api.recurring.budgetReportCategory).toHaveBeenCalledWith('food', '2026-12-01')
    await within(dialog).findByTestId('budget-detail-transactions')

    const compare = within(dialog).getByTestId('budget-detail-compare')
    expect(within(compare).getByText(t('budgetReport.detail.card')).closest('tr')).toHaveTextContent('$600.00$700.00+$100.00')
    const breakdown = within(dialog).getByTestId('budget-detail-breakdown')
    expect(breakdown).toHaveTextContent(`${t('budgetReport.detail.expectedTotal', { count: 2 })}$420.00`)
    expect(breakdown).toHaveTextContent(`${t('budgetReport.detail.othersTotal', { count: 1 })}$700.00`)
    // What came in folds away; what is still open stays in view.
    expect(within(dialog).getByTestId('budget-detail-expected')).toHaveTextContent('Box delivery')
    expect(within(dialog).queryByTestId('budget-detail-done')).toBeNull()
    await user.click(within(dialog).getByRole('button', { name: new RegExp(t('budgetReport.detail.doneTitle', { count: 1 }).replace(/[()]/g, '\\$&')) }))
    expect(within(dialog).getByTestId('budget-detail-done')).toHaveTextContent(t('budgetReport.detail.paidDifferent', { amount: '$350.00' }))
    // Not expected first; a card row says which bill pays it.
    const rows = within(within(dialog).getByTestId('budget-detail-transactions')).getAllByRole('listitem')
    expect(rows[0]).toHaveTextContent('BIG STORE')
    expect(rows[0]).toHaveTextContent(t('budgetReport.detail.notExpected'))
    expect(rows[0]).toHaveTextContent(t('budgetReport.detail.billOf', { month: 'Jan 27' }))
    // A reporting period the user set is shown on the row.
    expect(rows[1]).toHaveTextContent(t('budgetReport.detail.reportingDate', { date: 'Dec 01' }))
    expect(within(dialog).getByRole('link', { name: t('budgetReport.detail.openStatement') })).toHaveAttribute(
      'href',
      '/transactions?category_id=food&from=2026-12-01&to=2026-12-09',
    )

    // A past month opens in the same window, to see what made it.
    await user.click(within(within(dialog).getByTestId('budget-detail-history')).getByRole('button', { name: /Nov 26/ }))
    expect(api.recurring.budgetReportCategory).toHaveBeenLastCalledWith('food', '2026-11-01')
    expect(within(dialog).getByTestId('budget-detail-month')).toHaveTextContent('November 2026')
  })

  it('guesses the transaction that paid an unlinked recurring one, and links it on confirm', async () => {
    localStorage.clear()
    api.recurring.linkTransaction.mockResolvedValue({})
    api.recurring.budgetReportCategory.mockResolvedValue({
      ...detail,
      expected: [
        {
          recurring_id: 'r1', description: 'Market club', date: '2026-12-02', amount: '360.00', on_card: false,
          status: 'probable', transaction_ids: [],
          guess: { transaction_id: 't1', date: '2026-12-02', description: 'MARKET CLUB', account_name: 'Checking', amount: '350.00', pending: false },
        },
        {
          recurring_id: 'r2', description: 'Box delivery', date: '2026-12-20', amount: '120.00', on_card: false,
          status: 'scheduled', transaction_ids: [],
          guess: { transaction_id: 't9', date: '2026-12-20', description: 'BOX', account_name: 'Visa', amount: '120.00', pending: true },
        },
      ],
      transactions: detail.transactions.map((tx) => ({ ...tx, recurring_transaction_id: null })),
    })
    const workspace = { canWrite: true, hasModule: () => true } as unknown as React.ContextType<typeof WorkspaceContext>
    const { user } = renderWithProviders(
      <WorkspaceContext.Provider value={workspace}>
        <BudgetReportView />
      </WorkspaceContext.Provider>,
    )
    await screen.findAllByTestId('budget-report-table')
    await user.click(screen.getByText('Groceries'))
    const dialog = await screen.findByTestId('budget-category-detail')
    const expected = await within(dialog).findByTestId('budget-detail-expected')

    const market = within(expected).getByText('Market club').closest('li') as HTMLElement
    expect(market).toHaveTextContent(t('budgetReport.detail.statusProbable', { date: 'Dec 02' }))
    expect(market).toHaveTextContent(t('budgetReport.detail.paidDifferent', { amount: '$350.00' }))
    expect(within(dialog).getByText('MARKET CLUB', { selector: 'p' }).closest('li')).toHaveTextContent(
      t('budgetReport.detail.probableOf', { name: 'Market club' }),
    )
    expect(within(dialog).getByTestId('budget-detail-breakdown')).toHaveTextContent(`${t('budgetReport.detail.probableTotal')}$350.00`)
    const box = within(expected).getByText('Box delivery').closest('li') as HTMLElement
    expect(box).toHaveTextContent(t('budgetReport.detail.statusScheduled', { account: 'Visa', amount: '$120.00' }))
    expect(within(box).queryByRole('button', { name: t('budgetReport.detail.confirm') })).toBeNull()

    await user.click(within(market).getByRole('button', { name: t('budgetReport.detail.confirm') }))
    expect(api.recurring.linkTransaction).toHaveBeenCalledWith('r1', 't1', '2026-12-02')

    await user.click(within(market).getByRole('button', { name: t('budgetReport.detail.dismiss') }))
    expect(market).toHaveTextContent(t('budgetReport.detail.statusLate'))
    expect(market).toHaveTextContent(t('budgetReport.detail.guessDismissed'))
    await user.click(within(market).getByRole('button', { name: t('budgetReport.detail.restoreGuess') }))
    expect(within(market).getByRole('button', { name: t('budgetReport.detail.confirm') })).toBeInTheDocument()
  })

  it('adds the spending up by type and groups the table by type', async () => {
    api.recurring.budgetReport.mockImplementation(async () => report([month('2026-12-01', {
      partial: true,
      lines: [
        ...month('2026-12-01').lines.map((line) => (line.category_id === 'food' ? { ...line, spending_type: 'essential_variable' as const } : line)),
      ],
      by_spending_type: [
        { spending_type: 'essential_variable', planned: '900.00', actual: '1050.00', unbudgeted: '0' },
        { spending_type: 'untyped', planned: '0', actual: '0', unbudgeted: '80.00' },
      ],
    })]))
    const { user } = renderWithProviders(<BudgetReportView />)

    const types = await screen.findByTestId('budget-report-types')
    const rows = within(types).getAllByTestId('budget-report-type')
    expect(rows[0]).toHaveTextContent(t('spendingType.essentialVariable'))
    expect(rows[0]).toHaveTextContent('117%')
    expect(rows[1]).toHaveTextContent(t('spendingType.none'))
    expect(rows[1]).toHaveTextContent('$80.00')

    await user.click(within(types).getByRole('checkbox', { name: t('budgetReport.types.group') }))
    const tables = screen.getAllByTestId('budget-report-expense')
    expect(tables).toHaveLength(2)
    expect(tables[0]).toHaveTextContent(t('spendingType.essentialVariable'))
    expect(within(tables[0]).getByText('Groceries')).toBeInTheDocument()
    expect(within(tables[1]).getByText('Dining')).toBeInTheDocument()
  })

  it('says how many transactions have a type of their own, which the subtotals do not read (ADR 0124)', async () => {
    api.recurring.budgetReport.mockImplementation(async () => report([month('2026-12-01', {
      partial: true,
      by_spending_type: [
        { spending_type: 'essential_variable', planned: '900.00', actual: '1050.00', unbudgeted: '0' },
        { spending_type: 'untyped', planned: '0', actual: '0', unbudgeted: '80.00' },
      ],
      own_spending_types: 2,
    })]))
    renderWithProviders(<BudgetReportView />)
    const types = await screen.findByTestId('budget-report-types')
    expect(within(types).getByTestId('budget-report-own-types')).toHaveTextContent(
      t('budgetReport.types.ownNote', { count: 2 }),
    )
  })

  it('shows no type block when nothing is classified', async () => {
    renderWithProviders(<BudgetReportView />)
    await screen.findAllByTestId('budget-report-table')
    expect(screen.queryByTestId('budget-report-types')).not.toBeInTheDocument()
  })
})

