/**
 * A category can show what comes in and what goes out apart (ADR 0107).
 *
 * Turning it on for a category that already has budgets asks which side those
 * budgets plan, and the answer goes with the change.
 */
import { createContext } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'

import CategoriesPage from '@/pages/categories'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({
  categories: { listIncludingHidden: vi.fn(), usage: vi.fn(), delete: vi.fn(), create: vi.fn(), update: vi.fn(), ruleUsage: vi.fn() },
  categoryGroups: { listIncludingHidden: vi.fn(), create: vi.fn(), update: vi.fn(), delete: vi.fn() },
}))

vi.mock('@/lib/api', () => ({ categories: api.categories, categoryGroups: api.categoryGroups }))
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { id: 'user-1' } }),
}))

vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ canWrite: true }),
  WorkspaceContext: createContext<{ canWrite: boolean } | undefined>({ canWrite: true }),
}))

const SHAY = {
  id: 'shay', user_id: 'user-1', name: 'Shay', icon: 'circle-help', color: '#123456', group_id: null,
  is_system: false, is_hidden: false, treat_as_transfer: false, is_ignored: false, separate_directions: false,
}

beforeEach(() => {
  vi.clearAllMocks()
  api.categories.listIncludingHidden.mockResolvedValue([SHAY])
  api.categoryGroups.listIncludingHidden.mockResolvedValue([])
  api.categories.update.mockResolvedValue({ ...SHAY, separate_directions: true })
})

function openEdit() {
  let row = screen.getByText('Shay').parentElement!
  while (!row.querySelector('button[title="Edit"]')) row = row.parentElement!
  fireEvent.click(row.querySelector('button[title="Edit"]')!)
}

describe('Separate directions on a category', () => {
  it('sends the side of the budgets already there when turned on', async () => {
    renderWithProviders(<CategoriesPage />)
    await screen.findByText('Shay')
    openEdit()

    expect(screen.queryByLabelText(t('categories.existingBudgetsSide'))).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('checkbox', { name: new RegExp(t('categories.separateDirections')) }))
    fireEvent.change(screen.getByLabelText(t('categories.existingBudgetsSide')), { target: { value: 'inflow' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(api.categories.update).toHaveBeenCalledWith(
        'shay',
        expect.objectContaining({ separate_directions: true, existing_budgets_direction: 'inflow' }),
      )
    })
  })

  it('does not ask again for a category that already has it', async () => {
    api.categories.listIncludingHidden.mockResolvedValue([{ ...SHAY, separate_directions: true }])
    renderWithProviders(<CategoriesPage />)
    expect(await screen.findByText(t('categories.separateDirectionsBadge'))).toBeInTheDocument()
    openEdit()

    expect(screen.getByRole('checkbox', { name: new RegExp(t('categories.separateDirections')) })).toBeChecked()
    expect(screen.queryByLabelText(t('categories.existingBudgetsSide'))).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.categories.update).toHaveBeenCalled())
    expect(api.categories.update.mock.calls[0][1]).not.toHaveProperty('existing_budgets_direction')
  })
})
