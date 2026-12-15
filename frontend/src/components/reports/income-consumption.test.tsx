import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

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

const nets = [7800, -3500, 3200, 4100, 4600, 4400, 4500, 2300, 4300, 3900, 3500, 1500]
const keys = ['2025-12', '2026-01', '2026-02', '2026-03', '2026-04', '2026-05', '2026-06', '2026-07', '2026-08', '2026-09', '2026-10', '2026-11']
const months: IncomeConsumptionMonth[] = keys.map((k, i) => ({
  month: `${k}-01`,
  income: '18900.00',
  consumption: String(18900 - nets[i]),
  net: String(nets[i]),
  savings_rate: String(nets[i] / 18900),
  net_trend: i >= 2 ? '3000.00' : null,
  before_history: false,
  partial: false,
}))

const base: IncomeConsumption = {
  workspace_id: 'ws-1',
  currency: 'USD',
  today: '2026-12-09',
  month: '2026-11-01',
  first_month: '2025-12-01',
  months,
  savings: { rate: '0.0794', average_6: '0.1790', months_6: 6, average_12: '0.1750', months_12: 12 },
  comparison: {
    months: 6, average: '14750.00', actual: '17400.00', difference: '2650.00', share: '0.1797',
    drivers: [
      {
        category_id: 'shop', category_name: 'Shopping', actual: '2180.00', average: '900.00', difference: '1280.00',
        count: 3, average_count: '2.0',
        top: { name: 'Notebook', amount: '2000.00', date: '2026-11-27', installments: 10, installment_number: 1, on_card: true },
      },
      {
        category_id: 'fun', category_name: 'Leisure', actual: '480.00', average: '600.00', difference: '-120.00',
        count: 2, average_count: '3.0', top: null,
      },
    ],
  },
  trend: {
    direction: 'falling', streak: 3, streak_start: '2026-08-01', streak_from: '4300.00', net_now: '1500.00',
    consumption_3: '15933.33', consumption_prev_3: '14700.00', consumption_change: '0.0839', income_change: '0.0272',
  },
  seasonality: {
    state: 'waiting', history_months: 8, required_months: 12, shown_from: '2027-04-01', typical: null,
    months: Array.from({ length: 12 }, (_, i) => ({
      month: i + 1, recorded: i >= 3 && i <= 10, consumption: null, share: null, extra: null, income_share: null, years: 0, categories: [],
    })),
  },
  bridge: {
    total: '4120.00',
    bills: [{ account_id: 'c1', account_name: 'Visa', due_date: '2026-12-15', bought: '4120.00', amount: '5300.00', estimated: true }],
    later_installments: '5620.00',
    later_until: '2027-06-10',
  },
  new_installments: {
    count: 1,
    total: '20000.00',
    this_month: '2000.00',
    later: '18000.00',
    purchases: [
      {
        name: 'Notebook', date: '2026-11-27', installments: 10, installment_amount: '2000.00',
        total: '20000.00', this_month: '2000.00', later: '18000.00', on_card: true,
      },
    ],
  },
  unconverted_currencies: [],
}

describe('IncomeConsumptionView', () => {
  beforeEach(() => {
    api.recurring.incomeConsumption.mockReset()
  })

  it('reads the month against the average, the trend and the bridge', async () => {
    api.recurring.incomeConsumption.mockResolvedValue(base)
    renderWithProviders(<IncomeConsumptionView />)

    expect(await screen.findByTestId('savings-rate')).toHaveTextContent('7.9%')
    expect(
      screen.getByText(t('incomeConsumption.comparison.above', { month: 'November', percent: 18, n: 6 })),
    ).toBeInTheDocument()
    expect(
      screen.getByText(t('incomeConsumption.comparison.topInstallments', { name: 'Notebook', amount: '$2,000.00', number: 1, n: 10 })),
    ).toBeInTheDocument()
    expect(screen.getByTestId('trend-headline')).toHaveTextContent(
      t('incomeConsumption.trend.falling', { n: 3, from: '$4,300.00', start: 'August', now: '$1,500.00', month: 'November' }),
    )
    // The bridge's total leaves out the installments on the later bills (ADR 0125).
    expect(screen.getAllByText('$4,120.00').length).toBeGreaterThan(0)
    const fresh = screen.getByTestId('income-consumption-new-installments')
    expect(fresh).toHaveTextContent('$20,000.00')
    expect(fresh).toHaveTextContent('$18,000.00')
    expect(fresh).toHaveTextContent(t('incomeConsumption.newInstallments.item', { n: 10, amount: '$2,000.00' }))
    expect(screen.getByTestId('season-waiting')).toHaveTextContent(
      t('incomeConsumption.season.waiting', { n: 4, date: 'April 2027' }),
    )
  })

  it('reads my part by default and asks for the others\' or the whole when told to', async () => {
    const { user } = renderWithProviders(<IncomeConsumptionView />)
    await screen.findByTestId('income-consumption-month')
    expect(api.recurring.incomeConsumption).toHaveBeenLastCalledWith(undefined, 'mine')
    expect(screen.queryByTestId('income-consumption-scope-note')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: t('reports.scope.all') }))
    expect(api.recurring.incomeConsumption).toHaveBeenLastCalledWith(undefined, 'all')
    expect(await screen.findByTestId('income-consumption-scope-note')).toHaveTextContent(t('incomeConsumption.scopeAllNote'))

    await user.click(screen.getByRole('button', { name: t('reports.scope.others') }))
    expect(api.recurring.incomeConsumption).toHaveBeenLastCalledWith(undefined, 'others')
    expect(await screen.findByTestId('income-consumption-scope-note')).toHaveTextContent(t('incomeConsumption.scopeOthersNote'))
  })

  it('says a rising net and a month below the average, and shows the months that weighed', async () => {
    api.recurring.incomeConsumption.mockResolvedValue({
      ...base,
      comparison: { ...base.comparison!, share: '-0.1000', difference: '-1475.00', actual: '13275.00', drivers: [] },
      trend: { ...base.trend!, direction: 'rising', streak: 2, streak_start: '2026-09-01', streak_from: '3900.00' },
      bridge: null,
      new_installments: null,
      seasonality: {
        state: 'one_year', history_months: 12, required_months: 12, shown_from: null, typical: '15100.00',
        months: Array.from({ length: 12 }, (_, i) => ({
          month: i + 1, recorded: true, consumption: '15100.00', share: i === 0 ? '0.4500' : '0.0000',
          extra: i === 0 ? '6800.00' : '0.00', income_share: '0.0000', years: 1, categories: i === 0 ? ['Taxes'] : [],
        })),
      },
    })
    renderWithProviders(<IncomeConsumptionView />)

    expect(
      await screen.findByText(t('incomeConsumption.comparison.below', { month: 'November', percent: 10, n: 6 })),
    ).toBeInTheDocument()
    expect(screen.getByTestId('trend-headline')).toHaveTextContent(
      t('incomeConsumption.trend.rising', { n: 2, from: '$3,900.00', start: 'September', now: '$1,500.00', month: 'November' }),
    )
    expect(screen.getByText(t('incomeConsumption.season.titleOneYear'))).toBeInTheDocument()
    // December is under way and weighed nothing; January is coming and did.
    expect(screen.getByText(t('incomeConsumption.season.coming', { month: 'January' }))).toBeInTheDocument()
    expect(screen.queryByTestId('income-consumption-bridge')).not.toBeInTheDocument()
    expect(screen.queryByTestId('income-consumption-new-installments')).not.toBeInTheDocument()
  })
})
