import { useTranslation } from 'react-i18next'

import { cn } from '@/lib/utils'
import type { CashPlan, CashPlanEvent, CashPlanSheetLine } from '@/types'

import { DoneList } from '@/components/reports/cash-plan-sheet'

type Money = (v: string | number | null | undefined) => string

/** The month under way day by day, read with the month's cash sheet: each
 *  coming day with something on it and the money left at its end, what the
 *  month still holds with no day, and what already happened. */
export function CashPlanDays({ plan, money, dayOf }: { plan: CashPlan; money: Money; dayOf: (iso: string) => string }) {
  const { t } = useTranslation()
  const month = plan.months[0]
  const sheet = month?.sheet ?? []
  const balanceOn = new Map(plan.days.map((d) => [d.date, d.balance]))
  // A dated flow in a budgeted category is named after that budget.
  const budgetOf = new Map(
    sheet.filter((l) => l.kind === 'budget').map((l) => [l.key.slice('budget:'.length), l.name ?? '']),
  )
  const byDay = new Map<string, CashPlanEvent[]>()
  for (const e of plan.agenda) {
    if (e.done || e.date <= plan.today) continue
    byDay.set(e.date, [...(byDay.get(e.date) ?? []), e])
  }
  const coming = [...plan.days].filter((d) => !d.actual)
  const lowest = coming.reduce<(typeof coming)[number] | null>(
    (low, d) => (low === null || Number(d.balance) < Number(low.balance) ? d : low),
    null,
  )
  const undated = sheet.filter((l) => Number(l.undated ?? 0) > 0)
  const perDay =
    coming.length > 0
      ? undated.reduce((sum, l) => sum + (l.direction === 'inflow' ? 1 : -1) * Number(l.undated), 0) / coming.length
      : 0

  return (
    <div className="space-y-4" data-testid="cash-plan-days">
      <div>
        <p className="text-sm font-medium">{t('cashPlan.nextDays')}</p>
        <p className="text-xs text-muted-foreground">{t('cashPlan.nextDaysHint')}</p>
        {byDay.size === 0 ? (
          <p className="py-3 text-sm text-muted-foreground">{t('cashPlan.nextDaysEmpty')}</p>
        ) : (
          <ul className="mt-2 divide-y divide-border">
            {[...byDay.entries()].map(([date, events]) => {
              const low = lowest?.date === date
              return (
                <li
                  key={date}
                  className={cn('grid grid-cols-[3.5rem_1fr_8rem] items-start gap-3 py-2', low && 'rounded-md bg-rose-50 dark:bg-rose-500/10')}
                  data-testid="cash-plan-day"
                >
                  <span className="ps-1 text-sm font-semibold">{dayOf(date)}</span>
                  <ul className="space-y-0.5 text-sm">
                    {events.map((e, n) => (
                      <li key={`${e.name}-${n}`} className="flex justify-between gap-3">
                        <span className="min-w-0">
                          {e.name}
                          <Tag>{(e.category_id && budgetOf.get(e.category_id)) || t(`cashPlan.kind_${e.kind}`)}</Tag>
                        </span>
                        <span className={cn('shrink-0 tabular-nums', e.direction === 'inflow' && 'text-emerald-700 dark:text-emerald-400')}>
                          {e.direction === 'inflow' ? '+' : '−'}
                          {e.estimated ? '~' : ''}
                          {money(e.amount)}
                        </span>
                      </li>
                    ))}
                  </ul>
                  <span className="pe-1 text-end">
                    <span className={cn('block text-sm font-semibold tabular-nums', Number(balanceOn.get(date)) < 0 && 'text-rose-600 dark:text-rose-400')}>
                      {money(balanceOn.get(date))}
                    </span>
                    <span className="block text-[11px] text-muted-foreground">{low ? t('cashPlan.lowestDay') : t('cashPlan.endOfDay')}</span>
                  </span>
                </li>
              )
            })}
          </ul>
        )}
      </div>

      {undated.length > 0 && (
        <div className="rounded-lg bg-muted/50 px-3 py-2.5" data-testid="cash-plan-undated">
          <p className="text-sm font-medium">{t('cashPlan.undated')}</p>
          <p className="text-xs text-muted-foreground">
            {t(perDay < 0 ? 'cashPlan.undatedHintOut' : 'cashPlan.undatedHintIn', { amount: money(Math.abs(perDay)) })}
          </p>
          <ul className="mt-1.5 space-y-0.5 text-sm">
            {undated.map((l) => (
              <li key={l.key} className="flex justify-between gap-3">
                <span>
                  {lineName(l, t)}
                  <Tag>{l.kind === 'outside' ? t('cashPlan.tagAverage') : t('cashPlan.tagBudget')}</Tag>
                </span>
                <span className={cn('tabular-nums', l.direction === 'inflow' && 'text-emerald-700 dark:text-emerald-400')}>
                  {l.direction === 'inflow' ? '+' : '−'}
                  {l.kind === 'outside' ? '~' : ''}
                  {money(l.undated)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {month && (
        <div className="text-xs">
          <DoneList month={month} money={money} dayOf={dayOf} />
        </div>
      )}
    </div>
  )
}

function lineName(line: CashPlanSheetLine, t: (key: string) => string) {
  if (line.kind === 'outside') return line.direction === 'inflow' ? t('cashPlan.outsideIn') : t('cashPlan.outsideOut')
  return line.name ?? t('cashPlan.uncategorized')
}

function Tag({ children }: { children: React.ReactNode }) {
  return <span className="ms-1.5 rounded bg-muted px-1.5 py-px text-[10px] font-normal text-muted-foreground">{children}</span>
}
