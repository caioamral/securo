import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import AssetsPage from '@/pages/assets'
import { renderWithProviders, t } from '@/test/utils'
import type { Asset } from '@/types'

const api = vi.hoisted(() => ({
  assets: { list: vi.fn(), archivedCount: vi.fn(), portfolioTrend: vi.fn() },
  assetGroups: { list: vi.fn() },
  currencies: { list: vi.fn() },
  fxRates: { status: vi.fn() },
}))

vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
  useDateLocale: () => 'en-US',
}))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false }),
}))
vi.mock('@/hooks/use-timezone', () => ({ useEffectiveTimezone: () => 'UTC' }))
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { is_superuser: false, preferences: { currency_display: 'USD' } } }),
}))
vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ canWrite: false }),
}))
vi.mock('@/contexts/collection-filter-context', () => ({
  useCollectionFilter: () => ({ activeWalletIds: null }),
}))
vi.mock('@/lib/page-chat-context', () => ({
  useRegisterPageChatContext: () => {},
}))

const BASE: Asset = {
  id: 'reserve-1', user_id: 'user-1', name: 'Wedding pocket', type: 'investment', currency: 'USD',
  units: null, valuation_method: 'manual', purchase_date: null, purchase_price: null,
  sell_date: null, sell_price: null, is_sold: false, growth_type: null, growth_rate: null,
  growth_frequency: null, growth_start_date: null, is_archived: false, position: 0,
  current_value: 1000, current_value_primary: 1000, gain_loss: 10, gain_loss_primary: 10,
  value_count: 3, source: 'pluggy', connection_id: 'conn-1', isin: null, maturity_date: null,
  group_id: null, ticker: null, ticker_exchange: null, last_price: null, last_price_at: null,
  logo_url: null, provider_value_date: null, average_price: null, total_invested: 990,
  realized_gain: null, transaction_count: 0, contributed_amount: 990, return_unmeasured: false,
}

const UNMEASURED: Asset = {
  ...BASE,
  id: 'reserve-2', name: 'Laptop pocket', position: 1, gain_loss: null, gain_loss_primary: null,
  total_invested: null, contributed_amount: 300, return_unmeasured: true,
}

beforeEach(() => {
  vi.clearAllMocks()
  api.assets.list.mockResolvedValue([BASE, UNMEASURED])
  api.assets.archivedCount.mockResolvedValue({ count: 0, by_wallet: {}, ungrouped: 0 })
  api.assets.portfolioTrend.mockResolvedValue({ assets: [], trend: [], total: 0 })
  api.assetGroups.list.mockResolvedValue([])
  api.currencies.list.mockResolvedValue([])
  api.fxRates.status.mockResolvedValue({ configured: false })
})

describe('Savings pocket return (ADR 0202)', () => {
  it('shows the gain over what went in', async () => {
    renderWithProviders(<AssetsPage />)

    const row = (await screen.findByText('Wedding pocket')).closest('.grid') as HTMLElement
    expect(within(row).getByText('+$10.00')).toBeVisible()
    expect(within(row).getByText('+1.01%')).toBeVisible()
    expect(within(row).queryByTestId('reserve-return-unmeasured')).toBeNull()
  })

  it('says the return is not measured when the statement misses the start', async () => {
    renderWithProviders(<AssetsPage />)

    const row = (await screen.findByText('Laptop pocket')).closest('.grid') as HTMLElement
    const note = within(row).getByTestId('reserve-return-unmeasured')
    expect(note).toHaveTextContent(t('assets.reserveReturnUnmeasured'))
    expect(note).toHaveAttribute('title', t('assets.reserveReturnUnmeasuredHint'))
  })
})
