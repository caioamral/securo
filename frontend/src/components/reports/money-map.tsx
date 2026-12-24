import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { AlertCircle, ArrowRight, ChevronLeft, ChevronRight } from 'lucide-react'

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
import { isPeople, moneyMapFlows, type MapFlow, type MapTarget } from '@/lib/money-map'
import { monthRange } from '@/lib/month-utils'
import { SPENDING_TYPE_KEY } from '@/lib/spending-types'
import { cn } from '@/lib/utils'
import type { MoneyMapForecast, MoneyMapForecastKind, MoneyMapGroupBy, MoneyMapResponse, MoneyMapScope, SpendingType } from '@/types'

type Money = (value: string | number, currency?: string) => string

const LEGEND = [
  ['reports.income', 'var(--chart-income)'],
  ['reports.expenses', 'var(--chart-expense)'],
  ['reports.mapMoves', 'var(--chart-5)'],
  ['reports.deficit', 'var(--chart-2)'],
] as const

const PEOPLE_LEGEND = ['reports.mapPeople', 'var(--chart-6)'] as const

const VIEWS: [MoneyMapGroupBy, string][] = [
  ['category', 'reports.category'],
  ['spending_type', 'spendingType.label'],
  ['nature', 'reports.mapNature'],
]

// A dated bill, an installment or a subscription goes by its own name.
const FORECAST_NAME: Partial<Record<MoneyMapForecastKind, string>> = {
  booked: 'reports.mapBooked',
  budget: 'reports.mapBudgetLeft',
  typical: 'reports.mapPace',
}

const HATCHED: React.CSSProperties = {
  backgroundColor: 'color-mix(in srgb, var(--muted-foreground) 30%, transparent)',
  backgroundImage: 'repeating-linear-gradient(135deg, var(--muted-foreground) 0 1.5px, transparent 1.5px 4px)',
}

/** A choice between a few ways to see the map. */
function Segments<T extends string>({ label, options, value, onChange }: {
  label: string
  options: [T, string][]
  value: T
  onChange: (value: T) => void
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className="flex w-full rounded-lg bg-muted p-0.5 text-xs font-medium sm:w-auto"
    >
      {options.map(([key, text]) => (
        <button
          key={key}
          type="button"
          aria-pressed={value === key}
          onClick={() => onChange(key)}
          className={cn(
            'min-h-11 flex-1 whitespace-nowrap rounded-md px-3 transition-colors sm:min-h-8',
            value === key
              ? 'bg-primary text-primary-foreground'
              : 'text-muted-foreground hover:bg-card hover:text-foreground',
          )}
        >
          {text}
        </button>
      ))}
    </div>
  )
}

/** The Money Map (ADR 0223): the period's result, the diagram of where the
 *  money came from and went, and each node opened into its transactions. */
export function MoneyMapView({ from, to, today, accountIds }: {
  from: string
  to: string
  today: string
  accountIds?: string[]
}) {
  const { t } = useTranslation()
  const { mask } = usePrivacyMode()
  const locale = useDisplayLocale()
  const [groupBy, setGroupBy] = useState<MoneyMapGroupBy>('category')
  // The month under way goes to its end unless asked not to (ADR 0228); it is
  // of every account, as the budget and the cash plan are.
  const [until, setUntil] = useState<'month_end' | 'today'>('month_end')
  // The person's own part, or the people too, each in a node of their own (ADR 0230).
  const [scope, setScope] = useState<MoneyMapScope>('mine')
  const month = monthRange(today.slice(0, 7))
  const underWay = from === month.from && to >= today && to <= month.to && !accountIds
  const forecast = underWay && until === 'month_end'
  const { data, isLoading, isPlaceholderData, isError, error, refetch } = useQuery({
    queryKey: ['reports', 'money-map', from, to, accountIds ?? null, forecast, scope, groupBy],
    queryFn: () => reports.moneyMap(from, to, groupBy, accountIds, forecast, scope),
    // Another view of the same period only redraws the spending.
    placeholderData: (previous, query) =>
      query && String(query.queryKey.slice(2, 7)) === String([from, to, accountIds ?? null, forecast, scope]) ? previous : undefined,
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
            person: (group, name) =>
              name === null ? t('reports.mapReimbursed')
                : t(group === 'advanced' ? 'reports.mapAdvancedTo' : 'reports.mapPaidBack', { name }),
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
        <div className="px-5 pt-5 pb-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <p className="text-sm font-semibold text-foreground">{t('reports.moneyMap')}</p>
          <div className="flex w-full flex-wrap gap-2 sm:w-auto">
            {underWay && (
              <Segments
                label={t('reports.mapPeriod')}
                options={[['today', t('reports.mapUpToToday')], ['month_end', t('reports.mapMonthEnd')]]}
                value={until}
                onChange={setUntil}
              />
            )}
            <Segments
              label={t('reports.mapViewBy')}
              options={VIEWS.map(([view, label]) => [view, t(label)])}
              value={groupBy}
              onChange={setGroupBy}
            />
            <Segments
              label={t('reports.scope.label')}
              options={[['mine', t('reports.scope.mine')], ['all', t('reports.scope.all')]]}
              value={scope}
              onChange={setScope}
            />
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 min-w-0">
            {(scope === 'all' ? [...LEGEND, PEOPLE_LEGEND] : LEGEND).map(([label, color]) => (
              <div key={label} className="flex items-center gap-1.5">
                <div className="w-2 h-2 rounded-full" style={{ backgroundColor: color }} />
                <span className="text-[11px] text-muted-foreground">{t(label)}</span>
              </div>
            ))}
            {forecast && (
              <div className="flex items-center gap-1.5">
                <div className="h-2.5 w-2.5 rounded-sm" style={HATCHED} />
                <span className="text-[11px] text-muted-foreground">{t('reports.mapForecast')}</span>
              </div>
            )}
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
      {data?.forecast && <Bridge result={data.result} forecast={data.forecast} money={money} />}
      <TargetDialog
        targets={opened}
        groupBy={groupBy}
        from={from}
        to={to}
        until={data?.forecast ? data.end : to}
        forecast={forecast}
        scope={scope}
        accountIds={accountIds}
        money={money}
        onClose={() => setOpened(null)}
      />
    </>
  )
}

/** Line by line, why the map's result is not the cash plan's (ADR 0228). */
function Bridge({ result, forecast, money }: { result: string; forecast: MoneyMapForecast; money: Money }) {
  const { t } = useTranslation()
  const cash = t('reports.cashPlan')
  const signed = (value: string) => `${Number(value) > 0 ? '+' : ''}${money(value)}`
  return (
    <section
      aria-labelledby="money-map-bridge"
      data-testid="money-map-bridge"
      className="bg-card rounded-xl border border-border shadow-sm mb-5 px-5 py-4"
    >
      <h2 id="money-map-bridge" className="text-sm font-semibold text-foreground">{t('reports.mapBridge', { cash })}</h2>
      <p className="mt-0.5 text-xs text-muted-foreground">{t('reports.mapBridgeNote', { cash })}</p>
      <dl className="mt-3 divide-y divide-border text-sm">
        <div className="flex items-baseline justify-between gap-3 py-2 font-semibold">
          <dt>{t('reports.mapBridgeStart')}</dt>
          <dd className="shrink-0 tabular-nums">{money(result)}</dd>
        </div>
        {forecast.bridge.map((line) => (
          <div key={line.key} className="flex items-baseline justify-between gap-3 py-2">
            <dt className={cn('min-w-0', line.key === 'other' ? 'text-foreground' : 'text-muted-foreground')}>
              {t(`reports.mapBridgeLines.${line.key}`, { cash })}
              {Number(line.forecast) !== 0 && (
                <span className="block text-xs">{t('reports.mapForecastPart', { amount: money(line.forecast) })}</span>
              )}
            </dt>
            <dd className="shrink-0 tabular-nums">{signed(line.amount)}</dd>
          </div>
        ))}
        <div className="flex items-baseline justify-between gap-3 py-2 font-semibold">
          <dt>
            <Link
              to="/reports?tab=cash_plan"
              className="inline-flex min-h-11 items-center gap-1 text-primary hover:underline sm:min-h-0"
            >
              {t('reports.mapBridgeEnd', { cash })}
              <ArrowRight size={14} className="rtl-mirror" aria-hidden="true" />
            </Link>
          </dt>
          <dd className="shrink-0 tabular-nums" data-testid="money-map-bridge-end">{money(forecast.cash_result)}</dd>
        </div>
      </dl>
    </section>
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
  const paidBack = Number(data.paid_back)
  const advanced = Number(data.advanced)
  const surplus = Number(data.surplus)
  const figures: { label: string; value: number; color: string }[] = [
    { label: t('reports.income'), value: Number(data.income), color: 'var(--chart-income)' },
    { label: t('reports.expenses'), value: Number(data.expenses), color: 'var(--chart-expense)' },
    ...(paidBack ? [{ label: t('reports.mapPaidBackTotal'), value: paidBack, color: 'var(--chart-6)' }] : []),
    ...(advanced ? [{ label: t('reports.mapAdvancedTotal'), value: advanced, color: 'var(--chart-6)' }] : []),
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
            <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
              {t(data.forecast ? 'reports.mapResultEnd' : 'reports.mapResult')}
            </p>
            <InfoTip
              className="max-w-sm"
              label={
                <span className="block space-y-1.5">
                  {[data.forecast ? 'mapHowForecast' : 'mapHowResult', 'mapHowSurplus', 'mapHowCard', data.scope === 'all' ? 'mapHowAll' : 'mapHowShare', 'mapHowMoves', 'mapHowNature'].map((key) => (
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
          <p className="text-xs text-muted-foreground mt-0.5" data-testid="money-map-note">
            {data.forecast
              ? t('reports.mapSoFar', {
                  result: money(data.forecast.result_today),
                  income: money(Number(data.forecast.income) + Number(data.forecast.paid_back)),
                  expenses: money(Number(data.forecast.expenses) + Number(data.forecast.advanced)),
                })
              : t('reports.mapResultNote')}
          </p>
          {data.scope === 'all' && (
            <p className="text-xs text-muted-foreground mt-0.5" data-testid="money-map-scope-note">
              {t('reports.mapAllNote')}
            </p>
          )}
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
  until,
  forecast,
  scope,
  accountIds,
  money,
  onClose,
}: {
  targets: MapTarget[] | null
  groupBy: MoneyMapGroupBy
  from: string
  to: string
  /** The last day shown: with the forecast, the month's. */
  until: string
  forecast: boolean
  scope: MoneyMapScope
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
  const people = !!shown?.length && isPeople(shown[0].group)
  const valueOf = (one: MapTarget) => (one.reversed ? -one.amount : one.amount)
  const nameOf = (one: MapTarget) => {
    const name = one.title ?? t('reports.uncategorized')
    return one.reversed ? t('reports.mapReversed', { name }) : name
  }

  return (
    <Dialog open={!!targets} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl" data-testid="money-map-detail">
        <DialogHeader>
          <DialogTitle>{target ?? root ? nameOf((target ?? root)!) : t(people ? 'reports.mapOtherPeople' : 'reports.mapOthers')}</DialogTitle>
          <DialogDescription>{`${day(from)} – ${day(until)}`}</DialogDescription>
        </DialogHeader>
        {picked && (
          <button
            type="button"
            onClick={() => setPicked(null)}
            className="flex min-h-11 items-center gap-1 self-start text-sm text-primary hover:underline sm:min-h-0"
          >
            <ChevronLeft size={16} className="rtl-mirror" aria-hidden="true" />
            {t(people ? 'common.back' : 'reports.mapBackToList')}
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
            forecast={forecast}
            scope={scope}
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
                    <span className="min-w-0 flex-1 break-words">
                      {nameOf(one)}
                      {one.forecast !== 0 && (
                        <span className="block text-xs text-muted-foreground">
                          {t('reports.mapForecastPart', { amount: money(one.reversed ? -one.forecast : one.forecast) })}
                        </span>
                      )}
                    </span>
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

/** Heads what already happened, or what is still to come. */
function Part({ label, value, hatched = false }: { label: string; value: string; hatched?: boolean }) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-border pb-1.5 text-xs font-medium text-muted-foreground">
      <span className="flex items-center gap-1.5">
        {hatched && <span className="h-2.5 w-2.5 rounded-sm" style={HATCHED} aria-hidden="true" />}
        {label}
      </span>
      <span className="tabular-nums">{value}</span>
    </div>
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
  forecast,
  scope,
  accountIds,
  money,
  day,
}: {
  target: MapTarget
  groupBy: MoneyMapGroupBy
  from: string
  to: string
  forecast: boolean
  scope: MoneyMapScope
  accountIds?: string[]
  money: Money
  day: (iso: string) => string
}) {
  const { t } = useTranslation()
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: [
      'reports', 'money-map', 'transactions', from, to, accountIds ?? null, forecast, scope, groupBy, target.group,
      target.key ?? null, target.category ?? null,
    ],
    queryFn: () =>
      reports.moneyMapTransactions(
        from, to, { group: target.group, key: target.key, category: target.category, groupBy }, accountIds, forecast,
        scope,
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
  const people = isPeople(target.group)
  const filter = target.category || people ? null : target.categoryId ? `category_id=${target.categoryId}` : target.key ? 'uncategorized=1' : null
  const expected = data.forecast ?? []
  const stillToCome = expected.reduce((sum, row) => sum + Number(row.amount), 0)
  return (
    <div>
      {expected.length > 0 && data.transactions.length > 0 && (
        <Part label={t('reports.mapDone')} value={money((Number(data.total) - stillToCome) * side)} />
      )}
      <ul className="divide-y divide-border">
        {data.transactions.map((tx, i) => (
          <li key={`${tx.transaction_id}-${i}`} className="flex items-start gap-3 py-2.5 text-sm">
            <div className="min-w-0 flex-1">
              <p className="break-words font-medium">{tx.name}</p>
              <p className="text-xs text-muted-foreground">
                {day(tx.date)} · {tx.account_name}
                {(people || !target.key) && tx.category_name && ` · ${tx.category_name}`}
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
      {expected.length > 0 && (
        <div data-testid="money-map-forecast-rows" className={cn(data.transactions.length > 0 && 'mt-4')}>
          <Part label={t('reports.mapForecast')} value={money(stillToCome * side)} hatched />
          <ul className="divide-y divide-border">
            {expected.map((row, i) => (
              <li key={i} className="flex items-start gap-3 py-2.5 text-sm">
                <div className="min-w-0 flex-1">
                  <p className="break-words font-medium">
                    {row.name ?? t(FORECAST_NAME[row.kind] ?? 'reports.mapForecast')}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {row.date ? day(row.date) : t('reports.mapSpread')}
                    {row.on_card && ` · ${t('accounts.typeCreditCard')}`}
                    {(people || !target.key) && row.category_name && ` · ${row.category_name}`}
                  </p>
                </div>
                <p className="shrink-0 font-semibold tabular-nums">{money(Number(row.amount) * side)}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
      <Total value={money(Number(data.total) * side)} />
      {people && <p className="mt-3 text-xs text-muted-foreground">{t('reports.mapPeopleNote')}</p>}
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
