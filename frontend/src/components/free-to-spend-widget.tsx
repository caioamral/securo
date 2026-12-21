import { useState } from 'react'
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
  const [open, setOpen] = useState(true)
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
  const spentShare = !short && spent + free > 0 ? Math.round((spent / (spent + free)) * 100) : 100
  const nextMonthName = day(data.next_month).toLocaleDateString(locale, { month: 'long' })
  const nextCycle = Number(data.next_cycle_card)
  const incomingTotal = Number(data.incoming_total)
  const committed = Number(data.committed_so_far ?? 0)

  const rows: { key: string; label: string; hint?: string; value: string }[] = [
    { key: 'available', label: t('widgets.freeToSpend.available'), value: `+ ${m(data.available_now)}` },
  ]
  if (Number(data.bills_total) > 0) {
    rows.push({
      key: 'bills',
      label: t('widgets.freeToSpend.bills', { date: shortDay(data.month_end) }),
      hint: data.bills.map((b) => `${b.account_name} (${shortDay(b.due_date)})`).join(' · '),
      value: `− ${m(data.bills_total)}`,
    })
  }
  if (Number(data.commitments_total) > 0) {
    rows.push({
      key: 'commitments',
      label: t('widgets.freeToSpend.commitments'),
      hint: data.commitments.map((c) => `${c.name} (${shortDay(c.date)})`).join(' · '),
      value: `− ${m(data.commitments_total)}`,
    })
  }
  if (Number(data.goals_total) > 0) {
    rows.push({
      key: 'goals',
      label: t('widgets.freeToSpend.goals'),
      hint: data.goals.map((g) => g.name).join(' · '),
      value: `− ${m(data.goals_total)}`,
    })
  }

  return (
    <WidgetCard title={t('widgets.freeToSpend.title')} action={link}>
      <div className="grid gap-6 @2xl:grid-cols-2">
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

          {/* Two labelled figures, each with the colour of its share of the
              bar below, so the bar reads as a legend-backed split and not as
              a slider. */}
          <div className="rounded-xl border border-border bg-muted/30 p-3">
            <div className="grid grid-cols-2 divide-x divide-border">
              <div className="min-w-0 pe-3">
                <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <span aria-hidden className="size-2 shrink-0 rounded-full bg-slate-400 dark:bg-slate-500" />
                  {t('widgets.freeToSpend.spent')}
                </p>
                <p className="mt-0.5 truncate text-lg font-bold tabular-nums">{m(spent)}</p>
              </div>
              <div className="min-w-0 ps-3">
                <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <span aria-hidden className="size-2 shrink-0 rounded-full bg-emerald-500" />
                  {t('widgets.freeToSpend.free')}
                </p>
                <p className="mt-0.5 truncate text-lg font-bold tabular-nums">{m(short ? 0 : free)}</p>
              </div>
            </div>
            <div
              role="img"
              aria-label={`${t('widgets.freeToSpend.spent')}: ${m(spent)}. ${t('widgets.freeToSpend.free')}: ${m(short ? 0 : free)}`}
              className="mt-3 flex h-1.5 gap-0.5"
            >
              <div className="rounded-s-sm bg-slate-400 dark:bg-slate-500" style={{ width: `${spentShare}%` }} />
              {spentShare < 100 && <div className="flex-1 rounded-e-sm bg-emerald-500" />}
            </div>
            {committed > 0 && (
              <p className="mt-2.5 text-xs text-muted-foreground">
                {t('widgets.freeToSpend.committed', { amount: m(committed) })}
              </p>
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

          {nextCycle > 0 && (
            <p className="rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm">
              <span className="font-semibold">{t('widgets.freeToSpend.nextCycle', { amount: m(nextCycle), month: nextMonthName })}</span>
            </p>
          )}
        </div>

        <div className="min-w-0">
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
            className="flex min-h-9 w-full items-center justify-between gap-3 text-start text-sm font-semibold"
          >
            <span>{t('widgets.freeToSpend.how')}</span>
            <span className="text-xs font-medium text-primary">{open ? t('widgets.freeToSpend.hide') : t('widgets.freeToSpend.show')}</span>
          </button>
          {open && (
            <div className="mt-1 divide-y divide-border rounded-lg border border-border text-sm">
              {rows.map((row) => (
                <div key={row.key} className="flex justify-between gap-4 px-3 py-2.5">
                  <div className="min-w-0">
                    <p className="font-medium">{row.label}</p>
                    {row.hint && <p className="mt-0.5 text-xs text-muted-foreground">{row.hint}</p>}
                  </div>
                  <p className="whitespace-nowrap font-semibold tabular-nums">{row.value}</p>
                </div>
              ))}
              <div className="flex justify-between gap-4 rounded-b-lg bg-muted/40 px-3 py-2.5 font-bold">
                <p>{t('widgets.freeToSpend.free')}</p>
                <p className={`tabular-nums ${short ? 'text-rose-600 dark:text-rose-400' : ''}`}>{short ? `− ${m(Math.abs(free))}` : m(free)}</p>
              </div>
            </div>
          )}
          <p className="mt-2 text-xs text-muted-foreground">{t('widgets.freeToSpend.footnote')}</p>
        </div>
      </div>
    </WidgetCard>
  )
}
