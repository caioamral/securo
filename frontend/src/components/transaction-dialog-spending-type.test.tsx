import { screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { TransactionDialog } from '@/components/transaction-dialog'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { currencies, payees, settings } from '@/lib/api'
import { renderWithProviders, t } from '@/test/utils'
import type { Category, Transaction } from '@/types'

vi.mock('@/contexts/auth-context', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/contexts/auth-context')>()),
  useAuth: () => ({ user: null }),
}))
vi.mock('@/hooks/use-display-locale', () => ({
  useDateLocale: () => 'en-US',
  useDisplayLocale: () => 'en-US',
}))

afterEach(() => vi.restoreAllMocks())

const housing = {
  id: 'cat-housing',
  name: 'Housing',
  icon: 'home',
  color: '#000',
  is_system: false,
  treat_as_transfer: false,
  is_ignored: false,
  spending_type: 'fixed',
} as unknown as Category

function tx(extra: Partial<Transaction> = {}): Transaction {
  return {
    id: 'tx-1',
    account_id: 'acct-1',
    category_id: housing.id,
    description: 'Plumber',
    amount: '300.00',
    currency: 'USD',
    date: '2026-11-10',
    type: 'debit',
    source: 'manual',
    status: 'posted',
    notes: null,
    is_ignored: false,
    reporting_date_override: null,
    spending_type_override: null,
    splits: [],
    ...extra,
  } as unknown as Transaction
}

function renderDialog(transaction: Transaction) {
  vi.spyOn(currencies, 'list').mockResolvedValue([])
  vi.spyOn(payees, 'list').mockResolvedValue([])
  vi.spyOn(settings, 'attachments').mockResolvedValue({
    allowed_extensions: ['pdf'],
    max_file_size_mb: 10,
    max_attachments_per_transaction: 10,
  })
  const onSave = vi.fn()
  const rendered = renderWithProviders(
    <WorkspaceContext.Provider
      value={{ canWrite: true } as unknown as React.ContextType<typeof WorkspaceContext>}
    >
      <TransactionDialog
        open
        onClose={vi.fn()}
        transaction={transaction}
        categories={[housing]}
        categoryGroups={[]}
        accounts={[{ id: 'acct-1', name: 'Checking', currency: 'USD' }]}
        onSave={onSave}
        loading={false}
        error={null}
      />
    </WorkspaceContext.Provider>,
  )
  return { ...rendered, onSave }
}

describe('TransactionDialog spending type (ADR 0124)', () => {
  it("shows the category's type and saves an own one", async () => {
    const { user, onSave } = renderDialog(tx())
    const dialog = await screen.findByRole('dialog')
    const select = within(dialog).getByTestId('transaction-spending-type') as HTMLSelectElement
    expect(select.value).toBe('')
    expect(within(select).getByRole('option', { name: t('spendingType.fromCategory', { type: t('spendingType.fixed') }) })).toBeInTheDocument()

    await user.selectOptions(select, 'reducible')
    await user.click(within(dialog).getByRole('button', { name: t('common.save') }))

    expect(onSave).toHaveBeenCalledTimes(1)
    expect(onSave.mock.calls[0][0].spending_type_override).toBe('reducible')
  })

  it("goes back to the category's type with null, and sends nothing when unchanged", async () => {
    const { user, onSave } = renderDialog(tx({ spending_type_override: 'cuttable' }))
    const dialog = await screen.findByRole('dialog')
    const select = within(dialog).getByTestId('transaction-spending-type') as HTMLSelectElement
    expect(select.value).toBe('cuttable')

    await user.click(within(dialog).getByRole('button', { name: t('common.save') }))
    expect(onSave.mock.calls[0][0]).not.toHaveProperty('spending_type_override')

    await user.selectOptions(select, '')
    await user.click(within(dialog).getByRole('button', { name: t('common.save') }))
    expect(onSave.mock.calls[1][0].spending_type_override).toBeNull()
  })

  it('is hidden on money in', async () => {
    renderDialog(tx({ type: 'credit' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByTestId('transaction-spending-type')).toBeNull()
  })
})
