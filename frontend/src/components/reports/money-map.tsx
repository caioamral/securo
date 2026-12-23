import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { AlertCircle, ChevronLeft, ChevronRight } from 'lucide-react'

import { CashflowSankey } from '@/components/reports/CashflowSankey'
import { LoadingRegion, SkeletonRows } from '@/components/loading-skeleton'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { InfoTip, INFO_TIP_TAP_AREA } from '@/components/ui/info-tip'
import { Skeleton } from '@/components/ui/skeleton'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { reports } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { formatCurrency } from '@/lib/format'
import { moneyMapFlows, type MapFlow, type MapTarget } from '@/lib/money-map'
import { SPENDING_TYPE_KEY } from '@/lib/spending-types'
import { cn } from '@/lib/utils'
import type { MoneyMapGroupBy, MoneyMapResponse, SpendingType } from '@/types'

type Money = (value: string | number, currency?: string) => string

const LEGEND = [
  ['reports.income', 'var(--chart-income)'],
  ['reports.expenses', 'var(--chart-expense)'],
  ['reports.mapMoves', 'var(--chart-5)'],
  ['reports.deficit', 'var(--chart-2)'],
] as const

const VIEWS: [MoneyMapGroupBy, string][] = [
  ['category', 'reports.category'],
  ['spending_type', 'spendingType.label'],
  ['nature', 'reports.mapNature'],
]

/** The Money Map (ADR 0223): the period's result, the diagram of where the
 *  money came from and went, and each node opened into its transactions. */
export function MoneyMapView({ from, to, accountIds }: { from: string; to: string; accountIds?: string[] }) {
  const { t } = useTranslation()
  const { mask } = usePrivacyMode()
  const locale = useDisplayLocale()
  const [groupBy, setGroupBy] = useState<MoneyMapGroupBy>('category')
  const { data, isLoading, isPlaceholderData, isError, error, refetch } = useQuery({
    queryKey: ['reports', 'money-map', from, to, accountIds ?? null, groupBy],
    queryFn: () => reports.moneyMap(from, to, groupBy, accountIds),
    // Another view of the same period only redraws the spending.
    placeholderData: (previous, query) =>
      query && String(query.queryKey.slice(2, 5)) === String([from, to, accountIds ?? null]) ? previous : undefined,
  })
  // What was opened: one node, or the nodes folded into "Other".
  const [opened, setOpened] = useState<MapTarget[] | null>(null)
  const currency = data?.currency ?? 'USD'
  const money: Money = (value, of = currency) => mask(formatCurrency(Number(value), of, locale))

  const flows = useMemo(
    () =>
      data
        ? moneyMapFlows(data, {
            contributions: t('reports.mapContributions'),
            withdrawals: t('reports.investmentWithdrawals'),
            uncategorized: t('reports.uncategorized'),
            reversed: (name) => t('reports.mapReversed', { name }),
            grouped: (key) =>
              key === 'untyped' ? t('spendingType.none')
                : key in SPENDING_TYPE_KEY ? t(`spendingType.${SPENDING_TYPE_KEY[key as SpendingType]}`)
                  : t(`reports.mapNatures.${key}`),
          })
        : [],
    [data, t],
  )

  if (isError) {
    return (
      <div className="flex items-center justify-between gap-3 bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/30 rounded-lg px-4 py-2.5 mb-5">
        <div className="flex items-center gap-2.5 min-w-0">
          <AlertCircle size={16} className="shrink-0 text-rose-600 dark:text-rose-400" />
          <span className="text-sm text-rose-900 dark:text-rose-200 truncate">
            {extractApiError(error, t('reports.loadError'))}
          </span>
        </div>
        <button
          type="button"
          onClick={() => refetch()}
          className="shrink-0 text-sm font-semibold text-rose-600 dark:text-rose-400 hover:underline"
        >
          {t('common.retry')}
        </button>
      </div>
    )
  }

  return (
    <>
      <Summary data={isLoading ? undefined : data} money={money} />
      <div className="bg-card rounded-xl border border-border shadow-sm mb-5">
        <div className="px-5 pt-5 pb-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
          <p className="text-sm font-semibold text-foreground">{t('reports.moneyMap')}</p>
          <div
            role="group"
            aria-label={t('reports.mapViewBy')}
            className="flex w-full rounded-lg bg-muted p-0.5 text-xs font-medium sm:w-auto"
          >
            {VIEWS.map(([view, label]) => (
              <button
                key={view}
                type="button"
                aria-pressed={groupBy === view}
                onClick={() => setGroupBy(view)}
                className={cn(
                  'min-h-11 flex-1 whitespace-nowrap rounded-md px-3 transition-colors sm:min-h-8',
                  groupBy === view
                    ? 'bg-primary text-primary-foreground'
                    : 'text-muted-foreground hover:bg-card hover:text-foreground',
                )}
              >
                {t(label)}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 min-w-0">
            {LEGEND.map(([label, color]) => (
              <div key={label} className="flex items-center gap-1.5">
                <div className="w-2 h-2 rounded-full" style={{ backgroundColor: color }} />
                <span className="text-[11px] text-muted-foreground">{t(label)}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="px-3 pb-5">
          {isLoading || !data ? (
            <div className="px-2"><Skeleton className="h-[380px] w-full" /></div>
          ) : (
            <CashflowSankey
              composition={flows}
              currency={currency}
              locale={locale}
              onSelect={(items) => {
                if (!isPlaceholderData) setOpened((items as MapFlow[]).map((item) => item.target))
              }}
            />
          )}
          {data && (data.round_trip_count > 0 || data.unconverted_currencies.length > 0) && (
            <div className="space-y-1 px-2 pt-3 text-xs text-muted-foreground">
              {data.round_trip_count > 0 && (
                <p data-testid="money-map-round-trips">
                  {t('reports.mapRoundTrips', { amount: money(data.round_trips) })}
                </p>
              )}
              {data.unconverted_currencies.length > 0 && (
                <p>
                  {t('people.breakdown_unconvertedNote', { currencies: data.unconverted_currencies.join(', ') })}
                </p>
              )}
            </div>
          )}
        </div>
      </div>
      <TargetDialog
        targets={opened}
        groupBy={groupBy}
        from={from}
        to={to}
        accountIds={accountIds}
        money={money}
        onClose={() => setOpened(null)}
      />
    </>
  )
}

function Summary({ data, money }: { data?: MoneyMapResponse; money: Money }) {
  const { t } = useTranslation()
  if (!data) {
    return (
      <div className="bg-card rounded-xl border border-border shadow-sm mb-5 px-5 py-4 flex flex-wrap items-center gap-8">
        <Skeleton className="h-20 w-48" />
        <div className="flex flex-wrap gap-6">
          {[0, 1, 2].map((i) => <Skeleton key={i} className="h-12 w-28" />)}
        </div>
      </div>
    )
  }
  const cameBack = Number(data.withdrawals) + Number(data.moved_in)
  const setAside = Number(data.contributions) + Number(data.moved_out)
  const surplus = Number(data.surplus)
  const figures: { label: string; value: number; color: string }[] = [
    { label: t('reports.income'), value: Number(data.income), color: 'var(--chart-income)' },
    { label: t('reports.expenses'), value: Number(data.expenses), color: 'var(--chart-expense)' },
    ...(cameBack ? [{ label: t('reports.mapCameBack'), value: cameBack, color: 'var(--chart-5)' }] : []),
    ...(setAside ? [{ label: t('reports.mapSetAside'), value: setAside, color: 'var(--chart-5)' }] : []),
    {
      label: t(surplus < 0 ? 'reports.deficit' : 'reports.surplus'),
      value: Math.abs(surplus),
      color: surplus < 0 ? 'var(--chart-2)' : 'var(--chart-income)',
    },
  ]
  return (
    <div className="bg-card rounded-xl border border-border shadow-sm mb-5" data-testid="money-map-summary">
      <div className="px-5 py-4 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 mb-0.5">
            <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">{t('reports.mapResult')}</p>
            <InfoTip
              className="max-w-sm"
              label={
                <span className="block space-y-1.5">
                  {['mapHowResult', 'mapHowSurplus', 'mapHowCard', 'mapHowShare', 'mapHowMoves', 'mapHowNature'].map((key) => (
                    <span key={key} className="block">{t(`reports.${key}`)}</span>
                  ))}
                </span>
              }
            >
              <button
                type="button"
                aria-label={t('reports.mapHow')}
                className={`${INFO_TIP_TAP_AREA} inline-flex items-center justify-center w-3.5 h-3.5 rounded-full bg-muted text-muted-foreground hover:bg-primary hover:text-primary-foreground transition-colors text-[9px] font-bold leading-none`}
              >
                ?
              </button>
            </InfoTip>
          </div>
          <p className="text-2xl sm:text-3xl font-bold tabular-nums text-foreground whitespace-nowrap" data-testid="reports-headline">
            {money(data.result)}
          </p>
          <p className="text-xs text-muted-foreground mt-0.5">{t('reports.mapResultNote')}</p>
        </div>
        <div className="flex flex-wrap gap-x-6 gap-y-3">
          {figures.map((figure) => (
            <div key={figure.label} className="min-w-0">
              <div className="flex items-center gap-1.5 mb-0.5">
                <div className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: figure.color }} />
                <p className="text-xs font-medium text-muted-foreground">{figure.label}</p>
              </div>
              <p className="text-lg font-bold tabular-nums text-foreground whitespace-nowrap">{money(figure.value)}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

function TargetDialog({
  targets,
  groupBy,
  from,
  to,
  accountIds,
  money,
  onClose,
}: {
  targets: MapTarget[] | null
  groupBy: MoneyMapGroupBy
  from: string
  to: string
  accountIds?: string[]
  money: Money
  onClose: () => void
}) {
  // Kept while the dialog closes, so it does not empty on the way out.
  const [shown, setShown] = useState<MapTarget[] | null>(targets)
  const [picked, setPicked] = useState<MapTarget | null>(null)
  if (targets && targets !== shown) {
    setShown(targets)
    setPicked(null)
  }
  const { t } = useTranslation()
  const dateLocale = useDateLocale()
  const day = (iso: string) =>
    new Date(iso + 'T00:00:00').toLocaleDateString(dateLocale, { day: '2-digit', month: 'short', year: 'numeric' })
  // One node opens its rows, or the categories inside it; several (the ones
  // folded into "Other") are listed.
  const root = shown?.length === 1 ? shown[0] : null
  const list = root?.inside ?? shown ?? []
  const target = picked ?? (root?.inside ? null : root)
  const valueOf = (one: MapTarget) => (one.reversed ? -one.amount : one.amount)
  const nameOf = (one: MapTarget) => {
    const name = one.title ?? t('reports.uncategorized')
    return one.reversed ? t('reports.mapReversed', { name }) : name
  }

  return (
    <Dialog open={!!targets} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl" data-testid="money-map-detail">
        <DialogHeader>
          <DialogTitle>{target ?? root ? nameOf((target ?? root)!) : t('reports.mapOthers')}</DialogTitle>
          <DialogDescription>{`${day(from)} – ${day(to)}`}</DialogDescription>
        </DialogHeader>
        {picked && (
          <button
            type="button"
            onClick={() => setPicked(null)}
            className="flex min-h-11 items-center gap-1 self-start text-sm text-primary hover:underline sm:min-h-0"
          >
            <ChevronLeft size={16} className="rtl-mirror" aria-hidden="true" />
            {t('reports.mapBackToList')}
          </button>
        )}
        {target ? (
          <TargetRows
            // Another node starts from its own loading state.
            key={`${target.group}-${target.key ?? ''}-${target.category ?? ''}`}
            target={target}
            groupBy={groupBy}
            from={from}
            to={to}
            accountIds={accountIds}
            money={money}
            day={day}
          />
        ) : (
          <div>
            <ul className="divide-y divide-border">
              {list.map((one) => (
                <li key={`${one.group}-${one.key}-${one.category ?? ''}`}>
                  <button
                    type="button"
                    onClick={() => setPicked(one)}
                    className="-mx-2 flex min-h-11 w-[calc(100%+1rem)] items-center gap-3 rounded-md px-2 py-2 text-start text-sm hover:bg-muted"
                  >
                    <span className="min-w-0 flex-1 break-words">{nameOf(one)}</span>
                    <span className="shrink-0 font-semibold tabular-nums">{money(valueOf(one))}</span>
                    <ChevronRight size={16} className="rtl-mirror shrink-0 text-muted-foreground" aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
            <Total value={money(list.reduce((sum, one) => sum + valueOf(one), 0))} />
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

function Total({ value }: { value: string }) {
  const { t } = useTranslation()
  return (
    <div className="mt-2 flex items-center justify-between border-t border-border pt-3 text-sm font-bold">
      <span>{t('assets.total')}</span>
      <span className="tabular-nums" data-testid="money-map-detail-total">{value}</span>
    </div>
  )
}

function TargetRows({
  target,
  groupBy,
  from,
  to,
  accountIds,
  money,
  day,
}: {
  target: MapTarget
  groupBy: MoneyMapGroupBy
  from: string
  to: string
  accountIds?: string[]
  money: Money
  day: (iso: string) => string
}) {
  const { t } = useTranslation()
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: [
      'reports', 'money-map', 'transactions', from, to, accountIds ?? null, groupBy, target.group,
      target.key ?? null, target.category ?? null,
    ],
    queryFn: () =>
      reports.moneyMapTransactions(
        from, to, { group: target.group, key: target.key, category: target.category, groupBy }, accountIds,
      ),
  })
  if (isLoading) {
    return (
      <LoadingRegion testId="money-map-detail-skeleton">
        <SkeletonRows rows={5} />
      </LoadingRegion>
    )
  }
  if (isError || !data) {
    return (
      <div role="alert" className="space-y-3 py-6 text-center text-sm">
        <p className="text-destructive">{t('dashboard.drillDownError')}</p>
        <button type="button" className="text-primary hover:underline" onClick={() => refetch()}>
          {t('common.retry')}
        </button>
      </div>
    )
  }
  // On the side it is drawn, so what adds to the node is positive.
  const side = target.reversed ? -1 : 1
  // That page cannot tell one nature or type of a category from another.
  const filter = target.category ? null : target.categoryId ? `category_id=${target.categoryId}` : target.key ? 'uncategorized=1' : null
  return (
    <div>
      <ul className="divide-y divide-border">
        {data.transactions.map((tx, i) => (
          <li key={`${tx.transaction_id}-${i}`} className="flex items-start gap-3 py-2.5 text-sm">
            <div className="min-w-0 flex-1">
              <p className="break-words font-medium">{tx.name}</p>
              <p className="text-xs text-muted-foreground">
                {day(tx.date)} · {tx.account_name}
                {!target.key && tx.category_name && ` · ${tx.category_name}`}
              </p>
            </div>
            <div className="shrink-0 text-end">
              <p className="font-semibold tabular-nums">{money(Number(tx.amount) * side)}</p>
              {tx.whole && (
                <p className="text-xs text-muted-foreground tabular-nums">
                  {t('categoryLines.partOf', { value: money(tx.whole, tx.whole_currency ?? undefined) })}
                </p>
              )}
            </div>
          </li>
        ))}
      </ul>
      <Total value={money(Number(data.total) * side)} />
      {filter && (
        <Link
          to={`/transactions?${filter}&from=${from}&to=${to}`}
          className="mt-3 inline-flex min-h-11 items-center text-sm text-primary hover:underline sm:min-h-0"
        >
          {t('reports.statementViewTransactions')}
        </Link>
      )}
    </div>
  )
}
