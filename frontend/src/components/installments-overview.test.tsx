import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import { InstallmentsOverview } from '@/components/installments-overview'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({
  recurring: { installments: vi.fn() },
  categories: { list: vi.fn().mockResolvedValue([{ id: 'cat-1', name: 'Casa' }]) },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => ({ current: { id: 'ws-1' } }) }))

const purchase = (key: string, description: string, amount: string, paid: number, total: number, ends: string) => ({
  key, description, account_id: 'card', category_id: null, currency: 'BRL', installment_amount: amount,
  paid_installments: paid, total_installments: total, ends_on: ends, remaining_amount: '0', monthly_amount: amount,
})

describe('InstallmentsOverview', () => {
  it('shows what is committed, each purchase and loans, and sorts by end', async () => {
    api.recurring.installments.mockResolvedValue({
      workspace_id: 'ws-1', currency: 'BRL',
      purchases: [
        purchase('a', 'macbook avaaz', '1358.00', 8, 10, '2027-02-03'),
        purchase('b', 'punta vidal', '1107.00', 4, 12, '2027-09-10'),
        purchase('c', 'fifo pneus', '60.00', 9, 10, '2027-01-05'),
      ],
      committed_by_month: [
        { month: '2027-01-01', amount: '2525.00' }, { month: '2027-02-01', amount: '2465.00' },
      ],
      remaining_total: '16325.00',
      by_category: [
        { category_id: 'cat-1', purchase_count: 2, monthly_amount: '1418.00', remaining_amount: '9000.00' },
        { category_id: null, purchase_count: 1, monthly_amount: '1107.00', remaining_amount: '7325.00' },
      ],
      last_ends_on: '2027-09-10',
      loans: [{ account_id: 'l', name: 'Crédito Imobiliário', currency: 'BRL', monthly_payment: 4872, payments_made: 40, total_payments: 235, payoff_date: '2043-04-10' }],
      unconverted_currencies: [],
    })
    const { user } = renderWithProviders(<InstallmentsOverview />)

    expect((await screen.findAllByText('R$2,525.00')).length).toBe(2) // headline and its bar
    expect(screen.getByText(t('recurringOverview.leftInTotal', { amount: 'R$16,325.00' }))).toBeInTheDocument()
    expect(screen.getByText(t('recurringOverview.progress', { paid: 8, total: 10, end: 'Feb 2027' }))).toBeInTheDocument()
    expect(screen.getByText('Crédito Imobiliário')).toBeInTheDocument()
    expect(screen.getByText(t('recurringOverview.progress', { paid: 40, total: 235, end: 'Apr 2043' }))).toBeInTheDocument()

    expect(screen.getByText(t('recurringOverview.byCategory'))).toBeInTheDocument()
    expect(screen.getByText('Casa')).toBeInTheDocument()
    expect(screen.getByText(t('recurringOverview.byCategoryLeft', { amount: 'R$9,000.00' }))).toBeInTheDocument()
    expect(screen.getByText(t('recurringOverview.noCategory'))).toBeInTheDocument()

    const names = () => screen.getAllByText(/macbook avaaz|punta vidal|fifo pneus/).map((el) => el.textContent)
    expect(names()).toEqual(['macbook avaaz', 'punta vidal', 'fifo pneus'])
    await user.click(screen.getByRole('button', { name: t('recurringOverview.sort_endsFirst') }))
    expect(names()).toEqual(['fifo pneus', 'macbook avaaz', 'punta vidal'])
  })
})
