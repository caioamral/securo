import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import {
  CashflowForecastWidget,
  CategoryAverageWidget,
  MonthInsightsWidget,
  OwedToMeWidget,
  TrendWidget,
  UpcomingWidget,
} from '@/components/dashboard-insights-widgets'
import type { DashboardScope } from '@/components/dashboard-widgets'
import { renderWithProviders, t } from '@/test/utils'
import type { DashboardSummary, Upcoming } from '@/types'

const api = vi.hoisted(() => ({
  dashboard: { summary: vi.fn(), spendingByCategory: vi.fn(), monthlyTrend: vi.fn(), upcoming: vi.fn(), categoryAverage: vi.fn() },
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

const upcoming = (over: Partial<Upcoming> = {}): Upcoming => ({
  currency: 'USD',
  today: '2026-12-22',
  window_end: '2027-01-10',
  outflow: { total: '30436.57', hidden_count: 10, hidden_total: '12127.45', items: [
    { date: '2026-12-23', title: 'ITAU UNIBANCO S.A.', subtitle: 'Mortgage', kind: 'dated', amount: '4855.16', estimated: false },
    { date: '2027-01-05', title: 'C6 Carbon', subtitle: null, kind: 'bill', amount: '10927.48', estimated: true },
  ] },
  inflow: { total: '23702.35', hidden_count: 4, hidden_total: '42.00', items: [
    { date: '2027-01-05', title: 'Shay', subtitle: null, kind: 'person', amount: '3660.35', estimated: false },
  ] },
  ...over,
})

describe('UpcomingWidget', () => {
  it('lists what goes out and what comes in, each flow on its own line, with the card marked as an estimate', async () => {
    api.dashboard.upcoming.mockResolvedValue(upcoming())
    renderWithProviders(<UpcomingWidget scope={scope} />)
    expect(await screen.findByText('ITAU UNIBANCO S.A.')).toBeInTheDocument()
    expect(screen.getByText('Mortgage')).toBeInTheDocument()
    expect(screen.getByText(t('widgets.upcoming.bill', { name: 'C6 Carbon' }))).toBeInTheDocument()
    expect(screen.getByText(t('widgets.upcoming.cardEstimated'))).toBeInTheDocument()
    expect(screen.getByText('Shay')).toBeInTheDocument()
    expect(screen.getByText(t('widgets.upcoming.person'))).toBeInTheDocument()
    expect(screen.getByText(t('widgets.upcoming.until', { date: '01/10' }))).toBeInTheDocument()
  })

  it('says how many flows did not fit and how much they add up to', async () => {
    api.dashboard.upcoming.mockResolvedValue(upcoming())
    renderWithProviders(<UpcomingWidget scope={scope} />)
    const hasText = (text: string) => (_: string, node: Element | null) =>
      node?.tagName === 'P' && (node.textContent ?? '').startsWith(text)
    expect(await screen.findByText(hasText(t('widgets.upcoming.more', { count: 10, amount: '$12,127.45' })))).toBeInTheDocument()
    expect(screen.getByText(hasText(t('widgets.upcoming.more', { count: 4, amount: '$42.00' })))).toBeInTheDocument()
  })

  it('says when nothing dated is coming', async () => {
    const none = { total: '0', items: [], hidden_count: 0, hidden_total: '0' }
    api.dashboard.upcoming.mockResolvedValue(upcoming({ outflow: none, inflow: none }))
    renderWithProviders(<UpcomingWidget scope={scope} />)
    expect(await screen.findByText(t('widgets.upcoming.empty'))).toBeInTheDocument()
  })

  it('says so, with a retry, when it cannot load', async () => {
    api.dashboard.upcoming.mockRejectedValue(new Error('boom'))
    renderWithProviders(<UpcomingWidget scope={scope} />)
    expect(await screen.findByRole('button', { name: t('common.retry') })).toBeInTheDocument()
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

describe('TrendWidget', () => {
  it('shows the trend only, asking for no spending by category', async () => {
    api.dashboard.monthlyTrend.mockResolvedValue([])
    api.reports.netWorth.mockResolvedValue({ trend: [{ value: 100 }, { value: 250 }] })
    renderWithProviders(<TrendWidget scope={scope} />)
    expect(await screen.findByText(t('widgets.trend.netWorth', { from: '$100.00', to: '$250.00' }))).toBeInTheDocument()
    expect(api.dashboard.spendingByCategory).not.toHaveBeenCalled()
  })
})

describe('CategoryAverageWidget', () => {
  const averages = {
    month: '2026-03-01', months_analyzed: 6,
    items: [
      { category_id: 'Trip', average: 300, months_with_spend: 4 },
      { category_id: 'Rent', average: 900, months_with_spend: 6 },
      { category_id: 'Gifts', average: null, months_with_spend: 2 },
    ],
  }
  const load = () => {
    api.dashboard.summary.mockResolvedValue(summary(0, 0))
    api.dashboard.spendingByCategory.mockResolvedValue([category('Rent', 900), category('Trip', 1200), category('Gifts', 80), category('Car', 40)])
    api.dashboard.categoryAverage.mockResolvedValue(averages)
  }

  it('sets each category against its average and marks the unusual one', async () => {
    load()
    renderWithProviders(<CategoryAverageWidget scope={scope} />)
    expect(await screen.findByText(t('widgets.categoryAverage.times', { times: '4.0' }))).toBeInTheDocument()
    expect(screen.getByText(t('widgets.categoryAverage.average', { amount: '$300.00', n: 6 }))).toBeInTheDocument()
    expect(screen.getByText(t('widgets.categoryAverage.caption', { n: 6 }))).toBeInTheDocument()
    // Only the unusual one carries the multiplier.
    expect(screen.getAllByText(/× the average/)).toHaveLength(1)
    expect(api.dashboard.categoryAverage).toHaveBeenCalledWith('2026-03-01', undefined)
  })

  it('keeps those without an average apart, saying why', async () => {
    load()
    renderWithProviders(<CategoryAverageWidget scope={scope} />)
    expect(await screen.findByText(t('widgets.categoryAverage.noAverage'))).toBeInTheDocument()
    expect(screen.getByText(t('widgets.categoryAverage.months', { n: 2, total: 6 }))).toBeInTheDocument()
    expect(screen.getByText(t('widgets.categoryAverage.noHistory'))).toBeInTheDocument()
  })

  it('loads nothing for a collection of wallets only', () => {
    renderWithProviders(<CategoryAverageWidget scope={{ ...scope, noAccounts: true }} />)
    expect(screen.getByText(t('widgets.insights.empty'))).toBeInTheDocument()
    expect(api.dashboard.spendingByCategory).not.toHaveBeenCalled()
    expect(api.dashboard.categoryAverage).not.toHaveBeenCalled()
  })
})
