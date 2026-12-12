import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import GoalsPage from '@/pages/goals'
import RecurringPage from '@/pages/recurring'
import { renderWithProviders, t } from '@/test/utils'

// Every request stays on its way, so each page is looked at while it loads.
const never = vi.hoisted(() => () => new Promise(() => {}))
const api = vi.hoisted(() => ({
  goals: { list: vi.fn() },
  accounts: { list: vi.fn() },
  assets: { list: vi.fn() },
  assetGroups: { list: vi.fn() },
  currencies: { list: vi.fn() },
  categories: { list: vi.fn(), listIncludingHidden: vi.fn() },
  categoryGroups: { list: vi.fn() },
  recurring: { list: vi.fn(), recentPriceChanges: vi.fn(), priceHistory: vi.fn() },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/components/card-recurring-section', () => ({ CardRecurringSection: () => null }))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => ({ user: { preferences: { currency_display: 'USD' } } }) }))
vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ canWrite: true, current: { id: 'ws-1' } }),
}))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))

for (const group of Object.values(api)) {
  for (const fn of Object.values(group)) fn.mockImplementation(never)
}

describe('page loading states', () => {
  it('goals: a skeleton, not "no goals yet", while the list loads', () => {
    renderWithProviders(<GoalsPage />)

    expect(screen.getByTestId('goals-skeleton')).toHaveAttribute('aria-busy', 'true')
    expect(screen.queryByText(t('goals.empty'))).not.toBeInTheDocument()
  })

  it('scheduled recurring: a table skeleton, not "no recurring transactions", while it loads', () => {
    renderWithProviders(<RecurringPage />, { route: '/recurring?tab=scheduled' })

    expect(screen.getByTestId('recurring-skeleton')).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByTestId('price-changes-skeleton')).toBeInTheDocument()
    expect(screen.queryByText(t('recurring.empty'))).not.toBeInTheDocument()
  })
})
