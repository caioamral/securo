import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { RuleDialog } from '@/components/rule-dialog'
import { assets as assetsApi, rules as rulesApi } from '@/lib/api'
import { renderWithProviders, t } from '@/test/utils'
import type { Asset, Rule } from '@/types'

vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences: { currency_display: 'BRL' } } }),
}))

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    rules: { ...actual.rules, list: vi.fn(), providerCategories: vi.fn() },
    assets: { ...actual.assets, list: vi.fn() },
  }
})

const makeAsset = (overrides: Partial<Asset> & Pick<Asset, 'id' | 'name'>): Asset => ({
  type: 'consortium',
  currency: 'BRL',
  valuation_method: 'contributions',
  source: 'manual',
  connection_id: null,
  transaction_count: 0,
  is_archived: false,
  ...overrides,
}) as unknown as Asset

const consortium = makeAsset({ id: 'cons', name: 'Consórcio Casa' })
const offPlan = makeAsset({ id: 'planta', name: 'Apartamento na planta', type: 'pre_construction' })
const stock = makeAsset({ id: 'stock', name: 'PETR4', type: 'investment', valuation_method: 'market_price' })
const synced = makeAsset({ id: 'synced', name: 'CDB do banco', type: 'investment', source: 'pluggy' })
const archived = makeAsset({ id: 'old', name: 'Consórcio antigo', is_archived: true })

const rule: Rule = {
  id: 'rule-1',
  user_id: 'user-1',
  name: 'Boleto do consórcio',
  conditions_op: 'and',
  conditions: [{ field: 'description', op: 'contains', value: 'CONSORCIO' }],
  actions: [{ op: 'link_asset', value: 'cons' }],
  priority: 0,
  is_active: true,
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(rulesApi.list).mockResolvedValue([])
  vi.mocked(rulesApi.providerCategories).mockResolvedValue([])
  vi.mocked(assetsApi.list).mockResolvedValue([consortium, offPlan, stock, synced, archived])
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

describe('RuleDialog "Link to asset" action (ADR 0090)', () => {
  it('offers only the assets a payment can be linked to', async () => {
    renderDialog()

    const select = await screen.findByRole('combobox', { name: t('rules.selectAsset') })
    await waitFor(() => expect(select).toHaveValue('cons'))
    const labels = Array.from((select as HTMLSelectElement).options).map((o) => o.textContent)
    expect(labels).toEqual([t('rules.selectAsset'), 'Consórcio Casa', 'Apartamento na planta'])
  })

  it('saves the asset chosen for the action', async () => {
    const { user, onSave } = renderDialog()

    const select = await screen.findByRole('combobox', { name: t('rules.selectAsset') })
    await screen.findByRole('option', { name: 'Apartamento na planta' })
    await user.selectOptions(select, 'planta')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    expect(onSave.mock.calls[0][0].actions).toEqual([{ op: 'link_asset', value: 'planta' }])
  })
})
