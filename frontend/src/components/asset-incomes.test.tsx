import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen } from '@testing-library/react'
import { renderWithProviders } from '@/test/utils'
import type { AssetIncomeItem, AssetIncomes } from '@/types'

const api = vi.hoisted(() => ({ assets: { incomes: vi.fn() } }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v, privacyMode: false }) }))

import { AssetIncomesCard, AssetIncomesSection } from './asset-incomes'

const item = (n: number, fields: Partial<AssetIncomeItem> = {}): AssetIncomeItem => ({
  id: `i${n}`, asset_id: 'itub', asset_name: 'ITUB4', ticker: 'ITUB4', transaction_id: `t${n}`, kind: 'jcp',
  date: `2026-${String(12 - (n % 12)).padStart(2, '0')}-01`, amount: '1.04', currency: 'BRL', amount_primary: '1.04',
  ...fields,
})

const incomes = (items: AssetIncomeItem[]): AssetIncomes => ({
  start_date: '2025-12-01', end_date: '2026-12-13', currency: 'BRL', items,
  by_asset: [
    { asset_id: 'vamo', asset_name: 'DEBENTURES - BTG', ticker: null, total: '410.41', count: 1 },
    { asset_id: 'itub', asset_name: 'ITUB4', ticker: 'ITUB4', total: '9.36', count: 9 },
  ],
  total: '419.77',
  unconverted_currencies: [],
})

describe('AssetIncomesCard', () => {
  it('shows each holding’s payouts and the latest, net of the tax', async () => {
    const rows = [
      item(0, { asset_id: 'vamo', asset_name: 'DEBENTURES - BTG', ticker: null, kind: 'coupon', amount: '482.83', amount_primary: '482.83' }),
      item(1, { asset_id: 'vamo', asset_name: 'DEBENTURES - BTG', ticker: null, kind: 'tax', amount: '-72.42', amount_primary: '-72.42' }),
      ...Array.from({ length: 9 }, (_, n) => item(n + 2)),
    ]
    api.assets.incomes.mockResolvedValue(incomes(rows))
    renderWithProviders(<AssetIncomesCard />)

    expect(await screen.findByText(/R\$\s?419\.77/)).toBeInTheDocument()
    expect(screen.getByText(/R\$\s?410\.41/)).toBeInTheDocument()
    expect(screen.getByText('9 payment(s)')).toBeInTheDocument()
    expect(screen.getByText('Coupon')).toBeInTheDocument()
    expect(screen.getByText('Tax withheld')).toBeInTheDocument()
    expect(screen.getAllByText('Interest on equity')).toHaveLength(6) // 8 latest shown

    fireEvent.click(screen.getByRole('button', { name: 'Show all 11' }))
    expect(screen.getAllByText('Interest on equity')).toHaveLength(9)
    expect(api.assets.incomes).toHaveBeenCalledWith({ start_date: expect.stringMatching(/^\d{4}-\d{2}-01$/) })
  })

  it('says how payouts arrive when there are none', async () => {
    api.assets.incomes.mockResolvedValue({ ...incomes([]), by_asset: [], total: '0' })
    renderWithProviders(<AssetIncomesCard />)
    expect(await screen.findByText(/No payouts in the last 12 months/)).toBeInTheDocument()
  })
})

describe('AssetIncomesSection', () => {
  it('lists one holding’s payouts and hides itself without any', async () => {
    api.assets.incomes.mockResolvedValue({ ...incomes([item(1)]), total: '1.04' })
    const { unmount } = renderWithProviders(<AssetIncomesSection assetId="itub" />)
    expect(await screen.findByText('Interest on equity')).toBeInTheDocument()
    expect(api.assets.incomes).toHaveBeenLastCalledWith({ start_date: expect.any(String), asset_id: 'itub' })
    unmount()

    api.assets.incomes.mockResolvedValue({ ...incomes([]), by_asset: [], total: '0' })
    const { container } = renderWithProviders(<AssetIncomesSection assetId="none" />)
    await vi.waitFor(() => expect(api.assets.incomes).toHaveBeenLastCalledWith({ start_date: expect.any(String), asset_id: 'none' }))
    expect(container).toBeEmptyDOMElement()
  })
})
