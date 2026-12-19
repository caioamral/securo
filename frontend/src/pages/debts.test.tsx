import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, within } from '@testing-library/react'

import DebtsPage from '@/pages/debts'
import { renderWithProviders, t } from '@/test/utils'
import type { DebtItem, DebtOverview } from '@/types'

const api = vi.hoisted(() => ({ recurring: { debts: vi.fn() } }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v, privacyMode: false, MASK: '••••' }) }))
const modules = vi.hoisted(() => ({ recurring: true }))
vi.mock('@/contexts/workspace-context', async () => {
  const { createContext } = await import('react')
  return {
    WorkspaceContext: createContext(null),
    useWorkspace: () => ({ canWrite: true }),
    useHasModule: () => (name: string) => (name === 'recurring' ? modules.recurring : true),
  }
})
vi.mock('@/components/card-bills-overview', () => ({
  CardBillsOverview: ({ scope }: { scope?: string }) => <div data-testid="bills">{scope}</div>,
}))
vi.mock('@/components/installments-overview', () => ({
  InstallmentsOverview: ({ scope }: { scope?: string }) => <div data-testid="installments">{scope}</div>,
}))

function item(overrides: Partial<DebtItem>): DebtItem {
  return {
    kind: 'loan',
    name: 'Car loan',
    account_id: 'acc-car',
    loan_kind: 'auto',
    currency: 'USD',
    balance: '48000.00',
    monthly_payment: null,
    interest_rate: null,
    rate_period: null,
    interest_paid_12m: '0.00',
    interest_paid_estimated: false,
    interest_remaining: null,
    interest_next_12m: null,
    payoff_date: null,
    progress: null,
    missing_terms: [],
    open_since: null,
    remaining_installments: null,
    total_installments: null,
    ...overrides,
  }
}

function overview(overrides: Partial<DebtOverview> = {}): DebtOverview {
  return {
    workspace_id: 'w',
    currency: 'USD',
    today: '2026-12-12',
    summary: {
      total_debt: '48000.00',
      total_commitments: '1800.00',
      grand_total: '49800.00',
      monthly_cost: '1627.48',
      average_income: '8200.00',
      income_months: 3,
      income_share: '0.1985',
      interest_paid_12m: '0.00',
      interest_next_12m: '6782.80',
      interest_next_12m_estimated: false,
      debt_free_on: '2030-04-15',
      debt_free_on_partial: true,
    },
    with_interest: [
      item({
        monthly_payment: '1347.58', interest_rate: '1.29', rate_period: 'monthly',
        interest_remaining: '16684.00', payoff_date: '2030-04-15', progress: '0.0000',
      }),
    ],
    without_interest: [
      item({ kind: 'card_bill', name: 'Visa', account_id: 'acc-card', loan_kind: null, balance: '300.00', payoff_date: '2027-01-10' }),
      item({ name: 'Dad', account_id: 'acc-dad', loan_kind: 'other', balance: '1500.00', interest_rate: '0', open_since: '2026-12-03' }),
    ],
    unconverted_currencies: [],
    ...overrides,
  }
}

describe('DebtsPage', () => {
  beforeEach(() => {
    api.recurring.debts.mockReset()
    modules.recurring = true
  })

  it('opens the card bills and the installments as tabs, without reading the debts', async () => {
    const { user } = renderWithProviders(<DebtsPage />, { route: '/dividas?tab=bills' })
    expect(await screen.findByTestId('bills')).toHaveTextContent('all')
    expect(api.recurring.debts).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: t('reports.scope.mine') }))
    expect(screen.getByTestId('bills')).toHaveTextContent('mine')
    expect(screen.getByTestId('debts-scope-note')).toHaveTextContent(t('recurringOverview.scopeMineNote'))

    await user.click(screen.getByRole('tab', { name: t('recurringOverview.tabInstallments') }))
    expect(await screen.findByTestId('installments')).toHaveTextContent('mine')
    expect(api.recurring.debts).not.toHaveBeenCalled()
  })

  it('has only the overview when the recurring module is off', async () => {
    modules.recurring = false
    api.recurring.debts.mockResolvedValue(overview())
    renderWithProviders(<DebtsPage />, { route: '/dividas?tab=bills' })

    expect(await screen.findByTestId('debts-total')).toBeInTheDocument()
    expect(screen.queryByRole('tab')).not.toBeInTheDocument()
    expect(screen.queryByTestId('bills')).not.toBeInTheDocument()
  })

  it('reads the chosen part and shows both parts of a split purchase', async () => {
    const split = item({
      kind: 'installments', name: 'Notebook', account_id: 'card', balance: '600.00',
      mine_balance: '600.00', others_balance: '600.00', others: ['Shay'],
      remaining_installments: 4, total_installments: 6, interest_rate: '0',
    })
    api.recurring.debts.mockResolvedValue(overview({ without_interest: [split] }))
    renderWithProviders(<DebtsPage />)

    await screen.findByTestId('debts-without-interest')
    expect(api.recurring.debts).toHaveBeenLastCalledWith('all')
    expect(screen.queryByTestId('debts-scope-note')).not.toBeInTheDocument()
    expect(screen.getByText(/Shay/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: t('reports.scope.others') }))
    await screen.findByTestId('debts-scope-note')
    expect(api.recurring.debts).toHaveBeenLastCalledWith('others')
    expect(screen.getByTestId('debts-scope-note')).toHaveTextContent(t('debts.scopeOthersNote'))
  })

  it('shows the totals and the two blocks apart', async () => {
    api.recurring.debts.mockResolvedValue(overview())
    renderWithProviders(<DebtsPage />)

    expect(await screen.findByTestId('debts-total')).toHaveTextContent('$48,000.00')
    expect(screen.getByTestId('debts-monthly')).toHaveTextContent('$1,627.48')
    expect(screen.getByTestId('debts-income-share')).toHaveTextContent('19.9%')
    expect(screen.getByTestId('debts-grand-total')).toHaveTextContent('$49,800.00')

    const withInterest = screen.getByTestId('debts-with-interest')
    expect(within(withInterest).getByText('Car loan')).toBeInTheDocument()
    expect(within(withInterest).getByText(/1.29% a month/)).toBeInTheDocument()
    expect(within(withInterest).getByRole('progressbar')).toBeInTheDocument()

    const without = screen.getByTestId('debts-without-interest')
    expect(within(without).getByText('Informal loan')).toBeInTheDocument()
    expect(within(without).getByText(/Open since Dec 3, 2026/)).toBeInTheDocument()
    expect(within(without).getByText(/Due on Jan 10, 2027/)).toBeInTheDocument()
  })

  it('opens what makes up the monthly cost, by kind, in a panel', async () => {
    api.recurring.debts.mockResolvedValue(
      overview({
        summary: { ...overview().summary, monthly_cost: '3000.00' },
        monthly_cost_parts: [
          { group: 'loans', name: 'Car loan', account_id: 'acc-car', amount: '1347.58' },
          { group: 'contracts', name: 'Lot off-plan', account_id: null, amount: '1500.00' },
          { group: 'installments', name: 'Shoe store', account_id: 'acc-card', amount: '152.42' },
        ],
      }),
    )
    renderWithProviders(<DebtsPage />)
    await screen.findByTestId('debts-monthly')
    expect(screen.queryByTestId('debts-cost-panel')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'See what makes it up' }))

    const panel = await screen.findByTestId('debts-cost-panel')
    // The subtotal of the kind and the row itself.
    expect(within(within(panel).getByTestId('debts-cost-loans')).getAllByText('$1,347.58')).toHaveLength(2)
    expect(within(within(panel).getByTestId('debts-cost-contracts')).getByText('Lot off-plan')).toBeInTheDocument()
    expect(within(within(panel).getByTestId('debts-cost-installments')).getByText('Shoe store')).toBeInTheDocument()
    expect(within(panel).getByTestId('debts-cost-total')).toHaveTextContent('$3,000.00')
  })

  it('has no breakdown link when the response carries no parts', async () => {
    api.recurring.debts.mockResolvedValue(overview())
    renderWithProviders(<DebtsPage />)
    await screen.findByTestId('debts-monthly')

    expect(screen.queryByRole('button', { name: 'See what makes it up' })).not.toBeInTheDocument()
  })

  it('asks for the contract terms a loan is missing', async () => {
    api.recurring.debts.mockResolvedValue(
      overview({ with_interest: [item({ missing_terms: ['loan_interest_rate'] })], without_interest: [] }),
    )
    renderWithProviders(<DebtsPage />)

    const link = await screen.findByRole('link', { name: 'Fill in the terms' })
    expect(link).toHaveAttribute('href', '/accounts/acc-car')
  })

  it('says when there is nothing to pay', async () => {
    api.recurring.debts.mockResolvedValue(overview({ with_interest: [], without_interest: [] }))
    renderWithProviders(<DebtsPage />)

    expect(await screen.findByTestId('debts-empty')).toBeInTheDocument()
  })

  it('leaves the income share empty without income', async () => {
    const data = overview()
    data.summary = { ...data.summary, average_income: null, income_months: 0, income_share: null }
    api.recurring.debts.mockResolvedValue(data)
    renderWithProviders(<DebtsPage />)

    expect(await screen.findByTestId('debts-income-share')).toHaveTextContent('No income recorded')
  })
  it('lists the contracts being paid off apart and keeps the interest block to its own total', async () => {
    api.recurring.debts.mockResolvedValue(
      overview({
        summary: { ...overview().summary, total_debt: '73000.00', total_contracts: '25000.00', grand_total: '74800.00' },
        contracts: [
          item({
            kind: 'contract', name: 'Lot off-plan', account_id: null, loan_kind: null, balance: '25000.00',
            monthly_payment: '1500.00', payoff_date: '2027-12-10', progress: '0.1667', asset_id: 'a1', unscheduled: '7000.00',
          }),
          item({
            kind: 'contract', name: 'Open quota', account_id: null, loan_kind: null, balance: '0.00',
            monthly_payment: '600.00', open_ended: true, balance_unknown: true,
          }),
        ],
      }),
    )
    renderWithProviders(<DebtsPage />)
    const block = await screen.findByTestId('debts-contracts')
    expect(within(block).getByText('Contracts being paid off')).toBeInTheDocument()
    expect(within(block).getAllByText('$25,000.00')).toHaveLength(2)
    expect(within(block).getByText(/\$7,000\.00 of the contract with no installment scheduled/)).toBeInTheDocument()
    expect(within(block).getByText('Balance unknown')).toBeInTheDocument()
    expect(within(block).getByText(/No end date/)).toBeInTheDocument()
    expect(within(screen.getByTestId('debts-with-interest')).getByText('$48,000.00', { selector: 'span.text-lg' })).toBeInTheDocument()
  })

  it('orders the debts of a block by due date or by amount and goes back', async () => {
    api.recurring.debts.mockResolvedValue(overview({
      without_interest: [
        item({ kind: 'card_bill', name: 'Visa', account_id: 'acc-card', loan_kind: null, balance: '300.00', next_payment_date: '2027-01-20' }),
        item({ name: 'Dad', account_id: 'acc-dad', loan_kind: 'other', balance: '1500.00', interest_rate: '0', next_payment_date: '2027-02-05' }),
        item({ kind: 'card_bill', name: 'Master', account_id: 'acc-m', loan_kind: null, balance: '900.00', next_payment_date: '2027-01-10' }),
      ],
    }))
    renderWithProviders(<DebtsPage />)
    const names = () => within(screen.getByTestId('debts-without-interest')).getAllByRole('listitem').map((li) => li.textContent ?? '')
    await screen.findByTestId('debts-without-interest')
    expect(names()[0]).toContain('Visa')

    fireEvent.click(within(screen.getByTestId('debts-order')).getByText(t('common.orderDue')))
    expect(['Master', 'Visa', 'Dad'].map((n, i) => names()[i].startsWith(n))).toEqual([true, true, true])
    fireEvent.click(within(screen.getByTestId('debts-order')).getByText(t('common.orderValue')))
    expect(names()[0]).toContain('Dad')
    fireEvent.click(within(screen.getByTestId('debts-order')).getByText(t('common.orderValue')))
    expect(names()[0]).toContain('Visa')
  })
})
