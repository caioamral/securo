import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { AssetContributionsSection, TransactionAssetLink } from '@/components/asset-contributions'
import { formatCurrency } from '@/lib/format'
import { renderWithProviders, t } from '@/test/utils'
import type { Asset, AssetContributions, Transaction } from '@/types'

const api = vi.hoisted(() => ({
  assets: {
    contributions: vi.fn(),
    linkContributions: vi.fn(),
    unlinkContribution: vi.fn(),
    linkRecurring: vi.fn(),
    unlinkRecurring: vi.fn(),
    list: vi.fn(),
  },
  transactions: { list: vi.fn() },
  recurring: { list: vi.fn() },
}))
vi.mock('@/lib/api', () => api)

const consortium = {
  id: 'cons', name: 'Consórcio Casa', type: 'consortium', currency: 'BRL',
  valuation_method: 'contributions', source: 'manual', connection_id: null,
  transaction_count: 0, is_archived: false,
} as unknown as Asset

const summary: AssetContributions = {
  asset_id: 'cons',
  currency: 'BRL',
  opening_amount: 10000,
  paid_in: 3000,
  paid_back: 0,
  contributed_amount: 3000,
  total: 13000,
  items: [
    { transaction_id: 'tx2', date: '2026-11-10', description: 'PARCELA 12/80', account_id: 'acc', type: 'debit', amount: 1500, currency: 'BRL', asset_amount: 1500 },
    { transaction_id: 'tx1', date: '2026-10-10', description: 'PARCELA 11/80', account_id: 'acc', type: 'debit', amount: 1500, currency: 'BRL', asset_amount: 1500 },
  ],
}

const props = { locale: 'en-US', dateLocale: 'en-US', mask: (value: string) => value }
const brl = (value: number) => formatCurrency(value, 'BRL', 'en-US')

beforeEach(() => {
  vi.clearAllMocks()
})

describe('AssetContributionsSection', () => {
  it('lists the linked payments with what was paid before and in total', async () => {
    api.assets.contributions.mockResolvedValue(summary)
    renderWithProviders(<AssetContributionsSection asset={consortium} canWrite {...props} />)

    expect(await screen.findByText('PARCELA 12/80')).toBeInTheDocument()
    expect(screen.getByText('PARCELA 11/80')).toBeInTheDocument()
    expect(screen.getByText(brl(10000))).toBeInTheDocument()
    expect(screen.getByText(brl(3000))).toBeInTheDocument()
    expect(screen.getByText(brl(13000))).toBeInTheDocument()
  })

  it('unlinks a payment', async () => {
    api.assets.contributions.mockResolvedValue(summary)
    api.assets.unlinkContribution.mockResolvedValue({ ...summary, items: summary.items.slice(1) })
    const { user } = renderWithProviders(<AssetContributionsSection asset={consortium} canWrite {...props} />)

    const [first] = await screen.findAllByRole('button', { name: t('assets.contributions.unlink') })
    await user.click(first)
    await waitFor(() => expect(api.assets.unlinkContribution).toHaveBeenCalledWith('cons', 'tx2'))
  })

  it('links the transactions picked in the dialog', async () => {
    api.assets.contributions.mockResolvedValue({ ...summary, items: [] })
    api.transactions.list.mockResolvedValue({
      items: [
        { id: 'tx9', description: 'BOLETO CONSORCIO', date: '2026-12-01', amount: 1500, currency: 'BRL', type: 'debit' },
      ],
      total: 1, page: 1, limit: 50,
    })
    api.assets.linkContributions.mockResolvedValue(summary)
    const { user } = renderWithProviders(<AssetContributionsSection asset={consortium} canWrite {...props} />)

    expect(await screen.findByText(t('assets.contributions.empty'))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('assets.contributions.link') }))
    await user.click(await screen.findByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: t('assets.contributions.linkSelected', { n: 1 }) }))
    await waitFor(() => expect(api.assets.linkContributions).toHaveBeenCalledWith('cons', ['tx9']))
  })

  it('offers no changes to a viewer', async () => {
    api.assets.contributions.mockResolvedValue(summary)
    renderWithProviders(<AssetContributionsSection asset={consortium} canWrite={false} {...props} />)

    expect(await screen.findByText('PARCELA 12/80')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('assets.contributions.link') })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('assets.contributions.unlink') })).not.toBeInTheDocument()
  })
})

describe('Scheduled installments (ADR 0091)', () => {
  const withBills: AssetContributions = {
    ...summary,
    committed_amount: 80000,
    uncovered: 52000,
    remaining: 15000,
    open_ended: false,
    next_date: '2027-01-10',
    next_amount: 1500,
    last_date: '2027-10-10',
    recurring: [
      {
        recurring_id: 'rec1', description: 'PARCELA CONSORCIO', amount: 1500, currency: 'BRL',
        type: 'debit', frequency: 'monthly', next_date: '2027-01-10', end_date: '2027-10-10',
        last_date: '2027-10-10', remaining_count: 10, remaining: 15000, is_active: true,
      },
    ],
  }
  const date = (value: string) => new Date(value + 'T00:00:00').toLocaleDateString('en-US')
  const monthYear = (value: string) =>
    new Date(value + 'T00:00:00').toLocaleDateString('en-US', { month: '2-digit', year: 'numeric' })

  it('tells what was paid of the contract, what is left, the next and the last installment', async () => {
    api.assets.contributions.mockResolvedValue(withBills)
    renderWithProviders(<AssetContributionsSection asset={consortium} canWrite {...props} />)

    const line = await screen.findByTestId('asset-commitment-summary')
    expect(line).toHaveTextContent(t('assets.commitments.paidOf', { paid: brl(13000), committed: brl(80000) }))
    expect(line).toHaveTextContent(t('assets.commitments.left', { amount: brl(15000) }))
    expect(line).toHaveTextContent(t('assets.commitments.next', { amount: brl(1500), date: date('2027-01-10') }))
    expect(line).toHaveTextContent(t('assets.commitments.last', { date: monthYear('2027-10-10') }))
    expect(line).toHaveTextContent(t('assets.commitments.unscheduled', { amount: brl(52000) }))

    const [row] = screen.getAllByTestId('asset-recurring-row')
    expect(row).toHaveTextContent('PARCELA CONSORCIO')
    expect(row).toHaveTextContent(
      t('assets.commitments.billLeft', { n: 10, date: date('2027-01-10'), last: monthYear('2027-10-10') }),
    )
  })

  it('says a property worth what was paid is not worth its contract, and what is owed (ADR 0149)', async () => {
    api.assets.contributions.mockResolvedValue({ ...withBills, contract_owed: 67000, valued_by_payments: true })
    renderWithProviders(<AssetContributionsSection asset={consortium} canWrite {...props} />)

    const note = await screen.findByTestId('asset-contract-value-note')
    expect(note).toHaveTextContent(
      t('assets.commitments.valuedByPayments', { paid: brl(13000), owed: brl(67000), full: brl(80000) }),
    )
  })

  it('says a value entered by hand is counted as typed, with the balance of the contract not taken off', async () => {
    api.assets.contributions.mockResolvedValue({ ...withBills, contract_owed: 67000, valued_by_payments: false })
    renderWithProviders(<AssetContributionsSection asset={consortium} canWrite {...props} />)

    expect(await screen.findByTestId('asset-contract-value-note')).toHaveTextContent(
      t('assets.commitments.valuedAtValue', { owed: brl(67000) }),
    )
  })

  it('shows no note when nothing is owed', async () => {
    api.assets.contributions.mockResolvedValue({ ...withBills, contract_owed: null, valued_by_payments: true })
    renderWithProviders(<AssetContributionsSection asset={consortium} canWrite {...props} />)

    await screen.findByTestId('asset-commitment-summary')
    expect(screen.queryByTestId('asset-contract-value-note')).not.toBeInTheDocument()
  })

  it('says what is left is unknown when an installment has no end date', async () => {
    api.assets.contributions.mockResolvedValue({
      ...withBills, committed_amount: null, uncovered: null, open_ended: true, last_date: null,
      recurring: [{ ...withBills.recurring![0], end_date: null, last_date: null, remaining_count: null, remaining: null }],
    })
    renderWithProviders(<AssetContributionsSection asset={consortium} canWrite {...props} />)

    const line = await screen.findByTestId('asset-commitment-summary')
    expect(line).toHaveTextContent(t('assets.commitments.leftOpen'))
    expect(line).not.toHaveTextContent(t('assets.commitments.last', { date: monthYear('2027-10-10') }))
    expect(screen.getByTestId('asset-recurring-row')).toHaveTextContent(
      t('assets.commitments.billOpenEnded', { date: date('2027-01-10') }),
    )
  })

  it('links the active recurring transactions picked in the dialog', async () => {
    api.assets.contributions.mockResolvedValue(summary)
    api.recurring.list.mockResolvedValue([
      { id: 'rec1', description: 'PARCELA CONSORCIO', amount: 1500, currency: 'BRL', is_active: true, next_occurrence: '2027-01-10', end_date: '2027-10-10', asset_id: null },
      { id: 'rec2', description: 'NETFLIX', amount: 55, currency: 'BRL', is_active: false, next_occurrence: '2027-01-05', end_date: null, asset_id: null },
    ])
    api.assets.linkRecurring.mockResolvedValue(withBills)
    const { user } = renderWithProviders(<AssetContributionsSection asset={consortium} canWrite {...props} />)

    expect(await screen.findByText(t('assets.commitments.empty'))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('assets.commitments.link') }))
    expect(await screen.findByRole('checkbox')).toBeInTheDocument()
    // A stopped bill is not offered.
    expect(screen.queryByText('NETFLIX')).not.toBeInTheDocument()
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: t('assets.commitments.linkSelected', { n: 1 }) }))
    await waitFor(() => expect(api.assets.linkRecurring).toHaveBeenCalledWith('cons', ['rec1']))
  })

  it('unlinks a recurring transaction, and offers no changes to a viewer', async () => {
    api.assets.contributions.mockResolvedValue(withBills)
    api.assets.unlinkRecurring.mockResolvedValue(summary)
    const { user, unmount } = renderWithProviders(<AssetContributionsSection asset={consortium} canWrite {...props} />)

    await user.click(await screen.findByRole('button', { name: t('assets.commitments.unlink') }))
    await waitFor(() => expect(api.assets.unlinkRecurring).toHaveBeenCalledWith('cons', 'rec1'))
    unmount()

    renderWithProviders(<AssetContributionsSection asset={consortium} canWrite={false} {...props} />)
    expect(await screen.findByTestId('asset-recurring-row')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('assets.commitments.link') })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('assets.commitments.unlink') })).not.toBeInTheDocument()
  })
})

describe('TransactionAssetLink', () => {
  const transaction = { id: 'tx9', asset_id: null } as unknown as Transaction

  it('loads the assets only once asked, and links the transaction to one', async () => {
    api.assets.list.mockResolvedValue([
      consortium,
      { ...consortium, id: 'stock', name: 'PETR4', valuation_method: 'market_price' },
    ])
    api.assets.linkContributions.mockResolvedValue(summary)
    const { user } = renderWithProviders(<TransactionAssetLink transaction={transaction} />)

    expect(api.assets.list).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: t('assets.contributions.transactionLabel') }))
    const select = await screen.findByLabelText(t('assets.contributions.transactionLabel'))
    await screen.findByRole('option', { name: 'Consórcio Casa' })
    expect(screen.queryByRole('option', { name: 'PETR4' })).not.toBeInTheDocument()

    await user.selectOptions(select, 'cons')
    await waitFor(() => expect(api.assets.linkContributions).toHaveBeenCalledWith('cons', ['tx9']))
  })
})
