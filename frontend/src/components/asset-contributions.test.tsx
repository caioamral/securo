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
    list: vi.fn(),
  },
  transactions: { list: vi.fn() },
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
