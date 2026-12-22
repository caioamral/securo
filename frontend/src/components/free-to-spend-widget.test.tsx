import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { FreeToSpendWidget } from '@/components/free-to-spend-widget'
import { renderWithProviders } from '@/test/utils'
import type { FreeToSpend } from '@/types'

const api = vi.hoisted(() => ({ recurring: { freeToSpend: vi.fn() } }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v, privacyMode: false, MASK: '••••' }) }))
vi.mock('@/contexts/workspace-context', () => ({ useHasModule: () => () => true }))

const base: FreeToSpend = {
  workspace_id: 'w',
  currency: 'USD',
  today: '2026-11-05',
  month_end: '2026-11-30',
  days_left: 26,
  available_now: '8000.00',
  bills: [{ account_id: 'c', account_name: 'Visa', due_date: '2026-11-10', amount: '1200.00', estimated: false }],
  bills_total: '1200.00',
  commitments: [{ name: 'Rent', date: '2026-11-20', amount: '2000.00' }],
  commitments_total: '2000.00',
  goals: [],
  goals_total: '0.00',
  free: '4800.00',
  incoming: [],
  incoming_total: '0.00',
  free_with_incoming: null,
  per_day: '184.62',
  spent_so_far: '900.00',
  next_cycle_card: '300.00',
  next_month: '2026-12-01',
  unconverted_currencies: [],
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('FreeToSpendWidget', () => {
  it('shows the free amount, the daily figure, the calculation and the next cycle line', async () => {
    api.recurring.freeToSpend.mockResolvedValue(base)
    renderWithProviders(<FreeToSpendWidget />)
    expect(await screen.findByText('$4,800.00', { selector: 'p.text-4xl' })).toBeInTheDocument()
    expect(screen.getByText(/\$184\.62 a day/)).toBeInTheDocument()
    expect(screen.getByText("What's ahead")).toBeInTheDocument()
    // The line runs from the money in the accounts to what is free, one stop per bill.
    expect(screen.getByText('Money in your accounts today')).toBeInTheDocument()
    expect(screen.getByText('Visa card bill')).toBeInTheDocument()
    expect(screen.getByText('11/10')).toBeInTheDocument()
    expect(screen.getByText('Rent')).toBeInTheDocument()
    expect(screen.getByText('11/20')).toBeInTheDocument()
    expect(screen.getByText('$6,800.00 left')).toBeInTheDocument()
    expect(screen.getByText('$4,800.00 left')).toBeInTheDocument()
    expect(screen.getByText(/\$300\.00 on cards this month/)).toBeInTheDocument()
    // No goal asks for a reserve: the line is not there.
    expect(screen.queryByText('Set aside for goals')).not.toBeInTheDocument()
  })

  it('lists, apart and uncounted, what people with no day to pay owe', async () => {
    api.recurring.freeToSpend.mockResolvedValue({ ...base, awaiting: [{ name: 'Avaaz', amount: '1240.00' }] })
    renderWithProviders(<FreeToSpendWidget />)
    expect(await screen.findByTestId('free-to-spend-awaiting')).toHaveTextContent(/Avaaz \$1,240\.00/)
    expect(screen.getByText('$4,800.00', { selector: 'p.text-4xl' })).toBeInTheDocument()
  })

  it('says how much is short, with no daily figure, when the month owes more than the accounts hold', async () => {
    api.recurring.freeToSpend.mockResolvedValue({ ...base, free: '-1500.00', per_day: null, next_cycle_card: '0.00' })
    renderWithProviders(<FreeToSpendWidget />)
    expect(await screen.findByText('$1,500.00 short')).toBeInTheDocument()
    expect(screen.queryByText(/a day/)).not.toBeInTheDocument()
    expect(screen.queryByText(/on cards this month/)).not.toBeInTheDocument()
  })

  it('lists the goals that set money aside, ahead of the dated stops', async () => {
    api.recurring.freeToSpend.mockResolvedValue({
      ...base,
      goals: [{ goal_id: 'g', name: 'Emergency fund', amount: '500.00' }],
      goals_total: '500.00',
      free: '4300.00',
      per_day: '165.38',
    })
    renderWithProviders(<FreeToSpendWidget />)
    expect(await screen.findByText('Set aside for goals')).toBeInTheDocument()
    expect(screen.getByText('Emergency fund')).toBeInTheDocument()
    const stops = screen.getAllByRole('listitem').map((li) => li.textContent ?? '')
    expect(stops.findIndex((t) => t.includes('Set aside for goals'))).toBeLessThan(stops.findIndex((t) => t.includes('Visa card bill')))
  })

  it('folds the last stops of a long month into one line that opens and closes', async () => {
    api.recurring.freeToSpend.mockResolvedValue({
      ...base,
      commitments: ['A', 'B', 'C', 'D', 'E'].map((name, i) => ({ name: `Bill ${name}`, date: `2026-11-${11 + i}`, amount: '100.00' })),
      commitments_total: '500.00',
      free: '6300.00',
    })
    renderWithProviders(<FreeToSpendWidget />)
    // Four stops show: the card bill and three of the five payments.
    expect(await screen.findByText('Bill C')).toBeInTheDocument()
    expect(screen.queryByText('Bill D')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /\+ 2 more until 11\/30/ }))
    expect(screen.getByText('Bill D')).toBeInTheDocument()
    expect(screen.getByText('Bill E')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Hide|Collapse/ }))
    expect(screen.queryByText('Bill E')).not.toBeInTheDocument()
  })

  it('lists the income still to come, which the free amount does not count', async () => {
    api.recurring.freeToSpend.mockResolvedValue({
      ...base,
      free: '-1500.00',
      per_day: null,
      incoming: [{ name: 'Rent received', date: '2026-11-15', amount: '3720.00' }],
      incoming_total: '3720.00',
      free_with_incoming: '2220.00',
    })
    renderWithProviders(<FreeToSpendWidget />)
    expect(await screen.findByText(/Not counted: \$3,720\.00 still to come by 11\/30 \(Rent received, 11\/15\)\. With it: \$2,220\.00/)).toBeInTheDocument()
  })

  it('shows what was paid into assets apart from what was spent', async () => {
    api.recurring.freeToSpend.mockResolvedValue({ ...base, committed_so_far: '6584.91' })
    renderWithProviders(<FreeToSpendWidget />)
    expect(await screen.findByText(/Spent this month/)).toBeInTheDocument()
    expect(screen.getByText('Plus $6,584.91 paid into assets (consortiums, property)')).toBeInTheDocument()
  })

  it('has no assets line when nothing was paid into one', async () => {
    api.recurring.freeToSpend.mockResolvedValue({ ...base, committed_so_far: '0.00' })
    renderWithProviders(<FreeToSpendWidget />)
    await screen.findByText(/Spent this month/)
    expect(screen.queryByText(/paid into assets/)).not.toBeInTheDocument()
  })

  it('offers a retry when the load fails', async () => {
    api.recurring.freeToSpend.mockRejectedValue(new Error('boom'))
    renderWithProviders(<FreeToSpendWidget />)
    expect(await screen.findByRole('button', { name: /retry/i })).toBeInTheDocument()
  })
})
