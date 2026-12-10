import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueries, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertCircle } from 'lucide-react'
import { AmountInput } from '@/components/budget-amount-input'
import { CategoryIcon } from '@/components/category-icon'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useAuth } from '@/contexts/auth-context'
import { useSidebarState } from '@/contexts/sidebar-state-context'
import { useWorkspace } from '@/contexts/workspace-context'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { budgets as budgetsApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { budgetDisplayAmount, budgetDisplayCard, parseBudgetDraft, planMonthOnlyChange, type MonthOnlyOperation } from '@/lib/budget-settings-utils'
import { formatAmountInput, formatCurrency } from '@/lib/format'
import { monthLabel } from '@/lib/month-utils'
import { cn } from '@/lib/utils'
import type { Category } from '@/types'

/** What was typed in a cell; a missing part shows what is stored. */
type Draft = { accounts?: string; card?: string }

const round = (value: number) => Math.round(value * 100) / 100
const cellKey = (categoryId: string, month: string) => `${categoryId}|${month}`

/**
 * Several months of budgets side by side. Every change is for the month it is
 * typed in; the repeat button copies a cell into the months to its right.
 */
export function BudgetMultiMonth({
  months,
  sections,
  loading,
  loadError,
  onRetry,
}: {
  months: string[]
  sections: { id: string; name: string; categories: Category[] }[]
  loading: boolean
  loadError: unknown
  onRetry: () => void
}) {
  const { t, i18n } = useTranslation()
  const uiLocale = i18n.resolvedLanguage ?? i18n.language
  const locale = useDisplayLocale()
  const { user } = useAuth()
  const { canWrite } = useWorkspace()
  const { mask, privacyMode } = usePrivacyMode()
  const { collapsed: sidebarCollapsed } = useSidebarState()
  const currency = user?.preferences?.currency_display ?? 'USD'
  const queryClient = useQueryClient()
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const [active, setActive] = useState<string | null>(null)
  const [focused, setFocused] = useState<string | null>(null)
  const [undo, setUndo] = useState<Record<string, Draft> | null>(null)

  const queries = useQueries({
    queries: months.map((month) => ({ queryKey: ['budgets', month], queryFn: () => budgetsApi.list(`${month}-01`) })),
  })
  const byMonth = new Map(months.map((month, index) => [month, new Map((queries[index].data ?? []).map((budget) => [budget.category_id, budget]))]))
  const error = loadError ?? queries.find((query) => query.isError)?.error

  const stored = (categoryId: string, month: string) => {
    const budget = byMonth.get(month)?.get(categoryId)
    const amount = budget ? budgetDisplayAmount(budget) : 0
    const card = budget && amount > 0 ? Math.min(budgetDisplayCard(budget), amount) : 0
    return { accounts: round(amount - card), card }
  }
  const textFor = (categoryId: string, month: string) => {
    const draft = drafts[cellKey(categoryId, month)]
    const saved = stored(categoryId, month)
    const show = (value: number) => (value > 0 ? formatAmountInput(value, locale) : '')
    return { accounts: draft?.accounts ?? show(saved.accounts), card: draft?.card ?? show(saved.card) }
  }
  const parsedFor = (categoryId: string, month: string) => {
    const text = textFor(categoryId, month)
    const accounts = parseBudgetDraft(text.accounts, locale)
    const card = parseBudgetDraft(text.card, locale)
    return accounts === null || card === null ? null : { amount: round(accounts + card), card }
  }
  const planFor = (categoryId: string, month: string) => {
    const parsed = parsedFor(categoryId, month)
    if (!parsed || !drafts[cellKey(categoryId, month)]) return []
    return planMonthOnlyChange({
      categoryId,
      amount: parsed.amount,
      cardAmount: parsed.card,
      current: byMonth.get(month)?.get(categoryId),
      month: `${month}-01`,
    })
  }

  const categories = sections.flatMap((section) => section.categories)
  const cells = categories.flatMap((category) => months.map((month) => ({ categoryId: category.id, month })))
  const operations = cells.flatMap((cell) => planFor(cell.categoryId, cell.month))
  const invalid = cells.some((cell) => parsedFor(cell.categoryId, cell.month) === null)
  const total = (categoryIds: string[], monthKeys: string[]) =>
    categoryIds.reduce((sum, categoryId) => sum + monthKeys.reduce((acc, month) => acc + (parsedFor(categoryId, month)?.amount ?? 0), 0), 0)
  const fmt = (amount: number) => mask(formatCurrency(amount, currency, locale))
  const shortMonth = (month: string) => monthLabel(month, uiLocale)

  const setPart = (key: string, part: keyof Draft, value: string) => {
    setUndo(null)
    setDrafts((state) => ({ ...state, [key]: { ...state[key], [part]: value } }))
  }
  const repeatForward = (categoryId: string, month: string) => {
    const source = textFor(categoryId, month)
    setUndo(drafts)
    setDrafts((state) => {
      const next = { ...state }
      for (const later of months.slice(months.indexOf(month) + 1)) next[cellKey(categoryId, later)] = { ...source }
      return next
    })
    setActive(null)
  }

  const saveMutation = useMutation({
    mutationFn: async (planned: MonthOnlyOperation[]) => {
      for (const operation of planned) {
        if (operation.type === 'create') await budgetsApi.create(operation.data)
        else if (operation.type === 'update') await budgetsApi.update(operation.id, operation.data)
        else {
          // The API only takes zero in an update, so the override is made first.
          const created = await budgetsApi.create({ ...operation.data, amount: 0.01, is_recurring: false })
          await budgetsApi.update(created.id, { amount: 0 })
        }
      }
    },
    onSuccess: () => {
      setDrafts({})
      setUndo(null)
      toast.success(t('budgets.saved'))
    },
    onError: (saveError: unknown) => toast.error(extractApiError(saveError, t('common.error'))),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['budgets'] }),
  })

  if (error) {
    return (
      <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-border bg-card px-4 py-4 text-sm text-rose-700 dark:text-rose-300">
        <span className="flex items-center gap-2"><AlertCircle size={16} />{extractApiError(error, t('common.error'))}</span>
        <Button variant="outline" size="sm" onClick={() => { onRetry(); queries.forEach((query) => { void query.refetch() }) }}>{t('common.retry')}</Button>
      </div>
    )
  }
  if (loading || queries.some((query) => !query.data)) {
    return <div className="space-y-3">{Array.from({ length: 5 }).map((_, index) => <Skeleton key={index} className="h-10 w-full" />)}</div>
  }

  const categoryIds = categories.map((category) => category.id)
  const nameCell = 'sticky start-0 z-10 w-48 min-w-40 bg-card px-4 text-start'

  return (
    <div className="space-y-2">
      <div className="flex min-h-9 flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <p>{t('budgets.multiDescription')}</p>
        {undo && <Button variant="outline" size="sm" onClick={() => { setDrafts(undo); setUndo(null) }}>{t('budgets.undoRepeat')}</Button>}
      </div>
      <div className="overflow-x-auto rounded-xl border border-border bg-card shadow-sm">
        <table className="w-full border-separate border-spacing-0 text-sm">
          <thead>
            <tr>
              <th scope="col" className={cn(nameCell, 'border-b border-border py-3')}>{t('budgets.category')}</th>
              {months.map((month) => (
                <th key={month} scope="col" className="min-w-36 border-b border-border px-2 py-3 text-start">
                  <span className="block text-xs font-medium text-muted-foreground">{shortMonth(month)}</span>
                  <span className="block text-base font-semibold tabular-nums">{fmt(total(categoryIds, [month]))}</span>
                </th>
              ))}
              <th scope="col" className="border-b border-border px-4 py-3 text-end">
                <span className="block text-xs font-medium text-muted-foreground">{t('budgets.periodTotal')}</span>
                <span className="block whitespace-nowrap text-base font-semibold tabular-nums">{fmt(total(categoryIds, months))}</span>
              </th>
            </tr>
          </thead>
          {sections.map((section) => (
            <tbody key={section.id}>
              <tr>
                <th scope="colgroup" colSpan={months.length + 2} className="border-b border-border bg-muted/30 px-4 py-2 text-start text-xs font-medium text-muted-foreground">{section.name}</th>
              </tr>
              {section.categories.map((category) => (
                <tr key={category.id}>
                  <th scope="row" className={cn(nameCell, 'border-b border-border py-2 font-medium')}>
                    <span className="flex items-center gap-2">
                      <CategoryIcon icon={category.icon} color={category.color} size="md" />
                      <span className="min-w-0 break-words">{category.name}</span>
                    </span>
                  </th>
                  {months.map((month, index) => {
                    const key = cellKey(category.id, month)
                    const text = textFor(category.id, month)
                    const changed = planFor(category.id, month).length > 0
                    const isInvalid = parsedFor(category.id, month) === null
                    return (
                      <td key={month} className="border-b border-border px-2 py-2 align-top">
                        <div className="space-y-1">
                          {(['accounts', 'card'] as const).map((part) => {
                            const masked = privacyMode && focused !== `${key}:${part}` && !!text[part] ? mask(text[part]) : text[part]
                            return (
                              <AmountInput
                                key={part}
                                label={`${t(part === 'accounts' ? 'budgets.accountsFor' : 'budgets.cardFor', { category: category.name })}, ${shortMonth(month)}`}
                                prefix={t(part === 'accounts' ? 'budgets.accountsShort' : 'budgets.cardShort')}
                                masked={masked}
                                invalid={parseBudgetDraft(text[part], locale) === null}
                                changed={changed}
                                disabled={!canWrite || saveMutation.isPending}
                                onFocus={() => { setFocused(`${key}:${part}`); setActive(key) }}
                                onBlur={() => setFocused(null)}
                                onChange={(value) => setPart(key, part, value)}
                              />
                            )
                          })}
                          {isInvalid && <p role="alert" className="text-[11px] text-destructive">{t('budgets.invalidAmount')}</p>}
                          {canWrite && active === key && !isInvalid && index < months.length - 1 && (
                            <Button
                              type="button"
                              size="sm"
                              className="h-7 w-full text-xs"
                              aria-label={t('budgets.repeatForwardFor', { category: category.name, month: shortMonth(month) })}
                              onClick={() => repeatForward(category.id, month)}
                            >
                              {t('budgets.repeatForward')} →
                            </Button>
                          )}
                        </div>
                      </td>
                    )
                  })}
                  <td className="border-b border-border px-4 py-2 text-end font-semibold tabular-nums">{fmt(total([category.id], months))}</td>
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
      {canWrite && (
        <div className={cn('fixed bottom-0 start-0 end-0 z-40', sidebarCollapsed ? 'lg:start-16' : 'lg:start-60')}>
          <div className="mx-auto max-w-7xl px-3 md:px-6 pb-4 md:pb-6">
            <div className="flex flex-wrap items-center justify-end gap-3 bg-card border border-border shadow-xl rounded-2xl px-4 py-3">
              <Button variant="outline" size="sm" disabled={Object.keys(drafts).length === 0 || saveMutation.isPending} onClick={() => { setDrafts({}); setUndo(null) }}>{t('common.cancel')}</Button>
              <Button size="sm" disabled={operations.length === 0 || invalid || saveMutation.isPending} onClick={() => saveMutation.mutate(operations)}>{t('common.save')}</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
