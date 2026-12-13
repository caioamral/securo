import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import { IncomeConsumptionView } from '@/components/reports/income-consumption'
import { renderWithProviders, t } from '@/test/utils'
import type { IncomeConsumption, IncomeConsumptionMonth } from '@/types'

const api = vi.hoisted(() => ({
  recurring: { incomeConsumption: vi.fn(), budgetReportCategory: vi.fn(), linkTransaction: vi.fn() },
  transactions: { unlinkRecurring: vi.fn() },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))

const month = (m: string, saved: string): IncomeConsumptionMonth => ({
  month: `${m}-01`,
  income: '10000.00',
  consumption: '6000.00',
  net: '4000.00',
  savings_rate: '0.4',
  net_trend: null,
  before_history: false,
  partial: false,
  by_spending_type: { fixed: '2500.00', essential_variable: '1500.00', reducible: '800.00', cuttable: '400.00', untyped: '800.00' },
  saved,
})

const data: IncomeConsumption = {
  workspace_id: 'ws-1',
  currency: 'USD',
  today: '2026-12-09',
  month: '2026-11-01',
  first_month: '2026-09-01',
  months: [month('2026-09', '1000.00'), month('2026-10', '1200.00'), month('2026-11', '3000.00')],
  savings: { rate: '0.4', average_6: '0.4', months_6: 2, average_12: '0.4', months_12: 2 },
  comparison: null,
  trend: null,
  seasonality: { state: 'waiting', history_months: 3, required_months: 12, shown_from: null, typical: null, months: [] },
  bridge: null,
  new_installments: null,
  unconverted_currencies: [],
  spending_types: {
    essential: '4000.00', essential_average: '4000.00', essential_share: '0.6667',
    cut_potential: '1200.00', cut_potential_average: '1200.00', cut_potential_share: '0.2',
    untyped: '800.00', untyped_share: '0.1333', months: 2, liquid_balance: '24000.00', emergency_months: '6.0',
  },
  saved: { amount: '3000.00', average: '1100.00', months: 2, into_assets: '2000.00', share_of_net: '0.75' },
}

describe('IncomeConsumptionView by spending type', () => {
  beforeEach(() => api.recurring.incomeConsumption.mockReset())

  it('shows the essential cost, what could be cut and what was saved', async () => {
    api.recurring.incomeConsumption.mockResolvedValue(data)
    renderWithProviders(<IncomeConsumptionView />)

    const card = await screen.findByTestId('income-consumption-types')
    expect(within(card).getByTestId('essential-cost')).toHaveTextContent('$4,000.00')
    expect(within(card).getByTestId('essential-cost')).toHaveTextContent('67%')
    expect(within(card).getByTestId('emergency-months')).toHaveTextContent(t('incomeConsumption.types.emergency', { months: '6' }))
    expect(within(card).getByTestId('cut-potential')).toHaveTextContent('$1,200.00')
    const saved = within(card).getByTestId('saved')
    expect(saved).toHaveTextContent('$3,000.00')
    expect(saved).toHaveTextContent(t('incomeConsumption.types.intoAssets', { amount: '$2,000.00' }))
    expect(saved).toHaveTextContent(t('incomeConsumption.types.savedShare', { percent: '75%' }))
    expect(within(card).getAllByTestId('type-bar')).toHaveLength(3)
    expect(within(card).getAllByTestId('type-bar')[2].getAttribute('aria-label')).toContain(`${t('spendingType.fixed')}: $2,500.00`)
  })

  it('asks to classify when much of the consumption has no type', async () => {
    api.recurring.incomeConsumption.mockResolvedValue(data)
    renderWithProviders(<IncomeConsumptionView />)

    const warning = await screen.findByTestId('untyped-warning')
    expect(within(warning).getByRole('link', { name: t('spendingType.classifyButton') })).toHaveAttribute('href', '/categories?classify=1')
  })

  it('leaves the card out without the summary and the warning out when almost all is typed', async () => {
    api.recurring.incomeConsumption.mockResolvedValue({ ...data, spending_types: null })
    const { unmount } = renderWithProviders(<IncomeConsumptionView />)
    await screen.findByTestId('income-consumption-savings')
    expect(screen.queryByTestId('income-consumption-types')).not.toBeInTheDocument()
    unmount()

    api.recurring.incomeConsumption.mockResolvedValue({
      ...data,
      spending_types: { ...data.spending_types!, untyped_share: '0.02' },
      saved: { ...data.saved!, into_assets: '0.00' },
    })
    renderWithProviders(<IncomeConsumptionView />)
    const card = await screen.findByTestId('income-consumption-types')
    expect(screen.queryByTestId('untyped-warning')).not.toBeInTheDocument()
    expect(within(card).getByTestId('saved')).not.toHaveTextContent(t('incomeConsumption.types.intoAssets', { amount: '$0.00' }))
  })

  it('shows the loan principal paid down inside what was saved, only when there is some', async () => {
    api.recurring.incomeConsumption.mockResolvedValue({
      ...data,
      saved: { ...data.saved!, into_loans: '900.00' },
    })
    const { unmount } = renderWithProviders(<IncomeConsumptionView />)
    const line = await screen.findByTestId('saved-into-loans')
    expect(line).toHaveTextContent(t('incomeConsumption.types.intoLoans', { amount: '$900.00' }))
    // The share's base is what was left plus the principal: the line says so.
    expect(screen.getByTestId('saved-share')).toHaveTextContent(t('incomeConsumption.types.savedShareWithLoans', { percent: '75%' }))
    unmount()

    api.recurring.incomeConsumption.mockResolvedValue({ ...data, saved: { ...data.saved!, into_loans: '0.00' } })
    renderWithProviders(<IncomeConsumptionView />)
    await screen.findByTestId('saved')
    expect(screen.queryByTestId('saved-into-loans')).not.toBeInTheDocument()
    expect(screen.getByTestId('saved-share')).toHaveTextContent(t('incomeConsumption.types.savedShare', { percent: '75%' }))
  })
})
