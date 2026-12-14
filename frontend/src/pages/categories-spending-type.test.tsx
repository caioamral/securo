/**
 * A category's spending type (ADR 0119): picked in the category dialog, shown
 * as a badge, and not offered for a category whose money is not consumption.
 */
import { createContext } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import CategoriesPage from '@/pages/categories'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({
  categories: { listIncludingHidden: vi.fn(), usage: vi.fn(), delete: vi.fn(), create: vi.fn(), update: vi.fn(), ruleUsage: vi.fn() },
  categoryGroups: { listIncludingHidden: vi.fn(), create: vi.fn(), update: vi.fn(), delete: vi.fn() },
}))

vi.mock('@/lib/api', () => ({ categories: api.categories, categoryGroups: api.categoryGroups }))
vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ canWrite: true }),
  WorkspaceContext: createContext<{ canWrite: boolean } | undefined>({ canWrite: true }),
}))

const BASE = {
  user_id: 'user-1', icon: 'circle-help', color: '#123456', group_id: null,
  is_system: false, is_hidden: false, treat_as_transfer: false, is_ignored: false, separate_directions: false,
}
const RENT = { ...BASE, id: 'rent', name: 'Aluguel', spending_type: 'fixed' }
const DELIVERY = { ...BASE, id: 'delivery', name: 'Delivery', spending_type: null }
const SAVINGS = { ...BASE, id: 'savings', name: 'Caixinha', treat_as_transfer: true, spending_type: null }

beforeEach(() => {
  vi.clearAllMocks()
  api.categories.listIncludingHidden.mockResolvedValue([RENT, DELIVERY, SAVINGS])
  api.categoryGroups.listIncludingHidden.mockResolvedValue([])
  api.categories.update.mockImplementation(async (id: string, data: object) => ({ ...BASE, id, ...data }))
})

function openEdit(name: string) {
  let row = screen.getByText(name).parentElement!
  while (!row.querySelector('button[title="Edit"]')) row = row.parentElement!
  fireEvent.click(row.querySelector('button[title="Edit"]')!)
}

describe('Spending type on a category', () => {
  it('shows the type as a badge', async () => {
    renderWithProviders(<CategoriesPage />)
    await screen.findByText('Aluguel')
    expect(screen.getAllByText(t('spendingType.fixed')).length).toBeGreaterThan(0)
  })

  it('sends the type picked in the dialog', async () => {
    renderWithProviders(<CategoriesPage />)
    await screen.findByText('Delivery')
    openEdit('Delivery')

    const segments = screen.getByRole('group', { name: t('spendingType.label') })
    expect(within(segments).getByRole('button', { name: t('spendingType.none') })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(within(segments).getByRole('button', { name: t('spendingType.reducible') }))
    expect(screen.getByText(new RegExp(t('spendingType.reducibleHint').slice(0, 20)))).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(api.categories.update).toHaveBeenCalledWith('delivery', expect.objectContaining({ spending_type: 'reducible' }))
    })
  })

  it('clears the type with "not set"', async () => {
    renderWithProviders(<CategoriesPage />)
    await screen.findByText('Aluguel')
    openEdit('Aluguel')
    const segments = screen.getByRole('group', { name: t('spendingType.label') })
    fireEvent.click(within(segments).getByRole('button', { name: t('spendingType.none') }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => {
      expect(api.categories.update).toHaveBeenCalledWith('rent', expect.objectContaining({ spending_type: null }))
    })
  })

  it('is not offered for a transfer-like category', async () => {
    renderWithProviders(<CategoriesPage />)
    await screen.findByText('Caixinha')
    openEdit('Caixinha')
    expect(screen.queryByRole('group', { name: t('spendingType.label') })).not.toBeInTheDocument()
  })

  it('classifies from the quick screen, one click at a time', async () => {
    renderWithProviders(<CategoriesPage />)
    await screen.findByText('Delivery')
    fireEvent.click(screen.getByRole('button', { name: t('spendingType.classifyButton') }))

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByText('Caixinha')).not.toBeInTheDocument()
    expect(within(dialog).getByText(t('spendingType.unclassifiedCount', { count: 1 }))).toBeInTheDocument()

    const row = within(dialog).getByRole('group', { name: t('spendingType.forCategory', { name: 'Delivery' }) })
    fireEvent.click(within(row).getByRole('button', { name: t('spendingType.cuttable') }))

    await waitFor(() => {
      expect(api.categories.update).toHaveBeenCalledWith('delivery', { spending_type: 'cuttable' })
    })
    expect(within(row).getByRole('button', { name: t('spendingType.cuttable') })).toHaveAttribute('aria-pressed', 'true')
    expect(within(dialog).getByText(t('spendingType.allClassified'))).toBeInTheDocument()
  })

  it('opens the quick screen from the report link', async () => {
    renderWithProviders(<CategoriesPage />, { route: '/categories?classify=1' })
    expect(await screen.findByRole('dialog')).toHaveTextContent(t('spendingType.classifyTitle'))
  })
})

describe('Counts as saved', () => {
  it('is offered only with treat as transfer and is sent', async () => {
    renderWithProviders(<CategoriesPage />)
    await screen.findByText('Delivery')
    openEdit('Delivery')
    expect(screen.queryByText(t('categories.countsAsSaved'))).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    openEdit('Caixinha')
    fireEvent.click(await screen.findByRole('checkbox', { name: new RegExp(t('categories.countsAsSaved')) }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => {
      expect(api.categories.update).toHaveBeenCalledWith('savings', expect.objectContaining({ counts_as_saved: true, treat_as_transfer: true }))
    })
  })
})

describe('Someone else\'s money on a category', () => {
  const SHAY = { ...BASE, id: 'shay', name: 'Shay', spending_type: null, third_party: true }

  it('shows a badge and takes no spending type', async () => {
    api.categories.listIncludingHidden.mockResolvedValue([SHAY, RENT])
    renderWithProviders(<CategoriesPage />)
    await screen.findByText('Shay')
    expect(screen.getAllByText(t('categories.thirdParty')).length).toBeGreaterThan(0)
    openEdit('Shay')
    expect(screen.queryByRole('group', { name: t('spendingType.label') })).not.toBeInTheDocument()
  })

  it('sends third_party from the dialog and hides it for transfers', async () => {
    renderWithProviders(<CategoriesPage />)
    await screen.findByText('Delivery')
    openEdit('Delivery')
    fireEvent.click(screen.getByLabelText(new RegExp(t('categories.thirdParty'))))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.categories.update).toHaveBeenCalled())
    expect(api.categories.update.mock.calls[0][1]).toMatchObject({ third_party: true, treat_as_transfer: false })
  })
})
