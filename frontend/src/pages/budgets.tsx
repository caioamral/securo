import { mapWithLimit } from '@/lib/concurrency'
import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertCircle, Copy as CopyIcon, Repeat, Sparkles } from 'lucide-react'
import { useDisplayLocale, useDisplayLocaleSettled } from '@/hooks/use-display-locale'
import { readAmountField, type AmountFieldError, type AmountFieldReading } from '@/lib/amount-field'
import { monthLabel, monthRange, shiftMonth } from '@/lib/month-utils'
import { categories as categoriesApi, categoryGroups as groupsApi, budgets as budgetsApi, recurring as recurringApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { PageHeader } from '@/components/page-header'
import { NumberHistoryButton } from '@/components/number-history-button'
import { BudgetCopyDialog } from '@/components/budget-copy-dialog'
import { AmountInput } from '@/components/budget-amount-input'
import { BudgetMonthsSelector, MAX_MONTHS } from '@/components/budget-months-selector'
import { BudgetMultiMonth } from '@/components/budget-multi-month'
import { MonthCloseBanner } from '@/components/month-close-banner'
import { TransactionDrillDown } from '@/components/transaction-drill-down'
import { CategoryIcon } from '@/components/category-icon'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useAuth } from '@/contexts/auth-context'
import { useCollectionFilter } from '@/contexts/collection-filter-context'
import { useWorkspace } from '@/contexts/workspace-context'
import { useSidebarState } from '@/contexts/sidebar-state-context'
import { cn } from '@/lib/utils'
import { useEffectiveTimezone } from '@/hooks/use-timezone'
import { budgetDisplayAmount, budgetDisplayCard, parseBudgetDraft, planBudgetChange, type BudgetOperation } from '@/lib/budget-settings-utils'
import { todayInTimezone } from '@/lib/date-utils'
import { formatAmountInput, formatCurrency, parseAmountInput } from '@/lib/format'
import type { BudgetCut, BudgetDirection, BudgetSuggestion, Category } from '@/types'

/**
 * One editable line: a category, or one side of a category that shows what
 * comes in and what goes out apart (ADR 0107), keyed `id` or `id:direction`.
 */
type EditorRow = { key: string; category: Category; direction: BudgetDirection }
const rowKey = (categoryId: string, direction: BudgetDirection = 'auto') =>
  direction === 'auto' ? categoryId : `${categoryId}:${direction}`
const rowsOf = (category: Category): EditorRow[] =>
  category.separate_directions
    ? (['inflow', 'outflow'] as const).map((direction) => ({ key: rowKey(category.id, direction), category, direction }))
    : [{ key: category.id, category, direction: 'auto' }]

/** Months of history shown per category; suggestion amounts come from the backend average. */
const HISTORY_MONTHS = 6

const STEP_BUTTON = 'h-8 w-8 flex items-center justify-center rounded-lg border border-border bg-card text-muted-foreground hover:border-border hover:text-foreground transition-all text-base'

function SectionCard({ children }: { children: React.ReactNode }) {
  return (
    <div className="bg-card rounded-xl border border-border shadow-sm overflow-hidden">
      {children}
    </div>
  )
}

function SectionHeader({ title, description, action }: { title: string; description?: string; action?: React.ReactNode }) {
  return (
    <div className="px-4 sm:px-5 py-4 border-b border-border flex flex-wrap items-center justify-between gap-2">
      <div className="min-w-0">
        <p className="text-sm font-semibold text-foreground">{title}</p>
        {description && <p className="text-xs text-muted-foreground mt-0.5">{description}</p>}
      </div>
      {action}
    </div>
  )
}

/** Six small bars, oldest first, so a category's usual spend is visible at a glance. */
function SpendHistory({ values, labels }: { values: number[]; labels: string[] }) {
  const max = Math.max(...values, 1)
  return (
    <div className="hidden md:flex md:col-start-2 md:row-start-1 h-6 items-end gap-0.5" aria-hidden>
      {values.map((value, index) => (
        <span
          key={index}
          title={labels[index]}
          className={`w-1.5 rounded-sm ${index === values.length - 1 ? 'bg-muted-foreground/60' : 'bg-muted-foreground/25'}`}
          style={{ height: `${Math.max(8, (value / max) * 100)}%` }}
        />
      ))}
    </div>
  )
}

/** What a tighter suggestion took and from where (ADR 0123), and, when the
 *  flexible averages did not reach it, the scheduled charges only cancelling
 *  would save. */
function CutSummary({ cut, fmt }: { cut: BudgetCut; fmt: (value: number) => string }) {
  const { t } = useTranslation()
  const short = Number(cut.short)
  return (
    <div className="rounded-lg border border-border bg-muted/40 px-3 py-2 text-xs space-y-1" data-testid="budget-cut-summary" role="status">
      <p className="font-medium text-foreground">
        {t('budgets.cut.reached', { reached: fmt(Number(cut.reached)), asked: fmt(Number(cut.asked)) })}
      </p>
      <p className="text-muted-foreground">
        {t('budgets.cut.from', { cuttable: fmt(Number(cut.from_cuttable)), reducible: fmt(Number(cut.from_reducible)) })}
      </p>
      {short > 0 && (
        <p className="text-amber-700 dark:text-amber-400">
          {cut.commitments.length > 0
            ? t('budgets.cut.shortCommitments', {
                short: fmt(short),
                list: cut.commitments.map((c) => `${c.category_name} (${fmt(Number(c.amount))})`).join(', '),
              })
            : t('budgets.cut.short', { short: fmt(short) })}
        </p>
      )}
    </div>
  )
}

function parseMonthsParam(value: string | null): string[] {
  const months = (value ?? '').split(',').filter((month) => /^\d{4}-(0[1-9]|1[0-2])$/.test(month))
  const unique = [...new Set(months)].sort().slice(0, MAX_MONTHS)
  return unique.length > 1 ? unique : []
}

export default function BudgetsPage() {
  const { t, i18n } = useTranslation()
  const id = useId()
  const { mask, privacyMode } = usePrivacyMode()
  const { user } = useAuth()
  const { canWrite } = useWorkspace()
  const { activeAccountIds } = useCollectionFilter()
  const noAccounts = activeAccountIds !== null && activeAccountIds.length === 0
  const { collapsed: sidebarCollapsed } = useSidebarState()
  const timeZone = useEffectiveTimezone()
  const today = todayInTimezone(timeZone)
  const [searchParams, setSearchParams] = useSearchParams()
  const requestedMonth = searchParams.get('month')
  const validRequestedMonth = requestedMonth && /^\d{4}-(0[1-9]|1[0-2])$/.test(requestedMonth)
    ? requestedMonth
    : null
  const userCurrency = user?.preferences?.currency_display ?? 'USD'
  const locale = useDisplayLocale()
  const localeSettled = useDisplayLocaleSettled()
  const queryClient = useQueryClient()
  const [monthOverride, setMonthOverride] = useState<string | null>(() => validRequestedMonth)
  const selectedMonth = monthOverride ?? today.slice(0, 7)
  // Two or more months open the side-by-side editor; one keeps the monthly view.
  const [multiMonths, setMultiMonths] = useState<string[]>(() => parseMonthsParam(searchParams.get('months')))
  const isMulti = multiMonths.length > 1
  const [drillDownCategoryId, setDrillDownCategoryId] = useState<string | null>(null)
  const [focusedCategoryId, setFocusedCategoryId] = useState<string | null>(null)
  const [suggestOpen, setSuggestOpen] = useState(false)
  const [copyOpen, setCopyOpen] = useState(false)
  const [suggestMonths, setSuggestMonths] = useState(3)
  // A tighter suggestion: spend this much less a month (ADR 0123). The field
  // is what is typed; `suggestCut` is what was applied.
  const [cutInput, setCutInput] = useState('')
  const [suggestCut, setSuggestCut] = useState<number | null>(null)
  const [suggestRecurring, setSuggestRecurring] = useState(false)
  const [suggestEdits, setSuggestEdits] = useState<Record<string, { checked?: boolean; amount?: string }>>({})
  const uiLocale = i18n.resolvedLanguage ?? i18n.language
  const monthParam = `${selectedMonth}-01`
  const monthTitle = monthLabel(selectedMonth, uiLocale).replace(/^\p{L}/u, (letter) => letter.toLocaleUpperCase(uiLocale))
  const selectMonth = (nextMonth: string) => {
    setMonthOverride(nextMonth)
    const next = new URLSearchParams(searchParams)
    next.set('month', nextMonth)
    next.delete('months')
    setSearchParams(next)
  }
  const selectMonths = (months: string[]) => {
    if (months.length < 2) {
      setMultiMonths([])
      selectMonth(months[0] ?? today.slice(0, 7))
      return
    }
    setMultiMonths(months)
    const next = new URLSearchParams(searchParams)
    next.set('months', months.join(','))
    next.delete('month')
    setSearchParams(next)
  }
  const stepMonths = (delta: number) =>
    isMulti ? selectMonths(multiMonths.map((month) => shiftMonth(month, delta))) : selectMonth(shiftMonth(selectedMonth, delta))
  // Drafts are per month: switching month starts from what is saved there.
  // Each category takes two amounts: what the accounts pay and what goes on a
  // card (ADR 0080). The limit stored is their sum, the card part beside it.
  type DraftState = { month: string; drafts: Record<string, string>; cardDrafts: Record<string, string>; recurring: Record<string, boolean> }
  const emptyDrafts = (): DraftState => ({ month: selectedMonth, drafts: {}, cardDrafts: {}, recurring: {} })
  const [draftState, setDraftState] = useState<DraftState>(emptyDrafts)
  const current = draftState.month === selectedMonth ? draftState : emptyDrafts()
  const drafts = current.drafts
  const cardDrafts = current.cardDrafts

  const fmt = (amount: number) => mask(formatCurrency(amount, userCurrency, locale))

  const { data: budgetsList, isLoading: budgetsLoading, isFetching: budgetsFetching, isError: budgetsError, error: budgetsLoadError, refetch: refetchBudgets } = useQuery({
    queryKey: ['budgets', selectedMonth],
    queryFn: () => budgetsApi.list(monthParam),
  })
  // The month's budgets show first; the heavier reads below (the payment mix, the
  // suggestions, the months compared) ask after them, since the API answers one
  // heavy read at a time on a small host.
  const primaryLoaded = budgetsList !== undefined || budgetsError
  // How each category was paid lately, to help split its budget.
  const { data: report } = useQuery({
    queryKey: ['budget-report', 'mix'],
    queryFn: () => recurringApi.budgetReport(undefined, 1),
    enabled: !noAccounts && primaryLoaded,
  })
  const paymentMix = new Map((report?.payment_mix ?? []).map((mix) => [mix.category_id, mix]))
  const { data: budgetSeries } = useQuery({
    queryKey: ['budgets', 'series'],
    queryFn: () => budgetsApi.list(),
  })
  const { data: categoriesList, isLoading: categoriesLoading, isError: categoriesError, error: categoriesLoadError, refetch: refetchCategories } = useQuery({
    queryKey: ['categories'],
    queryFn: categoriesApi.listIncludingHidden,
  })
  const { data: groupsList, isLoading: groupsLoading, isError: groupsError, error: groupsLoadError, refetch: refetchGroups } = useQuery({
    queryKey: ['category-groups'],
    queryFn: groupsApi.listIncludingHidden,
  })
  const { data: suggestionData, isPending: suggestionsPending, isError: suggestionsError } = useQuery({
    queryKey: ['budgets', 'suggestions', monthParam, suggestMonths, suggestCut],
    queryFn: () => budgetsApi.suggestions(monthParam, suggestMonths, suggestCut),
    enabled: primaryLoaded,
  })
  const historyMonthKeys = useMemo(
    () => Array.from({ length: HISTORY_MONTHS }, (_, index) => shiftMonth(selectedMonth, -(index + 1))),
    [selectedMonth],
  )
  // Same query as the budget overview's history, so the two pages share the cache.
  const { data: history } = useQuery({
    queryKey: ['budgets', 'history', selectedMonth],
    // Two months at a time: six heavy reads at once held every connection of a small host.
    queryFn: async () => mapWithLimit(historyMonthKeys, 2, (key) => budgetsApi.comparison(`${key}-01`)),
    enabled: primaryLoaded,
  })

  const budgetByCategory = useMemo(
    () => new Map((budgetsList ?? []).map((budget) => [rowKey(budget.category_id, budget.direction), budget])),
    [budgetsList],
  )
  const savedAmount = (categoryId: string) => {
    const budget = budgetByCategory.get(categoryId)
    return budget ? budgetDisplayAmount(budget) : 0
  }
  const savedCard = (categoryId: string) => {
    const budget = budgetByCategory.get(categoryId)
    return budget && savedAmount(categoryId) > 0 ? Math.min(budgetDisplayCard(budget), savedAmount(categoryId)) : 0
  }
  const savedAccounts = (categoryId: string) => Math.round((savedAmount(categoryId) - savedCard(categoryId)) * 100) / 100
  const draftFor = (categoryId: string) => drafts[categoryId] ?? (savedAccounts(categoryId) > 0 ? formatAmountInput(savedAccounts(categoryId), locale) : '')
  const cardDraftFor = (categoryId: string) => cardDrafts[categoryId] ?? (savedCard(categoryId) > 0 ? formatAmountInput(savedCard(categoryId), locale) : '')
  // New budgets repeat every month unless switched off, like the old add dialog's default.
  const recurringFor = (categoryId: string) => current.recurring[categoryId] ?? budgetByCategory.get(categoryId)?.is_recurring ?? true
  const parsedCardFor = (categoryId: string) => parseBudgetDraft(cardDraftFor(categoryId), locale)
  // The limit: the accounts' part plus the card's, or null while either is invalid.
  const parsedDraftFor = (categoryId: string) => {
    const accounts = parseBudgetDraft(draftFor(categoryId), locale)
    const card = parsedCardFor(categoryId)
    return accounts === null || card === null ? null : Math.round((accounts + card) * 100) / 100
  }
  // Every function above takes a row key: a category's id, or `id:direction`.
  const planFor = (key: string, recurringOverride?: boolean, keepSeries = false) => {
    const amount = parsedDraftFor(key)
    const row = rowByKey.get(key)
    if (amount === null || !row) return []
    return planBudgetChange({
      categoryId: row.category.id,
      direction: row.direction,
      amount,
      cardAmount: parsedCardFor(key) ?? 0,
      recurring: recurringOverride ?? recurringFor(key),
      current: budgetByCategory.get(key),
      series: (budgetSeries ?? []).filter((budget) => rowKey(budget.category_id, budget.direction) === key),
      month: monthParam,
      keepSeries,
    })
  }
  // Include hidden categories/groups because existing budgets still count in reports.
  // Transfers and ignored categories never get a budget.
  const sections = useMemo(() => {
    // A transfer-like category with separate directions plans money invested
    // and back from investments (ADR 0107).
    const budgetable = (category: Category) =>
      !category.is_ignored && (!category.treat_as_transfer || !!category.separate_directions)
    const grouped = (groupsList ?? [])
      .map((group) => ({ id: group.id, name: group.name, categories: group.categories.filter(budgetable) }))
      .filter((group) => group.categories.length > 0)
    const groupedCategoryIds = new Set(grouped.flatMap((group) => group.categories.map((category) => category.id)))
    const ungrouped = (categoriesList ?? []).filter((category) => !groupedCategoryIds.has(category.id) && budgetable(category))
    return ungrouped.length ? [...grouped, { id: 'ungrouped', name: t('budgets.otherCategories'), categories: ungrouped }] : grouped
  }, [groupsList, categoriesList, t])
  const allCategories = sections.flatMap((section) => section.categories)
  const allRows = allCategories.flatMap(rowsOf)
  const rowByKey = new Map(allRows.map((row) => [row.key, row]))
  const rowLabel = (row: EditorRow) =>
    row.direction === 'auto' ? row.category.name : `${row.category.name} · ${t(row.direction === 'inflow' ? 'budgets.sideInflow' : 'budgets.sideOutflow')}`
  // The multi-month editor plans one limit per category, so a category with
  // separate directions is edited here, month by month.
  const singleSideSections = useMemo(
    () => sections
      .map((section) => ({ ...section, categories: section.categories.filter((category) => !category.separate_directions) }))
      .filter((section) => section.categories.length > 0),
    [sections],
  )

  // Only plan categories the user edited in this month. Merely opening a
  // month must never turn stored zero tombstones into delete operations.
  const dirtyCategoryIds = new Set([...Object.keys(drafts), ...Object.keys(cardDrafts), ...Object.keys(current.recurring)])
  const operations = allRows.flatMap((row) => dirtyCategoryIds.has(row.key) ? planFor(row.key) : [])
  const changedCategories = new Set(allRows.filter((row) => dirtyCategoryIds.has(row.key) && planFor(row.key).length > 0).map((row) => row.key))
  // A limit edited without touching the repeat switch asks its scope on save:
  // only this month, or this month and the ones after.
  const askScopeFor = allRows.filter((row) => {
    if (!dirtyCategoryIds.has(row.key) || row.key in current.recurring) return false
    const amount = parsedDraftFor(row.key)
    return amount !== null && amount > 0 && planFor(row.key).length > 0
  })
  const planWithScope = (followingMonths: boolean) =>
    allRows.flatMap((row) => {
      if (!dirtyCategoryIds.has(row.key)) return []
      const asked = askScopeFor.some((candidate) => candidate.key === row.key)
      return planFor(row.key, asked ? followingMonths : undefined, asked && !followingMonths)
    })
  const invalidCategories = new Set(allRows.filter((row) => parsedDraftFor(row.key) === null).map((row) => row.key))
  // What the month plans to spend: money to receive and money invested are not part of it.
  const totalBudget = allRows.reduce(
    (sum, row) => sum + (row.direction === 'inflow' || row.category.treat_as_transfer ? 0 : parsedDraftFor(row.key) ?? 0),
    0,
  )
  // An amount the user never typed stays undefined, so it is written in the
  // display format as it stands now, also after a checkbox was toggled while
  // the number format was still loading.
  const rowFor = (suggestion: BudgetSuggestion) => {
    const edit = suggestEdits[suggestion.category_id]
    return {
      checked: edit?.checked ?? !suggestion.existing_budget,
      amount: edit?.amount ?? formatAmountInput(Number(suggestion.suggested_amount), locale),
    }
  }
  // A checked row left blank is refused too, instead of being dropped from
  // the batch without a word.
  const suggestionReading = (suggestion: BudgetSuggestion): AmountFieldReading => {
    const reading = readAmountField(rowFor(suggestion).amount, locale, { allowNegative: false })
    return reading.value === null && reading.error === null ? { value: null, error: 'invalid' } : reading
  }
  const suggestionByCategory = new Map((suggestionData?.suggestions ?? []).map((suggestion) => [suggestion.category_id, suggestion]))
  // What a suggestion is made of when something scheduled is due in the month:
  // installments, registered recurring transactions and the average of the rest.
  const compositionOf = (suggestion: BudgetSuggestion) => {
    const installments = Number(suggestion.installments_amount) || 0
    const recurring = Number(suggestion.recurring_amount) || 0
    const subscriptions = Number(suggestion.subscriptions_amount) || 0
    const cut = Number(suggestion.cut_amount) || 0
    if (installments <= 0 && recurring <= 0 && subscriptions <= 0 && cut <= 0) return null
    const parts = [
      installments > 0 ? t('budgets.partInstallments', { amount: fmt(installments) }) : null,
      recurring > 0 ? t('budgets.partRecurring', { amount: fmt(recurring) }) : null,
      subscriptions > 0 ? t('budgets.partSubscriptions', { amount: fmt(subscriptions) }) : null,
      t('budgets.partAverage', { amount: fmt(Number(suggestion.variable_amount) || 0) }),
    ].filter(Boolean).join(' + ')
    const composition = t('budgets.composition', { total: fmt(Number(suggestion.suggested_amount)), parts })
    return cut > 0 ? `${composition} − ${t('budgets.partCut', { amount: fmt(cut) })}` : composition
  }
  // What is scheduled on a card goes to the card's part; the rest follows how
  // the category is usually paid, unless it has scheduled payments, whose habit
  // is theirs.
  const cardPartFor = (suggestion: BudgetSuggestion) => {
    const amount = Number(rowFor(suggestion).amount)
    // A subscription found on a card is card spending whole.
    const scheduledCard = (Number(suggestion.installments_card_amount) || 0) + (Number(suggestion.recurring_card_amount) || 0)
      + (Number(suggestion.subscriptions_amount) || 0)
    const hasScheduled = Number(suggestion.installments_amount) > 0 || Number(suggestion.recurring_amount) > 0
      || Number(suggestion.subscriptions_amount) > 0
      || suggestion.has_installment_history === true || suggestion.has_recurring_history === true
      || suggestion.has_subscription_history === true
    const share = hasScheduled ? 0 : Number(paymentMix.get(suggestion.category_id)?.card_share) || 0
    const rest = Math.max(amount - scheduledCard, 0)
    return Math.min(Math.round((scheduledCard + rest * share) * 100) / 100, amount)
  }
  const suggestable = (suggestionData?.suggestions ?? []).filter((suggestion) => !suggestion.existing_budget)
  const batchItems = suggestable.filter((suggestion) => {
    const value = suggestionReading(suggestion).value
    return rowFor(suggestion).checked && value !== null && value > 0
  })
  // A checked row whose text does not read as an amount keeps Create off,
  // instead of being left out of the batch without a word.
  const suggestionsInvalid = suggestable.some((suggestion) => rowFor(suggestion).checked && suggestionReading(suggestion).error !== null)
  const amountErrorText = (error: AmountFieldError | null) =>
    error === 'tooLarge' ? t('budgets.amountTooLarge') : t('budgets.invalidAmount')

  const updateDrafts = (change: (state: DraftState) => Partial<DraftState>) =>
    setDraftState((state) => {
      const base = state.month === selectedMonth ? state : emptyDrafts()
      return { ...base, ...change(base) }
    })
  const setDraft = (categoryId: string, value: string) =>
    updateDrafts((state) => ({ drafts: { ...state.drafts, [categoryId]: value } }))
  const setCardDraft = (categoryId: string, value: string) =>
    updateDrafts((state) => ({ cardDrafts: { ...state.cardDrafts, [categoryId]: value } }))
  const toggleRecurring = (categoryId: string) =>
    updateDrafts((state) => ({ recurring: { ...state.recurring, [categoryId]: !recurringFor(categoryId) } }))

  const [scopeOpen, setScopeOpen] = useState(false)
  const saveMutation = useMutation({
    mutationFn: async (planned: BudgetOperation[]) => {
      // Sequential: a delete must land before the create that replaces it.
      for (const operation of planned) {
        if (operation.type === 'create') await budgetsApi.create(operation.data)
        else if (operation.type === 'update') await budgetsApi.update(operation.id, operation.data)
        else await budgetsApi.delete(operation.id)
      }
    },
    onSuccess: () => {
      setDraftState(emptyDrafts())
      toast.success(t('budgets.saved'))
    },
    onError: (error: unknown) => toast.error(extractApiError(error, t('common.error'))),
    // Even a partly failed save changed some budgets; show what is stored now.
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['budgets'] }),
  })

  const batchMutation = useMutation({
    mutationFn: () => budgetsApi.createBatch({
      month: monthParam,
      is_recurring: suggestRecurring,
      items: batchItems.map((suggestion) => ({
        category_id: suggestion.category_id,
        amount: suggestionReading(suggestion).value ?? 0,
        ...(cardPartFor(suggestion) > 0 ? { card_amount: cardPartFor(suggestion) } : {}),
      })),
    }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ['budgets'] })
      setSuggestOpen(false)
      toast.success(t('budgets.suggestCreated', { count: created.length }))
    },
    onError: (error: unknown) => toast.error(extractApiError(error, t('common.error'))),
  })

  const historyLabels = [...historyMonthKeys].reverse().map((key) => monthLabel(key, uiLocale))

  return (
    <div className={canWrite ? 'pb-28' : undefined}>
      <PageHeader
        section={t('nav.groupPlanning')}
        title={t('budgets.settingsTitle')}
        action={
          <div className="flex flex-wrap items-center gap-2">
            {canWrite && !isMulti && (
              <Button
                variant="outline"
                size="sm"
                className="gap-1.5 h-8"
                // Without the month's budgets the dialog cannot tell which
                // categories are missing, so it would overstate the copy —
                // and a refetch still in flight is just as stale.
                disabled={budgetsLoading || budgetsFetching || budgetsError || !budgetsList}
                onClick={() => setCopyOpen(true)}
              >
                <CopyIcon size={13} /> {t('budgets.copyAction')}
              </Button>
            )}
            {!isMulti && <NumberHistoryButton view="budget_comparison" />}
            <div className="flex flex-wrap items-center gap-1">
              <button type="button" className={STEP_BUTTON} aria-label={t('budgets.previousMonth')} onClick={() => stepMonths(-1)}>‹</button>
              <BudgetMonthsSelector
                months={isMulti ? multiMonths : [selectedMonth]}
                currentMonth={today.slice(0, 7)}
                singleLabel={monthTitle}
                locale={uiLocale}
                onChange={selectMonths}
              />
              <button type="button" className={STEP_BUTTON} aria-label={t('budgets.nextMonth')} onClick={() => stepMonths(1)}>›</button>
            </div>
          </div>
        }
      />

      <MonthCloseBanner />

      {isMulti ? (
        <BudgetMultiMonth
          months={multiMonths}
          sections={singleSideSections}
          loading={categoriesLoading || groupsLoading || !categoriesList || !groupsList}
          loadError={categoriesLoadError ?? groupsLoadError}
          onRetry={() => { void Promise.all([refetchCategories(), refetchGroups()]) }}
        />
      ) : (
      <SectionCard>
        <SectionHeader
          title={t('budgets.monthBudgets', { month: monthTitle })}
          description={t('budgets.splitDescription')}
          action={canWrite ? (
            <Button variant="outline" size="sm" className="gap-1.5 h-8" onClick={() => { setSuggestEdits({}); setSuggestOpen(true) }}>
              <Sparkles size={13} /> {t('budgets.suggest')}
            </Button>
          ) : undefined}
        />

        <p className="border-b border-border px-4 py-2 text-xs sm:px-5">
          <Link to="/reports?tab=budget_report" className="text-primary hover:underline">{t('budgets.compareLink')}</Link>
        </p>
        {canWrite && !budgetsFetching && budgetsList?.length === 0 && allCategories.length > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-muted/20 px-4 py-3 sm:px-5">
            <div className="min-w-0">
              <p className="text-sm font-medium text-foreground">{t('budgets.empty')}</p>
              <p className="text-xs text-muted-foreground">{t('budgets.copyEmptyHint')}</p>
            </div>
            <Button variant="outline" size="sm" className="gap-1.5 h-8" onClick={() => setCopyOpen(true)}>
              <CopyIcon size={13} /> {t('budgets.copyAction')}
            </Button>
          </div>
        )}
        {budgetsError || categoriesError || groupsError ? (
          <div role="alert" className="flex items-center justify-between gap-3 px-4 sm:px-5 py-4 text-sm text-rose-700 dark:text-rose-300">
            <span className="flex items-center gap-2"><AlertCircle size={16} />{extractApiError(budgetsLoadError ?? categoriesLoadError ?? groupsLoadError, t('common.error'))}</span>
            <Button variant="outline" size="sm" onClick={() => { void Promise.all([refetchBudgets(), refetchCategories(), refetchGroups()]) }}>{t('common.retry')}</Button>
          </div>
        ) : budgetsLoading || categoriesLoading || groupsLoading || !budgetsList || !categoriesList || !groupsList ? (
          <div className="p-5 space-y-3">{Array.from({ length: 5 }).map((_, index) => <Skeleton key={index} className="h-10 w-full" />)}</div>
        ) : allCategories.length === 0 ? (
          <p className="text-sm text-muted-foreground text-center py-10">{t('budgets.noCategories')}</p>
        ) : (
          sections.map((section) => (
            <div key={section.id}>
              <p className="bg-muted/30 px-4 sm:px-5 py-2 text-xs font-medium text-muted-foreground border-b border-border">{section.name}</p>
              <div className="divide-y divide-border border-b border-border">
                {section.categories.flatMap(rowsOf).map((row) => {
                  const { category, key } = row
                  const label = rowLabel(row)
                  const receives = row.direction === 'inflow'
                  const draft = draftFor(key)
                  const suggestion = row.direction === 'auto' ? suggestionByCategory.get(category.id) : undefined
                  const values = history
                    ? [...history].reverse().map((rows) => rows.find((line) => line.category_id === category.id && (line.direction ?? 'auto') === row.direction)?.actual_amount ?? 0)
                    : []
                  const changed = changedCategories.has(key)
                  const recurring = recurringFor(key)
                  const mix = receives ? undefined : paymentMix.get(category.id)
                  const cardShare = mix ? Math.round(Number(mix.card_share) * 100) : null
                  return (
                    <div key={key} className="grid grid-cols-[minmax(0,1fr)_auto] md:grid-cols-[minmax(0,1fr)_auto_auto_8rem_8rem] items-center gap-x-2 gap-y-2 md:gap-x-3 px-4 sm:px-5 py-2.5">
                      <div className="col-start-1 row-start-1 flex min-w-0 items-center gap-3">
                        <CategoryIcon icon={category.icon} color={category.color} size="md" />
                        <div className="min-w-0 flex-1">
                          <button
                            type="button"
                            onClick={(event) => {
                              event.currentTarget.focus()
                              setDrillDownCategoryId(key)
                            }}
                            aria-label={t('dashboard.drillDownCategory', { category: label, month: monthLabel(selectedMonth, uiLocale) })}
                            className="max-w-full break-words text-start text-sm font-medium text-foreground hover:text-primary rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                          >
                            {label}
                          </button>
                          {category.is_hidden && <span className="block text-[11px] text-muted-foreground">{t('budgets.hiddenCategory')}</span>}
                          {(suggestion || cardShare !== null) && (
                            <p className="text-[11px] text-muted-foreground tabular-nums">
                              {[
                                suggestion
                                  ? compositionOf(suggestion) ?? t('budgets.average', { amount: fmt(Number(suggestion.suggested_amount)) })
                                  : null,
                                cardShare === null ? null
                                  : cardShare >= 100 ? t('budgets.paidAllCard')
                                    : cardShare <= 0 ? t('budgets.paidAllAccounts')
                                      : t('budgets.paidSplit', { card: cardShare, accounts: 100 - cardShare }),
                              ].filter(Boolean).join(' · ')}
                            </p>
                          )}
                          {invalidCategories.has(key) && <p id={`budget-error-${key}`} role="alert" className="text-[11px] text-destructive">{amountErrorText(readAmountField(draftFor(key), locale, { allowNegative: false }).error)}</p>}
                        </div>
                      </div>
                      {values.length > 0 && (
                        <SpendHistory values={values} labels={values.map((value, index) => `${historyLabels[index]}: ${fmt(value)}`)} />
                      )}
                      <button
                        type="button"
                        aria-pressed={recurring}
                        aria-label={t('budgets.repeatEveryMonthFor', { category: label })}
                        title={t('budgets.repeatEveryMonth')}
                        disabled={!canWrite}
                        onClick={() => toggleRecurring(key)}
                        className={`col-start-2 row-start-1 md:col-start-3 justify-self-end p-1.5 rounded-md transition-colors disabled:opacity-60 ${recurring ? 'text-primary bg-primary/10 hover:bg-primary/15' : 'text-muted-foreground/60 hover:text-foreground hover:bg-muted'}`}
                      >
                        <Repeat size={13} />
                      </button>
                      <div className="col-span-2 row-start-2 grid grid-cols-2 gap-2 ps-11 md:col-span-2 md:col-start-4 md:row-start-1 md:ps-0">
                        <AmountInput
                          label={t(receives ? 'budgets.receiveFor' : 'budgets.accountsFor', { category: label })}
                          prefix={t(receives ? 'budgets.receiveShort' : 'budgets.accountsShort')}
                          masked={privacyMode && focusedCategoryId !== `${key}:accounts` && !!draft ? mask(draft) : draft}
                          invalid={parseBudgetDraft(draft, locale) === null}
                          changed={changed}
                          errorId={invalidCategories.has(key) ? `budget-error-${key}` : undefined}
                          disabled={!canWrite || !localeSettled}
                          onFocus={() => setFocusedCategoryId(`${key}:accounts`)}
                          onBlur={() => setFocusedCategoryId(null)}
                          onChange={(value) => setDraft(key, value)}
                        />
                        {receives ? <span aria-hidden="true" /> : (
                        <AmountInput
                          label={t('budgets.cardFor', { category: label })}
                          prefix={t('budgets.cardShort')}
                          masked={privacyMode && focusedCategoryId !== `${key}:card` && !!cardDraftFor(key) ? mask(cardDraftFor(key)) : cardDraftFor(key)}
                          invalid={parsedCardFor(key) === null}
                          changed={changed}
                          errorId={invalidCategories.has(key) ? `budget-error-${key}` : undefined}
                          disabled={!canWrite}
                          onFocus={() => setFocusedCategoryId(`${key}:card`)}
                          onBlur={() => setFocusedCategoryId(null)}
                          onChange={(value) => setCardDraft(key, value)}
                        />
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          ))
        )}
      </SectionCard>
      )}

      <Dialog open={suggestOpen} onOpenChange={(open) => { setSuggestOpen(open); if (!open) setSuggestEdits({}) }}>
        <DialogContent>
          <DialogHeader><DialogTitle>{t('budgets.suggestTitle')}</DialogTitle></DialogHeader>
          {/* DialogContent is a grid: min-w-0 stops this wrapper growing to its widest row. */}
          <div className="space-y-4 min-w-0">
            <div className="flex items-center gap-4">
              <div className="space-y-1">
                <Label htmlFor={`${id}-suggest-period`}>{t('budgets.suggestPeriod')}</Label>
                <select
                  id={`${id}-suggest-period`}
                  value={suggestMonths}
                  onChange={(event) => { setSuggestMonths(Number(event.target.value)); setSuggestEdits({}) }}
                  className="w-full border border-border rounded-lg px-3 py-2 text-sm bg-card text-foreground focus:outline-none focus:ring-2 focus:ring-primary"
                >
                  {[3, 6, 12].map((months) => <option key={months} value={months}>{months} {t('budgets.suggestMonths')}</option>)}
                </select>
              </div>
              <label htmlFor={`${id}-suggest-recurring`} className="flex items-center gap-2 cursor-pointer mt-5">
                <input id={`${id}-suggest-recurring`} type="checkbox" checked={suggestRecurring} onChange={(event) => setSuggestRecurring(event.target.checked)} className="rounded border-border" />
                <span className="text-sm text-foreground">{t('budgets.repeatEveryMonth')}</span>
              </label>
            </div>
            <p className="text-sm text-muted-foreground">{t('budgets.suggestDescription', { months: suggestMonths })}</p>
            <p className="text-sm text-muted-foreground">{t('budgets.suggestInstallmentsNote')}</p>
            <form
              className="space-y-1"
              onSubmit={(event) => {
                event.preventDefault()
                const value = parseAmountInput(cutInput, locale)
                setSuggestCut(value !== null && value > 0 ? value : null)
                setSuggestEdits({})
              }}
            >
              <Label htmlFor={`${id}-suggest-cut`}>{t('budgets.cut.label')}</Label>
              <div className="flex items-center gap-2">
                <Input
                  id={`${id}-suggest-cut`}
                  inputMode="decimal"
                  value={cutInput}
                  onChange={(event) => setCutInput(event.target.value)}
                  placeholder={t('budgets.cut.placeholder')}
                  className="h-8 w-36"
                />
                <Button type="submit" variant="outline" size="sm" className="h-8">{t('budgets.cut.apply')}</Button>
                {suggestCut !== null && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-8"
                    onClick={() => { setCutInput(''); setSuggestCut(null); setSuggestEdits({}) }}
                  >
                    {t('budgets.cut.clear')}
                  </Button>
                )}
              </div>
              <p className="text-[11px] text-muted-foreground">{t('budgets.cut.hint')}</p>
            </form>
            {suggestionData?.cut && <CutSummary cut={suggestionData.cut} fmt={fmt} />}
            {suggestionsPending ? (
              <p className="text-sm text-muted-foreground text-center py-8">{t('common.loading')}</p>
            ) : suggestionsError ? (
              <p role="alert" className="text-sm text-destructive text-center py-8">{t('budgets.suggestError')}</p>
            ) : suggestable.length === 0 ? (
              <p className="text-sm text-muted-foreground text-center py-8">{t('budgets.suggestEmpty')}</p>
            ) : (
              <div className="max-h-72 overflow-y-auto rounded-lg border border-border">
                {suggestable.map((suggestion) => {
                  const row = rowFor(suggestion)
                  const amountError = row.checked ? suggestionReading(suggestion).error : null
                  const errorId = `${id}-suggest-error-${suggestion.category_id}`
                  return (
                    // On a phone the name gets its own line and spent + amount sit under it;
                    // from sm up it is one line again. The amount input never shrinks.
                    <div key={suggestion.category_id} className="flex items-start sm:items-center gap-3 border-b border-border last:border-0 px-3 py-2">
                      <input
                        type="checkbox"
                        checked={row.checked}
                        onChange={(event) => setSuggestEdits((previous) => ({ ...previous, [suggestion.category_id]: { ...previous[suggestion.category_id], checked: event.target.checked } }))}
                        className="mt-1.5 sm:mt-0 shrink-0 rounded border-border"
                        aria-label={suggestion.category_name}
                      />
                      <div className="min-w-0 flex-1">
                      <div className="flex min-w-0 flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
                        <span className="min-w-0 break-words text-sm font-medium text-foreground sm:flex-1 sm:truncate">{suggestion.category_name}</span>
                        <div className="flex items-center justify-between gap-3 sm:justify-end">
                          <span className="min-w-0 text-xs text-muted-foreground tabular-nums">{t('budgets.suggestSpent', { amount: fmt(Number(suggestion.total_spent)) })}</span>
                          <Input
                            type="text"
                            inputMode="decimal"
                            disabled={!localeSettled}
                            placeholder={formatAmountInput(0, locale, 2, 2)}
                            value={row.amount}
                            onChange={(event) => setSuggestEdits((previous) => ({ ...previous, [suggestion.category_id]: { ...previous[suggestion.category_id], amount: event.target.value } }))}
                            className="w-28 h-8 shrink-0 text-end tabular-nums"
                            aria-label={`${suggestion.category_name} ${t('budgets.amount')}`}
                            aria-invalid={amountError !== null}
                            aria-describedby={amountError !== null ? errorId : undefined}
                          />
                        </div>
                        {amountError !== null && (
                          <p id={errorId} role="alert" className="text-xs text-destructive sm:basis-full sm:text-end">{amountErrorText(amountError)}</p>
                        )}
                      </div>
                      {compositionOf(suggestion) && (
                        <p className="mt-0.5 text-[11px] text-muted-foreground tabular-nums">{compositionOf(suggestion)}</p>
                      )}
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setSuggestOpen(false)}>{t('common.cancel')}</Button>
            <Button type="button" disabled={!localeSettled || suggestionsInvalid || batchMutation.isPending || batchItems.length === 0} onClick={() => batchMutation.mutate()}>{t('budgets.suggestCreate')}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <BudgetCopyDialog
        // A fresh mount per opening resets the source month and the strategy.
        key={copyOpen ? selectedMonth : 'closed'}
        open={copyOpen}
        onOpenChange={setCopyOpen}
        targetMonth={selectedMonth}
        targetBudgets={budgetsList ?? []}
        targetRefreshing={budgetsFetching}
      />

      {/* Save bar: same fixed placement as the transactions bulk-action bar, so it
          stays in reach while editing a long list. */}
      {!isMulti && canWrite && allCategories.length > 0 && !budgetsLoading && !categoriesLoading && !groupsLoading && !budgetsError && !categoriesError && !groupsError && budgetsList && budgetSeries && categoriesList && groupsList && (
        <div className={cn(
          'fixed bottom-0 start-0 end-0 z-40',
          'transition-[left] duration-300 ease-in-out motion-reduce:transition-none',
          sidebarCollapsed ? 'lg:start-16' : 'lg:start-60',
        )}>
          <div className="mx-auto max-w-7xl px-3 md:px-6 pb-4 md:pb-6">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between bg-card border border-border shadow-xl rounded-2xl px-4 py-3">
              <div className="text-sm tabular-nums">
                <span className="font-semibold text-foreground">{t('budgets.total', { amount: fmt(totalBudget) })}</span>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <Button variant="outline" size="sm" disabled={operations.length === 0 || saveMutation.isPending} onClick={() => setDraftState(emptyDrafts())}>
                  {t('common.cancel')}
                </Button>
                <Button size="sm" disabled={operations.length === 0 || invalidCategories.size > 0 || saveMutation.isPending} onClick={() => (askScopeFor.length > 0 ? setScopeOpen(true) : saveMutation.mutate(operations))}>
                  {t('common.save')}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      <Dialog open={scopeOpen} onOpenChange={setScopeOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('budgets.scopeTitle')}</DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">
            {t('budgets.scopeDescription', { month: monthTitle, categories: askScopeFor.map(rowLabel).join(', ') })}
          </p>
          <DialogFooter>
            <Button variant="outline" onClick={() => { setScopeOpen(false); saveMutation.mutate(planWithScope(false)) }}>
              {t('budgets.scopeThisMonth')}
            </Button>
            <Button onClick={() => { setScopeOpen(false); saveMutation.mutate(planWithScope(true)) }}>
              {t('budgets.scopeFollowing')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Render after the fixed Save bar so its backdrop also covers those controls. */}
      {drillDownCategoryId !== null && (
        <TransactionDrillDown
          useViewerShare={activeAccountIds === null}
          filter={{
            title: t('dashboard.drillDownCategory', {
              category: rowByKey.has(drillDownCategoryId) ? rowLabel(rowByKey.get(drillDownCategoryId) as EditorRow) : drillDownCategoryId,
              month: monthLabel(selectedMonth, uiLocale),
            }),
            category_id: rowByKey.get(drillDownCategoryId)?.category.id ?? drillDownCategoryId,
            // The budget's spending less what came back to it (#1177).
            type: rowByKey.get(drillDownCategoryId)?.direction === 'inflow' ? 'credit' : 'expense',
            // With no accounts picked, the spending is the user's own: less
            // what was settled or reimbursed, too.
            ownShareCredits: activeAccountIds === null,
            ...monthRange(selectedMonth),
            account_ids: activeAccountIds ?? undefined,
          }}
          onClose={() => setDrillDownCategoryId(null)}
        />
      )}
    </div>
  )
}
