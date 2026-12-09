import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import { BudgetReportView } from '@/components/reports/budget-report'
import { renderWithProviders, t } from '@/test/utils'
import type { BudgetReport, BudgetReportMonth } from '@/types'

const api = vi.hoisted(() => ({ recurring: { budgetReport: vi.fn() } }))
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

beforeEach(() => {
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
    expect(within(table).getAllByRole('columnheader')).toHaveLength(7)
    expect(within(table).getAllByText('Groceries')).toHaveLength(1)
  })
})
