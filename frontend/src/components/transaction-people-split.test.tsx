import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { TransactionPeopleSplit } from '@/components/transaction-people-split'
import { renderWithProviders } from '@/test/utils'

const api = vi.hoisted(() => ({
  groups: { balances: vi.fn() },
}))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))

const GROUP = {
  id: 'g1',
  default_currency: 'BRL',
  members: [
    { id: 'me', name: 'Me', is_self: true },
    { id: 'shay', name: 'Shay', is_self: false },
    { id: 'ana', name: 'Ana', is_self: false },
  ],
}
vi.mock('@/hooks/use-people', () => ({
  usePeople: () => ({
    group: GROUP,
    isLoading: false,
    selfMember: GROUP.members[0],
    people: GROUP.members.slice(1),
    ensureGroup: vi.fn(),
    addPerson: { mutateAsync: vi.fn(), isPending: false },
  }),
}))

beforeEach(() => {
  api.groups.balances.mockResolvedValue({
    group_id: 'g1',
    self_member_id: 'me',
    default_currency: 'BRL',
    lines: [{ member_id: 'shay', currency: 'BRL', amount: 800, amount_in_default_currency: 800 }],
  })
})

describe('quick split limits', () => {
  it('gives the second person only what is left and blocks adding a third', async () => {
    const { user } = renderWithProviders(
      <TransactionPeopleSplit isDebit amount={100} currency="BRL" value={null} onChange={vi.fn()} />,
    )
    await user.click(await screen.findByRole('button', { name: /pick or add a person/i }))
    await user.click(screen.getByRole('button', { name: 'Shay' }))
    await user.click(screen.getByRole('button', { name: /add another person/i }))
    await user.click(screen.getByRole('button', { name: 'Ana' }))
    // 50% + 50% = everything is handed out.
    expect(screen.getByRole('button', { name: /add another person/i })).toBeDisabled()
    // Neither row can take all of it any more.
    for (const b of screen.getAllByRole('button', { name: /^100% /i })) expect(b).toBeDisabled()
  })
})

describe('received from a person', () => {
  it('records the Pix as a payback from the person and shows the balance', async () => {
    const onSettle = vi.fn()
    const { user } = renderWithProviders(
      <TransactionPeopleSplit
        isDebit={false}
        amount={800}
        currency="BRL"
        value={null}
        onChange={vi.fn()}
        onSettle={onSettle}
      />,
    )
    await user.click(await screen.findByRole('button', { name: 'Shay' }))
    await waitFor(() =>
      expect(onSettle).toHaveBeenLastCalledWith({
        group_id: 'g1',
        to_member_id: 'me',
        payers: [{ member_id: 'shay', amount: 800 }],
      }),
    )
    expect(await screen.findByText(/Shay's balance/)).toHaveTextContent('R$800.00')
    expect(screen.getByText(/Shay's balance/)).toHaveTextContent('R$0.00')
  })

  it('refuses more than the Pix', async () => {
    const onSettle = vi.fn()
    const onValidityChange = vi.fn()
    const { user } = renderWithProviders(
      <TransactionPeopleSplit
        isDebit={false}
        amount={800}
        currency="BRL"
        value={null}
        onChange={vi.fn()}
        onSettle={onSettle}
        onValidityChange={onValidityChange}
      />,
    )
    await user.click(await screen.findByRole('button', { name: 'Shay' }))
    const input = screen.getByLabelText(/amount \(follows the pix\)/i)
    await user.clear(input)
    await user.type(input, '900')
    expect(await screen.findByText(/more than the amount received/i)).toBeInTheDocument()
    expect(onValidityChange).toHaveBeenLastCalledWith(false)
    expect(onSettle).toHaveBeenLastCalledWith(null)
  })
})
