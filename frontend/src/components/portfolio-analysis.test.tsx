import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, within } from '@testing-library/react'
import { renderWithProviders } from '@/test/utils'
import type { PortfolioAllocation, PortfolioMonthlyReturns } from '@/types'

const api = vi.hoisted(() => ({
  assets: {
    analysisAllocation: vi.fn(),
    analysisMonthlyReturns: vi.fn(),
    list: vi.fn(),
    performance: vi.fn(),
    benchmarkSearch: vi.fn(),
    listCustomBenchmarks: vi.fn(),
    analysisCommitments: vi.fn(),
    analysisIlliquidReturns: vi.fn().mockResolvedValue({ currency: 'BRL', cdi_available: false, ipca_available: false, items: [] }),
    analysisTargets: vi.fn(),
    setAnalysisTargets: vi.fn(),
    incomes: vi.fn(),
    deleteCustomBenchmark: vi.fn(),
  },
  auth: { me: vi.fn(), updateMe: vi.fn() },
}))
const updateUser = vi.hoisted(() => vi.fn())
let preferences: Record<string, unknown> = {}
vi.mock('@/lib/api', () => api)
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences }, updateUser }),
}))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => ({ hasModule: () => true, canWrite: true }) }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v, privacyMode: false }) }))

import { PortfolioAnalysis } from './portfolio-analysis'

const allocation: PortfolioAllocation = {
  currency: 'BRL',
  portfolio: {
    total: '6500.00',
    by_class: [
      { key: 'rf_inflation', value: '3000.00', share: 46.15, count: 1 },
      { key: 'other', value: '500.00', share: 7.69, count: 1 },
    ],
    by_liquidity: [{ key: 'until_maturity', value: '2000.00', share: 30.77, count: 1 }],
  },
  wealth: {
    total: '470000.00',
    by_class: [
      { key: 'real_estate', value: '400000.00', share: 85.11, count: 1 },
      { key: 'cash', value: '3500.00', share: 0.74, count: 0 },
    ],
    by_liquidity: [{ key: 'illiquid', value: '460000.00', share: 97.87, count: 2 }],
  },
  cash: '3500.00',
  unpriced: [{ asset_id: 'a', name: 'US fund', currency: 'XYZ' }],
  unclassified_count: 1,
}


// The month-by-month table starts hidden, behind its button.
async function openMonthly() {
  fireEvent.click(await screen.findByRole('button', { name: /^See month by month/ }))
  return screen.getByRole('table')
}

const noTargets = { currency: 'BRL', total: '0.00', tolerance_pp: 5, targets: [], rows: [], out_of_plan_count: 0 }

const noCommitments = {
  currency: 'BRL', months: 36, start_date: '2026-03-01', end_date: '2029-02-28', items: [], assets: [],
  total_in_horizon: '0.00', reserve: { cash: '0.00', liquid_holdings: '0.00', total: '0.00' },
  exceeds_reserve_month: null, unconverted_currencies: [],
}

const noIncomes = {
  start_date: '2025-03-01', end_date: '2026-03-15', currency: 'BRL', items: [], by_asset: [], total: '0',
  unconverted_currencies: [],
}

const monthly = (months: number): PortfolioMonthlyReturns => ({
  months,
  currency: 'BRL',
  start_date: '2025-04-01',
  end_date: '2026-03-15',
  cdi_available: true,
  items: [
    { month: '2026-01-01', portfolio: 1.0, cdi: 0.8, excess: 0.2, partial: false, incomes: '0' },
    { month: '2026-02-01', portfolio: -0.5, cdi: 0.8, excess: -1.3, partial: false, incomes: '22.25' },
    { month: '2026-03-01', portfolio: 0.3, cdi: 0.4, excess: -0.1, partial: true, incomes: '0' },
  ],
  portfolio_return: 0.8,
  cdi_return: 2.0,
  pct_of_cdi: 40,
  months_above_cdi: 1,
  months_compared: 3,
  holdings_count: 2,
  incomes_total: '22.25',
})

describe('PortfolioAnalysis', () => {
  beforeEach(() => {
    api.assets.performance.mockResolvedValue({
      benchmark_symbol: 'B3:DI', benchmark_provider: 'b3', method: 'twr', period: '1y',
      start_date: '2026-01-01', end_date: '2026-01-03', portfolio_return: 1.5, benchmark_return: 1.0,
      excess_return: 0.5, benchmarks: [],
      points: [
        { date: '2026-01-01', portfolio: 0, benchmark: 0, benchmarks: { 'b3:B3:DI': 0 } },
        { date: '2026-01-02', portfolio: 1, benchmark: 0.5, benchmarks: { 'b3:B3:DI': 0.5 } },
        { date: '2026-01-03', portfolio: 1.5, benchmark: 1, benchmarks: { 'b3:B3:DI': 1 } },
      ],
      risk: { start_date: '2026-01-01', observations: 3, annualized_return: 9, annualized_volatility: 3, max_drawdown: -1, current_drawdown: 0, sharpe: 0.5, sortino: 0.7, calmar: 2 },
    })
    api.assets.list.mockResolvedValue([
      { id: 'a1', name: 'Fund A', valuation_method: 'manual', classification: { asset_class: 'funds' } },
      { id: 'h1', name: 'House', valuation_method: 'manual', classification: { asset_class: 'real_estate' } },
    ])
  })

  it('shows the allocation of the portfolio and of all wealth', async () => {
    api.assets.analysisAllocation.mockResolvedValue(allocation)
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => monthly(m))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    renderWithProviders(<PortfolioAnalysis />)

    expect(await screen.findByText('Fixed income · inflation')).toBeInTheDocument()
    expect(screen.getByText('Until maturity')).toBeInTheDocument()
    expect(screen.getByText(/1 holding reads as Other/)).toBeInTheDocument()
    expect(screen.getByText(/US fund/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'All wealth' }))
    expect(screen.getByText('Real estate')).toBeInTheDocument()
    expect(screen.getByText('Money in accounts')).toBeInTheDocument()
    // Nothing being paid off: no exposure view to pick.
    expect(screen.queryByRole('tab', { name: 'Exposure' })).not.toBeInTheDocument()
  })

  it('values what is being paid off in full in the exposure view', async () => {
    api.assets.analysisAllocation.mockResolvedValue({
      ...allocation,
      contracts_owed: '200000.00',
      exposure: {
        total: '670000.00',
        by_class: [
          { key: 'real_estate', value: '400000.00', share: 59.7, count: 1 },
          { key: 'in_payment', value: '260000.00', share: 38.81, count: 1 },
        ],
        by_liquidity: [{ key: 'illiquid', value: '660000.00', share: 98.51, count: 2 }],
      },
    })
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => monthly(m))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    renderWithProviders(<PortfolioAnalysis />)

    fireEvent.click(await screen.findByRole('tab', { name: 'Exposure' }))
    expect(screen.getByText(/R\$\s?670,000\.00/)).toBeInTheDocument()
    expect(screen.getByText(/R\$\s?200,000\.00 the contracts still owe/)).toBeInTheDocument()
    expect(screen.getByText(/Not net worth/)).toBeInTheDocument()
  })

  it('shows an asset being paid off as one line, with what was paid and what is owed', async () => {
    const holding = { asset_class: 'in_payment', liquidity: 'illiquid', source: 'type' as const }
    api.assets.analysisAllocation.mockResolvedValue({
      ...allocation,
      contracts_owed: '196310.00',
      exposure: {
        total: '200000.00',
        by_class: [
          {
            key: 'in_payment',
            value: '200000.00',
            share: 100,
            count: 1,
            holdings: [
              { ...holding, asset_id: 'c1', name: 'Consórcio HS – Cota 1', value: '196310.00', kind: 'contract' },
              { ...holding, asset_id: 'c1', name: 'Consórcio HS – Cota 1', value: '3690.00', kind: 'holding' },
            ],
          },
        ],
        by_liquidity: [{ key: 'illiquid', value: '200000.00', share: 100, count: 1 }],
      },
    })
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => monthly(m))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    renderWithProviders(<PortfolioAnalysis />)

    fireEvent.click(await screen.findByRole('tab', { name: 'Exposure' }))
    fireEvent.click(screen.getAllByRole('button', { name: /Show what is in/ })[0])
    expect(screen.getAllByText(/Consórcio HS – Cota 1/)).toHaveLength(1)
    expect(screen.getByText(/R\$\s?3,690\.00 paid · R\$\s?196,310\.00 still owed/)).toBeInTheDocument()
    expect(screen.getAllByText(/R\$\s?200,000\.00/).length).toBeGreaterThan(0)
  })

  it('lists each month against the CDI and switches to 24 months', async () => {
    api.assets.analysisAllocation.mockResolvedValue(allocation)
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => monthly(m))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    renderWithProviders(<PortfolioAnalysis />)

    const table = await openMonthly()
    const rows = within(table).getAllByRole('row')
    expect(rows).toHaveLength(4)
    expect(within(rows[1]).getByText('(so far)')).toBeInTheDocument()
    expect(within(rows[2]).getByText('-1.30 p.p.')).toBeInTheDocument()
    expect(screen.getByText('40%')).toBeInTheDocument()
    expect(screen.getByText('1 / 3')).toBeInTheDocument()
    // What the holdings paid out, counted in the return (ADR 0139).
    expect(within(rows[2]).getByText(/R\$\s?22\.25/)).toBeInTheDocument()
    expect(screen.getByText(/counts the payouts as gain/)).toBeInTheDocument()

    const ranges = screen.getByRole('tablist', { name: 'Period' })
    fireEvent.click(within(ranges).getByRole('tab', { name: '24M' }))
    expect(api.assets.analysisMonthlyReturns).toHaveBeenLastCalledWith(24, { assetIds: [], method: 'twr', scope: 'liquid' })
    fireEvent.click(within(ranges).getByRole('tab', { name: '3Y' }))
    expect(api.assets.analysisMonthlyReturns).toHaveBeenLastCalledWith(36, { assetIds: [], method: 'twr', scope: 'liquid' })
  })

  it('draws the return over time with the period, method and holdings of the controls', async () => {
    api.assets.analysisAllocation.mockResolvedValue(allocation)
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => monthly(m))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    renderWithProviders(<PortfolioAnalysis />)

    expect(await screen.findByText('Return over time')).toBeInTheDocument()
    await screen.findByText('+1.50%')
    expect(api.assets.performance).toHaveBeenLastCalledWith(
      [expect.objectContaining({ symbol: 'B3:DI' })], '1y', null, undefined, [], null, 'twr', 'liquid',
    )
    fireEvent.click(within(screen.getByRole('tablist', { name: 'Period' })).getByRole('tab', { name: '24M' }))
    await screen.findByText('Return over time')
    expect(api.assets.performance).toHaveBeenLastCalledWith(
      [expect.objectContaining({ symbol: 'B3:DI' })], '2y', null, undefined, [], null, 'twr', 'liquid',
    )
  })

  it('adds another index to the chart from the search', async () => {
    api.assets.analysisAllocation.mockResolvedValue(allocation)
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => monthly(m))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    api.assets.listCustomBenchmarks.mockResolvedValue([])
    api.assets.benchmarkSearch.mockResolvedValue([
      { provider: 'yahoo', symbol: 'IVVB11.SA', name: 'iShares S&P 500', exchange: 'SAO' },
    ])
    renderWithProviders(<PortfolioAnalysis />)

    fireEvent.click(await screen.findByRole('button', { name: 'Other index' }))
    fireEvent.change(screen.getByPlaceholderText(/Search an index/), { target: { value: 'ivvb' } })
    fireEvent.click(await screen.findByText('iShares S&P 500', undefined, { timeout: 3000 }))
    await screen.findByRole('button', { name: /Remove iShares S&P 500/ })
    expect(api.assets.performance).toHaveBeenLastCalledWith(
      [expect.objectContaining({ symbol: 'B3:DI' }), expect.objectContaining({ symbol: 'IVVB11.SA' })],
      '1y', null, undefined, [], null, 'twr', 'liquid',
    )
  })

  it('reads only the holdings picked and the money-weighted return', async () => {
    api.assets.analysisAllocation.mockResolvedValue(allocation)
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => monthly(m))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    renderWithProviders(<PortfolioAnalysis />)

    await openMonthly()
    fireEvent.click(screen.getByRole('tab', { name: 'Money-weighted' }))
    expect(api.assets.analysisMonthlyReturns).toHaveBeenLastCalledWith(12, { assetIds: [], method: 'mwr', scope: 'liquid' })

    fireEvent.click(screen.getByRole('button', { name: 'All holdings' }))
    // A property is not part of the return, so it cannot be picked.
    expect(screen.queryByLabelText('House')).not.toBeInTheDocument()
    fireEvent.click(await screen.findByLabelText('Fund A'))
    expect(api.assets.analysisMonthlyReturns).toHaveBeenLastCalledWith(12, { assetIds: ['a1'], method: 'mwr', scope: 'liquid' })
    expect(screen.getByRole('button', { name: '1 of 1 holdings' })).toBeInTheDocument()
  })

  it('reads the illiquid holdings too, or only them, with the scope control', async () => {
    api.assets.analysisAllocation.mockResolvedValue(allocation)
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => monthly(m))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    renderWithProviders(<PortfolioAnalysis />)

    await openMonthly()
    const scope = screen.getByRole('tablist', { name: 'Scope' })
    fireEvent.click(within(scope).getByRole('tab', { name: 'Illiquid only' }))
    expect(api.assets.analysisMonthlyReturns).toHaveBeenLastCalledWith(12, { assetIds: [], method: 'twr', scope: 'illiquid' })
    await screen.findByText(/follow their appraisals/)
    expect(api.assets.performance).toHaveBeenLastCalledWith(
      [expect.objectContaining({ symbol: 'B3:DI' })], '1y', null, undefined, [], null, 'twr', 'illiquid',
    )
    // The picker now offers the property, not the fund.
    fireEvent.click(screen.getByRole('button', { name: 'All holdings' }))
    expect(await screen.findByLabelText('House')).toBeInTheDocument()
    expect(screen.queryByLabelText('Fund A')).not.toBeInTheDocument()

    fireEvent.click(within(scope).getByRole('tab', { name: 'All' }))
    expect(api.assets.analysisMonthlyReturns).toHaveBeenLastCalledWith(12, { assetIds: [], method: 'twr', scope: 'all' })
  })

  it('saves the picked holdings as a named view and opens it again', async () => {
    preferences = {}
    api.assets.analysisAllocation.mockResolvedValue(allocation)
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => monthly(m))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    api.auth.me.mockResolvedValue({ preferences: {} })
    api.auth.updateMe.mockImplementation(async (body: { preferences: Record<string, unknown> }) => ({
      preferences: body.preferences,
    }))
    renderWithProviders(<PortfolioAnalysis />)

    await openMonthly()
    fireEvent.click(screen.getByRole('button', { name: 'All holdings' }))
    fireEvent.click(await screen.findByLabelText('Fund A'))
    fireEvent.change(screen.getByLabelText('Name this selection (e.g. Retirement)'), { target: { value: 'Funds' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save view' }))

    await vi.waitFor(() => expect(api.auth.updateMe).toHaveBeenCalled())
    const saved = api.auth.updateMe.mock.calls[0][0].preferences.performance_views as Record<string, unknown[]>
    expect(Object.values(saved)[0]).toMatchObject([{ name: 'Funds', asset_ids: ['a1'], wallet_ids: [] }])
  })

  it('compares the same months with the IPCA', async () => {
    api.assets.analysisAllocation.mockResolvedValue(allocation)
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => ({
      ...monthly(m),
      items: monthly(m).items.map(item =>
        item.month === '2026-02-01' ? { ...item, ipca: 0.5, ipca_excess: -1.0 } : { ...item, ipca: null, ipca_excess: null },
      ),
      ipca_available: true,
      ipca_return: 0.5,
      real_return: -1.0,
      months_above_ipca: 0,
      months_compared_ipca: 1,
      excluded_count: 1,
    }))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    renderWithProviders(<PortfolioAnalysis />)

    await openMonthly()
    expect(screen.getByText(/Left out of the comparison, valued at what was paid into them/)).toBeInTheDocument()
    // With the CDI off, the table reads the IPCA.
    fireEvent.click(within(screen.getByRole('group', { name: 'Compare with' })).getByRole('button', { name: 'CDI' }))
    expect(screen.getByText('Above inflation')).toBeInTheDocument()
    expect(screen.getByText('0 / 1')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'IPCA' })).toBeInTheDocument()
    const rows = within(screen.getByRole('table')).getAllByRole('row')
    expect(within(rows[2]).getByText('-1.00 p.p.')).toBeInTheDocument()
    expect(screen.getByText(/published by the IBGE in the following month/)).toBeInTheDocument()
  })

  it('says from when it measures when the bank reported values only lately', async () => {
    api.assets.analysisAllocation.mockResolvedValue(allocation)
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => ({
      ...monthly(m),
      items: [{ month: '2026-03-01', portfolio: 0.3, cdi: 0.2, excess: 0.1, partial: true, incomes: '0', measured_from: '2026-03-05' }],
      observed_from: '2026-03-05',
    }))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    renderWithProviders(<PortfolioAnalysis />)

    await openMonthly()
    expect(screen.getByText(/Measured from .*only purchase prices were known/)).toBeInTheDocument()
    const rows = within(screen.getByRole('table')).getAllByRole('row')
    expect(rows).toHaveLength(2)
    expect(within(rows[1]).getByText(/\(from /)).toBeInTheDocument()
  })

  it('says how much each month covers and what was left out', async () => {
    const left = [
      { asset_id: 'b', name: 'Debenture', first_value_on: '2026-03-05' },
      { asset_id: 'c', name: 'Sold stock', first_value_on: null },
    ]
    api.assets.analysisAllocation.mockResolvedValue(allocation)
    api.assets.analysisMonthlyReturns.mockImplementation(async (m: number) => ({
      ...monthly(m),
      items: [
        { month: '2026-02-01', portfolio: 0.9, cdi: 1, excess: -0.1, partial: false, incomes: '0', coverage_percent: 38.4, left_out: left },
        { month: '2026-03-01', portfolio: 0.3, cdi: 0.2, excess: 0.1, partial: true, incomes: '0', coverage_percent: 100, left_out: [] },
      ],
      coverage_percent: 38.4,
    }))
    api.assets.analysisCommitments.mockResolvedValue(noCommitments)
    api.assets.analysisTargets.mockResolvedValue(noTargets)
    api.assets.incomes.mockResolvedValue(noIncomes)
    renderWithProviders(<PortfolioAnalysis />)

    const toggle = await screen.findByRole('button', { name: 'See month by month (2 months)' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    expect(screen.getByText('Lowest coverage')).toBeInTheDocument()
    expect(screen.getByText('38.4%')).toBeInTheDocument()

    fireEvent.click(toggle)
    // It opens on the latest month with something left out.
    expect(screen.getByRole('heading', { name: 'Left out in Feb 26' })).toBeInTheDocument()
    expect(screen.getByText('First value on Mar 05, 2026')).toBeInTheDocument()
    expect(screen.getByText('No price history')).toBeInTheDocument()

    // One under the month (phone) and one in the column (wider): both pick the month.
    fireEvent.click(screen.getAllByRole('button', { name: 'See what was left out in Mar 26: 100% covered' })[0])
    expect(screen.getByRole('heading', { name: 'Left out in Mar 26' })).toBeInTheDocument()
    expect(screen.getByText(/The whole portfolio was measured/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Hide month by month' }))
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })
})
