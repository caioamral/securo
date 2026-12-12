import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'

import OnboardingTrailPage from '@/pages/onboarding-trail'
import { renderWithProviders } from '@/test/utils'
import type { GettingStartedProgress, TrailBudget, TrailUncategorized } from '@/types'

const api = vi.hoisted(() => ({
  dashboard: { gettingStarted: vi.fn() },
  onboarding: { trailUncategorized: vi.fn(), trailBudget: vi.fn(), trailMark: vi.fn() },
  categories: { list: vi.fn() },
  categoryGroups: { list: vi.fn() },
  rules: { create: vi.fn() },
  budgets: { createBatch: vi.fn() },
  recurring: { cardDetected: vi.fn(), list: vi.fn(), incomeConsumption: vi.fn() },
  assets: { list: vi.fn(), create: vi.fn() },
  accounts: { list: vi.fn() },
  transactions: { list: vi.fn() },
  reports: { netWorth: vi.fn() },
}))
vi.mock('@/lib/api', () => api)

const ws = vi.hoisted(() => ({ canWrite: true, hasModule: () => true }))
vi.mock('@/contexts/workspace-context', async () => {
  const { createContext } = await import('react')
  return { useWorkspace: () => ws, WorkspaceContext: createContext(null) }
})
const session = vi.hoisted(() => ({ demo: false }))
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { is_demo: session.demo, preferences: { currency_display: 'BRL', language: 'en' } } }),
}))

const PROGRESS: GettingStartedProgress = {
  accounts: true,
  transactions: true,
  bank_connection: false,
  budget: false,
  goal: false,
  shared: false,
  assets: false,
  rules_reviewed: false,
  insight_seen: false,
  trail_dismissed: false,
}

const UNCATEGORIZED: TrailUncategorized = {
  total: 412,
  categorized: 321,
  active_rules: 56,
  top_categories: [{ category_id: 'c-1', name: 'Groceries', count: 64 }],
  groups: [
    { label: 'LOJAS CEM', pattern: '^LOJAS.*CEM', sample: 'LOJAS CEM 03/06', count: 6, total: '-1314.90', suggested_category_id: 'c-1' },
  ],
}

const BUDGET: TrailBudget = {
  month: '2026-12-01',
  months_analyzed: 3,
  average_income: '14200',
  lines: [
    {
      category_id: 'c-1', name: 'Groceries', icon: 'shopping-cart', color: '#10B981', suggested: '1420',
      card_share: '0.70', accounts_amount: '426', card_amount: '994', flexible: true, existing_budget: false,
    },
    {
      category_id: 'c-2', name: 'Housing', icon: 'house', color: '#8B5CF6', suggested: '3200',
      card_share: '0', accounts_amount: '3200', card_amount: '0', flexible: false, existing_budget: false,
    },
  ],
}

function renderAt(step: string) {
  return renderWithProviders(<OnboardingTrailPage />, { route: `/comecar/${step}`, path: '/comecar/:step?' })
}

beforeEach(() => {
  vi.clearAllMocks()
  ws.canWrite = true
  session.demo = false
  localStorage.clear()
  api.dashboard.gettingStarted.mockResolvedValue(PROGRESS)
  api.onboarding.trailUncategorized.mockResolvedValue(UNCATEGORIZED)
  api.onboarding.trailBudget.mockResolvedValue(BUDGET)
  api.onboarding.trailMark.mockResolvedValue({ marks: {} })
  api.categories.list.mockResolvedValue([{ id: 'c-1', name: 'Groceries', icon: 'shopping-cart', color: '#10B981', group_id: null }])
  api.categoryGroups.list.mockResolvedValue([])
  api.rules.create.mockResolvedValue({ id: 'r-1', applied_count: 6 })
  api.budgets.createBatch.mockResolvedValue([])
  api.recurring.cardDetected.mockResolvedValue({
    workspace_id: 'w', currency: 'BRL', active_subscriptions_monthly: '59.90', active_subscriptions_annual: '718.80',
    habits_annual: '0', installment_rows_left_out: 0, unconverted_currencies: [],
    items: [{
      key: 'netflix', brand: 'Netflix', kind: 'subscription', is_active: true, monthly_cost: '59.90', annual_cost: '718.80',
      last_amount: '59.90', previous_amount: '55.90', merchant_names: [], account_id: 'a', occurrence_count: 6,
      months_with_charges: 6, first_seen_date: '2026-06-01', last_seen_date: '2026-12-01', amount_varies: false, currency: 'BRL',
    }],
  })
  api.recurring.list.mockResolvedValue([])
  api.recurring.incomeConsumption.mockResolvedValue({ savings: { rate: null, average_6: '0.16', months_6: 6, average_12: null, months_12: 0 } })
  api.assets.list.mockResolvedValue([])
  api.accounts.list.mockResolvedValue([{ id: 'a1' }, { id: 'a2' }, { id: 'a3' }])
  api.transactions.list.mockResolvedValue({ items: [], total: 187, page: 1, limit: 1 })
  api.reports.netWorth.mockResolvedValue({ summary: { primary_value: 240000 }, composition: [] })
})

describe('OnboardingTrailPage', () => {
  it('shows how much the rules categorized and turns a group into a rule', async () => {
    renderAt('rules')

    expect(await screen.findByText(/78%/)).toBeInTheDocument()
    expect(screen.getByText('Active rules: 56')).toBeInTheDocument()
    expect(screen.getByText('LOJAS CEM')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Accept' }))
    await waitFor(() => expect(api.rules.create).toHaveBeenCalled())
    const rule = api.rules.create.mock.calls[0][0]
    expect(rule.conditions).toEqual([{ field: 'description', op: 'regex', value: '^LOJAS.*CEM' }])
    expect(rule.actions).toEqual([{ op: 'set_category', value: 'c-1' }])
    expect(rule.apply_to_existing).toBe(true)
  })

  it('proposes the budget with accounts and card apart, fixed costs left out', async () => {
    renderAt('budget')

    expect(await screen.findByText('Groceries')).toBeInTheDocument()
    expect(screen.getByText('70% by card')).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Include Housing in the budget' })).not.toBeChecked()

    fireEvent.click(screen.getByRole('button', { name: /Create budget/ }))
    await waitFor(() => expect(api.budgets.createBatch).toHaveBeenCalled())
    expect(api.budgets.createBatch.mock.calls[0][0]).toEqual({
      month: '2026-12-01',
      is_recurring: true,
      items: [{ category_id: 'c-1', amount: 1420, card_amount: 994 }],
    })
  })

  it('shows the subscriptions and marks the insight as seen', async () => {
    renderAt('insight')

    expect(await screen.findByText('Netflix')).toBeInTheDocument()
    expect(screen.getByText('up 7%')).toBeInTheDocument()
    await waitFor(() => expect(api.onboarding.trailMark).toHaveBeenCalledWith('insight'))
  })

  it('adds an asset and shows the net worth', async () => {
    renderAt('assets')

    expect(await screen.findByText('Net worth')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Home/ }))
    fireEvent.change(screen.getByLabelText('Current value (BRL)'), { target: { value: '620000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    await waitFor(() => expect(api.assets.create).toHaveBeenCalled())
    expect(api.assets.create.mock.calls[0][0]).toMatchObject({ type: 'real_estate', currency: 'BRL', current_value: 620000 })
  })

  it('sends a viewer back to the dashboard', async () => {
    ws.canWrite = false
    renderAt('rules')
    await waitFor(() => expect(screen.queryByText('Active rules: 56')).not.toBeInTheDocument())
    expect(api.onboarding.trailUncategorized).not.toHaveBeenCalled()
  })

  describe('in the public demo (ADR 0113)', () => {
    const reducedMotion = () => {
      window.matchMedia = ((q: string) => ({ matches: true, media: q, addEventListener() {}, removeEventListener() {} })) as never
    }

    it('plays the first step as a bank just connected, with the demo\'s own numbers', async () => {
      session.demo = true
      reducedMotion()
      renderAt('transactions')

      expect(await screen.findByText('Your transactions are in.')).toBeInTheDocument()
      expect(await screen.findByText('3 accounts connected · 187 transactions imported')).toBeInTheDocument()
    })

    it('leaving the trail marks the tour as seen and writes nothing', async () => {
      session.demo = true
      reducedMotion()
      renderAt('transactions')

      fireEvent.click(await screen.findByRole('button', { name: 'Do this later' }))
      await waitFor(() => expect(localStorage.getItem('securo.demo.tour')).toBe('1'))
      expect(api.onboarding.trailMark).not.toHaveBeenCalled()
    })

    it('leaves the real trail alone for a normal account', async () => {
      renderAt('transactions')
      expect(await screen.findByText('Your transactions are in.')).toBeInTheDocument()
      expect(screen.queryByText(/accounts connected/)).not.toBeInTheDocument()
    })
  })
})
