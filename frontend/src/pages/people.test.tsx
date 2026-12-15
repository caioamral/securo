import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import PeoplePage from '@/pages/people'
import { renderWithProviders, t } from '@/test/utils'

const mocks = vi.hoisted(() => ({
  update: vi.fn(),
  group: {
    id: 'g1', name: 'People', notes: 'securo:people', default_currency: 'BRL',
    members: [
      { id: 'me', name: 'Me', is_self: true, group_id: 'g1', created_at: '', linked_user_id: null, email: null },
      { id: 'shay', name: 'Shay', is_self: false, group_id: 'g1', created_at: '', linked_user_id: null, email: null, pays_on_day: 5 },
      { id: 'avaaz', name: 'Avaaz', is_self: false, group_id: 'g1', created_at: '', linked_user_id: null, email: null, pays_on_day: null },
    ],
  },
}))

vi.mock('@/lib/api', () => ({
  groups: {
    list: vi.fn().mockResolvedValue([mocks.group]),
    balances: vi.fn().mockResolvedValue({ group_id: 'g1', self_member_id: 'me', default_currency: 'BRL', lines: [] }),
    members: { update: mocks.update },
  },
}))
vi.mock('@/hooks/use-people', async () => {
  const people = mocks.group.members.filter((m) => !m.is_self)
  return {
    usePeople: () => ({ group: mocks.group, isLoading: false, selfMember: mocks.group.members[0], people, ensureGroup: vi.fn(), addPerson: { mutateAsync: vi.fn(), isPending: false } }),
    usePeopleGroup: () => ({ group: mocks.group, isLoading: false }),
  }
})
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => ({ canWrite: true }), useHasModule: () => () => true }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/components/split-tabs', () => ({ SplitTabs: () => null }))

beforeEach(() => {
  vi.clearAllMocks()
  mocks.update.mockResolvedValue({})
})

describe('People page, the day a person pays', () => {
  it('shows each person day and saves a new one or none', async () => {
    renderWithProviders(<PeoplePage />)
    const selects = (await screen.findAllByRole('combobox')) as HTMLSelectElement[]
    expect(selects.map((s) => s.value)).toEqual(['5', '', ''])

    await userEvent.selectOptions(selects[0], '')
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('g1', 'shay', { pays_on_day: null }))
    await userEvent.selectOptions(selects[2], '12')
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('g1', 'avaaz', { pays_on_day: 12 }))
    expect(t('people.paysOnDayNone')).toBeTruthy()
  })

  it('offers the cutoff day only for a person with a pay day, and saves it', async () => {
    renderWithProviders(<PeoplePage />)
    const selects = (await screen.findAllByRole('combobox')) as HTMLSelectElement[]
    // Shay (day 5) has two selects, Avaaz (no day) one.
    expect(selects).toHaveLength(3)
    await userEvent.selectOptions(selects[1], '30')
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('g1', 'shay', { charges_until_day: 30 }))
  })
})
