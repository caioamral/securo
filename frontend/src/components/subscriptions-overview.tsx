import { useMemo, useState } from 'react'
import { type Scope } from '@/components/reports/scope-select'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { ArrowUpRight, ChevronDown, ChevronUp } from 'lucide-react'

import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useWorkspace } from '@/contexts/workspace-context'
import { categories as categoriesApi, recurring as recurringApi } from '@/lib/api'
import { LoadingRegion, SkeletonRows } from '@/components/loading-skeleton'
import { Skeleton } from '@/components/ui/skeleton'
import { Button } from '@/components/ui/button'
import { EditableName } from '@/components/editable-name'
import { CategoryBreakdownCard } from '@/components/category-breakdown-card'
import { formatCurrency } from '@/lib/format'
import type { CardRecurringItem } from '@/types'

const monthYear = (iso: string, locale: string) =>
  new Date(iso + 'T00:00:00').toLocaleDateString(locale, { month: 'short', year: 'numeric' })

/** Card subscriptions at a glance: what they cost a month and a year, by
 *  category, which got dearer, and which stopped. Habits are left to the
 *  detailed list below it. */
export function SubscriptionsOverview({ scope = 'all' }: { scope?: Scope } = {}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { current } = useWorkspace()
  const [showStopped, setShowStopped] = useState(false)
  const [joiningKey, setJoiningKey] = useState<string | null>(null)
  const queryClient = useQueryClient()
  const merge = useMutation({
    mutationFn: ({ brand, into }: { brand: string; into: string | null }) => recurringApi.mergeSubscription(brand, into),
    onSuccess: () => {
      setJoiningKey(null)
      return queryClient.invalidateQueries({ queryKey: ['card-recurring'] })
    },
    onError: () => toast.error(t('recurringOverview.joinError')),
  })

  const { data, isPending } = useQuery({
    queryKey: ['card-recurring', current?.id, scope],
    queryFn: () => recurringApi.cardDetected(scope),
  })
  const { data: categories = [] } = useQuery({ queryKey: ['categories'], queryFn: categoriesApi.list })

  const money = (v: string | number | null | undefined, currency = data?.currency ?? 'BRL') =>
    mask(formatCurrency(Number(v ?? 0), currency, locale))

  // What was marked "not this" is out of the totals here as in the list below (ADR 0210).
  const subs = useMemo(() => (data?.items ?? []).filter((i) => i.kind === 'subscription' && !i.hidden), [data])
  const active = subs.filter((i) => i.is_active)
  const stopped = subs.filter((i) => !i.is_active)
  const rises = active.filter((i) => i.previous_amount)
  const monthly = active.reduce((sum, i) => sum + Number(i.monthly_cost), 0)

  const byCategory = useMemo(() => {
    const totals = new Map<string, number>()
    for (const i of active) {
      const name = categories.find((c) => c.id === i.category_id)?.name ?? t('recurringOverview.noCategory')
      totals.set(name, (totals.get(name) ?? 0) + Number(i.monthly_cost))
    }
    return [...totals.entries()].sort((a, b) => b[1] - a[1])
  }, [active, categories, t])

  if (isPending) return <SubscriptionsSkeleton />

  if (!data || subs.length === 0) {
    return (
      <div className="rounded-xl border border-border bg-card p-5 text-sm text-muted-foreground">
        {t('recurringOverview.noSubscriptions')}
      </div>
    )
  }

  const printed = (i: CardRecurringItem) => i.merchant_names[0] ?? i.brand
  const name = (i: CardRecurringItem) => i.display_name || printed(i)
  const categoryName = (i: CardRecurringItem) => categories.find((c) => c.id === i.category_id)?.name

  // A subscription that stopped may only have changed the name it is charged
  // under: the person joins it with the one that took its place.
  const joinControl = (i: CardRecurringItem, targets: CardRecurringItem[]) =>
    joiningKey === i.key ? (
      <select
        autoFocus
        className="h-8 rounded-md border border-border bg-background px-2 text-xs text-muted-foreground"
        data-testid="subscription-join"
        aria-label={t('recurringOverview.joinWith')}
        value=""
        onChange={(e) => e.target.value && merge.mutate({ brand: i.brand, into: e.target.value })}
        onBlur={() => setJoiningKey(null)}
      >
        <option value="">{t('recurringOverview.joinWith')}</option>
        {targets
          .filter((o) => o.brand !== i.brand)
          .map((o) => (
            <option key={o.brand} value={o.brand}>
              {name(o)}
            </option>
          ))}
      </select>
    ) : (
      <Button variant="outline" size="sm" data-testid="subscription-join-open" onClick={() => setJoiningKey(i.key)}>
        {t('recurringOverview.joinWith')}
      </Button>
    )

  return (
    <div className="space-y-4">
      <CategoryBreakdownCard
        label={t('recurringOverview.perMonth')}
        total={`~${money(Math.round(monthly))}`}
        chip={t('recurringOverview.activeCount', { count: active.length })}
        noteLabel={t('recurringOverview.perYear')}
        note={money(monthly * 12)}
        slices={byCategory.map(([name, value]) => ({ name, value }))}
        money={(value) => money(value)}
      />

      {rises.length > 0 && (
        <div className="rounded-xl border border-border bg-card">
          <p className="flex justify-between px-5 pt-4 text-sm text-muted-foreground">
            {t('recurringOverview.attention')}
            <span>{rises.length}</span>
          </p>
          <ul>
            {rises.map((i) => (
              <li key={i.key} className="flex items-center gap-3 px-5 py-3">
                <span className="flex h-8 w-8 items-center justify-center rounded-md bg-amber-100 text-amber-700 dark:bg-amber-900/40">
                  <ArrowUpRight className="h-4 w-4" />
                </span>
                <div>
                  <p className="text-sm font-medium">{t('recurringOverview.gotDearer', { name: name(i) })}</p>
                  <p className="text-xs text-muted-foreground tabular-nums">
                    {money(i.previous_amount, i.currency)} → {money(i.last_amount, i.currency)}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div>
        <p className="mb-2 flex justify-between px-1 text-sm">
          <span className="font-medium">{t('recurringOverview.active')}</span>
          <span className="text-xs text-muted-foreground">{t('recurringOverview.perMonthShort')}</span>
        </p>
        <ul className="divide-y divide-border rounded-xl border border-border bg-card">
          {active.map((i) => (
            <li key={i.key} className="flex items-center justify-between gap-3 px-5 py-3">
              <div className="min-w-0">
                <EditableName
                  scope="card_recurring"
                  itemKey={i.key}
                  original={printed(i)}
                  displayName={i.display_name}
                  className="truncate text-sm font-medium"
                />
                {categoryName(i) && <p className="text-xs text-muted-foreground">{categoryName(i)}</p>}
                {i.merged && i.merged.length > 0 && (
                  <ul className="mt-1 flex flex-wrap items-center gap-1.5 text-xs" data-testid="subscription-merged">
                    <li className="text-muted-foreground">{t('recurringOverview.includes')}</li>
                    {i.merged.map((m) => (
                      <li key={m.brand} className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5">
                        <span>{m.name}</span>
                        <button
                          type="button"
                          className="font-semibold text-muted-foreground hover:text-foreground"
                          aria-label={t('recurringOverview.separate', { name: m.name })}
                          onClick={() => merge.mutate({ brand: m.brand, into: null })}
                        >
                          ×
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div className="text-right">
                <p className="text-sm font-semibold tabular-nums">{money(i.monthly_cost, i.currency)}</p>
                <p className="text-xs text-muted-foreground">
                  {t('recurringOverview.everyDay', { day: Number(i.last_seen_date.slice(8, 10)) })}
                </p>
              </div>
            </li>
          ))}
        </ul>
      </div>

      {stopped.length > 0 && (
        <div className="rounded-xl border border-border bg-card">
          <button
            type="button"
            className="flex w-full items-center justify-between px-5 py-4 text-left"
            onClick={() => setShowStopped((v) => !v)}
            aria-expanded={showStopped}
          >
            <span>
              <span className="block text-sm font-medium">{t('recurringOverview.stopped', { count: stopped.length })}</span>
              <span className="block text-xs text-muted-foreground">{t('recurringOverview.stoppedHint')}</span>
            </span>
            {showStopped ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </button>
          {showStopped && (
            <ul className="divide-y divide-border border-t border-border">
              {stopped.map((i) => (
                <li key={i.key} className="flex items-center justify-between gap-3 px-5 py-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{name(i)}</p>
                    <p className="text-xs text-muted-foreground">
                      {t('recurringOverview.noChargeSince', { date: monthYear(i.last_seen_date, dateLocale) })}
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <p className="text-sm tabular-nums text-muted-foreground">{money(i.last_amount, i.currency)}</p>
                    {active.length > 0 && joinControl(i, active)}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}

/** The overview's shape while the card subscriptions load: the monthly total
 *  with its category bars, then the list of active subscriptions. */
export function SubscriptionsSkeleton() {
  return (
    <LoadingRegion className="space-y-4" testId="subscriptions-skeleton">
      <div className="space-y-4 rounded-xl border border-border bg-card p-5">
        <div className="space-y-2">
          <Skeleton className="h-3 w-24" />
          <Skeleton className="h-7 w-36" />
        </div>
        <div className="space-y-2.5">
          {['w-3/4', 'w-1/2', 'w-1/3', 'w-1/5'].map((w) => (
            <div key={w} className="flex items-center gap-3">
              <Skeleton className="h-3 w-24 shrink-0" />
              <Skeleton className={`h-2 rounded-full ${w}`} />
            </div>
          ))}
        </div>
      </div>
      <div className="rounded-xl border border-border bg-card">
        <SkeletonRows rows={4} icon={false} />
      </div>
    </LoadingRegion>
  )
}
