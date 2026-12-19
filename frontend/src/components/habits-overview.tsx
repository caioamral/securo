import { useMemo, useState } from 'react'
import { type Scope } from '@/components/reports/scope-select'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight, ChevronUp, EyeOff, RotateCcw, TrendingDown, TrendingUp } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { CategoryBreakdownCard } from '@/components/category-breakdown-card'
import { EditableName } from '@/components/editable-name'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { useHiddenCardRecurring } from '@/hooks/use-hidden-card-recurring'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useWorkspace } from '@/contexts/workspace-context'
import { categories as categoriesApi, recurring as recurringApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { CardRecurringItem } from '@/types'
import { LoadingRegion, SkeletonRows } from '@/components/loading-skeleton'

type Filter = 'all' | 'confirmed' | 'emerging'
type Sort = 'value' | 'name' | 'last'

/** The value of the category filter that picks the purchases with no category. */
const NO_CATEGORY = '__none__'

/** A trend under this many percent, either way, reads as stable. */
const STABLE_BELOW = 5
/** The block of habits that grew shows those up by at least this much. */
const GROWING_FROM = 10

/** Twelve months of spending as a small line; the last (unfinished) month is dashed. */
function Sparkline({ series, label }: { series: { total: string }[]; label: string }) {
  const values = series.map((p) => Number(p.total))
  const max = Math.max(...values, 1)
  const w = 96
  const h = 28
  const pt = (v: number, i: number) =>
    `${((i / Math.max(values.length - 1, 1)) * w).toFixed(1)},${(h - 2 - (v / max) * (h - 4)).toFixed(1)}`
  const done = values.slice(0, -1).map(pt).join(' ')
  const last = values.length > 1 ? [pt(values[values.length - 2], values.length - 2), pt(values[values.length - 1], values.length - 1)].join(' ') : ''
  return (
    <svg
      role="img"
      aria-label={label}
      data-testid="habit-spark"
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      className="text-muted-foreground"
    >
      <polyline points={done} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
      {last && (
        <polyline points={last} fill="none" stroke="currentColor" strokeWidth="1.5" strokeDasharray="2 2" />
      )}
    </svg>
  )
}

const dayMonth = (iso: string, locale: string) =>
  new Date(iso + 'T00:00:00').toLocaleDateString(locale, { day: '2-digit', month: '2-digit' })

/** The purchases behind one habit, read when its row is opened. */
function HabitPurchases({
  itemKey,
  scope,
  only,
  categoryName,
  money,
  dateLocale,
}: {
  itemKey: string
  scope: Scope
  /** Show only the purchases of this category (NO_CATEGORY: none). */
  only: string
  categoryName: (id: string | null | undefined) => string
  money: (v: string | number | null | undefined, cur?: string) => string
  dateLocale: string
}) {
  const { t } = useTranslation()
  const { current } = useWorkspace()
  const { data, isLoading, isError } = useQuery({
    queryKey: ['card-recurring-charges', current?.id, itemKey, scope],
    queryFn: () => recurringApi.cardCharges(itemKey, scope),
  })
  const rows = (data?.charges ?? []).filter(
    (c) => !only || (only === NO_CATEGORY ? !c.category_id : c.category_id === only),
  )
  return (
    <div className="mt-2 rounded-lg border border-border bg-muted/30" data-testid="habit-purchases">
      {isLoading && <p className="px-3 py-2 text-xs text-muted-foreground">{t('common.loading')}</p>}
      {isError && <p className="px-3 py-2 text-xs text-rose-500">{t('common.error')}</p>}
      {data && rows.length === 0 && <p className="px-3 py-2 text-xs text-muted-foreground">{t('habits.noPurchases')}</p>}
      {rows.length > 0 && (
        <ul className="max-h-64 divide-y divide-border overflow-y-auto">
          {rows.map((c) => (
            <li key={c.id} className="flex items-center gap-3 px-3 py-1.5 text-xs">
              <span className="w-12 shrink-0 tabular-nums text-muted-foreground">{dayMonth(c.date, dateLocale)}</span>
              <span className="min-w-0 flex-1 truncate">{c.description}</span>
              <span className="hidden shrink-0 text-muted-foreground sm:inline">{categoryName(c.category_id)}</span>
              <span className="shrink-0 tabular-nums font-medium">{money(c.amount, data?.currency)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** Card habits at a glance: what they cost a month and in the last twelve,
 *  by category, and each one in a list. A habit shows from two months of
 *  purchases (emerging) and is confirmed from three. */
export function HabitsOverview({ scope = 'all' }: { scope?: Scope } = {}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { current } = useWorkspace()
  const { hidden, toggle } = useHiddenCardRecurring(current?.id)
  const [showHidden, setShowHidden] = useState(false)
  const [showStopped, setShowStopped] = useState(false)
  const [filter, setFilter] = useState<Filter>('all')
  const [sort, setSort] = useState<Sort>('value')
  const [category, setCategory] = useState<string>('')
  const [openKey, setOpenKey] = useState<string | null>(null)
  const [joiningKey, setJoiningKey] = useState<string | null>(null)
  const queryClient = useQueryClient()
  const merge = useMutation({
    mutationFn: ({ brand, into }: { brand: string; into: string | null }) => recurringApi.mergeHabit(brand, into),
    onSuccess: () => {
      setJoiningKey(null)
      return queryClient.invalidateQueries({ queryKey: ['card-recurring'] })
    },
    onError: () => toast.error(t('habits.joinError')),
  })

  const { data, isLoading, isError } = useQuery({
    queryKey: ['card-recurring', current?.id, scope],
    queryFn: () => recurringApi.cardDetected(scope),
  })
  const { data: categories = [] } = useQuery({ queryKey: ['categories'], queryFn: categoriesApi.list })

  const currency = data?.currency ?? 'BRL'
  const money = (v: string | number | null | undefined, cur = currency) =>
    mask(formatCurrency(Number(v ?? 0), cur, locale))
  const categoryName = (id: string | null | undefined) =>
    (id ? categories.find((c) => c.id === id)?.name : undefined) ?? t('recurringOverview.noCategory')

  const habits = useMemo(() => (data?.items ?? []).filter((i) => i.kind === 'habit'), [data])
  // The summary counts what is on screen: hidden rows are out of it.
  const counted = habits.filter((i) => i.is_active && !hidden.has(i.key))
  const monthly = counted.reduce((sum, i) => sum + Number(i.monthly_cost), 0)
  const spent = habits
    .filter((i) => !hidden.has(i.key))
    .reduce((sum, i) => sum + Number(i.annual_cost), 0)
  const purchases = habits.filter((i) => !hidden.has(i.key)).reduce((sum, i) => sum + i.occurrence_count, 0)
  const emerging = counted.filter((i) => i.maturity === 'emerging').length

  // A habit's monthly cost is shared among its categories by what each took.
  const byCategory = useMemo(() => {
    const totals = new Map<string, number>()
    for (const i of counted) {
      const parts = i.category_totals?.length
        ? i.category_totals
        : [{ category_id: i.category_id ?? null, amount: i.monthly_cost }]
      const sum = parts.reduce((s, p) => s + Number(p.amount), 0) || 1
      for (const p of parts) {
        const name = categoryName(p.category_id)
        totals.set(name, (totals.get(name) ?? 0) + (Number(i.monthly_cost) * Number(p.amount)) / sum)
      }
    }
    return [...totals.entries()].sort((a, b) => b[1] - a[1])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [counted, categories, t])

  const growing = useMemo(
    () =>
      counted
        .filter((i) => i.trend_pct != null && Number(i.trend_pct) >= GROWING_FROM)
        .sort((a, b) => Number(b.trend_pct) - Number(a.trend_pct))
        .slice(0, 3),
    [counted],
  )

  // The categories the habits' purchases fell in, for the filter.
  const filterCategories = useMemo(() => {
    const seen = new Map<string, string>()
    for (const i of habits) {
      for (const p of i.category_totals ?? []) {
        const id = p.category_id ?? NO_CATEGORY
        if (!seen.has(id)) seen.set(id, categoryName(p.category_id))
      }
    }
    return [...seen.entries()].sort((a, b) => a[1].localeCompare(b[1]))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [habits, categories, t])
  const inCategory = (i: CardRecurringItem) =>
    (i.category_totals ?? []).find((p) => (p.category_id ?? NO_CATEGORY) === category)

  const hiddenCount = habits.filter((i) => hidden.has(i.key)).length
  const visible = useMemo(() => {
    const rows = habits.filter(
      (i) =>
        (showHidden || !hidden.has(i.key)) &&
        (filter === 'all' || i.maturity === filter) &&
        (!category || inCategory(i) != null),
    )
    const name = (i: CardRecurringItem) => (i.display_name || i.merchant_names[0] || i.brand).toLowerCase()
    return rows.sort((a, b) =>
      sort === 'name'
        ? name(a).localeCompare(name(b))
        : sort === 'last'
          ? b.last_seen_date.localeCompare(a.last_seen_date)
          : Number(b.monthly_cost) - Number(a.monthly_cost),
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [habits, hidden, showHidden, filter, sort, category])

  // Habits with no recent purchase are kept apart, below the active ones.
  const activeRows = visible.filter((i) => i.is_active)
  const stoppedRows = visible.filter((i) => !i.is_active)

  const onToggle = (item: CardRecurringItem) => {
    toggle(item.key)
    // Restoring the last hidden row on screen removes the toggle; turn it off.
    const next = new Set(hidden)
    if (next.has(item.key)) next.delete(item.key)
    else next.add(item.key)
    if (!habits.some((i) => next.has(i.key))) setShowHidden(false)
  }

  const trendTag = (item: CardRecurringItem) => {
    const pct = Number(item.trend_pct)
    const abs = Math.abs(pct).toFixed(0)
    const flat = Math.abs(pct) < STABLE_BELOW
    return (
      <span
        data-testid="habit-trend"
        className={cn(
          'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold tabular-nums',
          flat
            ? 'bg-muted text-muted-foreground'
            : pct > 0
              ? 'bg-rose-50 text-rose-700 dark:bg-rose-900/40 dark:text-rose-200'
              : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200',
        )}
      >
        {!flat && (pct > 0 ? <TrendingUp size={11} aria-hidden /> : <TrendingDown size={11} aria-hidden />)}
        {flat ? t('habits.trendFlat') : pct > 0 ? t('habits.trendUp', { pct: abs }) : t('habits.trendDown', { pct: abs })}
      </span>
    )
  }

  const row = (item: CardRecurringItem) => {
    const printed = item.platform_name ?? item.merchant_names[0] ?? item.brand
    const ticket = item.occurrence_count ? Number(item.annual_cost) / item.occurrence_count : 0
    const isHidden = hidden.has(item.key)
    const open = openKey === item.key
    return (
      <li
        key={item.key}
        data-testid="habit-row"
        className={cn(
          'px-4 sm:px-5 py-3 flex flex-wrap items-start gap-x-4 gap-y-2 text-sm border-b border-border last:border-0',
          (isHidden || !item.is_active) && 'opacity-60',
        )}
      >
        <div className="min-w-0 flex-1 basis-60">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-foreground min-w-0 truncate" data-testid="habit-name">
              <EditableName
                scope="card_recurring"
                itemKey={item.key}
                original={printed}
                displayName={item.display_name}
                className="truncate"
              />
            </span>
            {!item.is_active ? (
              <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-semibold text-muted-foreground">
                {t('cardRecurring.stopped')}
              </span>
            ) : (
              <span
                data-testid="habit-maturity"
                className={cn(
                  'rounded-full px-2 py-0.5 text-[11px] font-semibold',
                  item.maturity === 'emerging'
                    ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200'
                    : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200',
                )}
              >
                {item.maturity === 'emerging' ? t('habits.emerging') : t('habits.confirmed')}
              </span>
            )}
            {item.is_active && item.trend_pct != null && trendTag(item)}
            {item.is_platform && (
              <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-200">
                {t('habits.platform')}
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {t('habits.meta', {
              count: item.occurrence_count,
              months: item.months_with_charges,
              ticket: money(ticket, item.currency),
              date: dayMonth(item.last_seen_date, dateLocale),
            })}
          </p>
          {item.merged && item.merged.length > 0 && (
            <ul className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs" data-testid="habit-merged">
              <li className="text-muted-foreground">{t('habits.includes')}</li>
              {item.merged.map((m) => (
                <li key={m.brand} className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5">
                  <span>{m.name}</span>
                  <button
                    type="button"
                    className="font-semibold text-muted-foreground hover:text-foreground"
                    aria-label={t('habits.separate', { name: m.name })}
                    onClick={() => merge.mutate({ brand: m.brand, into: null })}
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          )}
          {category && inCategory(item) && (
            <p className="mt-0.5 text-xs text-foreground" data-testid="habit-in-category">
              {t('habits.inCategory', {
                category: categoryName(inCategory(item)!.category_id),
                amount: money(inCategory(item)!.amount, item.currency),
              })}
            </p>
          )}
          {(item.category_totals?.length ?? 0) > 0 && (
            <ul className="mt-1.5 flex flex-wrap gap-1.5" data-testid="habit-categories">
              {item.category_totals!.map((c) => (
                <li
                  key={c.category_id ?? 'none'}
                  className="rounded-md bg-muted px-2 py-0.5 text-[11px] text-muted-foreground tabular-nums"
                >
                  {categoryName(c.category_id)} {money(c.amount, item.currency)}
                </li>
              ))}
            </ul>
          )}
        </div>
        {(item.monthly_series?.length ?? 0) > 1 && (
          <div className="hidden sm:block self-center">
            <Sparkline series={item.monthly_series!} label={t('habits.sparkLabel')} />
          </div>
        )}
        <div className="text-right min-w-36">
          <p className="font-semibold tabular-nums" data-testid="habit-monthly">
            {t('cardRecurring.perMonth', { amount: money(item.monthly_cost, item.currency) })}
          </p>
          <p className="text-xs text-muted-foreground tabular-nums">
            {item.young
              ? t('habits.soFar', { amount: money(item.annual_cost, item.currency) })
              : t('cardRecurring.perYear', { amount: money(item.annual_cost, item.currency) })}
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => onToggle(item)}
          aria-label={isHidden ? t('cardRecurring.unhide') : t('cardRecurring.hide')}
        >
          {isHidden ? <RotateCcw size={14} aria-hidden /> : <EyeOff size={14} aria-hidden />}
          {isHidden ? t('cardRecurring.unhide') : t('habits.notThis')}
        </Button>
        {habits.length > 1 &&
          (joiningKey === item.key ? (
            <select
              autoFocus
              className="h-8 rounded-md border border-border bg-background px-2 text-xs text-muted-foreground"
              data-testid="habit-join"
              aria-label={t('habits.joinWith')}
              value=""
              onChange={(e) => e.target.value && merge.mutate({ brand: item.brand, into: e.target.value })}
              onBlur={() => setJoiningKey(null)}
            >
              <option value="">{t('habits.joinWith')}</option>
              {habits
                .filter((h) => h.brand !== item.brand)
                .map((h) => (
                  <option key={h.brand} value={h.brand}>
                    {h.display_name || h.platform_name || h.merchant_names[0] || h.brand}
                  </option>
                ))}
            </select>
          ) : (
            <Button variant="outline" size="sm" data-testid="habit-join-open" onClick={() => setJoiningKey(item.key)}>
              {t('habits.joinWith')}
            </Button>
          ))}
        <button
          type="button"
          className="basis-full text-left text-xs font-medium text-muted-foreground hover:text-foreground"
          aria-expanded={open}
          onClick={() => setOpenKey(open ? null : item.key)}
        >
          {open ? <ChevronDown size={12} aria-hidden className="mr-1 inline" /> : <ChevronRight size={12} aria-hidden className="mr-1 inline" />}
          {open ? t('habits.hidePurchases') : t('habits.showPurchases', { count: item.occurrence_count })}
        </button>
        {open && (
          <div className="basis-full">
            <HabitPurchases
              itemKey={item.key}
                scope={scope}
              only={category}
              categoryName={categoryName}
              money={money}
              dateLocale={dateLocale}
            />
          </div>
        )}
      </li>
    )
  }

  const filters: { id: Filter; label: string }[] = [
    { id: 'all', label: t('habits.filterAll') },
    { id: 'confirmed', label: t('habits.filterConfirmed') },
    { id: 'emerging', label: t('habits.filterEmerging') },
  ]

  return (
    <div className="space-y-4">
      <p className="max-w-2xl text-sm text-muted-foreground">{t('habits.intro')}</p>

      {isLoading && (
        <LoadingRegion testId="habits-skeleton" className="max-w-2xl rounded-xl border border-border bg-card">
          <SkeletonRows rows={5} />
        </LoadingRegion>
      )}
      {isError && <p className="text-sm text-rose-500">{t('common.error')}</p>}

      {data && habits.length === 0 && (
        <div className="rounded-xl border border-border bg-card p-5 text-sm text-muted-foreground">
          {t('habits.none')}
        </div>
      )}

      {data && habits.length > 0 && (
        <>
          <div className="max-w-2xl space-y-2">
            <CategoryBreakdownCard
              label={t('habits.summaryLabel')}
              total={`~${money(Math.round(monthly))}`}
              chip={t('habits.summaryChip', { active: counted.length, emerging })}
              noteLabel={t('habits.spentLabel')}
              note={money(spent)}
              slices={byCategory.map(([name, value]) => ({ name, value }))}
              money={(value) => money(value)}
            />
            {purchases > 0 && (
              <p className="px-1 text-xs text-muted-foreground" data-testid="habit-ticket">
                {t('habits.avgTicket', { amount: money(spent / purchases) })}
              </p>
            )}
          </div>

          {growing.length > 0 && (
            <section className="max-w-2xl rounded-xl border border-border bg-card p-4 shadow-sm" data-testid="habit-growing">
              <h3 className="text-sm font-semibold text-foreground">{t('habits.growingTitle')}</h3>
              <p className="text-xs text-muted-foreground">{t('habits.growingNote')}</p>
              <ul className="mt-2 space-y-1">
                {growing.map((i) => (
                  <li key={i.key} className="flex items-center justify-between gap-3 text-sm">
                    <span className="min-w-0 truncate">
                      {i.display_name || i.platform_name || i.merchant_names[0] || i.brand}
                    </span>
                    <span className="shrink-0 font-semibold tabular-nums text-rose-600 dark:text-rose-300">
                      {t('habits.trendUp', { pct: Number(i.trend_pct).toFixed(0) })}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {data.unconverted_currencies.length > 0 && (
            <p className="text-xs text-amber-600">
              {t('cardRecurring.unconverted', { currencies: data.unconverted_currencies.join(', ') })}
            </p>
          )}

          <section className="bg-card rounded-xl border border-border shadow-sm overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3 sm:px-5">
              <div className="flex flex-wrap gap-2" role="group" aria-label={t('habits.filterAll')}>
                {filters.map((f) => (
                  <Button
                    key={f.id}
                    size="sm"
                    variant={filter === f.id ? 'default' : 'outline'}
                    aria-pressed={filter === f.id}
                    onClick={() => setFilter(f.id)}
                  >
                    {f.label}
                  </Button>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {filterCategories.length > 0 && (
                  <label className="flex items-center gap-2 text-xs text-muted-foreground">
                    {t('habits.filterCategory')}
                    <select
                      className="h-8 max-w-44 rounded-md border border-border bg-background px-2 text-sm text-foreground"
                      value={category}
                      onChange={(e) => setCategory(e.target.value)}
                    >
                      <option value="">{t('habits.allCategories')}</option>
                      {filterCategories.map(([id, name]) => (
                        <option key={id} value={id}>
                          {name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <label className="flex items-center gap-2 text-xs text-muted-foreground">
                  {t('habits.sortBy')}
                  <select
                    className="h-8 rounded-md border border-border bg-background px-2 text-sm text-foreground"
                    value={sort}
                    onChange={(e) => setSort(e.target.value as Sort)}
                  >
                    <option value="value">{t('habits.sortValue')}</option>
                    <option value="name">{t('habits.sortName')}</option>
                    <option value="last">{t('habits.sortLast')}</option>
                  </select>
                </label>
                {hiddenCount > 0 && (
                  <Button variant="outline" size="sm" onClick={() => setShowHidden((v) => !v)}>
                    {showHidden ? t('cardRecurring.hideHidden') : t('cardRecurring.showHidden', { count: hiddenCount })}
                  </Button>
                )}
              </div>
            </div>
            {activeRows.length > 0 ? (
              <ul>{activeRows.map(row)}</ul>
            ) : (
              <p className="px-5 py-3 text-sm text-muted-foreground">{t('cardRecurring.none')}</p>
            )}
            {stoppedRows.length > 0 && (
              <div className="border-t border-border" data-testid="habits-stopped">
                <button
                  type="button"
                  onClick={() => setShowStopped((v) => !v)}
                  className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-muted/40 sm:px-5"
                  aria-expanded={showStopped}
                >
                  <span>
                    <span className="block text-sm font-medium">{t('habits.stopped', { count: stoppedRows.length })}</span>
                    <span className="block text-xs text-muted-foreground">{t('habits.stoppedHint')}</span>
                  </span>
                  {showStopped ? <ChevronUp size={16} aria-hidden /> : <ChevronDown size={16} aria-hidden />}
                </button>
                {showStopped && <ul className="border-t border-border">{stoppedRows.map(row)}</ul>}
              </div>
            )}
          </section>

          <p className="text-xs text-muted-foreground">{t('habits.hiddenNote')}</p>
          {data.installment_rows_left_out > 0 && (
            <p className="text-xs text-muted-foreground">
              {t('cardRecurring.installmentsLeftOut', { count: data.installment_rows_left_out })}
            </p>
          )}
        </>
      )}
    </div>
  )
}
