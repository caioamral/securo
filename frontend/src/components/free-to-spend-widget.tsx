import { useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { recurring } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useHasModule } from '@/contexts/workspace-context'
import { useAfterPrimary } from '@/hooks/use-after-primary'
import { Skeleton } from '@/components/ui/skeleton'
import { CardLink, Failed, WidgetCard } from '@/components/dashboard-widgets'
import { cn } from '@/lib/utils'

/** `2026-12-31` read as a day, not as UTC midnight. */
function day(iso: string): Date {
  return new Date(`${iso}T00:00:00`)
}

/**
 * What is free to spend until the end of the month (ADR 0085): the money in the
 * accounts less the card bills due, the recurring bills still to pay and what the
 * goals set aside. Cash basis, read from the same figures as the Cash report.
 */
export function FreeToSpendWidget() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const hasModule = useHasModule()
  const [expanded, setExpanded] = useState(false)
  // After the page's main figures: this read is one of the heavy ones.
  const afterSummary = useAfterPrimary(['dashboard', 'summary'])
  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ['forecast', 'free-to-spend'],
    queryFn: () => recurring.freeToSpend(),
    enabled: afterSummary,
  })
  const isLoading = isPending && !isError

  const money = (value: number, currency: string) => mask(formatCurrency(value, currency, locale))
  const shortDay = (iso: string) => day(iso).toLocaleDateString(locale, { day: '2-digit', month: '2-digit' })

  const link = hasModule('reports') ? <CardLink to="/reports?tab=cash_plan" label={t('widgets.freeToSpend.openCash')} /> : undefined

  if (isLoading) {
    return (
      <WidgetCard title={t('widgets.freeToSpend.title')} action={link}>
        <Skeleton className="h-32 w-full" />
      </WidgetCard>
    )
  }
  if (isError || !data) {
    return (
      <WidgetCard title={t('widgets.freeToSpend.title')} action={link}>
        <Failed onRetry={() => void refetch()} />
      </WidgetCard>
    )
  }

  const m = (value: string | number) => money(Number(value), data.currency)
  const free = Number(data.free)
  const spent = Number(data.spent_so_far)
  const short = free < 0
  const nextMonthName = day(data.next_month).toLocaleDateString(locale, { month: 'long' })
  const nextCycle = Number(data.next_cycle_card)
  const incomingTotal = Number(data.incoming_total)
  const committed = Number(data.committed_so_far ?? 0)

  // What is still to leave the accounts, in the order it happens: goals (no day
  // of their own) first, then bills and fixed payments by date.
  const outflows: Outflow[] = [
    ...data.goals.map((g) => ({
      key: `goal-${g.goal_id}`,
      date: null,
      label: t('widgets.freeToSpend.goals'),
      hint: g.name,
      amount: Number(g.amount),
    })),
    ...data.bills.map((b) => ({
      key: `bill-${b.account_id}-${b.due_date}`,
      date: b.due_date,
      label: t('widgets.freeToSpend.bill', { name: b.account_name }),
      amount: Number(b.amount),
    })),
    ...data.commitments.map((c, i) => ({
      key: `commitment-${i}-${c.date}`,
      date: c.date,
      label: c.name,
      amount: Number(c.amount),
    })),
  ].sort((x, y) => (x.date ?? '').localeCompare(y.date ?? ''))

  // A long month folds the last stops into one line the person can open.
  const folds = !expanded && outflows.length > VISIBLE_STOPS + 1
  const shown = folds ? outflows.slice(0, VISIBLE_STOPS) : outflows
  const folded = folds ? outflows.slice(VISIBLE_STOPS) : []
  const start = Number(data.available_now)
  const share = (value: number) => (start > 0 ? Math.min(100, Math.max(0, (value / start) * 100)) : 0)
  // What is left in the accounts after each stop.
  const stops = shown.map((o, i) => ({
    ...o,
    left: start - shown.slice(0, i + 1).reduce((sum, x) => sum + x.amount, 0),
  }))
  const foldedTotal = folded.reduce((sum, o) => sum + o.amount, 0)

  return (
    <WidgetCard title={t('widgets.freeToSpend.title')} action={link}>
      <div className="grid gap-8 @2xl:grid-cols-[5fr_7fr]">
        <div className="min-w-0 space-y-4">
          <div>
            <p className="text-xs text-muted-foreground">{t('widgets.freeToSpend.basis', { date: shortDay(data.month_end) })}</p>
            {short ? (
              <>
                <p className="mt-1 text-4xl font-extrabold tabular-nums text-rose-600 dark:text-rose-400">
                  {t('widgets.freeToSpend.short', { amount: m(Math.abs(free)) })}
                </p>
                <p className="mt-1 text-sm text-muted-foreground">{t('widgets.freeToSpend.shortHint')}</p>
              </>
            ) : (
              <>
                <p className="mt-1 text-4xl font-extrabold tabular-nums text-foreground">{m(free)}</p>
                {data.per_day !== null && (
                  <p className="mt-1 text-sm text-muted-foreground">
                    {t('widgets.freeToSpend.perDay', { amount: m(data.per_day), days: data.days_left })}
                  </p>
                )}
              </>
            )}
          </div>

          {nextCycle > 0 && (
            <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
              <span className="font-semibold">{t('widgets.freeToSpend.nextCycle', { amount: m(nextCycle), month: nextMonthName })}</span>
            </p>
          )}

          <div className="rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
            <p>{t('widgets.freeToSpend.spent')}: <strong className="font-semibold text-foreground tabular-nums">{m(spent)}</strong></p>
            {committed > 0 && (
              <p className="mt-0.5">{t('widgets.freeToSpend.committed', { amount: m(committed) })}</p>
            )}
          </div>

          {incomingTotal > 0 && data.free_with_incoming !== null && (
            <p className="rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm">
              {t('widgets.freeToSpend.incoming', {
                amount: m(incomingTotal),
                date: shortDay(data.month_end),
                items: data.incoming.map((i) => `${i.name}, ${shortDay(i.date)}`).join(' · '),
                total: m(data.free_with_incoming),
              })}
            </p>
          )}

          {(data.awaiting ?? []).length > 0 && (
            <p className="rounded-lg border border-dashed border-border px-3 py-2 text-sm text-muted-foreground" data-testid="free-to-spend-awaiting">
              {t('widgets.freeToSpend.awaiting', {
                items: (data.awaiting ?? []).map((a) => `${a.name} ${m(Number(a.amount))}`).join(' · '),
              })}
            </p>
          )}
        </div>

        <div className="min-w-0">
          <h3 className="mb-2 text-sm font-semibold">{t('widgets.freeToSpend.ahead')}</h3>
          <ol>
            <Stop
              date={shortDay(data.today)}
              dot="bg-slate-400 dark:bg-slate-500"
              label={t('widgets.freeToSpend.available')}
              bar={100}
              barClass="bg-slate-300 dark:bg-slate-600"
              amount={m(start)}
              first
            />
            {stops.map((o) => (
              <Stop
                key={o.key}
                date={o.date ? shortDay(o.date) : ''}
                dot="bg-amber-500"
                label={o.label}
                hint={o.hint}
                bar={share(o.left)}
                barClass="bg-slate-300 dark:bg-slate-600"
                amount={`− ${m(o.amount)}`}
                amountClass="text-amber-700 dark:text-amber-400"
                left={t('widgets.freeToSpend.left', { amount: m(o.left) })}
              />
            ))}
            {folded.length > 0 && (
              <Stop
                date={folded[0].date ? shortDay(folded[0].date) : ''}
                dot="border border-border bg-background"
                label={
                  <button
                    type="button"
                    aria-expanded={false}
                    onClick={() => setExpanded(true)}
                    className="-ms-1 min-h-9 rounded px-1 text-start text-sm font-semibold text-primary focus-visible:outline-none focus-visible:ring-[2px] focus-visible:ring-ring/30"
                  >
                    {t('widgets.freeToSpend.more', { n: folded.length, date: shortDay(data.month_end) })} ▾
                  </button>
                }
                hint={folded.map((o) => o.label).join(' · ')}
                bar={share(free)}
                barClass="bg-slate-300 dark:bg-slate-600"
                amount={`− ${m(foldedTotal)}`}
                amountClass="text-amber-700 dark:text-amber-400"
              />
            )}
            <Stop
              date={shortDay(data.month_end)}
              dot={short ? 'size-4 bg-rose-500' : 'size-4 bg-emerald-500'}
              label={<strong>{t('widgets.freeToSpend.free')}</strong>}
              bar={share(free)}
              barClass={short ? 'bg-rose-500' : 'bg-emerald-500'}
              amount={short ? `− ${m(Math.abs(free))}` : m(free)}
              amountClass={short ? 'text-rose-600 dark:text-rose-400' : 'text-emerald-600 dark:text-emerald-400'}
              last
            />
          </ol>
          {expanded && outflows.length > VISIBLE_STOPS + 1 && (
            <button
              type="button"
              aria-expanded
              onClick={() => setExpanded(false)}
              className="mt-1 min-h-9 text-xs font-medium text-primary focus-visible:outline-none focus-visible:ring-[2px] focus-visible:ring-ring/30"
            >
              {t('widgets.freeToSpend.hide')}
            </button>
          )}
          <p className="mt-2 text-xs text-muted-foreground">{t('widgets.freeToSpend.footnote')}</p>
        </div>
      </div>
    </WidgetCard>
  )
}

/** The stops shown before the rest fold into one line. */
const VISIBLE_STOPS = 4

interface Outflow {
  key: string
  date: string | null
  label: string
  hint?: string
  amount: number
}

/**
 * One stop of the line: the day, a dot on the line, what leaves, a bar for what
 * is left after it and the amount. The line runs behind the dots, from the
 * first stop to the last.
 */
function Stop({
  date, dot, label, hint, bar, barClass, amount, amountClass = '', left, first, last,
}: {
  date: string
  dot: string
  label: ReactNode
  hint?: string
  bar: number
  barClass: string
  amount: string
  amountClass?: string
  left?: string
  first?: boolean
  last?: boolean
}) {
  return (
    <li
      className={cn(
        'relative grid min-h-14 grid-cols-[3rem_1.25rem_minmax(0,1fr)_8.5rem] items-center gap-x-2 @md:grid-cols-[3rem_1.25rem_minmax(0,1fr)_minmax(3rem,6rem)_8.5rem]',
        "before:absolute before:start-[4.0625rem] before:w-0.5 before:bg-border before:content-['']",
        first ? 'before:top-1/2 before:bottom-0' : last ? 'before:top-0 before:bottom-1/2' : 'before:inset-y-0',
      )}
    >
      <span className="text-end text-xs font-semibold tabular-nums text-muted-foreground">{date}</span>
      <span className="relative z-10 flex justify-center">
        <span aria-hidden className={cn('size-3 rounded-full ring-2 ring-card', dot)} />
      </span>
      <div className="min-w-0 py-1.5 text-sm">
        <div className="truncate">{label}</div>
        {hint && <p className="truncate text-xs text-muted-foreground">{hint}</p>}
      </div>
      <div aria-hidden className="hidden h-2 overflow-hidden rounded-full bg-muted @md:block">
        <div className={cn('h-full rounded-full', barClass)} style={{ width: `${bar}%` }} />
      </div>
      <div className={cn('text-end text-sm font-bold tabular-nums whitespace-nowrap', amountClass)}>
        {amount}
        {left && <p className="text-[11px] font-normal text-muted-foreground">{left}</p>}
      </div>
    </li>
  )
}
