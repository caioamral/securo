import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import AssetsPage from '@/pages/assets'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({
  assets: {
    list: vi.fn(),
    archivedCount: vi.fn(),
    portfolioTrend: vi.fn(),
    marketSearch: vi.fn(),
    marketQuote: vi.fn(),
    create: vi.fn(),
  },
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
  useAuth: () => ({ user: { is_superuser: false, preferences: { currency_display: 'BRL' } } }),
}))
vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ canWrite: true }),
}))
vi.mock('@/contexts/collection-filter-context', () => ({
  useCollectionFilter: () => ({ activeWalletIds: null }),
}))
vi.mock('@/lib/page-chat-context', () => ({
  useRegisterPageChatContext: () => {},
}))

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  api.assets.list.mockResolvedValue([])
  api.assets.archivedCount.mockResolvedValue({ count: 0, by_wallet: {}, ungrouped: 0 })
  api.assets.portfolioTrend.mockResolvedValue({ assets: [], trend: [], total: 0 })
  api.assets.marketSearch.mockResolvedValue([])
  api.assets.create.mockResolvedValue({ id: 'new' })
  api.assetGroups.list.mockResolvedValue([])
  api.currencies.list.mockResolvedValue([])
  api.fxRates.status.mockResolvedValue({ configured: false })
})

function fieldUnder(label: string): HTMLElement {
  const container = screen.getByText(label).parentElement as HTMLElement
  return container.querySelector('input, select') as HTMLElement
}

describe('Adding an asset valued by what was paid in (ADR 0090)', () => {
  it('offers the consortium and off-plan types', async () => {
    const { user } = renderWithProviders(<AssetsPage />)
    await user.click(await screen.findByRole('button', { name: t('assets.addAsset') }))

    const type = fieldUnder(t('assets.type'))
    const labels = Array.from((type as HTMLSelectElement).options).map((o) => o.textContent)
    expect(labels).toContain(t('assets.typeConsortium'))
    expect(labels).toContain(t('assets.typePreConstruction'))
  })

  it('asks for the contract total only for an asset valued by what was paid in', async () => {
    const { user } = renderWithProviders(<AssetsPage />)
    await user.click(await screen.findByRole('button', { name: t('assets.addAsset') }))

    expect(screen.queryByText(t('assets.committedAmount'))).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('assets.contributionsMethod') }))
    expect(screen.getByText(t('assets.committedAmount'))).toBeInTheDocument()
  })

  it('creates a consortium valued by its contributions, with what was paid before the links', async () => {
    const { user } = renderWithProviders(<AssetsPage />)
    await user.click(await screen.findByRole('button', { name: t('assets.addAsset') }))

    await user.type(fieldUnder(t('assets.name')), 'Consórcio Casa')
    await user.selectOptions(fieldUnder(t('assets.type')), 'consortium')
    await user.click(screen.getByRole('button', { name: t('assets.contributionsMethod') }))
    expect(screen.getByText(t('assets.contributionsMethodHint'))).toBeInTheDocument()
    // The purchase price is read as what was paid before the first linked payment.
    expect(screen.queryByText(t('assets.purchasePrice'))).not.toBeInTheDocument()
    await user.type(fieldUnder(t('assets.paidBeforeLinks')), '15120')
    await user.type(fieldUnder(t('assets.committedAmount')), '80000')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() => expect(api.assets.create).toHaveBeenCalledTimes(1))
    expect(api.assets.create.mock.calls[0][0]).toMatchObject({
      name: 'Consórcio Casa',
      type: 'consortium',
      valuation_method: 'contributions',
      purchase_price: 15120,
      committed_amount: 80000,
    })
  })
})
