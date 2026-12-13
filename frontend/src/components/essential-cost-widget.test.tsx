import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import { EssentialCostWidget } from '@/components/essential-cost-widget'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({ recurring: { incomeConsumption: vi.fn() } }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))

const summary = {
  essential: '3800.00', essential_average: '4000.00', essential_share: '0.6',
  cut_potential: '1200.00', cut_potential_average: '1100.00', cut_potential_share: '0.2',
  untyped: '100.00', untyped_share: '0.02', months: 6, liquid_balance: '30000.00', emergency_months: '7.5',
}

describe('EssentialCostWidget', () => {
  beforeEach(() => api.recurring.incomeConsumption.mockReset())

  it('shows the average essential cost and the months the accounts cover', async () => {
    api.recurring.incomeConsumption.mockResolvedValue({ currency: 'USD', spending_types: summary })
    renderWithProviders(<EssentialCostWidget />)

    expect(await screen.findByTestId('essential-cost-widget')).toHaveTextContent('$4,000.00')
    expect(screen.getByText(t('widgets.essentialCost.average', { n: 6 }))).toBeInTheDocument()
    expect(screen.getByTestId('essential-cost-emergency')).toHaveTextContent(t('incomeConsumption.types.emergency', { months: '7.5' }))
    expect(screen.queryByText(t('widgets.essentialCost.untyped'))).not.toBeInTheDocument()
  })

  it('asks to classify when there is no essential cost yet', async () => {
    api.recurring.incomeConsumption.mockResolvedValue({ currency: 'USD', spending_types: { ...summary, essential: '0', essential_average: null } })
    renderWithProviders(<EssentialCostWidget />)
    expect(await screen.findByText(t('widgets.essentialCost.empty'))).toBeInTheDocument()
  })
})
