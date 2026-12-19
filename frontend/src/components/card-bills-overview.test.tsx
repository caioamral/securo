import { describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import { CardBillsOverview } from '@/components/card-bills-overview'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({
  recurring: { cardBills: vi.fn(), moveToNextBill: vi.fn() },
  categories: { list: vi.fn().mockResolvedValue([{ id: 'cat-1', name: 'Lazer' }]) },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => ({ current: { id: 'ws-1' }, canWrite: true }) }))

const zero = {
  installments_charged: '0', installments_upcoming: '0', subscriptions_charged: '0',
  subscriptions_upcoming: '0', one_off: '0', credits: '0', total: '0',
}
const summary = {
  due_date: '2026-12-10', close_date: '2026-12-03', status: 'open', charged_total: '344.90',
  upcoming_total: '21.90', projected_total: '366.80', bank_total: null,
}
const line = (kind: string, status: string, description: string, amount: string, extra = {}) => ({
  kind, status, date: '2026-11-19', description, display_name: null, category_id: 'cat-1', amount,
  installment_number: null, total_installments: null, transaction_id: null, ...extra,
})

const response = (accountId: string) => ({
  workspace_id: 'ws-1',
  currency: 'BRL',
  cards: [
    { account_id: 'azul', name: 'Azul', currency: 'BRL', assumed_cycle: false, bills: [summary] },
    { account_id: 'black', name: 'Black', currency: 'BRL', assumed_cycle: true, bills: [summary] },
  ],
  account_id: accountId,
  bill: {
    ...summary,
    period_start: '2026-11-03',
    period_end: '2026-12-02',
    totals: { ...zero, installments_charged: '300.00', subscriptions_charged: '44.90', subscriptions_upcoming: '21.90', total: '366.80' },
    categories: [{ ...zero, category_id: 'cat-1', installments_charged: '300.00', subscriptions_charged: '44.90', subscriptions_upcoming: '21.90', total: '366.80' }],
    lines: [
      line('installment', 'charged', 'MAGAZINE', '300.00', { installment_number: 2, total_installments: 6, transaction_id: 't1' }),
      line('subscription', 'charged', 'NETFLIX.COM', '44.90', { transaction_id: 't2' }),
      line('subscription', 'upcoming', 'EBN*SPOTIFY', '21.90'),
    ],
  },
  unconverted_currencies: [],
})

describe('CardBillsOverview', () => {
  it('opens a bill split by kind and category, and switches cards', async () => {
    api.recurring.cardBills.mockImplementation(async (accountId?: string) => response(accountId ?? 'azul'))
    const { user } = renderWithProviders(<CardBillsOverview />)

    expect((await screen.findAllByText('R$366.80')).length).toBeGreaterThan(1) // headline, the card tile and the category
    expect(screen.getAllByText(t('cardBills.status_open')).length).toBeGreaterThan(0)
    // One row per kind with something in it; the empty ones are left out.
    expect(screen.getByText(t('cardBills.kind_installments_charged'))).toBeInTheDocument()
    expect(screen.getByText(t('cardBills.kind_subscriptions_upcoming'))).toBeInTheDocument()
    expect(screen.queryByText(t('cardBills.kind_one_off'))).not.toBeInTheDocument()
    expect(screen.getByText(t('cardBills.installmentOf', { number: 2, total: 6 }))).toBeInTheDocument()
    expect(screen.getByText(t('cardBills.expected'))).toBeInTheDocument()
    expect(screen.queryByText(t('cardBills.assumedCycle'))).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Black/ }))
    expect(await screen.findByText(t('cardBills.assumedCycle'))).toBeInTheDocument()
    expect(api.recurring.cardBills).toHaveBeenLastCalledWith('black', undefined, 'all')
  })

  it('walks the bills and filters the entries by kind', async () => {
    const base = response('azul')
    const earlier = { ...summary, due_date: '2026-11-10', close_date: '2026-11-03', status: 'closed', projected_total: '300.00' }
    api.recurring.cardBills.mockImplementation(async (accountId?: string, dueDate?: string) => ({
      ...base,
      cards: base.cards.map((c) => ({ ...c, bills: [earlier, summary] })),
      bill: dueDate === earlier.due_date ? { ...base.bill, ...earlier } : base.bill,
      account_id: accountId ?? 'azul',
    }))
    const { user } = renderWithProviders(<CardBillsOverview />)

    await screen.findByText(t('cardBills.installmentOf', { number: 2, total: 6 }))
    // The open bill is 22% above the one before it.
    expect(screen.getByText('+22%')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: t('cardBills.lines_subscription') + ' 2' }))
    expect(screen.queryByText('MAGAZINE')).not.toBeInTheDocument()
    expect(screen.getByText('NETFLIX.COM')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: t('cardBills.previousBill') }))
    expect(api.recurring.cardBills).toHaveBeenLastCalledWith('azul', '2026-11-10', 'all')
  })

  it('orders the entries by date or by amount and goes back', async () => {
    const base = response('azul')
    api.recurring.cardBills.mockResolvedValue({
      ...base,
      bill: {
        ...base.bill,
        lines: [
          line('one_off', 'charged', 'SMALL LATE', '10.00', { date: '2026-11-20', transaction_id: 'a' }),
          line('one_off', 'charged', 'BIG EARLY', '90.00', { date: '2026-11-05', transaction_id: 'b' }),
          line('one_off', 'charged', 'MID', '50.00', { date: '2026-11-10', transaction_id: 'c' }),
        ],
      },
    })
    const { user } = renderWithProviders(<CardBillsOverview />)
    const order = () => screen.getAllByText(/SMALL LATE|BIG EARLY|MID/).map((e) => e.textContent)
    await screen.findByText('SMALL LATE')
    expect(order()).toEqual(['SMALL LATE', 'BIG EARLY', 'MID'])

    const toggle = within(screen.getByTestId('bill-lines-order'))
    await user.click(toggle.getByText(t('common.orderDate')))
    expect(order()).toEqual(['BIG EARLY', 'MID', 'SMALL LATE'])
    await user.click(toggle.getByText(t('common.orderValue')))
    expect(order()).toEqual(['BIG EARLY', 'MID', 'SMALL LATE'])
    await user.click(toggle.getByText(t('common.orderValue')))
    expect(order()).toEqual(['SMALL LATE', 'BIG EARLY', 'MID'])
  })

  it('moves a purchase and the later ones to the next bill after asking', async () => {
    api.recurring.cardBills.mockImplementation(async (accountId?: string) => response(accountId ?? 'azul'))
    api.recurring.moveToNextBill.mockResolvedValue({ moved: 2, due_date: '2027-01-10' })
    const { user } = renderWithProviders(<CardBillsOverview />)

    // Only purchases already on the card have the action: the expected charge has none.
    const buttons = await screen.findAllByRole('button', { name: t('cardBills.moveToNext') })
    expect(buttons).toHaveLength(2)

    await user.click(buttons[0])
    expect(api.recurring.moveToNextBill).not.toHaveBeenCalled()
    expect(screen.getByText(t('cardBills.moveToNextConfirm'))).toBeInTheDocument()
    await user.click(screen.getAllByRole('button', { name: t('cardBills.moveToNext') }).at(-1)!)
    expect(api.recurring.moveToNextBill).toHaveBeenCalledWith('t1')
  })

  it('says when a bill is empty and when a currency has no rate', async () => {
    const base = response('azul')
    api.recurring.cardBills.mockResolvedValue({
      ...base,
      bill: { ...base.bill, totals: zero, categories: [], lines: [], charged_total: '0', upcoming_total: '0', projected_total: '0' },
      unconverted_currencies: ['USD'],
    })
    renderWithProviders(<CardBillsOverview />)
    expect(await screen.findByText(t('cardBills.empty'))).toBeInTheDocument()
    expect(screen.getByText(t('cardBills.unconverted', { currencies: 'USD' }))).toBeInTheDocument()
    expect(screen.queryByText(t('cardBills.byCategory'))).not.toBeInTheDocument()
  })

  it('says when there is no card', async () => {
    api.recurring.cardBills.mockResolvedValue({ workspace_id: 'ws-1', currency: 'BRL', cards: [], account_id: null, bill: null, unconverted_currencies: [] })
    renderWithProviders(<CardBillsOverview />)
    expect(await screen.findByText(t('cardBills.noCards'))).toBeInTheDocument()
  })
})
