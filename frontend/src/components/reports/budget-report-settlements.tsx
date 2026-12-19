import { useTranslation } from 'react-i18next'

import { cn } from '@/lib/utils'
import { upperFirst } from '@/lib/utils'
import type { PersonSettlement } from '@/types'

type Money = (v: string | number | null | undefined) => string

/** Settlements with people (ADR 0177): for each person you split with, month by
 *  month over the months the screen shows, what was expected (the splits of their
 *  window, the cash plan's projection when their pay day is ahead), what they paid
 *  back, and at the end of the period what is still missing. A person with no pay
 *  day has nothing expected: only what they still owe. */
export function BudgetReportSettlements({
  settlements,
  money,
  monthOf,
  dayOf,
}: {
  settlements: PersonSettlement[]
  money: Money
  /** A month's short name, for the columns of the six-month view. */
  monthOf: (iso: string) => string
  /** A pay date as "5 Dec". */
  dayOf: (iso: string) => string
}) {
  const { t } = useTranslation()
  if (settlements.length === 0) return null
  const single = settlements[0].months.length === 1
  const months = settlements[0].months.map((m) => m.month)
  // The column of what you paid them only shows when someone was paid in the period.
  const anyPaid = settlements.some((p) => p.months.some((m) => Number(m.paid ?? 0) > 0))
  return (
    <div
      className="overflow-x-auto rounded-xl border border-border border-t-[3px] border-t-sky-500 bg-card p-4 text-sm"
      data-testid="budget-report-settlements"
    >
      <div className="mb-1 flex flex-wrap items-center gap-x-2">
        <i className="inline-block h-2.5 w-2.5 rounded-full bg-sky-500" aria-hidden="true" />
        <h3 className="text-[15px] font-semibold">{t('budgetReport.settlements.title')}</h3>
      </div>
      <p className="mb-2 text-xs text-muted-foreground">{t('budgetReport.settlements.hint')}</p>
      <table className="w-full min-w-[32rem]">
        <thead>
          <tr className="text-[11px] uppercase tracking-wide text-muted-foreground">
            <th className="pb-2 text-start font-normal">{t('budgetReport.settlements.person')}</th>
            {single ? (
              <>
                <th className="pb-2 text-end font-normal">{t('budgetReport.settlements.expected')}</th>
                <th className="pb-2 text-end font-normal">{t('budgetReport.settlements.received')}</th>
                {anyPaid && <th className="pb-2 text-end font-normal">{t('budgetReport.settlements.paid')}</th>}
              </>
            ) : (
              months.map((m) => (
                <th key={m} className="pb-2 text-end font-normal">
                  {upperFirst(monthOf(m))}
                </th>
              ))
            )}
            <th className="pb-2 ps-3 text-end font-normal">{t('budgetReport.settlements.missing')}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-dashed divide-border">
          {settlements.map((person) => {
            const missing = Number(person.still_missing)
            return (
              <tr key={person.member_id} data-testid="budget-report-settlement">
                <td className="py-1.5 align-top">
                  <p className="font-medium">{person.name}</p>
                  <p className="text-[11px] text-muted-foreground">
                    {person.pays_on_day
                      ? t('budgetReport.settlements.paysOn', { day: person.pays_on_day })
                      : t('budgetReport.settlements.noForecast')}
                  </p>
                </td>
                {single ? (
                  <>
                    <td className="py-1.5 text-end align-top tabular-nums">
                      {person.months[0].expected === null ? '—' : money(person.months[0].expected)}
                      {person.months[0].pay_date && (
                        <span className="block text-[11px] text-muted-foreground">{dayOf(person.months[0].pay_date)}</span>
                      )}
                    </td>
                    <td className="py-1.5 text-end align-top font-semibold tabular-nums">
                      {person.months[0].received === null ? '—' : money(person.months[0].received)}
                    </td>
                    {anyPaid && (
                      <td className="py-1.5 text-end align-top tabular-nums" data-testid="budget-report-settlement-paid">
                        {Number(person.months[0].paid ?? 0) > 0 ? money(person.months[0].paid) : '—'}
                      </td>
                    )}
                  </>
                ) : (
                  person.months.map((m) => (
                    <td key={m.month} className="py-1.5 text-end align-top tabular-nums" data-testid="budget-report-settlement-month">
                      {m.expected === null ? '—' : money(m.expected)}
                      <span className="block whitespace-nowrap text-[11px] text-muted-foreground">
                        {m.received === null ? t('budgetReport.settlements.ahead') : t('budgetReport.settlements.receivedOf', { amount: money(m.received) })}
                      </span>
                      {Number(m.paid ?? 0) > 0 && (
                        <span className="block whitespace-nowrap text-[11px] text-muted-foreground" data-testid="budget-report-settlement-paid">
                          {t('budgetReport.settlements.paidOf', { amount: money(m.paid) })}
                        </span>
                      )}
                    </td>
                  ))
                )}
                <td
                  className={cn('py-1.5 ps-3 text-end align-top font-semibold tabular-nums', missing > 0 && 'text-amber-600 dark:text-amber-400')}
                  data-testid="budget-report-settlement-missing"
                >
                  {missing > 0 ? money(missing) : t('budgetReport.settlements.upToDate')}
                  {missing > 0 && !person.pays_on_day && (
                    <span className="block text-[11px] font-normal text-muted-foreground">{t('budgetReport.settlements.noForecast')}</span>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
