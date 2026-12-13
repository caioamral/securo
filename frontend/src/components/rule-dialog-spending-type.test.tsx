import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { RuleDialog } from '@/components/rule-dialog'
import { rules as rulesApi } from '@/lib/api'
import { renderWithProviders, t } from '@/test/utils'
import type { Rule } from '@/types'

vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences: { currency_display: 'BRL' } } }),
}))

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    rules: { ...actual.rules, list: vi.fn(), providerCategories: vi.fn() },
  }
})

const rule: Rule = {
  id: 'rule-1',
  user_id: 'user-1',
  name: 'Conserto na moradia',
  conditions_op: 'and',
  conditions: [{ field: 'description', op: 'contains', value: 'CONSERTO' }],
  actions: [{ op: 'set_spending_type', value: 'reducible' }],
  priority: 0,
  is_active: true,
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(rulesApi.list).mockResolvedValue([])
  vi.mocked(rulesApi.providerCategories).mockResolvedValue([])
})

function renderDialog(onSave = vi.fn()) {
  return {
    onSave,
    ...renderWithProviders(
      <RuleDialog
        open
        onClose={vi.fn()}
        rule={rule}
        categories={[]}
        categoryGroups={[]}
        accounts={[]}
        payees={[]}
        onSave={onSave}
        loading={false}
      />,
    ),
  }
}

describe('RuleDialog "Set spending type" action (ADR 0129)', () => {
  it('offers the four types and says a type chosen by hand stays', async () => {
    renderDialog()

    const select = await screen.findByRole('combobox', { name: t('rules.selectSpendingType') })
    expect(select).toHaveValue('reducible')
    const labels = Array.from((select as HTMLSelectElement).options).map((o) => o.textContent)
    expect(labels).toEqual([
      t('rules.selectSpendingType'),
      t('spendingType.fixed'),
      t('spendingType.essentialVariable'),
      t('spendingType.reducible'),
      t('spendingType.cuttable'),
    ])
    expect(screen.getByText(t('rules.setSpendingTypeHint'))).toBeInTheDocument()
  })

  it('saves the type chosen for the action', async () => {
    const { user, onSave } = renderDialog()

    const select = await screen.findByRole('combobox', { name: t('rules.selectSpendingType') })
    await user.selectOptions(select, 'cuttable')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    expect(onSave.mock.calls[0][0].actions).toEqual([{ op: 'set_spending_type', value: 'cuttable' }])
  })
})
