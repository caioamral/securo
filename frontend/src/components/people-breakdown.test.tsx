import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import { PeopleBreakdownPanel } from '@/components/people-breakdown'
import { renderWithProviders, t } from '@/test/utils'

const mocks = vi.hoisted(() => ({ peopleBreakdown: vi.fn() }))
vi.mock('@/lib/api', () => ({ groups: { peopleBreakdown: mocks.peopleBreakdown } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))

describe('PeopleBreakdownPanel', () => {
  it('lists what counts, the installments by bill and how the balance moves', async () => {
    mocks.peopleBreakdown.mockResolvedValue({
      currency: 'BRL', today: '2026-12-15', unconverted: [],
      people: [{
        member_id: 'shay', name: 'Shay', balance: '2148.53', older_count: 0, later_total: '0.00',
        items: [
          { transaction_id: 't1', description: 'Chronos', date: '2027-01-02', share_pct: '100', currency: 'BRL', amount: '1118.86', amount_default: '1118.86', partial: false, other: false },
          { transaction_id: null, description: '', date: null, share_pct: null, currency: 'BRL', amount: '1029.67', amount_default: '1029.67', partial: false, other: true },
        ],
        bills: [{
          account_id: 'visa', account_name: 'Visa', due_date: '2027-01-10', open: true, total_default: '359.28',
          items: [{ description: 'Vivara', number: 4, total: 7, share_pct: '100', currency: 'BRL', amount: '109.28', amount_default: '109.28', late: true, follows_previous: false }],
        }],
        path: [{ due_date: '2027-01-10', delta: '359.28', balance: '2507.81' }],
      }],
    })

    renderWithProviders(<PeopleBreakdownPanel memberId="shay" />)

    expect(await screen.findByText('Chronos')).toBeTruthy()
    expect(screen.getByText(t('people.breakdown_otherLine'))).toBeTruthy()
    expect(screen.getByText(/Vivara 4\/7/)).toBeTruthy()
    expect(screen.getByText(t('people.breakdown_lateTag'))).toBeTruthy()
    expect(screen.getAllByText(/2,507\.81/).length).toBe(1)
    expect(screen.getByText(/2,148\.53/)).toBeTruthy()
  })
})
