import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { EyeOff, RotateCcw } from 'lucide-react'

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

type Filter = 'all' | 'confirmed' | 'emerging'
type Sort = 'value' | 'name' | 'last'

const dayMonth = (iso: string, locale: string) =>
  new Date(iso + 'T00:00:00').toLocaleDateString(locale, { day: '2-digit', month: '2-digit' })

/** Card habits at a glance: what they cost a month and in the last twelve,
 *  by category, and each one in a list. A habit shows from two months of
 *  purchases (emerging) and is confirmed from three. */
export function HabitsOverview() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { current } = useWorkspace()
  const { hidden, toggle } = useHiddenCardRecurring(current?.id)
  const [showHidden, setShowHidden] = useState(false)
  const [onlyActive, setOnlyActive] = useState(false)
  const [filter, setFilter] = useState<Filter>('all')
  const [sort, setSort] = useState<Sort>('value')

  const { data, isLoading, isError } = useQuery({
    queryKey: ['card-recurring', current?.id],
    queryFn: () => recurringApi.cardDetected(),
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

  const hiddenCount = habits.filter((i) => hidden.has(i.key)).length
  const visible = useMemo(() => {
    const rows = habits.filter(
      (i) =>
        (showHidden || !hidden.has(i.key)) &&
        (!onlyActive || i.is_active) &&
        (filter === 'all' || i.maturity === filter),
    )
    const name = (i: CardRecurringItem) => (i.display_name || i.merchant_names[0] || i.brand).toLowerCase()
    return rows.sort((a, b) =>
      sort === 'name'
        ? name(a).localeCompare(name(b))
        : sort === 'last'
          ? b.last_seen_date.localeCompare(a.last_seen_date)
          : Number(b.monthly_cost) - Number(a.monthly_cost),
    )
  }, [habits, hidden, showHidden, onlyActive, filter, sort])

  const onToggle = (item: CardRecurringItem) => {
    toggle(item.key)
    // Restoring the last hidden row on screen removes the toggle; turn it off.
    const next = new Set(hidden)
    if (next.has(item.key)) next.delete(item.key)
    else next.add(item.key)
    if (!habits.some((i) => next.has(i.key))) setShowHidden(false)
  }

  const row = (item: CardRecurringItem) => {
    const printed = item.platform_name ?? item.merchant_names[0] ?? item.brand
    // The lines the bank printed: all of a platform's, the others of any other.
    const others = item.platform_name ? item.merchant_names : item.merchant_names.slice(1)
    const ticket = item.occurrence_count ? Number(item.annual_cost) / item.occurrence_count : 0
    const isHidden = hidden.has(item.key)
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
          {others.length > 0 && (
            <p className="mt-0.5 text-[11px] text-muted-foreground/80">
              {t('habits.alsoAs', { names: others.join(', ') })}
            </p>
          )}
          {item.is_platform && (item.category_totals?.length ?? 0) > 0 && (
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

      {isLoading && <p className="text-sm text-muted-foreground">{t('common.loading')}</p>}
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
                <Button
                  size="sm"
                  variant={onlyActive ? 'default' : 'outline'}
                  aria-pressed={onlyActive}
                  onClick={() => setOnlyActive((v) => !v)}
                >
                  {t('cardRecurring.onlyActive')}
                </Button>
              </div>
              <div className="flex flex-wrap items-center gap-2">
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
            {visible.length > 0 ? (
              <ul>{visible.map(row)}</ul>
            ) : (
              <p className="px-5 py-3 text-sm text-muted-foreground">{t('cardRecurring.none')}</p>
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
