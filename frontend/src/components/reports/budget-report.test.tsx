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
      actual_accounts: '350.00', actual_card: '700.00', actual: '1050.00',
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
    // Spent with no budget: its own section, planned nothing.
    expect(screen.getByText(t('budgetReport.unbudgetedTitle'))).toBeInTheDocument()
    expect((screen.getByText('Dining').closest('li') as HTMLElement)).toHaveTextContent('—')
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

  it('projects the month under way: where it closes, what is at risk and what is left a day', async () => {
    const paced = month('2026-12-01', {
      partial: true, days_left: 22, days_in_month: 31, projected_outflow: '1500.00', planned_outflow: '1000.00',
      actual_outflow: '540.00',
      lines: [
        {
          category_id: 'gym', category_name: 'Gym', direction: 'outflow', planned: '100.00', card_planned: '0.00',
          actual_accounts: '40.00', actual_card: '0.00', actual: '40.00', projected: '40.00', scheduled: '0.00',
          daily_typical: null, daily_allowance: null, projection_kind: 'none',
        },
        {
          category_id: 'food', category_name: 'Groceries', direction: 'outflow', planned: '900.00', card_planned: '600.00',
          actual_accounts: '200.00', actual_card: '300.00', actual: '500.00', projected: '1460.00', scheduled: '120.00',
          daily_typical: '38.18', daily_allowance: '12.73', projection_kind: 'pace',
        },
      ],
    })
    api.recurring.budgetReport.mockResolvedValue(report([paced]))
    api.recurring.budgetReportCategory.mockResolvedValue({
      ...detail, actual: '500.00', projected: '1460.00', scheduled: '120.00', daily_typical: '38.18',
      daily_allowance: '12.73', projection_kind: 'pace', days_left: 22,
    })
    const { user } = renderWithProviders(<BudgetReportView />)

    expect(await screen.findByTestId('budget-report-closes')).toHaveTextContent('~$1,500.00')
    expect(screen.getByTestId('budget-report-closes')).toHaveTextContent(t('budgetReport.closesOver', { amount: '$500.00' }))
    expect(screen.getByTestId('budget-pace-legend')).toBeInTheDocument()
    const rows = screen.getAllByTestId('budget-pace-row')
    // The one headed past its budget comes first.
    expect(rows[0]).toHaveTextContent('Groceries')
    expect(within(rows[0]).getByTestId('budget-pace-closes')).toHaveTextContent('$1,460.00')
    expect(within(rows[0]).getByTestId('budget-pace-day')).toHaveTextContent(t('budgetReport.perDayUpTo', { amount: '$12.73' }))
    expect(rows[1]).toHaveTextContent(t('budgetReport.noProjection'))

    await user.click(within(rows[0]).getByText('Groceries'))
    const pace = await screen.findByTestId('budget-detail-pace')
    expect(pace).toHaveTextContent(t('budgetReport.detail.paceCloses', { amount: '~$1,460.00' }))
    expect(pace).toHaveTextContent(
      t('budgetReport.detail.paceHow', { actual: '$500.00', daily: '$38.18', days: 22, scheduled: '$120.00' }),
    )
    expect(pace).toHaveTextContent(t('budgetReport.detail.allowance', { amount: '$12.73', days: 22 }))
  })

  it('shows a closed month with the difference, the biggest overrun first', async () => {
    api.recurring.budgetReport.mockResolvedValue(report([month('2026-11-01')]))
    renderWithProviders(<BudgetReportView />)

    expect(await screen.findByText(t('budgetReport.outflowByOverrun'))).toBeInTheDocument()
    expect(screen.queryByTestId('budget-report-closes')).not.toBeInTheDocument()
    expect(screen.getAllByText(t('budgetReport.colDifference')).length).toBeGreaterThan(0)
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
})
