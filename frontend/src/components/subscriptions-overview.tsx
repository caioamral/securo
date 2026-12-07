import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ArrowUpRight, ChevronDown, ChevronUp } from 'lucide-react'

import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useWorkspace } from '@/contexts/workspace-context'
import { categories as categoriesApi, recurring as recurringApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import type { CardRecurringItem } from '@/types'

// Same palette order for the bar and its legend.
const COLORS = ['#a5a1f0', '#a8e6c9', '#f5c98b', '#f2a7b5', '#9ccbf0', '#d6c2a8']

const monthYear = (iso: string, locale: string) =>
  new Date(iso + 'T00:00:00').toLocaleDateString(locale, { month: 'short', year: 'numeric' })

/** Card subscriptions at a glance: what they cost a month and a year, by
 *  category, which got dearer, and which stopped. Habits are left to the
 *  detailed list below it. */
export function SubscriptionsOverview() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { current } = useWorkspace()
  const [showStopped, setShowStopped] = useState(false)

  const { data } = useQuery({
    queryKey: ['card-recurring', current?.id],
    queryFn: () => recurringApi.cardDetected(),
  })
  const { data: categories = [] } = useQuery({ queryKey: ['categories'], queryFn: categoriesApi.list })

  const money = (v: string | number | null | undefined, currency = data?.currency ?? 'BRL') =>
    mask(formatCurrency(Number(v ?? 0), currency, locale))

  const subs = useMemo(() => (data?.items ?? []).filter((i) => i.kind === 'subscription'), [data])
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

  if (!data || subs.length === 0) {
    return (
      <div className="rounded-xl border border-border bg-card p-5 text-sm text-muted-foreground">
        {t('recurringOverview.noSubscriptions')}
      </div>
    )
  }

  const name = (i: CardRecurringItem) => i.merchant_names[0] ?? i.brand
  const categoryName = (i: CardRecurringItem) => categories.find((c) => c.id === i.category_id)?.name

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-border bg-card p-5 space-y-4">
        <div>
          <p className="text-sm text-muted-foreground">{t('recurringOverview.perMonth')}</p>
          <p className="text-4xl font-bold tabular-nums">~{money(Math.round(monthly))}</p>
          <span className="mt-2 inline-block rounded-full border border-border px-2 py-0.5 text-xs font-medium">
            {t('recurringOverview.activeCount', { count: active.length })}
          </span>
        </div>
        <div className="rounded-lg bg-muted/60 p-3">
          <p className="text-xs text-muted-foreground">{t('recurringOverview.perYear')}</p>
          <p className="text-xl font-semibold tabular-nums">{money(monthly * 12)}</p>
        </div>
        {monthly > 0 && (
          <div className="space-y-2">
            <div className="flex h-3 overflow-hidden rounded-full border border-border">
              {byCategory.map(([cat, value], n) => (
                <div key={cat} style={{ width: `${(value / monthly) * 100}%`, background: COLORS[n % COLORS.length] }} />
              ))}
            </div>
            {byCategory.map(([cat, value], n) => (
              <div key={cat} className="flex items-center justify-between text-sm">
                <span className="flex items-center gap-2">
                  <span className="h-3 w-3 rounded-sm" style={{ background: COLORS[n % COLORS.length] }} />
                  {cat}
                </span>
                <span className="font-medium tabular-nums">{money(value)}</span>
              </div>
            ))}
          </div>
        )}
      </div>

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
                <p className="truncate text-sm font-medium">{name(i)}</p>
                {categoryName(i) && <p className="text-xs text-muted-foreground">{categoryName(i)}</p>}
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
                  <p className="text-sm tabular-nums text-muted-foreground">{money(i.last_amount, i.currency)}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
