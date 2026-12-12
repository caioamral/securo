import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import { CardBillsOverview } from '@/components/card-bills-overview'
import { HabitsOverview } from '@/components/habits-overview'
import { ImportHistory } from '@/components/import-history'
import { InstallmentsOverview } from '@/components/installments-overview'
import { ReconciliationHistory } from '@/components/reconciliation-history'
import { ReconciliationQueue } from '@/components/reconciliation-queue'
import { SubscriptionsOverview } from '@/components/subscriptions-overview'
import { renderWithProviders, t } from '@/test/utils'

// Every request stays on its way, so each screen is looked at while it loads.
const pending = vi.hoisted(() => () => new Promise(() => {}))
const api = vi.hoisted(() => ({
  recurring: {
    cardDetected: vi.fn(),
    installments: vi.fn(),
    cardBills: vi.fn(),
  },
  categories: { list: vi.fn() },
  accounts: { list: vi.fn() },
  importLogs: { list: vi.fn(), delete: vi.fn() },
  reconciliation: { suggestions: vi.fn(), history: vi.fn() },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))
vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ current: { id: 'ws-1' }, canWrite: true }),
}))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => ({ user: { preferences: { currency_display: 'USD' } } }) }))

for (const fn of [
  api.recurring.cardDetected, api.recurring.installments, api.recurring.cardBills, api.categories.list,
  api.accounts.list, api.importLogs.list, api.reconciliation.suggestions, api.reconciliation.history,
]) fn.mockImplementation(pending)

const screens: [string, () => React.ReactElement, string, string][] = [
  ['subscriptions', () => <SubscriptionsOverview />, 'subscriptions-skeleton', t('recurringOverview.noSubscriptions')],
  ['installments', () => <InstallmentsOverview />, 'installments-skeleton', t('recurringOverview.noInstallments')],
  ['card bills', () => <CardBillsOverview />, 'card-bills-skeleton', t('cardBills.noCards')],
  ['habits', () => <HabitsOverview />, 'habits-skeleton', t('habits.none')],
  ['import history', () => <ImportHistory entity="transactions" />, 'import-history-skeleton', t('import.noHistory')],
  ['reconciliation queue', () => <ReconciliationQueue canWrite />, 'reconciliation-queue-skeleton', t('reconciliation.queue.empty')],
  ['reconciliation history', () => <ReconciliationHistory />, 'reconciliation-history-skeleton', t('reconciliation.history.empty')],
]

describe('loading states', () => {
  it.each(screens)('%s shows a skeleton, never its empty state, while loading', (_name, render, testId, emptyText) => {
    renderWithProviders(render())

    const region = screen.getByTestId(testId)
    expect(region).toHaveAttribute('aria-busy', 'true')
    expect(region.querySelector('[data-slot="skeleton"]')).toBeInTheDocument()
    expect(screen.queryByText(emptyText)).not.toBeInTheDocument()
  })
})
