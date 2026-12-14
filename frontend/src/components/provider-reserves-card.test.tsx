import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { ProviderReservesCard } from '@/components/provider-reserves-card'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({
  accounts: { setReservedCountsInNetWorth: vi.fn() },
}))
vi.mock('@/lib/api', () => api)

const ACCOUNT = {
  id: 'acc-1',
  name: 'Mercado Pago',
  display_name: null,
  is_closed: false,
  reserved_balances: [
    { id: 'r1', external_id: 'x1', name: 'Cofrinho Viagem', currency: 'BRL', amount: 1500, counts_in_net_worth: false },
    { id: 'r2', external_id: 'x2', name: 'Cofrinho Reserva', currency: 'BRL', amount: 2500, counts_in_net_worth: true },
  ],
} as never

const props = { locale: 'en-US', mask: (v: string) => v }

beforeEach(() => {
  vi.clearAllMocks()
  api.accounts.setReservedCountsInNetWorth.mockResolvedValue({ id: 'r1', counts_in_net_worth: true })
})

describe('ProviderReservesCard', () => {
  it('lists each reserve with its amount under its account', () => {
    renderWithProviders(<ProviderReservesCard accounts={[ACCOUNT]} canWrite={false} {...props} />)
    expect(screen.getByText('Mercado Pago')).toBeInTheDocument()
    expect(screen.getByText('Cofrinho Viagem')).toBeInTheDocument()
    expect(screen.getByText(/1,500\.00/)).toBeInTheDocument()
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  })

  it('renders nothing without reserves or for a closed account', () => {
    const closed = { ...(ACCOUNT as object), is_closed: true } as never
    const none = { ...(ACCOUNT as object), reserved_balances: [] } as never
    const { container } = renderWithProviders(
      <ProviderReservesCard accounts={[closed, none]} canWrite {...props} />,
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('switches a reserve into net worth', async () => {
    const { user } = renderWithProviders(<ProviderReservesCard accounts={[ACCOUNT]} canWrite {...props} />)
    const off = screen.getByRole('switch', { name: t('accounts.reservedCountsInNetWorth', { name: 'Cofrinho Viagem' }) })
    expect(off).not.toBeChecked()
    expect(
      screen.getByRole('switch', { name: t('accounts.reservedCountsInNetWorth', { name: 'Cofrinho Reserva' }) }),
    ).toBeChecked()
    await user.click(off)
    await waitFor(() =>
      expect(api.accounts.setReservedCountsInNetWorth).toHaveBeenCalledWith('acc-1', 'r1', true),
    )
  })
})
