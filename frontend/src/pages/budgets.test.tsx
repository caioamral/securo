import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, screen, waitFor, within } from '@testing-library/react'
import { Toaster } from 'sonner'

import { monthLabel } from '@/lib/month-utils'

import BudgetsPage from '@/pages/budgets'
import { renderWithProviders, t } from '@/test/utils'
import type { Budget, BudgetVsActual, Category } from '@/types'

const api = vi.hoisted(() => ({
  activeAccountIds: null as string[] | null,
  locale: 'en-US',
  localeSettled: true,
  canWrite: true,
  privacyMode: false,
  mask: vi.fn((value: string) => value),
  dashboard: { spendingByCategory: vi.fn(), projectedTransactions: vi.fn() },
  transactions: { list: vi.fn() },
  admin: { accountingMode: vi.fn() },
  budgets: { list: vi.fn(), comparison: vi.fn(), suggestions: vi.fn(), createBatch: vi.fn(), create: vi.fn(), update: vi.fn(), delete: vi.fn(), copyMonth: vi.fn() },
  categories: { listIncludingHidden: vi.fn() },
  categoryGroups: { listIncludingHidden: vi.fn() },
  recurring: { budgetReport: vi.fn() },
}))

vi.mock('@/lib/api', () => ({
  budgets: api.budgets, categories: api.categories, categoryGroups: api.categoryGroups,
  dashboard: api.dashboard, transactions: api.transactions, admin: api.admin, recurring: api.recurring,
}))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => api.locale, useDisplayLocaleSettled: () => api.localeSettled, useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-timezone', () => ({ useEffectiveTimezone: () => 'UTC' }))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => ({ user: { preferences: { currency_display: 'USD' } } }) }))
vi.mock('@/contexts/workspace-context', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/contexts/workspace-context')>()),
  useWorkspace: () => ({ canWrite: api.canWrite, current: { id: 'ws-1' } }),
}))
vi.mock('@/contexts/collection-filter-context', () => ({
  useCollectionFilter: () => ({ activeAccountIds: api.activeAccountIds }),
}))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: api.mask, privacyMode: api.privacyMode, MASK: '••••' }),
}))
const toasts = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
// The spies forward to sonner's real toast, and a test renders its real
// Toaster, so what the user would read is asserted on the screen and not only
// on the mock.
vi.mock('sonner', async (importOriginal) => {
  const actual = await importOriginal<typeof import('sonner')>()
  return {
    ...actual,
    toast: {
      ...actual.toast,
      success: vi.fn((...args: Parameters<typeof actual.toast.success>) => {
        toasts.success(...args)
        return actual.toast.success(...args)
      }),
      error: vi.fn((...args: Parameters<typeof actual.toast.error>) => {
        toasts.error(...args)
        return actual.toast.error(...args)
      }),
    },
  }
})

function category(id: string, name: string, is_hidden = false): Category {
  return { id, user_id: 'u', group_id: 'g', name, icon: 'circle-help', color: '#000', is_system: false, is_hidden, treat_as_transfer: false, is_ignored: false }
}

function comparisonRow(categoryId: string, actual: number): BudgetVsActual {
  return {
    category_id: categoryId, category_name: categoryId, category_icon: 'x', category_color: '#000', group_id: null, group_name: null,
    budget_amount: null, actual_amount: actual, projected_amount: actual, prev_month_amount: 0, projected_prev_month_amount: 0,
    percentage_used: null, is_recurring: false,
  }
}

const rent: Budget = { id: 'b-rent', user_id: 'u', category_id: 'rent', amount: 900, month: '2026-08-01', is_recurring: true }
const hiddenBudget: Budget = { id: 'b-hidden', user_id: 'u', category_id: 'hidden', amount: 120, month: '2026-08-01', is_recurring: true }
const foodTombstone: Budget = { id: 'b-food-zero', user_id: 'u', category_id: 'food', amount: 0, month: '2026-09-01', is_recurring: true }

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(Date.UTC(2026, 9, 10, 12)))
  vi.clearAllMocks()
  api.activeAccountIds = null
  api.locale = 'en-US'
  api.localeSettled = true
  api.canWrite = true
  api.privacyMode = false
  api.mask.mockImplementation(value => value)
  api.dashboard.spendingByCategory.mockResolvedValue([])
  api.dashboard.projectedTransactions.mockResolvedValue([])
  api.transactions.list.mockResolvedValue({ items: [], total: 0 })
  api.admin.accountingMode.mockResolvedValue({ mode: 'cash' })
  api.budgets.list.mockResolvedValue([rent, hiddenBudget, foodTombstone])
  api.categories.listIncludingHidden.mockResolvedValue([])
  api.categoryGroups.listIncludingHidden.mockResolvedValue([{
    id: 'g', user_id: 'u', name: 'Housing', icon: 'home', color: '#000', position: 0, is_system: false, is_hidden: false,
    categories: [category('rent', 'Rent'), category('food', 'Groceries'), category('hidden', 'Archived utilities', true)],
  }])
  api.budgets.suggestions.mockResolvedValue({
    month: '2026-10-01', months_requested: 3, months_analyzed: 3,
    suggestions: [{
      category_id: 'food', category_name: 'Groceries', category_icon: 'x', category_color: '#000', group_id: 'g', group_name: 'Housing',
      suggested_amount: '880', total_spent: '2640', months_with_data: 3, existing_budget: false,
    }],
  })
  api.budgets.createBatch.mockResolvedValue([hiddenBudget])
  api.budgets.comparison.mockImplementation(async (month: string) => ({
    '2026-09-01': [comparisonRow('food', 300)],
    '2026-08-01': [comparisonRow('food', 2000)],
    '2026-07-01': [comparisonRow('food', 340)],
  }[month] ?? []))
  api.budgets.update.mockResolvedValue(rent)
  api.recurring.budgetReport.mockResolvedValue({ workspace_id: 'ws-1', currency: 'USD', today: '2026-10-10', months: [], payment_mix: [] })
  api.budgets.create.mockResolvedValue(rent)
})

afterEach(() => vi.useRealTimers())

describe('Budget settings page', () => {
  it('keeps hidden category budgets manageable and uses the history suggestion dialog', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)

    expect(await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Archived utilities' }) })).toHaveValue('120')
    expect(screen.getByText(t('budgets.hiddenCategory'))).toBeInTheDocument()
    expect(await screen.findByText(t('budgets.average', { amount: '$880.00' }))).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: t('budgets.suggest') }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(api.budgets.suggestions).toHaveBeenCalledWith('2026-10-01', 3, null)
    await user.click(screen.getByRole('button', { name: t('budgets.suggestCreate') }))

    await waitFor(() => {
      expect(api.budgets.createBatch).toHaveBeenCalledWith({
        month: '2026-10-01', is_recurring: false, items: [{ category_id: 'food', amount: 880 }],
      })
    })
  })

  it('reads suggested amounts in the display format, so "10,25" under pt-BR is 10.25', async () => {
    api.locale = 'pt-BR'
    const { user } = renderWithProviders(<BudgetsPage />)

    await user.click(await screen.findByRole('button', { name: t('budgets.suggest') }))
    const dialog = await screen.findByRole('dialog')
    const amount = await within(dialog).findByRole('textbox', { name: `Groceries ${t('budgets.amount')}` })
    await user.clear(amount)
    await user.type(amount, '10,25')
    await user.click(within(dialog).getByRole('button', { name: t('budgets.suggestCreate') }))

    await waitFor(() => {
      expect(api.budgets.createBatch).toHaveBeenCalledWith({
        month: '2026-10-01', is_recurring: false, items: [{ category_id: 'food', amount: 10.25 }],
      })
    })
  })

  it('never sends "10.25" under pt-BR as 1025', async () => {
    api.locale = 'pt-BR'
    const { user } = renderWithProviders(<BudgetsPage />)

    await user.click(await screen.findByRole('button', { name: t('budgets.suggest') }))
    const dialog = await screen.findByRole('dialog')
    const amount = await within(dialog).findByRole('textbox', { name: `Groceries ${t('budgets.amount')}` })
    await user.clear(amount)
    await user.type(amount, '10.25')
    await user.click(within(dialog).getByRole('button', { name: t('budgets.suggestCreate') }))

    await waitFor(() => expect(api.budgets.createBatch).toHaveBeenCalled())
    expect(api.budgets.createBatch.mock.calls[0][0].items).toEqual([{ category_id: 'food', amount: 10.25 }])
  })

  it('shows why a suggested amount is refused and keeps Create off', async () => {
    api.locale = 'pt-BR'
    const { user } = renderWithProviders(<BudgetsPage />)

    await user.click(await screen.findByRole('button', { name: t('budgets.suggest') }))
    const dialog = await screen.findByRole('dialog')
    const amount = await within(dialog).findByRole('textbox', { name: `Groceries ${t('budgets.amount')}` })
    const create = within(dialog).getByRole('button', { name: t('budgets.suggestCreate') })

    for (const [text, message] of [
      ['abc', t('budgets.invalidAmount')],
      ['10,255', t('budgets.invalidAmount')],
      ['-5', t('budgets.invalidAmount')],
      ['10000000000000', t('budgets.amountTooLarge')],
    ]) {
      await user.clear(amount)
      await user.type(amount, text)
      expect(within(dialog).getByRole('alert')).toHaveTextContent(message)
      expect(amount).toHaveAttribute('aria-invalid', 'true')
      expect(create).toBeDisabled()
    }
    expect(api.budgets.createBatch).not.toHaveBeenCalled()
  })

  it('refuses a checked suggestion left blank instead of dropping it from the batch', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)

    await user.click(await screen.findByRole('button', { name: t('budgets.suggest') }))
    const dialog = await screen.findByRole('dialog')
    const amount = await within(dialog).findByRole('textbox', { name: `Groceries ${t('budgets.amount')}` })
    await user.clear(amount)

    expect(within(dialog).getByRole('alert')).toHaveTextContent(t('budgets.invalidAmount'))
    expect(amount).toHaveAttribute('aria-invalid', 'true')
    expect(within(dialog).getByRole('button', { name: t('budgets.suggestCreate') })).toBeDisabled()
    // Unchecked, the blank row is left out and blocks nothing.
    await user.click(within(dialog).getByRole('checkbox', { name: 'Groceries' }))
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
  })

  it('keeps suggested amounts and Create closed until the number format loads', async () => {
    api.localeSettled = false
    const { user } = renderWithProviders(<BudgetsPage />)

    await user.click(await screen.findByRole('button', { name: t('budgets.suggest') }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByRole('textbox', { name: `Groceries ${t('budgets.amount')}` })).toBeDisabled()
    expect(within(dialog).getByRole('button', { name: t('budgets.suggestCreate') })).toBeDisabled()
  })

  it('writes an untouched suggested amount in the settled format, even after its checkbox was toggled', async () => {
    api.localeSettled = false
    api.budgets.suggestions.mockResolvedValue({
      month: '2026-10-01', months_requested: 3, months_analyzed: 3,
      suggestions: [{
        category_id: 'food', category_name: 'Groceries', category_icon: 'x', category_color: '#000', group_id: 'g', group_name: 'Housing',
        suggested_amount: '10.25', total_spent: '30.75', months_with_data: 3, existing_budget: false,
      }],
    })
    const { user, rerender } = renderWithProviders(<BudgetsPage />)

    await user.click(await screen.findByRole('button', { name: t('budgets.suggest') }))
    const dialog = await screen.findByRole('dialog')
    const checkbox = await within(dialog).findByRole('checkbox', { name: 'Groceries' })
    await user.click(checkbox)
    await user.click(checkbox)
    expect(within(dialog).getByRole('textbox', { name: `Groceries ${t('budgets.amount')}` })).toHaveValue('10.25')

    api.locale = 'pt-BR'
    api.localeSettled = true
    rerender(<BudgetsPage />)

    expect(within(dialog).getByRole('textbox', { name: `Groceries ${t('budgets.amount')}` })).toHaveValue('10,25')
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: t('budgets.suggestCreate') }))
    await waitFor(() => {
      expect(api.budgets.createBatch).toHaveBeenCalledWith({
        month: '2026-10-01', is_recurring: false, items: [{ category_id: 'food', amount: 10.25 }],
      })
    })
  })

  it('lets the suggestion dialog body shrink so long rows cannot push past its edge', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)

    await user.click(await screen.findByRole('button', { name: t('budgets.suggest') }))
    const description = await screen.findByText(t('budgets.suggestDescription', { months: 3 }))

    // jsdom has no layout, so the class that stops the grid item growing is what can be asserted.
    expect(description.parentElement).toHaveClass('min-w-0')
  })

  it('keeps the category name and the full suggested amount in a narrow suggestion row', async () => {
    const longName = 'Restaurants and food delivery'
    api.budgets.suggestions.mockResolvedValue({
      month: '2026-10-01', months_requested: 3, months_analyzed: 3,
      suggestions: [{
        category_id: 'food', category_name: longName, category_icon: 'x', category_color: '#000', group_id: 'g', group_name: 'Housing',
        suggested_amount: '2806.00', total_spent: '8418.00', months_with_data: 3, existing_budget: false,
      }],
    })
    const { user } = renderWithProviders(<BudgetsPage />)

    await user.click(await screen.findByRole('button', { name: t('budgets.suggest') }))
    const dialog = await screen.findByRole('dialog')
    const name = await within(dialog).findByText(longName)
    const amount = within(dialog).getByRole('textbox', { name: `${longName} ${t('budgets.amount')}` })
    const spent = within(dialog).getByText(t('budgets.suggestSpent', { amount: '$8,418.00' }))

    expect(amount).toHaveValue('2806')
    // jsdom has no layout, so the classes that decide the 390px layout are what can be asserted:
    // below sm the name wraps on its own line instead of truncating to nothing, the spent text
    // can wrap, and the amount input keeps its width.
    expect(name).toHaveClass('min-w-0', 'break-words', 'sm:truncate')
    expect(name).not.toHaveClass('truncate')
    expect(name.parentElement).toHaveClass('flex-col', 'sm:flex-row')
    expect(spent).not.toHaveClass('whitespace-nowrap')
    expect(spent.parentElement).toContainElement(amount)
    expect(amount).toHaveClass('w-28', 'shrink-0')
    expect(amount).not.toHaveClass('w-full')
  })

  it('shows what a suggestion is made of when installments fall due, and sends their card part', async () => {
    api.budgets.suggestions.mockResolvedValue({
      month: '2026-10-01', months_requested: 3, months_analyzed: 3,
      suggestions: [{
        category_id: 'food', category_name: 'Groceries', category_icon: 'x', category_color: '#000', group_id: 'g', group_name: 'Housing',
        suggested_amount: '370.00', total_spent: '1110.00', months_with_data: 3, existing_budget: false,
        variable_amount: '120.00', installments_amount: '250.00', installments_card_amount: '250.00', installments_count: 1,
        has_installment_history: true, recurring_amount: '0.00', recurring_card_amount: '0.00', recurring_count: 0,
        has_recurring_history: false,
      }],
    })
    const { user } = renderWithProviders(<BudgetsPage />)

    const composition = t('budgets.composition', {
      total: '$370.00',
      parts: `${t('budgets.partInstallments', { amount: '$250.00' })} + ${t('budgets.partAverage', { amount: '$120.00' })}`,
    })
    expect((await screen.findAllByText(composition)).length).toBeGreaterThan(0)

    await user.click(screen.getByRole('button', { name: t('budgets.suggest') }))
    expect(await screen.findByText(t('budgets.suggestInstallmentsNote'))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('budgets.suggestCreate') }))

    await waitFor(() => {
      expect(api.budgets.createBatch).toHaveBeenCalledWith({
        month: '2026-10-01', is_recurring: false, items: [{ category_id: 'food', amount: 370, card_amount: 250 }],
      })
    })
  })

  it('adds registered recurring transactions to the composition and to the card part', async () => {
    api.budgets.suggestions.mockResolvedValue({
      month: '2026-10-01', months_requested: 3, months_analyzed: 3,
      suggestions: [{
        category_id: 'food', category_name: 'Groceries', category_icon: 'x', category_color: '#000', group_id: 'g', group_name: 'Housing',
        suggested_amount: '500.00', total_spent: '1500.00', months_with_data: 3, existing_budget: false,
        variable_amount: '100.00', installments_amount: '250.00', installments_card_amount: '250.00', installments_count: 1,
        has_installment_history: true, recurring_amount: '150.00', recurring_card_amount: '50.00', recurring_count: 2,
        has_recurring_history: true,
      }],
    })
    const { user } = renderWithProviders(<BudgetsPage />)

    const composition = t('budgets.composition', {
      total: '$500.00',
      parts: [
        t('budgets.partInstallments', { amount: '$250.00' }),
        t('budgets.partRecurring', { amount: '$150.00' }),
        t('budgets.partAverage', { amount: '$100.00' }),
      ].join(' + '),
    })
    expect((await screen.findAllByText(composition)).length).toBeGreaterThan(0)

    await user.click(screen.getByRole('button', { name: t('budgets.suggest') }))
    await user.click(await screen.findByRole('button', { name: t('budgets.suggestCreate') }))

    await waitFor(() => {
      expect(api.budgets.createBatch).toHaveBeenCalledWith({
        month: '2026-10-01', is_recurring: false, items: [{ category_id: 'food', amount: 500, card_amount: 300 }],
      })
    })
  })

  it('adds card subscriptions to the composition and sends them whole as card spending', async () => {
    api.budgets.suggestions.mockResolvedValue({
      month: '2026-10-01', months_requested: 3, months_analyzed: 3,
      suggestions: [{
        category_id: 'food', category_name: 'Groceries', category_icon: 'x', category_color: '#000', group_id: 'g', group_name: 'Housing',
        suggested_amount: '200.00', total_spent: '600.00', months_with_data: 3, existing_budget: false,
        variable_amount: '100.00', installments_amount: '0.00', installments_card_amount: '0.00', installments_count: 0,
        has_installment_history: false, recurring_amount: '0.00', recurring_card_amount: '0.00', recurring_count: 0,
        has_recurring_history: false, subscriptions_amount: '100.00', subscriptions_count: 2, has_subscription_history: true,
      }],
    })
    const { user } = renderWithProviders(<BudgetsPage />)

    const composition = t('budgets.composition', {
      total: '$200.00',
      parts: `${t('budgets.partSubscriptions', { amount: '$100.00' })} + ${t('budgets.partAverage', { amount: '$100.00' })}`,
    })
    expect((await screen.findAllByText(composition)).length).toBeGreaterThan(0)

    await user.click(screen.getByRole('button', { name: t('budgets.suggest') }))
    await user.click(await screen.findByRole('button', { name: t('budgets.suggestCreate') }))

    await waitFor(() => {
      expect(api.budgets.createBatch).toHaveBeenCalledWith({
        month: '2026-10-01', is_recurring: false, items: [{ category_id: 'food', amount: 200, card_amount: 100 }],
      })
    })
  })

  it('saves budget edits together and persists a recurring toggle-off without changing amount', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)
    const rentInput = await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    await user.clear(rentInput)
    await user.type(rentInput, '950')
    await user.click(screen.getByRole('button', { name: t('budgets.repeatEveryMonthFor', { category: 'Archived utilities' }) }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await user.click(await screen.findByRole('button', { name: t('budgets.scopeFollowing') }))

    await waitFor(() => {
      expect(api.budgets.create).toHaveBeenCalledWith({ category_id: 'hidden', amount: 120, card_amount: 0, month: '2026-10-01', is_recurring: false })
      expect(api.budgets.update).toHaveBeenCalledWith('b-hidden', { amount: 0, effective_month: '2026-11-01' })
    })
    expect(api.budgets.update).toHaveBeenCalledWith('b-rent', { amount: 950, card_amount: 0, effective_month: '2026-10-01' })
    expect(api.budgets.delete).not.toHaveBeenCalledWith('b-food-zero')
  })

  it('asks whether an edited limit is only for this month and saves it as an override', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)
    const rentInput = await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    await user.clear(rentInput)
    await user.type(rentInput, '950')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(api.budgets.update).not.toHaveBeenCalled()
    await user.click(await screen.findByRole('button', { name: t('budgets.scopeThisMonth') }))

    await waitFor(() => expect(api.budgets.create).toHaveBeenCalledWith({ category_id: 'rent', amount: 950, card_amount: 0, month: '2026-10-01', is_recurring: false }))
    // The recurring rent keeps running for the months after.
    expect(api.budgets.update).not.toHaveBeenCalled()
    expect(api.budgets.delete).not.toHaveBeenCalled()
  })

  it('asks once for several edited limits and leaves a row with its own repeat switch out of the question', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)
    const rentInput = await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    await user.clear(rentInput)
    await user.type(rentInput, '950')
    await user.type(await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Groceries' }) }), '400')
    await user.click(screen.getByRole('button', { name: t('budgets.repeatEveryMonthFor', { category: 'Archived utilities' }) }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/Rent, Groceries/)).toBeInTheDocument()
    expect(within(dialog).queryByText(/Archived utilities/)).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: t('budgets.scopeThisMonth') }))

    await waitFor(() => {
      expect(api.budgets.create).toHaveBeenCalledWith({ category_id: 'rent', amount: 950, card_amount: 0, month: '2026-10-01', is_recurring: false })
      expect(api.budgets.create).toHaveBeenCalledWith({ category_id: 'food', amount: 400, card_amount: 0, month: '2026-10-01', is_recurring: false })
      // The switched-off row follows its own switch: it stops repeating after this month.
      expect(api.budgets.update).toHaveBeenCalledWith('b-hidden', { amount: 0, effective_month: '2026-11-01' })
    })
    expect(api.budgets.update).not.toHaveBeenCalledWith('b-rent', expect.anything())
    expect(api.budgets.update).not.toHaveBeenCalledWith('b-food-zero', expect.anything())
  })

  it('refuses a limit past what can be stored before saving', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)
    const rentInput = await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    await user.clear(rentInput)
    await user.type(rentInput, '99999999999999')

    expect(rentInput).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText(t('budgets.amountTooLarge'))).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('common.save') })).toBeDisabled()
    expect(api.budgets.update).not.toHaveBeenCalled()
  })

  it('shows the limit error a rejected save answers with, in the page language', async () => {
    api.budgets.update.mockRejectedValue({
      response: {
        data: {
          detail: [
            {
              type: 'budget_amount_too_large',
              loc: ['body', 'amount'],
              msg: 'The budget limit is too large',
              ctx: {},
            },
          ],
        },
      },
    })
    const { user } = renderWithProviders(<><BudgetsPage /><Toaster /></>)
    const rentInput = await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    await user.clear(rentInput)
    await user.type(rentInput, '1000')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await user.click(await screen.findByRole('button', { name: t('budgets.scopeFollowing') }))

    await waitFor(() => expect(toasts.error).toHaveBeenCalledWith(t('budgets.amountTooLarge')))
    expect(await screen.findByText(t('budgets.amountTooLarge'))).toBeInTheDocument()
  })
})


const selectedMonth = '2026-10-01'

function budgetInput(name = 'Rent') {
  return screen.getByRole('textbox', { name: t('budgets.accountsFor', { category: name }) })
}

function cardInput(name = 'Rent') {
  return screen.getByRole('textbox', { name: t('budgets.cardFor', { category: name }) })
}

function categoryTrigger(name = 'Rent', month = '2026-10') {
  return screen.getByRole('button', { name: t('dashboard.drillDownCategory', { category: name, month: monthLabel(month, 'en') }) })
}

function expectNoBudgetWrites() {
  expect(api.budgets.create).not.toHaveBeenCalled()
  expect(api.budgets.update).not.toHaveBeenCalled()
  expect(api.budgets.delete).not.toHaveBeenCalled()
  expect(api.budgets.createBatch).not.toHaveBeenCalled()
}


describe('The two amounts of a budget', () => {
  it('splits a saved budget into what the accounts pay and what goes on a card', async () => {
    api.budgets.list.mockResolvedValue([{ ...rent, card_amount: '300.00' }])
    renderWithProviders(<BudgetsPage />)

    expect(await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })).toHaveValue('600')
    expect(cardInput()).toHaveValue('300')
    expect(screen.getByRole('button', { name: t('common.save') })).toBeDisabled()
    expectNoBudgetWrites()
  })

  it('saves the sum as the limit and the card amount beside it', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)
    await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    await user.clear(budgetInput())
    await user.type(budgetInput(), '700')
    await user.type(cardInput(), '250')
    await user.type(cardInput('Groceries'), '400')
    expect(screen.getByText(t('budgets.total', { amount: '$1,470.00' }))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await user.click(await screen.findByRole('button', { name: t('budgets.scopeFollowing') }))

    await waitFor(() => {
      expect(api.budgets.update).toHaveBeenCalledWith('b-rent', { amount: 950, card_amount: 250, effective_month: selectedMonth })
      // Groceries had its recurring budget cleared (a zero row): it comes back with both amounts.
      expect(api.budgets.update).toHaveBeenCalledWith('b-food-zero', { amount: 400, card_amount: 400, effective_month: selectedMonth })
    })
  })

  it('says how each category was paid lately', async () => {
    api.recurring.budgetReport.mockResolvedValue({
      workspace_id: 'ws-1', currency: 'USD', today: '2026-10-10', months: [],
      payment_mix: [
        { category_id: 'food', card_share: '0.60', accounts_monthly: '200', card_monthly: '300' },
        { category_id: 'rent', card_share: '0.00', accounts_monthly: '900', card_monthly: '0' },
      ],
    })
    renderWithProviders(<BudgetsPage />)

    expect(await screen.findByText(new RegExp(t('budgets.paidSplit', { card: 60, accounts: 40 })))).toBeInTheDocument()
    expect(screen.getByText(t('budgets.paidAllAccounts'))).toBeInTheDocument()
  })

  it('edits a limit typed in another currency in the display currency', async () => {
    api.budgets.list.mockResolvedValue([{ ...rent, amount: 4500, currency: 'BRL', amount_primary: '900.00', card_amount: '1500' }])
    renderWithProviders(<BudgetsPage />)
    await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })

    expect(budgetInput()).toHaveValue('600')
    expect(cardInput()).toHaveValue('300')
    expect(screen.getByRole('button', { name: t('common.save') })).toBeDisabled()
    expectNoBudgetWrites()
  })

  it('marks an invalid amount and does not save', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)
    await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    await user.type(cardInput(), 'abc')

    expect(screen.getByText(t('budgets.invalidAmount'))).toBeInTheDocument()
    expect(cardInput()).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('button', { name: t('common.save') })).toBeDisabled()
  })

  it('opens the category transactions without losing drafts', async () => {
    api.transactions.list.mockResolvedValue({ items: [{
      id: 'tx-rent', description: 'October rent payment', date: selectedMonth,
      type: 'debit', amount: 450, currency: 'USD', status: 'posted',
    }], total: 1 })
    const { user } = renderWithProviders(<BudgetsPage />)
    await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    await user.clear(budgetInput())
    await user.type(budgetInput(), '1200')

    const trigger = categoryTrigger()
    trigger.focus()
    await user.keyboard('{Enter}')
    expect(await screen.findByText('October rent payment')).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(trigger).toHaveFocus()
    expect(budgetInput()).toHaveValue('1200')
    expectNoBudgetWrites()
  })

  it('masks idle amounts and reveals only the focused one', async () => {
    api.privacyMode = true
    api.mask.mockImplementation(() => '••••')
    api.budgets.list.mockResolvedValue([{ ...rent, card_amount: '300.00' }])
    const { user } = renderWithProviders(<BudgetsPage />)
    await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    expect(budgetInput()).toHaveValue('••••')
    expect(cardInput()).toHaveValue('••••')

    await user.click(cardInput())
    expect(cardInput()).toHaveValue('300')
    expect(budgetInput()).toHaveValue('••••')
  })

  it('points to the report that compares the budget with what happened', async () => {
    renderWithProviders(<BudgetsPage />)
    expect(await screen.findByRole('link', { name: t('budgets.compareLink') })).toHaveAttribute('href', '/reports?tab=budget_report')
  })

  it('keeps every input read-only in a viewer workspace', async () => {
    api.canWrite = false
    renderWithProviders(<BudgetsPage />)
    await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    expect(budgetInput()).toBeDisabled()
    expect(cardInput()).toBeDisabled()
    expect(screen.queryByRole('button', { name: t('common.save') })).not.toBeInTheDocument()
  })
})

describe('Copying the previous month', () => {
  it('opens the copy dialog from the page header', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)
    await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })

    await user.click(screen.getByRole('button', { name: t('budgets.copyAction') }))

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: t('budgets.copyTitle') })).toBeInTheDocument()
    // Pinned to the active workspace, so a switch in another tab cannot move
    // it, and read at the target month's rate for the preview total.
    expect(api.budgets.list).toHaveBeenCalledWith('2026-09-01', 'ws-1', '2026-10-01')
  })

  it('offers the copy action in the empty month state', async () => {
    api.budgets.list.mockImplementation(async (month?: string) => (month === '2026-10-01' ? [] : [rent]))
    const { user } = renderWithProviders(<BudgetsPage />)

    expect(await screen.findByText(t('budgets.empty'))).toBeInTheDocument()
    expect(screen.getByText(t('budgets.copyEmptyHint'))).toBeInTheDocument()
    const copyButtons = screen.getAllByRole('button', { name: t('budgets.copyAction') })
    expect(copyButtons).toHaveLength(2)

    await user.click(copyButtons[1])
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('keeps the header copy action disabled until the month has loaded', async () => {
    let resolveTable: (budgets: Budget[]) => void = () => {}
    api.budgets.list.mockImplementation((month?: string) => (
      month === '2026-10-01'
        ? new Promise<Budget[]>((resolve) => { resolveTable = resolve })
        : Promise.resolve([rent])
    ))
    renderWithProviders(<BudgetsPage />)

    const button = await screen.findByRole('button', { name: t('budgets.copyAction') })
    expect(button).toBeDisabled()

    await act(async () => { resolveTable([rent]) })
    await waitFor(() => expect(button).toBeEnabled())
  })

  it('keeps the copy actions disabled while the month is refetched after a copy', async () => {
    api.budgets.copyMonth.mockResolvedValue([rent])
    let targetCalls = 0
    let resolveRefresh: (budgets: Budget[]) => void = () => {}
    api.budgets.list.mockImplementation((month?: string) => {
      if (month !== '2026-10-01') return Promise.resolve([rent])
      targetCalls += 1
      return targetCalls === 1
        ? Promise.resolve([])
        : new Promise<Budget[]>((resolve) => { resolveRefresh = resolve })
    })
    const { user } = renderWithProviders(<BudgetsPage />)

    expect(await screen.findByText(t('budgets.empty'))).toBeInTheDocument()
    await user.click(screen.getAllByRole('button', { name: t('budgets.copyAction') })[1])
    const confirm = await screen.findByRole('button', { name: t('budgets.copyConfirm') })
    await waitFor(() => expect(confirm).toBeEnabled())
    await user.click(confirm)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    // The copy invalidated the month, and the rows on screen are the ones from
    // before it until the refetch lands — so no second copy yet, and no empty
    // state that claims the month has nothing.
    const header = screen.getByRole('button', { name: t('budgets.copyAction') })
    expect(header).toBeDisabled()
    expect(screen.queryByText(t('budgets.copyEmptyHint'))).not.toBeInTheDocument()

    await act(async () => { resolveRefresh([]) })
    await waitFor(() => expect(header).toBeEnabled())
  })

  it('hides the copy action from a viewer, with and without budgets in the month', async () => {
    api.canWrite = false
    const { unmount } = renderWithProviders(<BudgetsPage />)
    await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })
    expect(screen.queryByRole('button', { name: t('budgets.copyAction') })).not.toBeInTheDocument()
    unmount()

    api.budgets.list.mockImplementation(async (month?: string) => (month === '2026-10-01' ? [] : [rent]))
    renderWithProviders(<BudgetsPage />)
    await waitFor(() => expect(api.budgets.list).toHaveBeenCalledWith('2026-10-01'))
    await screen.findByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })

    expect(screen.queryByRole('button', { name: t('budgets.copyAction') })).not.toBeInTheDocument()
  })
})

describe('Budget settings page, several months', () => {
  const route = '/budgets?months=2026-10,2026-11,2026-12'
  const rentIn = (month: string) => `${t('budgets.accountsFor', { category: 'Rent' })}, ${monthLabel(month, 'en')}`

  it('repeats a cell forward and saves month-only overrides without asking the scope', async () => {
    const { user } = renderWithProviders(<BudgetsPage />, { route })
    const november = await screen.findByRole('textbox', { name: rentIn('2026-11') })

    await user.clear(november)
    await user.type(november, '950')
    await user.click(screen.getByRole('button', { name: t('budgets.repeatForwardFor', { category: 'Rent', month: monthLabel('2026-11', 'en') }) }))
    expect(screen.getByRole('textbox', { name: rentIn('2026-12') })).toHaveValue('950')
    expect(screen.getByRole('textbox', { name: rentIn('2026-10') })).toHaveValue('900')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() => expect(api.budgets.create).toHaveBeenCalledTimes(2))
    for (const month of ['2026-11-01', '2026-12-01']) {
      expect(api.budgets.create).toHaveBeenCalledWith({ category_id: 'rent', amount: 950, card_amount: 0, month, is_recurring: false })
    }
    expect(api.budgets.update).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('clears one month of a recurring budget with a zero override, leaving the series alone', async () => {
    const { user } = renderWithProviders(<BudgetsPage />, { route })
    const november = await screen.findByRole('textbox', { name: rentIn('2026-11') })

    await user.clear(november)
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    // The API takes zero only in an update, so the override is created first.
    await waitFor(() => expect(api.budgets.update).toHaveBeenCalledWith('b-rent', { amount: 0 }))
    expect(api.budgets.create).toHaveBeenCalledTimes(1)
    expect(api.budgets.create).toHaveBeenCalledWith({ category_id: 'rent', amount: 0.01, month: '2026-11-01', is_recurring: false })
    expect(api.budgets.delete).not.toHaveBeenCalled()
  })

  it('selects several months from the selector and goes back to one', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)
    await user.click(await screen.findByRole('button', { name: new RegExp(monthLabel('2026-10', 'en'), 'i') }))
    await user.click(screen.getByRole('button', { name: t('budgets.nextMonthsPreset', { count: 3 }) }))
    expect(await screen.findByRole('textbox', { name: rentIn('2026-12') })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /\(3\)/ }))
    await user.click(screen.getByRole('button', { name: t('budgets.onlyCurrentMonth') }))
    await waitFor(() => expect(screen.queryByRole('textbox', { name: rentIn('2026-12') })).not.toBeInTheDocument())
    expect(screen.getByRole('textbox', { name: t('budgets.accountsFor', { category: 'Rent' }) })).toBeInTheDocument()
  })
})

describe('A category with money in and out apart (ADR 0107)', () => {
  const shay: Category = { ...category('shay', 'Shay'), separate_directions: true }
  const received: Budget = { id: 'b-shay-in', user_id: 'u', category_id: 'shay', amount: 2547, month: '2026-10-01', is_recurring: true, direction: 'inflow' }

  beforeEach(() => {
    api.budgets.list.mockResolvedValue([received])
    api.categoryGroups.listIncludingHidden.mockResolvedValue([{
      id: 'g', user_id: 'u', name: 'People', icon: 'home', color: '#000', position: 0, is_system: false, is_hidden: false,
      categories: [shay],
    }])
  })

  it('gives each side its own row and saves a new limit on the side it was typed', async () => {
    const { user } = renderWithProviders(<BudgetsPage />)
    const toReceive = `Shay · ${t('budgets.sideInflow')}`
    const toPay = `Shay · ${t('budgets.sideOutflow')}`

    expect(await screen.findByRole('textbox', { name: t('budgets.receiveFor', { category: toReceive }) })).toHaveValue('2547')
    // Money to receive has no card part.
    expect(screen.queryByRole('textbox', { name: t('budgets.cardFor', { category: toReceive }) })).not.toBeInTheDocument()

    const paying = screen.getByRole('textbox', { name: t('budgets.accountsFor', { category: toPay }) })
    await user.type(paying, '900')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await user.click(await screen.findByRole('button', { name: t('budgets.scopeFollowing') }))

    await waitFor(() => {
      expect(api.budgets.create).toHaveBeenCalledWith({
        category_id: 'shay', amount: 900, card_amount: 0, month: '2026-10-01', is_recurring: true, direction: 'outflow',
      })
    })
    expect(api.budgets.update).not.toHaveBeenCalled()
  })

  it('asks for a tighter suggestion and says what was cut and what is short', async () => {
    api.budgets.suggestions.mockImplementation(async (_month: string, _months: number, cut?: number | null) => ({
      month: '2026-10-01', months_requested: 3, months_analyzed: 3,
      suggestions: [{
        category_id: 'food', category_name: 'Groceries', category_icon: 'x', category_color: '#000', group_id: 'g', group_name: 'Housing',
        suggested_amount: cut ? '780' : '880', total_spent: '2640', months_with_data: 3, existing_budget: false,
        variable_amount: '880', spending_type: 'reducible', cut_amount: cut ? '100' : '0',
      }],
      cut: cut ? {
        asked: '500.00', reached: '100.00', from_cuttable: '0', from_reducible: '100.00', short: '400.00',
        commitments: [{ category_id: 'gym', category_name: 'Gym', spending_type: 'cuttable', amount: '120.00' }],
      } : null,
    }))
    const { user } = renderWithProviders(<BudgetsPage />)
    await user.click(await screen.findByRole('button', { name: t('budgets.suggest') }))
    const dialog = await screen.findByRole('dialog')

    await user.type(within(dialog).getByLabelText(t('budgets.cut.label')), '500')
    await user.click(within(dialog).getByRole('button', { name: t('budgets.cut.apply') }))

    await waitFor(() => expect(api.budgets.suggestions).toHaveBeenCalledWith('2026-10-01', 3, 500))
    const summary = await within(dialog).findByTestId('budget-cut-summary')
    expect(summary).toHaveTextContent(t('budgets.cut.reached', { reached: '$100.00', asked: '$500.00' }))
    expect(summary).toHaveTextContent(t('budgets.cut.shortCommitments', { short: '$400.00', list: 'Gym ($120.00)' }))
    expect(within(dialog).getByRole('textbox', { name: `Groceries ${t('budgets.amount')}` })).toHaveValue('780')
    expect(dialog).toHaveTextContent(t('budgets.partCut', { amount: '$100.00' }))

    await user.click(within(dialog).getByRole('button', { name: t('budgets.cut.clear') }))
    await waitFor(() => expect(within(dialog).queryByTestId('budget-cut-summary')).not.toBeInTheDocument())
  })
})
