import { useMemo, useState } from 'react'
import { type Scope } from '@/components/reports/scope-select'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useWorkspace } from '@/contexts/workspace-context'
import { categories as categoriesApi, recurring as recurringApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { CategoryBreakdownCard } from '@/components/category-breakdown-card'
import { EditableName } from '@/components/editable-name'
import { LoadingRegion, SkeletonRows } from '@/components/loading-skeleton'
import { Skeleton } from '@/components/ui/skeleton'
import type { InstallmentPurchase } from '@/types'
import { cn } from '@/lib/utils'

type SortBy = 'largest' | 'endsFirst'

const asDate = (iso: string) => new Date(iso.slice(0, 10) + 'T00:00:00')

/** Purchases paid in installments: what they already take from the coming
 *  months, each purchase's progress, and loans. */
export function InstallmentsOverview({ scope = 'all' }: { scope?: Scope } = {}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { current } = useWorkspace()
  const [sortBy, setSortBy] = useState<SortBy>('largest')

  const { data, isPending } = useQuery({
    queryKey: ['installments-overview', current?.id, scope],
    queryFn: () => recurringApi.installments(scope),
  })

  const { data: categories = [] } = useQuery({ queryKey: ['categories'], queryFn: categoriesApi.list })

  const currency = data?.currency ?? 'BRL'
  const money = (v: string | number | null | undefined, cur = currency) =>
    mask(formatCurrency(Number(v ?? 0), cur, locale))
  const month = (iso: string, opts: Intl.DateTimeFormatOptions = { month: 'short' }) =>
    asDate(iso).toLocaleDateString(dateLocale, opts)
  const monthYear = (iso: string) => month(iso, { month: 'short', year: 'numeric' })

  const purchases = useMemo(() => {
    const list = [...(data?.purchases ?? [])]
    return sortBy === 'largest'
      ? list.sort((a, b) => Number(b.monthly_amount ?? 0) - Number(a.monthly_amount ?? 0))
      : list.sort((a, b) => a.ends_on.localeCompare(b.ends_on))
  }, [data, sortBy])

  const categoryName = (p: InstallmentPurchase) => categories.find((c) => c.id === p.category_id)?.name

  if (!data) return isPending ? <InstallmentsSkeleton /> : null
  const months = data.committed_by_month
  const peak = Math.max(1, ...months.map((m) => Number(m.amount)))
  const first = months[0]
  // What each category takes a month, biggest first, as the subscriptions card does.
  const byCategory = (data.by_category ?? [])
    .map((c) => ({
      name: categories.find((x) => x.id === c.category_id)?.name ?? t('recurringOverview.noCategory'),
      value: Number(c.monthly_amount),
    }))
    .filter((c) => c.value > 0)
    .sort((a, b) => b.value - a.value)
  const monthlyTotal = byCategory.reduce((sum, c) => sum + c.value, 0)

  return (
    <div className="space-y-4">
      {data.unconverted_currencies.length > 0 && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-2 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
          {t('recurringOverview.unconverted', { currencies: data.unconverted_currencies.join(', ') })}
        </p>
      )}
      {purchases.length === 0 ? (
        <div className="rounded-xl border border-border bg-card p-5 text-sm text-muted-foreground">
          {t('recurringOverview.noInstallments')}
        </div>
      ) : (
        <>
          <div className="rounded-xl border border-border bg-card p-5 space-y-4">
            {first && (
              <div>
                <p className="text-sm text-muted-foreground">
                  {t('recurringOverview.committedIn', { month: month(first.month, { month: 'long' }) })}
                </p>
                <p className="text-4xl font-bold tabular-nums">{money(first.amount)}</p>
              </div>
            )}
            <div className="grid grid-cols-2 gap-3">
              <div className="rounded-lg bg-muted/60 p-3">
                <p className="text-xs text-muted-foreground">{t('recurringOverview.installmentsCount')}</p>
                <p className="text-lg font-semibold">{purchases.length}</p>
              </div>
              {data.last_ends_on && (
                <div className="rounded-lg bg-muted/60 p-3">
                  <p className="text-xs text-muted-foreground">{t('recurringOverview.lastEnds')}</p>
                  <p className="text-lg font-semibold">{monthYear(data.last_ends_on)}</p>
                </div>
              )}
            </div>
            <div className="space-y-1.5">
              <p className="text-sm font-medium">{t('recurringOverview.nextMonths')}</p>
              {months.map((m) => (
                <div key={m.month} className="flex items-center gap-3 text-sm">
                  <span className="w-10 text-muted-foreground">{month(m.month)}</span>
                  <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-muted">
                    <div className="h-full rounded-full bg-primary" style={{ width: `${(Number(m.amount) / peak) * 100}%` }} />
                  </div>
                  <span className="w-28 text-right font-medium tabular-nums">{money(m.amount)}</span>
                </div>
              ))}
              <p className="pt-1 text-xs text-muted-foreground">{t('recurringOverview.nextMonthsHint')}</p>
            </div>
          </div>

          {byCategory.length > 0 && (
            <CategoryBreakdownCard
              label={t('recurringOverview.installmentsPerMonth')}
              total={money(monthlyTotal)}
              chip={t('recurringOverview.purchasesCount', { count: purchases.length })}
              noteLabel={t('recurringOverview.leftToPay')}
              note={money(data.remaining_total)}
              slices={byCategory}
              money={(value) => money(value)}
            />
          )}

          <div className="rounded-xl border border-border bg-card">
            <div className="flex flex-wrap items-center justify-between gap-2 px-5 pt-4">
              <p className="text-sm font-medium">{t('recurringOverview.purchases')}</p>
              <p className="text-xs text-muted-foreground">
                {t('recurringOverview.leftInTotal', { amount: money(data.remaining_total) })}
              </p>
            </div>
            <div className="flex items-center justify-between gap-2 px-5 py-3">
              <span className="text-xs text-muted-foreground">{t('recurringOverview.sortBy')}</span>
              <div className="flex rounded-lg bg-muted p-0.5 text-xs" role="group">
                {(['largest', 'endsFirst'] as SortBy[]).map((key) => (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={sortBy === key}
                    onClick={() => setSortBy(key)}
                    className={cn('rounded-md px-3 py-1', sortBy === key && 'bg-card font-medium shadow-sm')}
                  >
                    {t(`recurringOverview.sort_${key}`)}
                  </button>
                ))}
              </div>
            </div>
            <ul className="divide-y divide-border border-t border-border">
              {purchases.map((p) => (
                <li key={p.key} className="flex items-center justify-between gap-4 px-5 py-3">
                  <div className="min-w-0 flex-1">
                    <EditableName
                      scope="installment"
                      itemKey={p.key}
                      original={p.description}
                      displayName={p.display_name}
                      className="truncate text-sm font-medium"
                    />
                    {categoryName(p) && <p className="text-xs text-muted-foreground">{categoryName(p)}</p>}
                    <p className="text-xs text-muted-foreground">
                      {t('recurringOverview.progress', {
                        paid: p.paid_installments,
                        total: p.total_installments,
                        end: monthYear(p.ends_on),
                      })}
                    </p>
                    <div className="mt-1.5 h-1.5 max-w-xs overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full rounded-full bg-foreground/70"
                        style={{ width: `${(p.paid_installments / p.total_installments) * 100}%` }}
                      />
                    </div>
                  </div>
                  <p className="text-sm font-semibold tabular-nums whitespace-nowrap">
                    {money(p.installment_amount, p.currency)}
                    <span className="text-xs font-normal text-muted-foreground">{t('recurringOverview.perMonthSuffix')}</span>
                  </p>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}

      {data.loans.length > 0 && (
        <div className="rounded-xl border border-border bg-card">
          <p className="flex justify-between px-5 pt-4 text-sm font-medium">
            {t('recurringOverview.loans')}
            <span className="text-xs font-normal text-muted-foreground">{t('recurringOverview.perMonthShort')}</span>
          </p>
          <ul className="divide-y divide-border">
            {data.loans.map((loan) => (
              <li key={loan.account_id} className="flex items-center justify-between gap-4 px-5 py-3">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">{loan.name}</p>
                  {loan.payments_made != null && loan.total_payments && (
                    <>
                      <p className="text-xs text-muted-foreground">
                        {loan.payoff_date
                          ? t('recurringOverview.progress', {
                              paid: loan.payments_made,
                              total: loan.total_payments,
                              end: monthYear(loan.payoff_date),
                            })
                          : t('recurringOverview.progressNoEnd', { paid: loan.payments_made, total: loan.total_payments })}
                      </p>
                      <div className="mt-1.5 h-1.5 max-w-xs overflow-hidden rounded-full bg-muted">
                        <div
                          className="h-full rounded-full bg-foreground/70"
                          style={{ width: `${(loan.payments_made / loan.total_payments) * 100}%` }}
                        />
                      </div>
                    </>
                  )}
                </div>
                {loan.monthly_payment != null && (
                  <p className="text-sm font-semibold tabular-nums whitespace-nowrap">
                    {money(loan.monthly_payment, loan.currency)}
                    <span className="text-xs font-normal text-muted-foreground">{t('recurringOverview.perMonthSuffix')}</span>
                  </p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

/** The tab's shape while the installments load: the amount committed next
 *  month with the bars of the months after it, then the purchases. */
function InstallmentsSkeleton() {
  return (
    <LoadingRegion className="space-y-4" testId="installments-skeleton">
      <div className="space-y-4 rounded-xl border border-border bg-card p-5">
        <div className="space-y-2">
          <Skeleton className="h-3.5 w-40" />
          <Skeleton className="h-9 w-44" />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Skeleton className="h-14 rounded-lg" />
          <Skeleton className="h-14 rounded-lg" />
        </div>
        <div className="space-y-2">
          {['w-full', 'w-4/5', 'w-3/5', 'w-2/5', 'w-1/4'].map((w) => (
            <div key={w} className="flex items-center gap-3">
              <Skeleton className="h-3 w-10 shrink-0" />
              <div className="flex-1">
                <Skeleton className={`h-2.5 rounded-full ${w}`} />
              </div>
              <Skeleton className="h-3 w-20 shrink-0" />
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
