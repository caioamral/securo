import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import MonthClosePage from '@/pages/month-close'
import { renderWithProviders } from '@/test/utils'
import type { MonthClose } from '@/types'

const api = vi.hoisted(() => ({
  budgets: { closeData: vi.fn(), close: vi.fn() },
  categories: { list: vi.fn() },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v, privacyMode: false, MASK: '••••' }) }))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => ({ canWrite: true }) }))

const data: MonthClose = {
  workspace_id: 'w',
  currency: 'USD',
  today: '2026-12-05',
  month: '2026-11-01',
  next_month: '2026-12-01',
  closable: true,
  closed_at: null,
  decisions: null,
  summary: { planned_outflow: 1900, actual_outflow: 2000, unbudgeted_outflow: 150, income: 5000, savings_rate: 0.2, savings_average_6: 0.15 },
  over: [{ category_id: 'food', category_name: 'Groceries', group_name: null, planned: 1000, actual: 1300, difference: 300 }],
  under: [{ category_id: 'fun', category_name: 'Leisure', group_name: null, planned: 500, actual: 300, difference: -200 }],
  price_changes: [
    { recurring_id: 'r1', description: 'Streaming', category_id: 'fun', on_card: true, currency: 'USD', direction: 'up', previous_amount: 40, current_amount: 45, monthly_amount: 45, monthly_saving: null },
    { recurring_id: 'r2', description: 'Gym', category_id: 'fun', on_card: false, currency: 'USD', direction: 'down', previous_amount: 120, current_amount: 90, monthly_amount: 90, monthly_saving: 30 },
  ],
  ended_installments: [{ key: 'k1', description: 'Laptop', display_name: null, category_id: 'food', on_card: true, total_installments: 10, ended_on: '2026-11-10', monthly_amount: 150 }],
  budgets: [
    { category_id: 'food', category_name: 'Groceries', category_icon: null, category_color: null, group_name: null, amount: '1000.00' as unknown as number, card_amount: '600.00' as unknown as number, last_amount: 1000, last_card_amount: 600, last_actual: 1300, direction: 'auto' },
    { category_id: 'fun', category_name: 'Leisure', category_icon: null, category_color: null, group_name: null, amount: 500, card_amount: 200, last_amount: 500, last_card_amount: 200, last_actual: 300, direction: 'auto' },
  ],
  savings: {
    since: '2026-09-01',
    monthly: 20,
    accumulated: 85,
    items: [
      { kind: 'cancelled', description: 'Music', decided_in: '2026-09-01', monthly_amount: 25, accumulated: 25, held: false, last_charge: '2026-11-03' },
      { kind: 'saved', description: 'Phone', decided_in: '2026-09-01', monthly_amount: 20, accumulated: 60, held: true, last_charge: null },
    ],
  },
  unconverted_currencies: [],
}

beforeEach(() => {
  vi.clearAllMocks()
  api.budgets.closeData.mockResolvedValue(data)
  api.budgets.close.mockResolvedValue(data)
  api.categories.list.mockResolvedValue([{ id: 'save', name: 'Savings', icon: 'piggy-bank', color: '#10B981', is_hidden: false }])
})

describe('MonthClosePage', () => {
  it('walks the steps and writes the next month with the decisions applied', async () => {
    const user = userEvent.setup()
    renderWithProviders(<MonthClosePage />, { route: '/budgets/close/2026-11', path: '/budgets/close/:month' })

    expect(await screen.findByText('$1,900.00')).toBeInTheDocument()
    expect(screen.getByText(/ended \$100\.00 over the budget/)).toBeInTheDocument()
    // What earlier closings decided, and whether it held.
    expect(screen.getByText('Savings achieved')).toBeInTheDocument()
    expect(screen.getByText('$85.00')).toBeInTheDocument()
    expect(screen.getByText('Still charged in November 2026')).toBeInTheDocument()
    expect(screen.getByText('Kept')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByText('+$300.00')).toBeInTheDocument()
    expect(screen.getByText('−$200.00')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('radio', { name: "I'll cancel" }))
    await user.click(screen.getByRole('radio', { name: 'Keep it' }))

    await user.click(screen.getByRole('button', { name: 'Next' }))
    // 45 cancelled + 30 cheaper + 150 kept.
    expect(screen.getByText(/Savings found: \$2,700\.00 a year/)).toBeInTheDocument()
    // The ended installment leaves the groceries card side; the cancelled
    // subscription leaves the leisure card side, the cheaper one its accounts
    // side. The installment's money goes nowhere else.
    expect(screen.getByLabelText('Groceries on the card')).toHaveValue('450')
    expect(screen.getByLabelText('Leisure on the card')).toHaveValue('155')
    expect(screen.getByLabelText('Leisure from the accounts')).toHaveValue('270')
    expect(screen.queryByLabelText('Savings from the accounts')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Save the .* budget and close/ }))
    await waitFor(() => expect(api.budgets.close).toHaveBeenCalled())
    const [month, payload] = api.budgets.close.mock.calls[0]
    expect(month).toBe('2026-11-01')
    expect(payload.budgets).toEqual([
      { category_id: 'food', direction: 'auto', amount: 850, card_amount: 450 },
      { category_id: 'fun', direction: 'auto', amount: 425, card_amount: 155 },
    ])
    expect(payload.decisions).toEqual({
      subscriptions: [
        { recurring_id: 'r1', kind: 'dearer', action: 'cancel', description: 'Streaming', monthly_amount: 45 },
        { recurring_id: 'r2', kind: 'cheaper', action: 'lower', description: 'Gym', monthly_amount: 30 },
      ],
      installments: [{ key: 'k1', action: 'save', category_id: 'food', description: 'Laptop', monthly_amount: 150 }],
      savings_found_monthly: 225,
    })
  })

  it('sends a card subscription by its key, with no recurring transaction', async () => {
    const user = userEvent.setup()
    api.budgets.closeData.mockResolvedValue({
      ...data,
      savings: { since: null, monthly: 0, accumulated: 0, items: [] },
      ended_installments: [],
      price_changes: [
        { recurring_id: null, key: 'netflix:monthly', description: 'NETFLIX.COM', category_id: 'fun', on_card: true, currency: 'USD', direction: 'up', previous_amount: 39.9, current_amount: 44.9, monthly_amount: 44.9, monthly_saving: null },
      ],
    })
    renderWithProviders(<MonthClosePage />, { route: '/budgets/close/2026-11', path: '/budgets/close/:month' })

    await screen.findByText('$1,900.00')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByText('NETFLIX.COM')).toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: "I'll cancel" }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: /Save the .* budget and close/ }))

    await waitFor(() => expect(api.budgets.close).toHaveBeenCalled())
    const [, payload] = api.budgets.close.mock.calls[0]
    expect(payload.decisions.subscriptions).toEqual([
      { recurring_id: null, key: 'netflix:monthly', kind: 'dearer', action: 'cancel', description: 'NETFLIX.COM', monthly_amount: 44.9 },
    ])
  })

  it('keeps each side of a category with money in and out apart', async () => {
    const user = userEvent.setup()
    api.budgets.closeData.mockResolvedValue({
      ...data,
      savings: { since: null, monthly: 0, accumulated: 0, items: [] },
      ended_installments: [],
      price_changes: [],
      budgets: [
        { category_id: 'shay', category_name: 'Shay', category_icon: null, category_color: null, group_name: null, amount: 900, card_amount: 0, last_amount: 900, last_card_amount: 0, last_actual: 800, direction: 'outflow' },
        { category_id: 'shay', category_name: 'Shay', category_icon: null, category_color: null, group_name: null, amount: 600, card_amount: 0, last_amount: 600, last_card_amount: 0, last_actual: 600, direction: 'inflow' },
      ],
    })
    renderWithProviders(<MonthClosePage />, { route: '/budgets/close/2026-11', path: '/budgets/close/:month' })

    await screen.findByText('$1,900.00')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    const toPay = screen.getByLabelText('Shay · to pay from the accounts')
    expect(toPay).toHaveValue('900')
    expect(screen.getByLabelText('Shay · to receive from the accounts')).toHaveValue('600')
    // What came in is read as received, not spent.
    expect(screen.getByText('in November 2026: budgeted $600.00 · received $600.00')).toBeInTheDocument()
    expect(screen.getByText('in November 2026: budgeted $900.00 · spent $800.00')).toBeInTheDocument()
    await user.clear(toPay)
    await user.type(toPay, '700')
    await user.click(screen.getByRole('button', { name: /Save the .* budget and close/ }))

    await waitFor(() => expect(api.budgets.close).toHaveBeenCalled())
    const [, payload] = api.budgets.close.mock.calls[0]
    expect(payload.budgets).toEqual([
      { category_id: 'shay', direction: 'outflow', amount: 700, card_amount: 0 },
      { category_id: 'shay', direction: 'inflow', amount: 600, card_amount: 0 },
    ])
  })
})
