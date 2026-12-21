import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { EyeOff, RotateCcw } from 'lucide-react'

import { Hint } from '@/components/ui/tooltip'
import { Button } from '@/components/ui/button'
import { LoadingRegion, SkeletonRows } from '@/components/loading-skeleton'
import { EditableName } from '@/components/editable-name'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { useHiddenCardRecurring } from '@/hooks/use-hidden-card-recurring'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useWorkspace } from '@/contexts/workspace-context'
import { recurring as recurringApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { CardRecurringItem } from '@/types'

export function CardRecurringSection() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const { current } = useWorkspace()
  const { hidden, toggle: toggleHidden } = useHiddenCardRecurring(current?.id)
  const [showHidden, setShowHidden] = useState(false)
  const [onlyActive, setOnlyActive] = useState(false)

  const { data, isLoading, isError } = useQuery({
    queryKey: ['card-recurring', current?.id],
    queryFn: () => recurringApi.cardDetected(),
  })

  const toggle = (item: CardRecurringItem) => {
    toggleHidden(item.key)
    // Restoring the last hidden row on screen removes the toggle; turn it off.
    // Keys of items the list no longer returns don't count.
    const next = new Set(hidden)
    if (next.has(item.key)) next.delete(item.key)
    else next.add(item.key)
    if (!(data?.items ?? []).some((i) => next.has(i.key))) setShowHidden(false)
  }

  const visible = useMemo(
    () =>
      (data?.items ?? []).filter(
        (i) => i.kind === 'subscription' && (showHidden || !hidden.has(i.key)) && (!onlyActive || i.is_active),
      ),
    [data, hidden, showHidden, onlyActive],
  )
  const hiddenCount = (data?.items ?? []).filter((i) => i.kind === 'subscription' && hidden.has(i.key)).length
  const subscriptions = visible
  // Totals leave out what was hidden, so they match the list on screen.
  const activeMonthly = subscriptions
    .filter((i) => i.is_active && !hidden.has(i.key))
    .reduce((sum, i) => sum + Number(i.monthly_cost), 0)
  const money = (value: number | string) =>
    mask(formatCurrency(Number(value), data?.currency ?? 'BRL', locale))

  const row = (item: CardRecurringItem) => (
    <li
      key={item.key}
      data-testid="card-recurring-row"
      className={cn(
        'px-4 sm:px-5 py-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm border-b border-border last:border-0',
        (hidden.has(item.key) || !item.is_active) && 'bg-muted/30',
      )}
    >
      {/* On a phone the name takes the first line and the rest goes below it:
          sharing one line with the status, amount and button left one letter.
          Below the name, the status wraps rather than truncating, so "Active"
          and "Stopped" stay readable at 320 px next to the amount and button.
          It keeps its automatic min-width (its longest word): with min-w-0 it
          shrank to a few pixels and break-words split it letter by letter. */}
      <span
        data-testid="card-recurring-name"
        className="font-medium text-foreground min-w-0 flex-1 break-words sm:truncate max-sm:basis-full"
        title={item.merchant_names.join(' / ')}
      >
        <EditableName
          scope="card_recurring"
          itemKey={item.key}
          original={item.merchant_names[0] ?? item.brand}
          displayName={item.display_name}
          className="truncate"
        />
      </span>
      <span
        data-testid="card-recurring-status"
        className="text-xs text-muted-foreground max-sm:flex-1 max-sm:break-words"
      >
        {item.is_active ? t('cardRecurring.active') : t('cardRecurring.stopped')}
        {' · '}
        {t('cardRecurring.charges', { count: item.occurrence_count })}
      </span>
      {/* A bill that varies costs its average, said on the row itself; the
          last charge stays visible for comparison, including on touch. */}
      <span
        data-testid="card-recurring-amount"
        className="tabular-nums text-foreground whitespace-nowrap"
      >
        {item.amount_varies
          ? t('cardRecurring.perMonthAverage', { amount: money(item.monthly_cost) })
          : t('cardRecurring.perMonth', { amount: money(item.monthly_cost) })}
      </span>
      <Hint label={hidden.has(item.key) ? t('cardRecurring.unhide') : t('cardRecurring.hide')}>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => toggle(item)}
          aria-label={hidden.has(item.key) ? t('cardRecurring.unhide') : t('cardRecurring.hide')}
        >
          {hidden.has(item.key) ? <RotateCcw size={14} aria-hidden /> : <EyeOff size={14} aria-hidden />}
        </Button>
      </Hint>
      {item.amount_varies && (
        <span className="basis-full text-xs text-muted-foreground">
          {t('cardRecurring.lastCharge', { amount: money(item.last_amount) })}
        </span>
      )}
    </li>
  )

  const group = (
    title: string,
    hint: string,
    total: string,
    items: CardRecurringItem[],
  ) => (
    <section className="bg-card rounded-xl border border-border shadow-sm overflow-hidden">
      <div className="px-4 sm:px-5 py-3 border-b border-border flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-foreground">{title}</h3>
          <p className="text-xs text-muted-foreground">{hint}</p>
        </div>
        <p className="text-sm font-medium tabular-nums">{total}</p>
      </div>
      {items.length > 0
        ? <ul>{items.map(row)}</ul>
        : <p className="px-5 py-3 text-sm text-muted-foreground">{t('cardRecurring.none')}</p>}
    </section>
  )

  return (
    <div className="mt-6 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-foreground">{t('cardRecurring.title')}</p>
          <p className="text-xs text-muted-foreground">{t('cardRecurring.description')}</p>
        </div>
        <div className="flex gap-2">
          <Button
            variant="outline"
            className={cn(onlyActive && 'bg-foreground text-card hover:bg-accent hover:text-accent-foreground dark:bg-foreground dark:hover:bg-accent')}
            size="sm"
            aria-pressed={onlyActive}
            onClick={() => setOnlyActive((v) => !v)}
          >
            {t('cardRecurring.onlyActive')}
          </Button>
          {hiddenCount > 0 && (
            <Button variant="outline" size="sm" aria-pressed={showHidden} onClick={() => setShowHidden((v) => !v)}>
              {showHidden ? t('cardRecurring.hideHidden') : t('cardRecurring.showHidden', { count: hiddenCount })}
            </Button>
          )}
        </div>
      </div>

      {isLoading && (
        <LoadingRegion testId="card-recurring-skeleton" className="rounded-xl border border-border bg-card">
          <SkeletonRows rows={4} />
        </LoadingRegion>
      )}
      {isError && <p className="text-sm text-rose-700 dark:text-rose-400">{t('common.error')}</p>}

      {data && (
        <>
          {data.unconverted_currencies.length > 0 && (
            <p className="text-xs text-amber-700 dark:text-amber-400">
              {t('cardRecurring.unconverted', { currencies: data.unconverted_currencies.join(', ') })}
            </p>
          )}
          {group(
            t('cardRecurring.subscriptions'),
            t('cardRecurring.subscriptionsHint'),
            t('cardRecurring.activeTotal', { amount: money(activeMonthly) }),
            subscriptions,
          )}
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
