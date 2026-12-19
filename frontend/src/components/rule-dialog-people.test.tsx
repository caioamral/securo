import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { RuleDialog } from '@/components/rule-dialog'
import { rules as rulesApi } from '@/lib/api'
import { renderWithProviders, t } from '@/test/utils'
import type { Rule } from '@/types'

vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences: { currency_display: 'BRL' } } }),
}))

const people = vi.hoisted(() => ({ list: [] as { id: string; name: string }[] }))
vi.mock('@/hooks/use-people', () => ({
  usePeople: () => ({ people: people.list, isLoading: false }),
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
  name: 'Estética da Alexandrina',
  conditions_op: 'and',
  conditions: [{ field: 'description', op: 'contains', value: 'ALEXANDRINA' }],
  actions: [{ op: 'split_with_person', value: '' }],
  priority: 0,
  is_active: true,
}

beforeEach(() => {
  vi.clearAllMocks()
  people.list = [{ id: 'shay', name: 'Shay' }]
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

describe('RuleDialog person actions (ADR 0174)', () => {
  it('offers the person of the people group and says what the action does', async () => {
    renderDialog()

    const select = await screen.findByRole('combobox', { name: t('rules.selectPerson') })
    const labels = Array.from((select as HTMLSelectElement).options).map((o) => o.textContent)
    expect(labels).toEqual([t('rules.selectPerson'), 'Shay'])
    expect(screen.getByText(t('rules.splitWithPersonHint'))).toBeInTheDocument()
  })

  it('saves the person chosen for the action', async () => {
    const { user, onSave } = renderDialog()

    await user.selectOptions(await screen.findByRole('combobox', { name: t('rules.selectPerson') }), 'shay')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    expect(onSave.mock.calls[0][0].actions).toEqual([{ op: 'split_with_person', value: 'shay' }])
  })

  it('tells where to add a person when there is no one yet', async () => {
    people.list = []
    renderDialog()

    expect(await screen.findByText(t('rules.noPeopleYet'))).toBeInTheDocument()
  })
})
