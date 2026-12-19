/** The card tabs of Recorrentes read the part the person picks (ADR 0179). */
import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import RecurringPage from '@/pages/recurring'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({
  categories: { list: vi.fn(), listIncludingHidden: vi.fn() },
  categoryGroups: { list: vi.fn() },
  accounts: { list: vi.fn() },
  currencies: { list: vi.fn() },
  recurring: { list: vi.fn(), recentPriceChanges: vi.fn(), priceHistory: vi.fn(), monthSummary: vi.fn() },
}))

vi.mock('@/lib/api', () => api)
vi.mock('@/components/card-recurring-section', () => ({ CardRecurringSection: () => null }))
vi.mock('@/components/subscriptions-overview', () => ({
  SubscriptionsOverview: ({ scope }: { scope?: string }) => <div data-testid="subs">{scope}</div>,
}))
vi.mock('@/components/habits-overview', () => ({
  HabitsOverview: ({ scope }: { scope?: string }) => <div data-testid="habits">{scope}</div>,
}))
vi.mock('@/components/installments-overview', () => ({
  InstallmentsOverview: ({ scope }: { scope?: string }) => <div data-testid="installments">{scope}</div>,
}))
vi.mock('@/components/card-bills-overview', () => ({
  CardBillsOverview: ({ scope }: { scope?: string }) => <div data-testid="bills">{scope}</div>,
}))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences: { currency_display: 'BRL' } } }),
}))
vi.mock('@/contexts/workspace-context', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/contexts/workspace-context')>()
  return { ...actual, useWorkspace: () => ({ canWrite: true }) }
})

describe('Recorrentes scope', () => {
  it('reads everything by default and passes the chosen part to the card tabs', async () => {
    const { user } = renderWithProviders(<RecurringPage />, { route: '/recurring?tab=installments' })
    expect(await screen.findByTestId('installments')).toHaveTextContent('all')
    expect(screen.queryByTestId('recurring-scope-note')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: t('reports.scope.mine') }))
    expect(screen.getByTestId('installments')).toHaveTextContent('mine')
    expect(screen.getByTestId('recurring-scope-note')).toHaveTextContent(t('recurringOverview.scopeMineNote'))

    await user.click(screen.getByRole('button', { name: t('reports.scope.others') }))
    expect(screen.getByTestId('installments')).toHaveTextContent('others')
  })

  it('has no control on the scheduled tab, which is not read from cards', async () => {
    api.recurring.list.mockResolvedValue([])
    renderWithProviders(<RecurringPage />, { route: '/recurring?tab=scheduled' })
    await screen.findByRole('tab', { name: t('recurringOverview.tabScheduled') })
    expect(screen.queryByTestId('scope-select')).not.toBeInTheDocument()
  })
})
