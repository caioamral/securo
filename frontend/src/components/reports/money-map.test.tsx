import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import { MoneyMapView } from '@/components/reports/money-map'
import { renderWithProviders, t } from '@/test/utils'
import type { MoneyMapNode, MoneyMapResponse } from '@/types'

const api = vi.hoisted(() => ({ reports: { moneyMap: vi.fn(), moneyMapTransactions: vi.fn() } }))
vi.mock('@/lib/api', () => ({ reports: api.reports }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))

const node = (group: MoneyMapNode['group'], key: string, amount: string, name: string | null = key): MoneyMapNode => ({
  group, key, amount, name, category_id: name ? key : null, icon: null, color: null, count: 1, categories: [],
})

const report: MoneyMapResponse = {
  start: '2026-11-01', end: '2026-11-30', currency: 'USD', income: '5000.00', expenses: '1066.00', result: '3934.00',
  contributions: '700.00', withdrawals: '0.00', moved_in: '0.00', moved_out: '0.00', surplus: '3234.00',
  round_trips: '90.00', round_trip_count: 1, unconverted_currencies: [],
  nodes: [
    node('income', 'Salary', '5000.00'),
    ...Array.from({ length: 11 }, (_, i) => node('expenses', `Category ${i}`, `${100 - i}.00`)),
    node('expenses', 'uncategorized', '21.00', null),
    node('contributions', 'Stocks', '700.00'),
  ],
}

const rows = (total: string, whole: string | null = null) => ({
  currency: 'USD', total,
  transactions: [{
    transaction_id: 'tx1', date: '2026-11-08', name: 'CORNER SHOP', account_name: 'My card', category_name: 'Stocks',
    amount: total, whole, whole_currency: whole ? 'USD' : null,
  }],
})

beforeEach(() => {
  api.reports.moneyMap.mockResolvedValue(report)
  api.reports.moneyMapTransactions.mockResolvedValue(rows('100.00'))
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ width: 900 } as DOMRect)
})
afterEach(() => vi.restoreAllMocks())

const open = () => renderWithProviders(<MoneyMapView from="2026-11-01" to="2026-11-30" />)

describe('MoneyMapView', () => {
  it('heads the map with the result it draws, and says what went and came back', async () => {
    open()

    expect(await screen.findByTestId('reports-headline')).toHaveTextContent('$3,934.00')
    const summary = within(screen.getByTestId('money-map-summary'))
    expect(summary.getByText('$3,234.00')).toBeInTheDocument()
    expect(summary.getByText(t('reports.mapSetAside'))).toBeInTheDocument()
    expect(summary.queryByText(t('reports.mapCameBack'))).not.toBeInTheDocument()
    expect(screen.getByTestId('money-map-round-trips')).toHaveTextContent('$90.00')
  })

  it('opens a category into its transactions, with their total and a link to them', async () => {
    api.reports.moneyMapTransactions.mockResolvedValue(rows('100.00', '150.00'))
    const { user } = open()

    await user.click(await screen.findByRole('button', { name: /^Category 0/ }))

    const dialog = within(await screen.findByRole('dialog'))
    expect(await dialog.findByText('CORNER SHOP')).toBeInTheDocument()
    expect(dialog.getByText(t('categoryLines.partOf', { value: '$150.00' }))).toBeInTheDocument()
    expect(dialog.getByTestId('money-map-detail-total')).toHaveTextContent('$100.00')
    expect(dialog.getByRole('link')).toHaveAttribute(
      'href', '/transactions?category_id=Category 0&from=2026-11-01&to=2026-11-30',
    )
    expect(api.reports.moneyMapTransactions).toHaveBeenCalledWith(
      '2026-11-01', '2026-11-30', { group: 'expenses', key: 'Category 0', groupBy: 'category' }, undefined,
    )
  })

  it('opens Other into its categories, and each of those into its transactions and back', async () => {
    const { user } = open()

    await user.click(await screen.findByRole('button', { name: /^Other/ }))

    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByRole('heading', { name: t('reports.mapOthers') })).toBeInTheDocument()
    // 12 categories, 8 drawn: 92, 91, 90 and the 21 with no category.
    expect(dialog.getByTestId('money-map-detail-total')).toHaveTextContent('$294.00')

    await user.click(dialog.getByRole('button', { name: new RegExp(t('reports.uncategorized')) }))
    expect(await dialog.findByText('CORNER SHOP')).toBeInTheDocument()
    expect(dialog.getByRole('link')).toHaveAttribute('href', expect.stringContaining('uncategorized=1'))

    await user.click(dialog.getByRole('button', { name: t('reports.mapBackToList') }))
    expect(dialog.getByText('Category 10')).toBeInTheDocument()
  })

  it('opens what was invested as a whole, each row with its category', async () => {
    const { user } = open()

    await user.click(await screen.findByRole('button', { name: new RegExp(`^${t('reports.mapContributions')}`) }))

    const dialog = within(await screen.findByRole('dialog'))
    expect(await dialog.findByText(/Stocks/)).toBeInTheDocument()
    expect(dialog.queryByRole('link')).not.toBeInTheDocument()
    expect(api.reports.moneyMapTransactions).toHaveBeenLastCalledWith(
      '2026-11-01', '2026-11-30', { group: 'contributions', groupBy: 'category' }, undefined,
    )
  })

  it('groups the spending by nature, and opens one into its categories and then their rows', async () => {
    const category = (key: string, amount: string) => ({
      key, amount, name: key, category_id: key, icon: null, color: null, count: 1,
    })
    api.reports.moneyMap.mockImplementation(async (_from, _to, groupBy) =>
      groupBy === 'category' ? report : {
        ...report,
        nodes: [
          node('income', 'Salary', '5000.00'),
          { ...node('expenses', 'subscription', '1066.00', null), categories: [category('Video', '1100.00'), category('Music', '-34.00')] },
        ],
      },
    )
    const { user } = open()

    expect(await screen.findByRole('button', { name: t('reports.category') })).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: t('reports.mapNature') }))
    const nature = t('reports.mapNatures.subscription')
    await user.click(await screen.findByRole('button', { name: new RegExp(`^${nature}`) }))

    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByRole('heading', { name: nature })).toBeInTheDocument()
    expect(dialog.getByTestId('money-map-detail-total')).toHaveTextContent('$1,066.00')
    await user.click(dialog.getByRole('button', { name: /Video/ }))
    expect(await dialog.findByText('CORNER SHOP')).toBeInTheDocument()
    expect(dialog.queryByRole('link')).not.toBeInTheDocument()
    expect(api.reports.moneyMapTransactions).toHaveBeenLastCalledWith(
      '2026-11-01', '2026-11-30',
      { group: 'expenses', key: 'subscription', category: 'Video', groupBy: 'nature' }, undefined,
    )
  })

  it('says when it could not be read, and tries again', async () => {
    api.reports.moneyMap.mockRejectedValueOnce(new Error('down'))
    const { user } = open()

    await user.click(await screen.findByRole('button', { name: t('common.retry') }))

    expect(await screen.findByTestId('reports-headline')).toBeInTheDocument()
  })
})
