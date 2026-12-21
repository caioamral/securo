import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'

import { groups as groupsApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import type { PersonBreakdown } from '@/types'
import { Skeleton } from '@/components/ui/skeleton'

const BADGE = 'ms-2 inline-block rounded-full px-2 py-px text-[11px]'

/** What counts in one person's balance, what is still to come by bill and how the
 *  balance moves if all of it arrives (ADR 0207). Read only: it explains the
 *  balance the card shows, it never changes it. */
export function PeopleBreakdownPanel({ memberId }: { memberId: string }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { data, isLoading } = useQuery({
    queryKey: ['people-breakdown'],
    queryFn: () => groupsApi.peopleBreakdown(),
    staleTime: 60_000,
  })
  if (isLoading) return <Skeleton className="mt-3 h-24 w-full" />
  const person: PersonBreakdown | undefined = data?.people.find((p) => p.member_id === memberId)
  if (!data || !person) return null
  const money = (v: string, currency = data.currency) => formatCurrency(Number(v), currency, locale)
  const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(locale)
  const empty = person.items.length === 0 && person.bills.length === 0

  return (
    <div className="mt-3 space-y-4 border-t border-border pt-3 text-sm" data-testid={`breakdown-${memberId}`}>
      {empty && <p className="text-muted-foreground">{t('people.breakdown_nothingOpen')}</p>}

      {person.items.length > 0 && (
        <section>
          <div className="mb-1 flex items-baseline justify-between gap-2">
            <h3 className="text-xs font-semibold">{t('people.breakdown_countingTitle')}</h3>
            <span className="text-xs text-muted-foreground">
              {t('people.breakdown_countingCount', { count: person.items.filter((i) => !i.other).length })}
            </span>
          </div>
          <ul className="divide-y divide-border rounded-lg border border-border">
            {person.items.map((item, i) => (
              <li key={`${item.transaction_id ?? 'other'}-${i}`} className="flex items-start justify-between gap-3 px-3 py-2">
                <div className="min-w-0">
                  <div className="truncate">{item.other ? t('people.breakdown_otherLine') : item.description}</div>
                  <div className="text-xs text-muted-foreground">
                    {item.date ? day(item.date) : null}
                    {item.share_pct ? ` · ${Number(item.share_pct)}%` : null}
                    {item.partial ? ` · ${t('people.breakdown_partialRow')}` : null}
                    {item.currency !== data.currency ? ` · ${money(item.amount, item.currency)}` : null}
                  </div>
                </div>
                <div className="shrink-0 tabular-nums">{money(item.amount_default)}</div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {person.bills.length > 0 && (
        <section>
          <h3 className="text-xs font-semibold">{t('people.breakdown_upcomingTitle')}</h3>
          <p className="mb-2 text-xs text-muted-foreground">{t('people.breakdown_upcomingHint')}</p>
          <div className="space-y-2">
            {person.bills.map((bill) => (
              <div key={`${bill.account_id}-${bill.due_date}`} className="overflow-hidden rounded-lg border border-dashed border-border">
                <div className="flex items-center justify-between gap-2 bg-muted/50 px-3 py-1.5 text-xs font-semibold">
                  <span>
                    {t('people.breakdown_billTitle', { card: bill.account_name, date: day(bill.due_date) })}
                    {bill.open && (
                      <span className="ms-1 font-normal text-muted-foreground">({t('people.breakdown_openBill')})</span>
                    )}
                  </span>
                  <span className="tabular-nums">{money(bill.total_default)}</span>
                </div>
                {bill.items.map((it) => (
                  <div key={`${it.description}-${it.number}`} className="flex items-center justify-between gap-3 border-t border-border px-3 py-2">
                    <span>
                      {it.description} {it.number}/{it.total}
                      {it.late && <span className={`${BADGE} bg-orange-100 text-orange-800`}>{t('people.breakdown_lateTag')}</span>}
                      {!it.late && it.follows_previous && (
                        <span className={`${BADGE} bg-emerald-100 text-emerald-800`}>{t('people.breakdown_followsTag')}</span>
                      )}
                      {it.share_pct ? <span className="ms-2 text-xs text-muted-foreground">{Number(it.share_pct)}%</span> : null}
                    </span>
                    <span className="tabular-nums">{money(it.amount_default)}</span>
                  </div>
                ))}
              </div>
            ))}
          </div>
          {Number(person.later_total) !== 0 && (
            <p className="mt-2 text-xs text-muted-foreground">
              {t('people.breakdown_thenLater', { amount: money(person.later_total) })}
            </p>
          )}
        </section>
      )}

      {person.path.length > 0 && (
        <section>
          <h3 className="mb-1 text-xs font-semibold">{t('people.breakdown_pathTitle')}</h3>
          <table className="w-full text-sm">
            <thead className="text-xs text-muted-foreground">
              <tr>
                <th className="py-1 text-start font-medium">{t('people.breakdown_pathWhen')}</th>
                <th className="py-1 text-end font-medium">{t('people.breakdown_pathChange')}</th>
                <th className="py-1 text-end font-medium">{t('people.breakdown_pathBalance')}</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              <tr className="border-t border-border">
                <td className="py-1">{t('people.breakdown_pathToday')}</td>
                <td aria-hidden="true">{" "}</td>
                <td className="py-1 text-end font-semibold">{money(person.balance)}</td>
              </tr>
              {person.path.map((step) => (
                <tr key={step.due_date} className="border-t border-border">
                  <td className="py-1">{t('people.breakdown_pathAfterDate', { date: day(step.due_date) })}</td>
                  <td className="py-1 text-end text-muted-foreground">
                    {Number(step.delta) >= 0 ? '+ ' : '− '}
                    {money(String(Math.abs(Number(step.delta))))}
                  </td>
                  <td className="py-1 text-end font-semibold">{money(step.balance)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {data.unconverted.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {t('people.breakdown_unconvertedNote', { currencies: data.unconverted.join(', ') })}
        </p>
      )}
    </div>
  )
}
