import { screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { PropertyEquitySummary } from '@/components/property-equity-summary'
import { formatCurrency } from '@/lib/format'
import { renderWithProviders, t } from '@/test/utils'
import type { Account, Asset } from '@/types'

// The amount-owed dialog's date field reads the signed-in user's timezone.
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => ({ user: null }) }))

const home = { id: 'home', type: 'real_estate', currency: 'EUR', current_value: 500000, current_value_primary: null } as Asset

function loan(id: string, name: string, balance: number, securedTo: string | null = 'home') {
  return {
    id, name, display_name: null, type: 'loan', secured_asset_id: securedTo,
    current_balance: balance, balance_primary: null, currency: 'EUR',
  } as unknown as Account
}

const props = { currency: 'EUR', locale: 'en-US', mask: (value: string) => value }

describe('PropertyEquitySummary', () => {
  it('lists the linked loans with the debt and the equity left', () => {
    renderWithProviders(
      <PropertyEquitySummary
        asset={home}
        loans={[loan('a', 'Part A', -200000), loan('b', 'Part B', -50000), loan('c', 'Elsewhere', -9000, 'other')]}
        {...props}
      />,
    )

    expect(screen.getByText('Part A')).toBeInTheDocument()
    expect(screen.getByText('Part B')).toBeInTheDocument()
    expect(screen.queryByText('Elsewhere')).not.toBeInTheDocument()
    expect(screen.getByText(t('assets.propertyEquity', {
      value: formatCurrency(500000, 'EUR', 'en-US'),
      debt: formatCurrency(250000, 'EUR', 'en-US'),
      equity: formatCurrency(250000, 'EUR', 'en-US'),
    }))).toBeInTheDocument()
  })

  it('shows nothing for a property without a linked loan', () => {
    const { container } = renderWithProviders(
      <PropertyEquitySummary asset={home} loans={[loan('c', 'Elsewhere', -9000, 'other')]} {...props} />,
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('still lists the linked loans when the property has no FX rate', () => {
    const abroad = { ...home, currency: 'GBP' } as Asset
    renderWithProviders(
      <PropertyEquitySummary asset={abroad} loans={[loan('a', 'Part A', -200000)]} {...props} />,
    )

    expect(screen.getByText('Part A')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Part A' })).toHaveAttribute('href', '/accounts/a')
    expect(screen.queryByText(/equity/i)).not.toBeInTheDocument()
  })
})

describe('PropertyEquitySummary, entering the amount owed', () => {
  it('offers to enter the amount owed for a property without a loan', async () => {
    const { user } = renderWithProviders(
      <PropertyEquitySummary asset={home} loans={[]} canWrite {...props} />,
    )

    expect(screen.getByText(t('assets.loanBalance.none'))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('assets.loanBalance.enter') }))
    expect(await screen.findByLabelText(t('assets.loanBalance.amount'))).toBeInTheDocument()
    expect(screen.getByLabelText(t('assets.loanBalance.name'))).toHaveValue(
      t('assets.loanBalance.defaultName', { name: home.name }),
    )
  })

  it('offers to update what a manual loan still owes', () => {
    renderWithProviders(
      <PropertyEquitySummary asset={home} loans={[loan('a', 'Part A', -200000)]} canWrite {...props} />,
    )

    expect(screen.getByRole('button', { name: t('assets.loanBalance.update') })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('assets.loanBalance.enter') })).not.toBeInTheDocument()
  })
})
