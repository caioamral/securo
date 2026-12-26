import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { SubscriptionsOverview } from '@/components/subscriptions-overview'
import { renderWithProviders, t } from '@/test/utils'
import type { CardRecurringItem } from '@/types'

const api = vi.hoisted(() => ({
  recurring: { cardDetected: vi.fn(), mergeSubscription: vi.fn() },
  categories: { list: vi.fn() },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => ({ current: { id: 'ws-1' } }) }))

const item = (over: Partial<CardRecurringItem>): CardRecurringItem => ({
  key: 'efi:monthly', brand: 'efi', kind: 'subscription', merchant_names: ['Efi'], account_id: 'card',
  occurrence_count: 6, months_with_charges: 6, first_seen_date: '2026-06-09', last_seen_date: '2026-11-09',
  last_amount: '65.00', monthly_cost: '65.00', annual_cost: '780.00', amount_varies: false,
  currency: 'BRL', is_active: true, category_id: 'digital', ...over,
})

describe('SubscriptionsOverview', () => {
  beforeEach(() => {
    api.categories.list.mockResolvedValue([{ id: 'digital', name: 'Assinaturas digitais' }, { id: 'gym', name: 'Academia' }])
    api.recurring.cardDetected.mockResolvedValue({
      workspace_id: 'ws-1', currency: 'BRL', active_subscriptions_monthly: '0', active_subscriptions_annual: '0',
      habits_annual: '0', installment_rows_left_out: 0, unconverted_currencies: [],
      items: [
        item({ previous_amount: '29.00', price_changed_on: '2026-10-09' }),
        item({ key: 'well:monthly', brand: 'wellhub', merchant_names: ['Wellhub'], monthly_cost: '54.90', last_amount: '54.90', category_id: 'gym' }),
        item({ key: 'para:monthly', brand: 'paramount', merchant_names: ['Paramountplus'], is_active: false, last_seen_date: '2026-09-01', last_amount: '24.43' }),
        item({ key: 'uber:habit', brand: 'uber', kind: 'habit', merchant_names: ['Uber'], monthly_cost: '300.00' }),
      ],
    })
  })

  it('totals active subscriptions only, by month and year, split by category', async () => {
    const { user } = renderWithProviders(<SubscriptionsOverview />)

    // 65 + 54.90: the stopped one and the habit are left out.
    expect(await screen.findByText('~R$120.00')).toBeInTheDocument()
    expect(screen.getByText(t('recurringOverview.activeCount', { count: 2 }))).toBeInTheDocument()
    expect(screen.getByText('R$1,438.80')).toBeInTheDocument()
    expect((await screen.findAllByText('Assinaturas digitais')).length).toBeGreaterThan(0)
    expect(screen.getAllByText('Academia').length).toBeGreaterThan(0)

    // A price that went up asks for attention.
    expect(screen.getByText(t('recurringOverview.gotDearer', { name: 'Efi' }))).toBeInTheDocument()
    expect(screen.getByText('R$29.00 → R$65.00')).toBeInTheDocument()

    // Stopped subscriptions are folded away until opened.
    expect(screen.queryByText('Paramountplus')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: new RegExp(t('recurringOverview.stopped', { count: 1 })) }))
    expect(screen.getByText('Paramountplus')).toBeInTheDocument()
  })

  it('leaves what was marked "not this" out of the totals', async () => {
    api.recurring.cardDetected.mockResolvedValue({
      workspace_id: 'ws-1', currency: 'BRL', active_subscriptions_monthly: '0', active_subscriptions_annual: '0',
      habits_annual: '0', installment_rows_left_out: 0, unconverted_currencies: [],
      items: [item({}), item({ key: 'gym:monthly', brand: 'gym', monthly_cost: '500.00', hidden: true })],
    })
    renderWithProviders(<SubscriptionsOverview />)

    expect(await screen.findByText('~R$65.00')).toBeInTheDocument()
    expect(screen.getByText(t('recurringOverview.activeCount', { count: 1 }))).toBeInTheDocument()
  })

  it('joins a stopped subscription with the one that took its place, and separates it again', async () => {
    api.recurring.mergeSubscription.mockResolvedValue({ brand: 'paramount', into_brand: 'efi' })
    const { user } = renderWithProviders(<SubscriptionsOverview />)

    await user.click(await screen.findByRole('button', { name: new RegExp(t('recurringOverview.stopped', { count: 1 })) }))
    await user.click(screen.getByTestId('subscription-join-open'))
    await user.selectOptions(screen.getByTestId('subscription-join'), 'efi')
    await waitFor(() => expect(api.recurring.mergeSubscription).toHaveBeenCalledWith('paramount', 'efi'))
  })

  it('shows what was folded into a subscription and lets the person separate it', async () => {
    api.recurring.mergeSubscription.mockResolvedValue({ brand: 'paramount', into_brand: null })
    api.recurring.cardDetected.mockResolvedValue({
      workspace_id: 'ws-1', currency: 'BRL', active_subscriptions_monthly: '0', active_subscriptions_annual: '0',
      habits_annual: '0', installment_rows_left_out: 0, unconverted_currencies: [],
      items: [item({ merged: [{ brand: 'paramount', name: 'Paramountplus' }] })],
    })
    const { user } = renderWithProviders(<SubscriptionsOverview />)

    const chips = await screen.findByTestId('subscription-merged')
    expect(chips).toHaveTextContent('Paramountplus')
    await user.click(screen.getByRole('button', { name: t('recurringOverview.separate', { name: 'Paramountplus' }) }))
    await waitFor(() => expect(api.recurring.mergeSubscription).toHaveBeenCalledWith('paramount', null))
  })
})
