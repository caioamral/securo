import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import PeoplePage from '@/pages/people'
import { renderWithProviders, t } from '@/test/utils'

const mocks = vi.hoisted(() => ({
  update: vi.fn(),
  create: vi.fn(),
  balances: vi.fn(),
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
    balances: mocks.balances,
    members: { update: mocks.update },
    settlements: { create: mocks.create },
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
  mocks.create.mockResolvedValue({})
  mocks.balances.mockResolvedValue({ group_id: 'g1', self_member_id: 'me', default_currency: 'BRL', lines: [] })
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

  it('saves the card bill cutoff instead of a fixed day', async () => {
    renderWithProviders(<PeoplePage />)
    const selects = (await screen.findAllByRole('combobox')) as HTMLSelectElement[]
    await userEvent.selectOptions(selects[1], t('people.chargesByBill'))
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('g1', 'shay', { charges_by_card_bill: true }))
  })
})


describe('People page, one balance in the group currency', () => {
  const lines = [
    { member_id: 'avaaz', currency: 'BRL', amount: -11011.88, amount_in_default_currency: -11011.88 },
    { member_id: 'avaaz', currency: 'USD', amount: 699.2, amount_in_default_currency: 4038.79 },
    { member_id: 'avaaz', currency: 'CAD', amount: 180.7, amount_in_default_currency: 723.83 },
  ]

  it('shows a person with several currencies as one net amount and clears every line on Paguei', async () => {
    mocks.balances.mockResolvedValue({ group_id: 'g1', self_member_id: 'me', default_currency: 'BRL', lines })
    renderWithProviders(<PeoplePage />)

    // -11011.88 + 4038.79 + 723.83 = -6249.26, once, in BRL.
    // Once in the total on top and once on the person; never the three lines apart.
    expect((await screen.findAllByText(/6,249\.26/)).length).toBeGreaterThanOrEqual(1)
    expect(screen.queryByText(/11,011\.88/, { selector: 'span.text-lg' })).toBeNull()
    expect(screen.getAllByText(t('people.youOweThem'))).toHaveLength(1)

    await userEvent.click(screen.getByRole('button', { name: t('people.paid') }))
    await userEvent.click(screen.getByRole('button', { name: t('people.register') }))

    await waitFor(() => expect(mocks.create).toHaveBeenCalledTimes(3))
    const sent = mocks.create.mock.calls.map(([, body]) => [body.currency, body.amount, body.from_member_id, body.to_member_id])
    expect(sent).toEqual([
      ['BRL', 11011.88, 'me', 'avaaz'],
      ['USD', 699.2, 'avaaz', 'me'],
      ['CAD', 180.7, 'avaaz', 'me'],
    ])
  })
})
