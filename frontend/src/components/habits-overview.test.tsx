import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { HabitsOverview } from '@/components/habits-overview'
import { renderWithProviders, t } from '@/test/utils'
import type { CardRecurringItem, CardRecurringResponse } from '@/types'

const api = vi.hoisted(() => ({
  recurring: { cardDetected: vi.fn(), cardCharges: vi.fn(), mergeHabit: vi.fn(), setHidden: vi.fn() },
  categories: { list: vi.fn() },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
}))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))
vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ current: { id: 'ws-1' } }),
}))

const habit = (over: Partial<CardRecurringItem>): CardRecurringItem => ({
  key: 'uber:habit', brand: 'uber', kind: 'habit', merchant_names: ['UBER TRIP'], account_id: 'card',
  occurrence_count: 60, months_with_charges: 12, first_seen_date: '2025-12-17', last_seen_date: '2026-12-09',
  last_amount: '24.00', monthly_cost: '600.00', annual_cost: '7200.00', amount_varies: false,
  currency: 'BRL', is_active: true, maturity: 'confirmed', is_platform: false, young: false,
  category_totals: [{ category_id: 'cat-transport', amount: '7200.00' }], ...over,
})

const response = (items: CardRecurringItem[]): CardRecurringResponse => ({
  workspace_id: 'ws-1', currency: 'BRL', items,
  active_subscriptions_monthly: '0', active_subscriptions_annual: '0', habits_annual: '0',
  installment_rows_left_out: 0, unconverted_currencies: [],
})

const platform = habit({
  key: 'mercadolivre:habit', brand: 'mercadolivre', merchant_names: ['MERCADO*MERCADOLIVRE OSASCO', 'MERCADO*DISTRIBRASIL'],
  occurrence_count: 8, months_with_charges: 5, monthly_cost: '400.00', annual_cost: '2000.00', is_platform: true,
  platform_name: 'Mercado Livre',
  category_totals: [
    { category_id: 'cat-tech', amount: '1200.00' }, { category_id: 'cat-home', amount: '500.00' },
    { category_id: 'cat-clothes', amount: '200.00' }, { category_id: null, amount: '100.00' },
  ],
})
const emerging = habit({
  key: 'cafeteria:habit', brand: 'cafeteria', merchant_names: ['CAFETERIA GRAO'], occurrence_count: 5,
  months_with_charges: 2, first_seen_date: '2026-11-03', last_seen_date: '2026-12-06', monthly_cost: '46.00',
  annual_cost: '92.00', maturity: 'emerging', young: true, category_totals: [],
})

describe('HabitsOverview', () => {
  beforeEach(() => {
    localStorage.clear()
    api.recurring.setHidden.mockReset()
    api.recurring.setHidden.mockResolvedValue({ keys: [], hidden: true })
    api.recurring.cardDetected.mockResolvedValue(response([
      habit({}), platform, emerging,
      habit({ key: 'netflix:monthly', brand: 'netflix', kind: 'subscription', merchant_names: ['NETFLIX.COM'], maturity: null }),
    ]))
    api.categories.list.mockResolvedValue([
      { id: 'cat-transport', name: 'Transport' }, { id: 'cat-tech', name: 'Electronics' },
      { id: 'cat-home', name: 'Home' }, { id: 'cat-clothes', name: 'Clothes' },
    ])
  })

  it('lists only habits, with the maturity of each one', async () => {
    renderWithProviders(<HabitsOverview />)

    expect(await screen.findByText('UBER TRIP')).toBeInTheDocument()
    expect(screen.queryByText('NETFLIX.COM')).not.toBeInTheDocument()
    const badges = screen.getAllByTestId('habit-maturity').map((b) => b.textContent)
    expect(badges).toContain(t('habits.emerging'))
    expect(badges).toContain(t('habits.confirmed'))
  })

  it('keeps the habits with no recent purchase apart from the active ones', async () => {
    api.recurring.cardDetected.mockResolvedValue(response([
      habit({}),
      habit({
        key: 'petfood:habit', brand: 'petfood', merchant_names: ['PET FOOD OLD'], is_active: false,
        last_seen_date: '2026-03-27', maturity: 'emerging', occurrence_count: 3, months_with_charges: 2,
      }),
    ]))
    renderWithProviders(<HabitsOverview />)
    await screen.findByText('UBER TRIP')

    // The stopped habit is not among the active rows: it sits in a section closed by default.
    expect(screen.getAllByTestId('habit-row')).toHaveLength(1)
    expect(screen.queryByText('PET FOOD OLD')).not.toBeInTheDocument()
    const section = screen.getByTestId('habits-stopped')
    expect(within(section).getByText(t('habits.stopped', { count: 1 }))).toBeInTheDocument()

    fireEvent.click(within(section).getByRole('button', { name: new RegExp(t('habits.stopped', { count: 1 })) }))
    expect(within(section).getByText('PET FOOD OLD')).toBeInTheDocument()
    expect(screen.getAllByTestId('habit-row')).toHaveLength(2)
  })

  it('shows no stopped section when every habit is active', async () => {
    renderWithProviders(<HabitsOverview />)
    await screen.findByText('UBER TRIP')

    expect(screen.queryByTestId('habits-stopped')).not.toBeInTheDocument()
  })

  it('shows every category of a platform with its value, and not the other names it was seen under', async () => {
    renderWithProviders(<HabitsOverview />)
    await screen.findByText('UBER TRIP')

    const platformRow = screen.getAllByTestId('habit-row').find((r) => within(r).queryByText('Mercado Livre'))!
    const chips = within(within(platformRow).getByTestId('habit-categories')).getAllByRole('listitem')
    expect(chips.map((c) => c.textContent)).toEqual([
      'Electronics R$1,200.00', 'Home R$500.00', 'Clothes R$200.00',
      `${t('recurringOverview.noCategory')} R$100.00`,
    ])
    expect(screen.getByText(t('habits.platform'))).toBeInTheDocument()
    expect(screen.getByText('Mercado Livre')).toBeInTheDocument()
    expect(screen.queryByText(/MERCADO\*DISTRIBRASIL/)).not.toBeInTheDocument()
  })

  it('lists the purchases of a habit only when it is opened', async () => {
    api.recurring.cardCharges.mockResolvedValue({
      key: 'uber:habit', currency: 'BRL',
      charges: [
        { id: 'p1', date: '2026-12-09', description: 'UBER TRIP SAO PAULO', amount: '24.00', category_id: 'cat-transport' },
        { id: 'p2', date: '2026-12-02', description: 'UBER EATS', amount: '58.00', category_id: null },
      ],
    })
    renderWithProviders(<HabitsOverview />)
    await screen.findByText('UBER TRIP')
    expect(api.recurring.cardCharges).not.toHaveBeenCalled()

    const uber = screen.getAllByTestId('habit-row').find((r) => within(r).queryByText('UBER TRIP'))!
    fireEvent.click(within(uber).getByRole('button', { name: t('habits.showPurchases', { count: 60 }) }))

    const list = await screen.findByTestId('habit-purchases')
    expect(await within(list).findByText('UBER TRIP SAO PAULO')).toBeInTheDocument()
    expect(within(list).getByText('UBER EATS')).toBeInTheDocument()
    expect(api.recurring.cardCharges).toHaveBeenCalledWith('uber:habit', 'all')

    fireEvent.click(within(uber).getByRole('button', { name: t('habits.hidePurchases') }))
    expect(screen.queryByTestId('habit-purchases')).not.toBeInTheDocument()
  })

  it('filters the habits by category and shows what each one spent there', async () => {
    renderWithProviders(<HabitsOverview />)
    await screen.findByText('UBER TRIP')

    fireEvent.change(screen.getByLabelText(t('habits.filterCategory')), { target: { value: 'cat-tech' } })

    const rows = screen.getAllByTestId('habit-row')
    expect(rows).toHaveLength(1)
    expect(within(rows[0]).getByText('Mercado Livre')).toBeInTheDocument()
    expect(within(rows[0]).getByTestId('habit-in-category').textContent).toBe(
      t('habits.inCategory', { category: 'Electronics', amount: 'R$1,200.00' }),
    )
    expect(screen.queryByText('UBER TRIP')).not.toBeInTheDocument()
  })

  it('shows what a young habit spent so far instead of a year', async () => {
    renderWithProviders(<HabitsOverview />)
    await screen.findByText('UBER TRIP')

    expect(screen.getByText(t('habits.soFar', { amount: 'R$92.00' }))).toBeInTheDocument()
    expect(screen.getByText(t('cardRecurring.perYear', { amount: 'R$7,200.00' }))).toBeInTheDocument()
  })

  it('filters by maturity', async () => {
    renderWithProviders(<HabitsOverview />)
    await screen.findByText('UBER TRIP')

    fireEvent.click(screen.getByRole('button', { name: t('habits.filterEmerging') }))

    expect(screen.getByText('CAFETERIA GRAO')).toBeInTheDocument()
    expect(screen.queryByText('UBER TRIP')).not.toBeInTheDocument()
  })

  it('moves a habit marked not this to a section of its own, and brings it back', async () => {
    // The server keeps the mark: the list comes back with it on the next read.
    const marked = new Set<string>()
    api.recurring.cardDetected.mockImplementation(async () =>
      response([habit({}), platform, emerging].map((i) => ({ ...i, hidden: marked.has(i.key) }))),
    )
    api.recurring.setHidden.mockImplementation(async (keys: string[], hidden: boolean) => {
      keys.forEach((k) => (hidden ? marked.add(k) : marked.delete(k)))
      return { keys, hidden }
    })
    renderWithProviders(<HabitsOverview />)
    await screen.findByText('UBER TRIP')

    const uber = screen.getAllByTestId('habit-row').find((r) => within(r).queryByText('UBER TRIP'))!
    fireEvent.click(within(uber).getByRole('button', { name: t('cardRecurring.hide') }))

    await waitFor(() => expect(within(screen.getByTestId('habits-hidden')).getByText('UBER TRIP')).toBeInTheDocument())
    expect(api.recurring.setHidden).toHaveBeenCalledWith(['uber:habit'], true)
    expect(screen.getByTestId('habits-hidden')).toHaveTextContent(`${t('habits.notThis')} (1)`)
    // Out of the main list, still on the page.
    expect(within(screen.getByTestId('habit-ticket').closest('div')!).queryByText('UBER TRIP')).not.toBeInTheDocument()

    const hiddenRow = within(screen.getByTestId('habits-hidden')).getByTestId('habit-row')
    fireEvent.click(within(hiddenRow).getByRole('button', { name: t('cardRecurring.unhide') }))

    await waitFor(() => expect(screen.queryByTestId('habits-hidden')).not.toBeInTheDocument())
    expect(api.recurring.setHidden).toHaveBeenLastCalledWith(['uber:habit'], false)
    expect(screen.getByText('UBER TRIP')).toBeInTheDocument()
  })

  it('lists a habit the server says is hidden apart from the others', async () => {
    api.recurring.cardDetected.mockResolvedValue(response([habit({ hidden: true }), emerging]))
    renderWithProviders(<HabitsOverview />)

    expect(await screen.findByText('CAFETERIA GRAO')).toBeInTheDocument()
    const section = screen.getByTestId('habits-hidden')
    expect(within(section).getByText('UBER TRIP')).toBeInTheDocument()
    expect(within(section).queryByText('CAFETERIA GRAO')).not.toBeInTheDocument()
  })

  it('sends the list an older version kept in this browser to the server, once', async () => {
    localStorage.setItem('securo.cardRecurring.hidden.ws-1', JSON.stringify(['uber:habit']))
    renderWithProviders(<HabitsOverview />)

    await waitFor(() => expect(api.recurring.setHidden).toHaveBeenCalledWith(['uber:habit'], true))
    await waitFor(() => expect(localStorage.getItem('securo.cardRecurring.hidden.ws-1')).toBeNull())
    expect(api.recurring.setHidden).toHaveBeenCalledTimes(1)
  })

  it('says what a habit is when there is none', async () => {
    api.recurring.cardDetected.mockResolvedValue(response([]))
    renderWithProviders(<HabitsOverview />)

    expect(await screen.findByText(t('habits.none'))).toBeInTheDocument()
  })

  it('shows each habit\'s trend and a block with the ones that grew the most', async () => {
    const series = Array.from({ length: 12 }, (_, n) => ({ month: `2026-${String(n + 1).padStart(2, '0')}`, total: String(10 * (n + 1)), count: 1 }))
    api.recurring.cardDetected.mockResolvedValue(response([
      habit({ trend_pct: '18.4', monthly_series: series }),
      habit({ key: 'padaria:habit', brand: 'padaria', merchant_names: ['PADARIA CENTRAL'], trend_pct: '2.0', monthly_series: series }),
      habit({ key: 'cinema:habit', brand: 'cinema', merchant_names: ['CINEMA'], trend_pct: '-30.0', monthly_series: series }),
      emerging,
    ]))
    renderWithProviders(<HabitsOverview />)
    await screen.findAllByTestId('habit-row')

    const tags = screen.getAllByTestId('habit-trend').map((x) => x.textContent)
    expect(tags).toContain(t('habits.trendUp', { pct: '18' }))
    expect(tags).toContain(t('habits.trendDown', { pct: '30' }))
    expect(tags).toContain(t('habits.trendFlat'))
    expect(screen.getAllByTestId('habit-spark')).toHaveLength(3)
    const growing = within(screen.getByTestId('habit-growing'))
    expect(growing.getByText('UBER TRIP')).toBeInTheDocument()
    expect(growing.queryByText('CINEMA')).not.toBeInTheDocument()
    expect(growing.queryByText('PADARIA CENTRAL')).not.toBeInTheDocument()
  })

  it('joins a habit with another one and separates it again', async () => {
    api.recurring.mergeHabit.mockResolvedValue({ brand: 'cafeteria', into_brand: 'uber' })
    api.recurring.cardDetected.mockResolvedValue(response([
      habit({ merged: [{ brand: 'padaria', name: 'PADARIA ALFA' }] }), emerging,
    ]))
    renderWithProviders(<HabitsOverview />)
    const rows = await screen.findAllByTestId('habit-row')
    expect(within(rows[0]).getByTestId('habit-merged').textContent).toContain('PADARIA ALFA')

    fireEvent.click(within(rows[1]).getByTestId('habit-join-open'))
    fireEvent.change(within(rows[1]).getByTestId('habit-join'), { target: { value: 'uber' } })
    await waitFor(() => expect(api.recurring.mergeHabit).toHaveBeenCalledWith('cafeteria', 'uber'))

    fireEvent.click(within(rows[0]).getByLabelText(t('habits.separate', { name: 'PADARIA ALFA' })))
    await waitFor(() => expect(api.recurring.mergeHabit).toHaveBeenCalledWith('padaria', null))
  })
})
