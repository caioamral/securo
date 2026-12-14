import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import {
  CashflowForecastWidget,
  CommitmentsWidget,
  MonthInsightsWidget,
  OwedToMeWidget,
} from '@/components/dashboard-insights-widgets'
import type { DashboardScope } from '@/components/dashboard-widgets'
import { renderWithProviders } from '@/test/utils'
import type { CardRecurringItem, DashboardSummary, InstallmentPurchase } from '@/types'

const api = vi.hoisted(() => ({
  dashboard: { summary: vi.fn(), spendingByCategory: vi.fn(), monthlyTrend: vi.fn() },
  recurring: { cardDetected: vi.fn(), installments: vi.fn(), cashflow: vi.fn(), cashPlan: vi.fn() },
  groups: { list: vi.fn(), balances: vi.fn() },
  reports: { netWorth: vi.fn() },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-people', () => ({
  usePeople: () => ({
    group: { id: 'g', members: [{ id: 'm1', name: 'Ana' }, { id: 'm2', name: 'Bia' }] },
  }),
}))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v, privacyMode: false, MASK: '••••' }) }))

const scope: DashboardScope = { month: '2026-03', activeAccountIds: null, activeWalletIds: null, noAccounts: false, currency: 'USD' }
const summary = (income: number, expenses: number) => ({ monthly_income_primary: income, monthly_expenses_primary: expenses }) as DashboardSummary
const category = (name: string, total: number) => ({ category_id: name, category_name: name, total }) as never

beforeEach(() => {
  vi.clearAllMocks()
})

describe('MonthInsightsWidget', () => {
  it('compares spending with last month and names the category that moved most', async () => {
    api.dashboard.summary.mockImplementation((day: string) =>
      Promise.resolve(day.startsWith('2026-03') ? summary(1000, 600) : summary(1000, 500)),
    )
    api.dashboard.spendingByCategory.mockImplementation((day: string) =>
      Promise.resolve(day.startsWith('2026-03') ? [category('Dining', 300), category('Rent', 300)] : [category('Dining', 100), category('Rent', 300)]),
    )
    renderWithProviders(<MonthInsightsWidget scope={scope} />)
    expect(await screen.findByText(/spent 20% more/)).toBeInTheDocument()
    expect(screen.getByText(/Dining rose the most/)).toBeInTheDocument()
    expect(screen.getByText(/keeping 40%/)).toBeInTheDocument()
  })
})

describe('OwedToMeWidget', () => {
  it('shows who owes you and who you owe', async () => {
    api.groups.list.mockResolvedValue([
      { id: 'g', notes: 'securo:people', members: [{ id: 'm1', name: 'Ana' }, { id: 'm2', name: 'Bia' }] },
    ])
    api.groups.balances.mockResolvedValue({
      default_currency: 'USD',
      lines: [
        { member_id: 'm1', currency: 'USD', amount: 50, amount_in_default_currency: 50 },
        { member_id: 'm2', currency: 'USD', amount: -20, amount_in_default_currency: -20 },
      ],
    })
    renderWithProviders(<OwedToMeWidget scope={scope} />)
    expect(await screen.findByText('Ana')).toBeInTheDocument()
    expect(screen.getByText('Bia')).toBeInTheDocument()
    expect(screen.getAllByText('$50.00').length).toBeGreaterThan(0)
  })
})

describe('CommitmentsWidget', () => {
  it('lists installments about to end and bills that went up', async () => {
    const soon = new Date(Date.now() + 20 * 24 * 60 * 60 * 1000).toISOString().slice(0, 10)
    api.recurring.installments.mockResolvedValue({
      purchases: [{ key: 'k', description: 'Sofa', paid_installments: 9, total_installments: 10, ends_on: soon } as InstallmentPurchase],
      committed_by_month: [],
    })
    api.recurring.cardDetected.mockResolvedValue({
      active_subscriptions_monthly: '40',
      items: [{ key: 'e', brand: 'Efi', is_active: true, previous_amount: '29', last_amount: '65' } as CardRecurringItem],
    })
    renderWithProviders(<CommitmentsWidget scope={scope} />)
    expect(await screen.findByText(/Sofa · 9\/10/)).toBeInTheDocument()
    expect(screen.getByText('Efi')).toBeInTheDocument()
    expect(screen.getByText(/\$29\.00 → \$65\.00/)).toBeInTheDocument()
  })
})

describe('CashflowForecastWidget', () => {
  const plan = {
    today: '2026-03-01',
    lowest_balance: '-100', lowest_date: '2026-04-10',
    months: [
      { month: '2026-03-01', balance: '500' },
      { month: '2026-08-01', balance: '50' },
    ],
  }

  it('reads the Cash screen projection and warns when the money runs out', async () => {
    api.recurring.cashPlan.mockResolvedValue({ ...plan, first_negative_date: '2026-04-05' })
    renderWithProviders(<CashflowForecastWidget scope={scope} />)
    expect(await screen.findByText(/may run out around/)).toBeInTheDocument()
    expect(api.recurring.cashPlan).toHaveBeenCalled()
    expect(api.recurring.cashflow).not.toHaveBeenCalled()
    expect(screen.getByText(/\$50\.00/)).toBeInTheDocument()
  })

  it('says nothing is expected to run short when the plan never goes negative', async () => {
    api.recurring.cashPlan.mockResolvedValue({ ...plan, first_negative_date: null, lowest_balance: '40' })
    renderWithProviders(<CashflowForecastWidget scope={scope} />)
    expect(await screen.findByText(/No shortfall expected in the next 183 days/)).toBeInTheDocument()
  })
})
