import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, within } from '@testing-library/react'
import { renderWithProviders } from '@/test/utils'
import type { IlliquidReturns } from '@/types'

const api = vi.hoisted(() => ({ assets: { analysisIlliquidReturns: vi.fn() } }))
vi.mock('@/lib/api', () => api)
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => ({ canWrite: true }) }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v, privacyMode: false }) }))

import { IlliquidReturnsCard } from './illiquid-returns'

const data: IlliquidReturns = {
  currency: 'BRL',
  cdi_available: true,
  ipca_available: true,
  items: [
    {
      asset_id: 'a', name: 'Geminado', asset_class: 'real_estate', valuation_method: 'manual', currency: 'BRL',
      status: 'unrealized', start_date: '2024-01-01', end_date: '2026-01-01', paid_in: '100000.00', received: '0.00',
      value: '121000.00', result: '21000.00', return_total: 21, return_annual: 10, valued_on: '2025-06-01',
      committed_amount: null, payouts: 0, distributions: 0, group_quotas: null, held_quotas: null,
      cdi: { value: '125000.00', return_total: 25, return_annual: 11.8 },
      ipca: { value: '109000.00', return_total: 9, return_annual: 4.4 },
    },
    {
      asset_id: 'b', name: 'Consórcio HS – Cota 1', asset_class: 'in_payment', valuation_method: 'contributions',
      currency: 'BRL', status: 'unrealized', start_date: '2025-07-24', end_date: '2026-01-01', paid_in: '3075.00',
      received: '0.00', value: '3075.00', result: '0.00', return_total: 0, return_annual: 0, valued_on: null,
      committed_amount: '200000.00', payouts: 0, distributions: 0, group_quotas: null, held_quotas: null,
      cdi: { value: '3200.00', return_total: 4.07, return_annual: 9.9 }, ipca: null,
    },
  ],
}

describe('IlliquidReturnsCard', () => {
  it('shows each asset against the same money in the CDI, then the IPCA', async () => {
    api.assets.analysisIlliquidReturns.mockResolvedValue(data)
    renderWithProviders(<IlliquidReturnsCard />)
    const property = (await screen.findByText('Geminado')).closest('article') as HTMLElement
    expect(within(property).getByText('Not realized')).toBeInTheDocument()
    expect(within(property).getByText('+10.00%')).toBeInTheDocument()
    expect(within(property).getByText('Same money in the CDI')).toBeInTheDocument()
    expect(within(property).getByText('+11.80%')).toBeInTheDocument()
    expect(within(property).getByText(/would be R\$\s?125,000\.00 today/)).toBeInTheDocument()
    expect(within(property).getByText(/-R\$\s?4,000\.00/)).toBeInTheDocument()
    expect(within(property).getByText(/appraisal of/)).toBeInTheDocument()
    expect(within(property).getByText(/its loan is not counted/)).toBeInTheDocument()

    const quota = screen.getByText('Consórcio HS – Cota 1').closest('article') as HTMLElement
    expect(within(quota).getByText(/Valued at what was paid/)).toBeInTheDocument()
    // Held under a year: the return over the period leads, not a rate a year.
    expect(within(property).getByText('Return a year')).toBeInTheDocument()
    expect(within(quota).getByText('Return in the period')).toBeInTheDocument()
    expect(within(quota).queryByText('Return a year')).not.toBeInTheDocument()
    expect(within(quota).getByText('+4.07%')).toBeInTheDocument()
    expect(within(quota).queryByText('+9.90%')).not.toBeInTheDocument()

    fireEvent.click(within(screen.getByRole('tablist', { name: "Illiquid assets' return: Compare with" })).getByRole('tab', { name: 'IPCA' }))
    expect(within(property).getByText('Same money in the IPCA')).toBeInTheDocument()
    expect(within(property).getByText('+4.40%')).toBeInTheDocument()
    expect(within(property).getByText(/R\$\s?12,000\.00/)).toBeInTheDocument()
    // The quota has no IPCA comparison: a dash, not a number.
    expect(within(quota).queryByText(/would be/)).not.toBeInTheDocument()
  })

  it('counts the quotas drawn of the group and shows the share held', async () => {
    const group = {
      ...data.items[1], asset_id: 'c', name: 'Isoalavanca', payouts: 1, distributions: 1,
      received: '4000.00', group_quotas: 24, held_quotas: '0.50',
    }
    api.assets.analysisIlliquidReturns.mockResolvedValue({ ...data, items: [group] })
    renderWithProviders(<IlliquidReturnsCard />)
    const card = (await screen.findByText('Isoalavanca')).closest('article') as HTMLElement
    expect(within(card).getByText(/1 of 24 quotas drawn/)).toBeInTheDocument()
    expect(within(card).getByText(/Your share: 0\.5 quota/)).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Money received' })).toBeInTheDocument()
  })

  it('says when there is nothing illiquid', async () => {
    api.assets.analysisIlliquidReturns.mockResolvedValue({ ...data, items: [] })
    renderWithProviders(<IlliquidReturnsCard />)
    expect(await screen.findByText(/No property, asset being paid off/)).toBeInTheDocument()
  })
})
