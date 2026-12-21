import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import AssetsPage from '@/pages/assets'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({
  assets: {
    list: vi.fn(),
    archivedCount: vi.fn(),
    portfolioTrend: vi.fn(),
    refreshPrices: vi.fn(),
  },
  assetGroups: { list: vi.fn() },
  currencies: { list: vi.fn() },
  fxRates: { status: vi.fn() },
}))

const toast = vi.hoisted(() => ({
  success: vi.fn(),
  info: vi.fn(),
  error: vi.fn(),
}))

const workspace = vi.hoisted(() => ({ canWrite: true, id: 'ws-1' as string }))

vi.mock('@/lib/api', () => api)
// The net worth view is the reports page showing that one report; a stand-in says which.
vi.mock('@/pages/reports', () => ({
  default: ({ only }: { only?: string }) => <p data-testid="reports-page">{only}</p>,
}))
vi.mock('sonner', () => ({ toast }))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
  useDateLocale: () => 'en-US',
}))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false }),
}))
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { is_superuser: false, preferences: { currency_display: 'USD' } } }),
}))
vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ canWrite: workspace.canWrite, current: { id: workspace.id } }),
}))
vi.mock('@/hooks/use-timezone', () => ({ useEffectiveTimezone: () => 'UTC' }))
vi.mock('@/contexts/collection-filter-context', () => ({
  useCollectionFilter: () => ({ activeWalletIds: null }),
}))
vi.mock('@/lib/page-chat-context', () => ({
  useRegisterPageChatContext: () => {},
}))


beforeEach(() => {
  vi.clearAllMocks()
  api.assets.list.mockResolvedValue([])
  api.assets.archivedCount.mockResolvedValue({ count: 0 })
  api.assets.portfolioTrend.mockResolvedValue({ assets: [], trend: [], total: 0 })
  api.assetGroups.list.mockResolvedValue([])
  api.currencies.list.mockResolvedValue([])
  api.fxRates.status.mockResolvedValue({})
})

afterEach(() => vi.clearAllMocks())

describe('Assets page views', () => {
  it('opens on the holdings and switches to net worth over time', async () => {
    const { user } = renderWithProviders(<AssetsPage />)

    expect(await screen.findByRole('tab', { name: t('assets.viewHoldings') })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByTestId('reports-page')).not.toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: t('reports.netWorth') }))
    expect(await screen.findByTestId('reports-page')).toHaveTextContent('net_worth')
    expect(screen.getByRole('tab', { name: t('reports.netWorth') })).toHaveAttribute('aria-selected', 'true')
  })

  it('opens straight on net worth from a link', async () => {
    renderWithProviders(<AssetsPage />, { route: '/assets?view=net_worth' })
    expect(await screen.findByTestId('reports-page')).toHaveTextContent('net_worth')
  })
})
