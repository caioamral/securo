import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithProviders } from '@/test/utils'
import type { AllocationTargets } from '@/types'

const api = vi.hoisted(() => ({ assets: { analysisTargets: vi.fn(), setAnalysisTargets: vi.fn() } }))
const workspace = vi.hoisted(() => ({ canWrite: true }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v, privacyMode: false }) }))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => workspace }))

import { AllocationTargetsCard } from './allocation-targets'

const empty: AllocationTargets = { currency: 'BRL', total: '10000.00', tolerance_pp: 5, targets: [], rows: [], out_of_plan_count: 0 }
const planned: AllocationTargets = {
  ...empty,
  targets: [
    { asset_class: 'rf_pos', target_pct: '40.00' },
    { asset_class: 'stocks_br', target_pct: '60.00' },
  ],
  rows: [
    { asset_class: 'rf_pos', value: '9000.00', current_pct: 90, target_pct: '40.00', deviation_pp: 50, deviation_value: '5000.00', out_of_plan: true },
    { asset_class: 'stocks_br', value: '1000.00', current_pct: 10, target_pct: '60.00', deviation_pp: -50, deviation_value: '-5000.00', out_of_plan: true },
  ],
  out_of_plan_count: 2,
}

describe('AllocationTargetsCard', () => {
  it('lists each class against its target', async () => {
    api.assets.analysisTargets.mockResolvedValue(planned)
    renderWithProviders(<AllocationTargetsCard />)
    expect(await screen.findByText('Classes out of plan: 2')).toBeInTheDocument()
    const rows = within(screen.getByRole('table')).getAllByRole('row')
    expect(rows).toHaveLength(3)
    expect(within(rows[1]).getByText('+50.0 p.p.')).toBeInTheDocument()
    expect(within(rows[1]).getByText('Out of plan')).toBeInTheDocument()
    expect(within(rows[2]).getByText('-50.0 p.p.')).toBeInTheDocument()
  })

  it('saves targets only when they add up to 100', async () => {
    api.assets.analysisTargets.mockResolvedValue(empty)
    api.assets.setAnalysisTargets.mockResolvedValue(planned)
    renderWithProviders(<AllocationTargetsCard />)
    fireEvent.click(await screen.findByRole('button', { name: 'Set targets' }))

    const inputs = screen.getAllByRole('textbox')
    fireEvent.change(inputs[0], { target: { value: '40' } })
    const save = screen.getByRole('button', { name: 'Save' })
    expect(save).toBeDisabled()
    expect(screen.getByText('Total: 40% (must be 100%)')).toBeInTheDocument()

    fireEvent.change(inputs[3], { target: { value: '60' } })
    expect(save).toBeEnabled()
    fireEvent.click(save)
    await waitFor(() =>
      expect(api.assets.setAnalysisTargets).toHaveBeenCalledWith([
        { asset_class: 'rf_pos', target_pct: 40 },
        { asset_class: 'stocks_br', target_pct: 60 },
      ]),
    )
    expect(await screen.findByText('Classes out of plan: 2')).toBeInTheDocument()
  })

  it('offers no editing to a viewer', async () => {
    workspace.canWrite = false
    api.assets.analysisTargets.mockResolvedValue(empty)
    renderWithProviders(<AllocationTargetsCard />)
    expect(await screen.findByText(/Set the share of the portfolio/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Set targets' })).not.toBeInTheDocument()
    workspace.canWrite = true
  })
})
