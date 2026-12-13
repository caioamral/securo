import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, within } from '@testing-library/react'
import { renderWithProviders } from '@/test/utils'
import type { InvestmentCommitments } from '@/types'

const api = vi.hoisted(() => ({ assets: { analysisCommitments: vi.fn() } }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v, privacyMode: false }) }))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => ({ hasModule: () => true }) }))

import { InvestmentCommitmentsCard } from './investment-commitments'

const commitments = (months: number, exceeds: string | null): InvestmentCommitments => ({
  currency: 'BRL',
  months,
  start_date: '2026-03-01',
  end_date: '2027-02-28',
  items: [
    { month: '2026-03-01', amount: '1000.00', cumulative: '1000.00' },
    { month: '2026-04-01', amount: '2500.00', cumulative: '3500.00' },
  ],
  assets: [
    {
      asset_id: 'a', name: 'Lote na planta', asset_class: 'in_payment', next_date: '2026-04-10',
      next_amount: '1500.00', in_horizon: '16500.00', remaining: '18000.00', last_date: '2027-03-10',
      open_ended: false, uncovered: '7000.00',
    },
    {
      asset_id: 'b', name: 'Consórcio', asset_class: 'in_payment', next_date: '2026-03-20',
      next_amount: '1000.00', in_horizon: '12000.00', remaining: null, last_date: null,
      open_ended: true, uncovered: null,
    },
  ],
  total_in_horizon: '28500.00',
  reserve: { cash: '10000.00', liquid_holdings: '1000.00', total: '11000.00' },
  exceeds_reserve_month: exceeds,
  unconverted_currencies: [],
})

describe('InvestmentCommitmentsCard', () => {
  it('shows the installments against the reserve, asset by asset', async () => {
    api.assets.analysisCommitments.mockImplementation(async (m: number) => commitments(m, '2026-08-01'))
    renderWithProviders(<InvestmentCommitmentsCard />)

    expect(await screen.findByText('August 2026')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Scheduled contributions vs. reserve' })).toBeInTheDocument()
    expect(screen.getByText(/balance owed on these contracts is on the Debts page/)).toBeInTheDocument()
    expect(screen.getByText(/R\$\s?11,000\.00/)).toBeInTheDocument()
    expect(screen.getByText(/No income is counted here/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'See the cash plan, with income' })).toHaveAttribute('href', '/reports?tab=cash_plan')

    const rows = within(screen.getByRole('table')).getAllByRole('row')
    expect(rows).toHaveLength(3)
    expect(within(rows[1]).getByText(/7,000\.00/)).toBeInTheDocument()
    expect(within(rows[1]).getByText('until March 2027')).toBeInTheDocument()
    expect(within(rows[2]).getByText('No end date')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: '60 months' }))
    expect(api.assets.analysisCommitments).toHaveBeenLastCalledWith(60)
  })

  it('says when the reserve covers the period, and when nothing is linked', async () => {
    api.assets.analysisCommitments.mockResolvedValueOnce(commitments(36, null))
    const { unmount } = renderWithProviders(<InvestmentCommitmentsCard />)
    expect(await screen.findByText('The reserve covers the period')).toBeInTheDocument()
    unmount()

    api.assets.analysisCommitments.mockResolvedValueOnce({ ...commitments(36, null), assets: [], items: [] })
    renderWithProviders(<InvestmentCommitmentsCard />)
    expect(await screen.findByText(/No asset has a recurring transaction linked/)).toBeInTheDocument()
  })
})
