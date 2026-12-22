import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { Link } from 'react-router-dom'

import type { DashboardSummary, UpcomingItem, UpcomingSide } from '@/types'
import { dashboard, groups as groupsApi, recurring, reports } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { compareWithAverage, type ComparedCategory } from '@/lib/category-average'
import { monthLabel, shiftMonth } from '@/lib/month-utils'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { usePeople } from '@/hooks/use-people'
import { useHasModule } from '@/contexts/workspace-context'
import { cn } from '@/lib/utils'
import { useAfterPrimary } from '@/hooks/use-after-primary'
import { Skeleton } from '@/components/ui/skeleton'
import {
  CardLink,
  Empty,
  Failed,
  WidgetCard,
  type DashboardScope,
} from '@/components/dashboard-widgets'

/** Same query key as the dashboard's own summary, so what is loaded is shared. */
function useSummary(scope: DashboardScope, month = scope.month) {
  return useQuery<DashboardSummary>({
    queryKey: ['dashboard', 'summary', month, scope.activeAccountIds, scope.activeWalletIds],
    queryFn: () => dashboard.summary(`${month}-01`, undefined, scope.activeAccountIds ?? undefined, scope.activeWalletIds ?? undefined),
  })
}

function useMoney(scope: DashboardScope) {
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  return (value: number) => mask(formatCurrency(value, scope.currency, locale))
}

/** Change from `before` to `now` as a whole percent; null when there is nothing to compare. */
function percentChange(now: number, before: number): number | null {
  if (!(before > 0)) return null
  return Math.round(((now - before) / before) * 100)
}

/** Sentences about the month: how it compares with the last, and what moved. */
export function MonthInsightsWidget({ scope }: { scope: DashboardScope }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const money = useMoney(scope)
  const previousMonth = shiftMonth(scope.month, -1)
  const accountIds = scope.activeAccountIds ?? undefined
  const current = useSummary(scope)
  const previous = useSummary(scope, previousMonth)
  const categoriesNow = useQuery({
    queryKey: ['dashboard', 'spending', scope.month, scope.activeAccountIds],
    queryFn: () => dashboard.spendingByCategory(`${scope.month}-01`, accountIds),
  })
  const categoriesBefore = useQuery({
    queryKey: ['dashboard', 'spending', previousMonth, scope.activeAccountIds],
    queryFn: () => dashboard.spendingByCategory(`${previousMonth}-01`, accountIds),
  })

  const loading = current.isLoading || previous.isLoading || categoriesNow.isLoading || categoriesBefore.isLoading
  const failed = current.isError || previous.isError || categoriesNow.isError || categoriesBefore.isError

  const lines = useMemo(() => {
    const out: { key: string; text: string; tone: 'good' | 'bad' | 'neutral' }[] = []
    const num = (v: unknown) => Number(v ?? 0)
    const spent = num(current.data?.monthly_expenses_primary ?? current.data?.monthly_expenses)
    const spentBefore = num(previous.data?.monthly_expenses_primary ?? previous.data?.monthly_expenses)
    const income = num(current.data?.monthly_income_primary ?? current.data?.monthly_income)
    const delta = percentChange(spent, spentBefore)
    if (delta !== null && delta !== 0) {
      out.push({
        key: 'spend',
        text: t(delta > 0 ? 'widgets.insights.spentMore' : 'widgets.insights.spentLess', {
          percent: Math.abs(delta),
          month: monthLabel(previousMonth, locale),
        }),
        tone: delta > 0 ? 'bad' : 'good',
      })
    }
    const before = new Map((categoriesBefore.data ?? []).map((c) => [c.category_id ?? c.category_name, c.total]))
    const moves = (categoriesNow.data ?? [])
      .map((c) => ({ name: c.category_name, diff: c.total - (before.get(c.category_id ?? c.category_name) ?? 0) }))
      .filter((m) => Math.abs(m.diff) >= 1)
      .sort((a, b) => Math.abs(b.diff) - Math.abs(a.diff))
    const up = moves.find((m) => m.diff > 0)
    const down = moves.find((m) => m.diff < 0)
    if (up) out.push({ key: 'up', text: t('widgets.insights.categoryUp', { name: up.name, amount: money(up.diff) }), tone: 'bad' })
    if (down) out.push({ key: 'down', text: t('widgets.insights.categoryDown', { name: down.name, amount: money(-down.diff) }), tone: 'good' })
    if (income > 0) {
      const saved = Math.round(((income - spent) / income) * 100)
      out.push({
        key: 'saving',
        text: t(saved >= 0 ? 'widgets.insights.saved' : 'widgets.insights.overspent', { percent: Math.abs(saved) }),
        tone: saved >= 0 ? 'good' : 'bad',
      })
    }
    return out
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current.data, previous.data, categoriesNow.data, categoriesBefore.data, previousMonth, locale, t, scope.currency])

  const toneClass = { good: 'bg-emerald-500', bad: 'bg-rose-500', neutral: 'bg-muted-foreground' }
  return (
    <WidgetCard title={t('widgets.insights.title')} action={<CardLink to="/reports" label={t('widgets.insights.reports')} />}>
      {loading ? (
        <Skeleton className="h-24 w-full" />
      ) : failed ? (
        <Failed onRetry={() => { void current.refetch(); void previous.refetch(); void categoriesNow.refetch(); void categoriesBefore.refetch() }} />
      ) : lines.length === 0 ? (
        <Empty>{t('widgets.insights.empty')}</Empty>
      ) : (
        <ul className="space-y-3">
          {lines.map((line) => (
            <li key={line.key} className="flex items-start gap-3 text-sm">
              <span className={`mt-1.5 size-2 shrink-0 rounded-full ${toneClass[line.tone]}`} aria-hidden="true" />
              <span>{line.text}</span>
            </li>
          ))}
        </ul>
      )}
    </WidgetCard>
  )
}

/** Who owes you, and whom you owe, from the people you split with. */
export function OwedToMeWidget({ scope }: { scope: DashboardScope }) {
  const { t } = useTranslation()
  const { group } = usePeople()
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['people-balances', group?.id],
    queryFn: () => groupsApi.balances(group!.id),
    enabled: !!group,
  })
  const names = new Map((group?.members ?? []).map((m) => [m.id, m.name]))
  const rows = useMemo(() => {
    const byMember = new Map<string, number>()
    for (const line of data?.lines ?? []) {
      byMember.set(line.member_id, (byMember.get(line.member_id) ?? 0) + Number(line.amount_in_default_currency))
    }
    return [...byMember.entries()].filter(([, v]) => Math.abs(v) >= 0.005).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
  }, [data])
  const owedToYou = rows.reduce((sum, [, v]) => sum + (v > 0 ? v : 0), 0)
  const youOwe = rows.reduce((sum, [, v]) => sum + (v < 0 ? -v : 0), 0)
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const format = (value: number) => mask(formatCurrency(value, data?.default_currency ?? scope.currency, locale))

  return (
    <WidgetCard title={t('widgets.owed.title')} action={<CardLink to="/people" label={t('widgets.viewAll')} />}>
      {isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : isError ? (
        <Failed onRetry={() => void refetch()} />
      ) : rows.length === 0 ? (
        <Empty>{t('widgets.owed.empty')}</Empty>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <p className="text-xs text-muted-foreground">{t('widgets.owed.toYou')}</p>
              <p className="text-lg font-bold tabular-nums text-emerald-600">{format(owedToYou)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">{t('widgets.owed.youOwe')}</p>
              <p className="text-lg font-bold tabular-nums text-rose-600">{format(youOwe)}</p>
            </div>
          </div>
          <ul className="space-y-2 text-sm">
            {rows.slice(0, 5).map(([id, value]) => (
              <li key={id} className="flex items-center justify-between gap-3">
                <span className="truncate">{names.get(id) ?? t('widgets.owed.someone')}</span>
                <span className={`tabular-nums ${value > 0 ? 'text-emerald-600' : 'text-rose-600'}`}>
                  {value > 0 ? '+' : '−'}{format(Math.abs(value))}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </WidgetCard>
  )
}

/**
 * What is coming in and going out with a date, until the end of the month (to
 * the 10th of the next one in its last ten days). Read from the cash plan, so
 * the amounts are the Cash screen's own. Each flow is its own line; what does
 * not fit says how many and how much, and links to the Cash screen.
 */
export function UpcomingWidget({ scope }: { scope: DashboardScope }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const money = useMoney(scope)
  const hasModule = useHasModule()
  // After the page's main figures: the plan behind it is one of the heavy reads.
  const afterSummary = useAfterPrimary(['dashboard', 'summary'])
  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ['dashboard', 'upcoming'],
    queryFn: () => dashboard.upcoming(),
    enabled: afterSummary,
  })
  const shortDay = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { day: '2-digit', month: '2-digit' })
  const cashLink = hasModule('reports') ? '/reports?tab=cash_plan' : null

  const title = t('widgets.upcoming.title')
  if (isPending && !isError) {
    return (
      <WidgetCard title={title}>
        <Skeleton className="h-40 w-full" />
      </WidgetCard>
    )
  }
  if (isError || !data) {
    return (
      <WidgetCard title={title}>
        <Failed onRetry={() => void refetch()} />
      </WidgetCard>
    )
  }

  const subtitle = (item: UpcomingItem) => {
    if (item.kind === 'bill') return t(item.estimated ? 'widgets.upcoming.cardEstimated' : 'widgets.upcoming.card')
    if (item.kind === 'person') return t('widgets.upcoming.person')
    return item.subtitle
  }
  const section = (label: string, side: UpcomingSide, sign: '+' | '-') => (
    <section className="space-y-2" aria-label={label}>
      <h3 className="text-xs font-semibold text-muted-foreground">
        {label} · <span className="tabular-nums">{money(Number(side.total))}</span>
      </h3>
      <ul className="space-y-1.5">
        {side.items.map((item, i) => (
          <li key={`${item.date}-${item.title}-${i}`} className="flex items-baseline gap-3 text-sm">
            <span className="w-11 shrink-0 text-xs tabular-nums text-muted-foreground">{shortDay(item.date)}</span>
            <span className="min-w-0 flex-1">
              <span className="block truncate">{item.kind === 'bill' ? t('widgets.upcoming.bill', { name: item.title }) : item.title}</span>
              {subtitle(item) && <span className="block truncate text-xs text-muted-foreground">{subtitle(item)}</span>}
            </span>
            <span className={cn('shrink-0 font-semibold tabular-nums', sign === '+' && 'text-emerald-600 dark:text-emerald-400')}>
              <span dir="ltr">{sign}{money(Number(item.amount))}</span>
            </span>
          </li>
        ))}
      </ul>
      {side.hidden_count > 0 && (
        <p className="text-xs text-muted-foreground">
          {t('widgets.upcoming.more', { count: side.hidden_count, amount: money(Number(side.hidden_total)) })}
          {cashLink && (
            <>
              {' · '}
              <Link to={cashLink} className="font-medium text-primary hover:underline">
                {t('widgets.upcoming.openCash')} <span aria-hidden="true" className="rtl-mirror">&rarr;</span>
              </Link>
            </>
          )}
        </p>
      )}
    </section>
  )

  const nothing = data.outflow.items.length === 0 && data.inflow.items.length === 0
  return (
    <WidgetCard title={title} action={<span className="text-xs text-muted-foreground">{t('widgets.upcoming.until', { date: shortDay(data.window_end) })}</span>}>
      {nothing ? (
        <Empty>{t('widgets.upcoming.empty')}</Empty>
      ) : (
        <div className="space-y-5">
          {data.outflow.items.length > 0 && section(t('widgets.upcoming.out'), data.outflow, '-')}
          {data.inflow.items.length > 0 && section(t('widgets.upcoming.in'), data.inflow, '+')}
        </div>
      )}
    </WidgetCard>
  )
}

/**
 * The lowest point the money reaches and where it ends, read from the same
 * projection as the Cash screen (`build_cash_plan`), so the two never disagree
 * (ADR 0147). The older forecast subtracted typical spending but added no
 * typical income, so it showed a shortfall the Cash screen did not.
 */
export function CashflowForecastWidget({ scope }: { scope: DashboardScope }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const money = useMoney(scope)
  const afterSummary = useAfterPrimary(['dashboard', 'summary'])
  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ['cash-plan', 'dashboard', 6],
    queryFn: () => recurring.cashPlan(6),
    enabled: afterSummary,
  })
  const isLoading = isPending && !isError
  const lastMonth = data?.months[data.months.length - 1]
  const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { day: '2-digit', month: 'short' })
  // Days from today to the end of the last month the plan covers.
  const horizonDays = lastMonth && data
    ? Math.round(
        (new Date(Number(lastMonth.month.slice(0, 4)), Number(lastMonth.month.slice(5, 7)), 0).getTime()
          - new Date(`${data.today}T00:00:00`).getTime()) / 86_400_000,
      )
    : 0

  return (
    <WidgetCard title={t('widgets.cashflow.title')}>
      {isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : isError || !data || !lastMonth ? (
        <Failed onRetry={() => void refetch()} />
      ) : (
        <div className="space-y-3 text-sm">
          <p
            className={`rounded-lg px-3 py-2 font-medium ${
              data.first_negative_date ? 'bg-rose-500/10 text-rose-700' : 'bg-emerald-500/10 text-emerald-700'
            }`}
          >
            {data.first_negative_date
              ? t('widgets.cashflow.risk', { date: day(data.first_negative_date) })
              : t('widgets.cashflow.ok', { days: horizonDays })}
          </p>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <p className="text-xs text-muted-foreground">{t('widgets.cashflow.lowest')}</p>
              <p className="font-bold tabular-nums">{money(Number(data.lowest_balance))}</p>
              <p className="text-xs text-muted-foreground">{day(data.lowest_date)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">{t('widgets.cashflow.ending')}</p>
              <p className="font-bold tabular-nums">{money(Number(lastMonth.balance))}</p>
              <p className="text-xs capitalize text-muted-foreground">{monthLabel(lastMonth.month.slice(0, 7), locale)}</p>
            </div>
          </div>
        </div>
      )}
    </WidgetCard>
  )
}

/** Income against spending for six months, net worth over the same time, and where the month's money goes. */
export function TrendWidget({ scope }: { scope: DashboardScope }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const money = useMoney(scope)
  const accountIds = scope.activeAccountIds ?? undefined
  const trend = useQuery({
    queryKey: ['dashboard', 'monthly-trend', 6, scope.activeAccountIds],
    queryFn: () => dashboard.monthlyTrend(6, accountIds),
  })
  const worth = useQuery({
    queryKey: ['reports', 'net-worth-widget', 6],
    queryFn: () => reports.netWorth(6, 'monthly'),
  })
  const bars = (trend.data ?? []).map((row) => ({
    label: monthLabel(row.month, locale),
    income: row.income,
    expenses: row.expenses,
  }))
  const points = worth.data?.trend ?? []
  const first = points[0]?.value
  const last = points[points.length - 1]?.value
  const loading = trend.isLoading || worth.isLoading

  return (
    <WidgetCard title={t('widgets.trend.title')} action={<CardLink to="/reports" label={t('widgets.insights.reports')} />}>
      {loading ? (
        <Skeleton className="h-40 w-full" />
      ) : trend.isError ? (
        <Failed onRetry={() => void trend.refetch()} />
      ) : (
        <div>
          <p className="mb-2 text-xs font-semibold text-muted-foreground">{t('widgets.trend.incomeVsExpenses')}</p>
          {bars.length === 0 ? (
            <Empty>{t('widgets.insights.empty')}</Empty>
          ) : (
            <div className="h-44">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={bars}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                  <YAxis hide />
                  <Tooltip formatter={(v) => money(Number(v))} />
                  <Bar dataKey="income" name={t('widgets.trend.income')} fill="#10b981" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="expenses" name={t('widgets.trend.expenses')} fill="#f43f5e" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
          {first != null && last != null && points.length > 1 && (
            <p className="mt-3 text-sm">
              {t('widgets.trend.netWorth', { from: money(first), to: money(last) })}
            </p>
          )}
        </div>
      )}
    </WidgetCard>
  )
}

/** A bar of the month's spending against the category's average: the tick stands at the average. */
const BAR_SPAN = 2.4

function AverageRow({ row, months, money, whole }: {
  row: ComparedCategory
  months: number
  money: (value: number) => string
  whole: (value: number) => string
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const tick = 100 / BAR_SPAN
  const times = row.average ? (row.total / row.average).toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) : ''
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 @md:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_7rem]">
      <span className="truncate text-sm" title={row.name}>{row.name}</span>
      <div className="relative order-last col-span-2 pb-4 pt-1 @md:order-none @md:col-span-1 @md:pt-0">
        <div className="h-2 rounded-full bg-muted" aria-hidden="true">
          <div
            className={cn('h-full rounded-full', row.unusual ? 'bg-amber-500' : 'bg-muted-foreground/50')}
            style={{ width: `${Math.min(100, (row.total / (row.average as number)) * tick)}%` }}
          />
        </div>
        <span className="absolute top-px h-3.5 w-0.5 @md:-top-[3px] rounded-full bg-foreground" style={{ insetInlineStart: `${tick}%` }} aria-hidden="true" />
        <span className="absolute top-4 -translate-x-1/2 @md:top-3 text-[10px] text-muted-foreground tabular-nums rtl:translate-x-1/2" style={{ insetInlineStart: `${tick}%` }} aria-hidden="true">
          {whole(row.average as number)}
        </span>
        <span className="sr-only">{t('widgets.categoryAverage.average', { amount: money(row.average as number), n: months })}</span>
      </div>
      <div className="text-end">
        <p className="text-sm font-semibold tabular-nums"><span dir="ltr">{money(row.total)}</span></p>
        {row.unusual && (
          <span className="mt-0.5 inline-block whitespace-nowrap rounded-full border border-amber-500/30 bg-amber-500/10 px-2 text-[11px] font-medium text-amber-700 dark:text-amber-400">
            {t('widgets.categoryAverage.times', { times })}
          </span>
        )}
      </div>
    </li>
  )
}

/** This month's spending by category against each one's average of the six closed months before. */
export function CategoryAverageWidget({ scope }: { scope: DashboardScope }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const money = useMoney(scope)
  const { mask } = usePrivacyMode()
  const whole = (value: number) => mask(value.toLocaleString(locale, { maximumFractionDigits: 0 }))
  const accountIds = scope.activeAccountIds ?? undefined
  const afterSummary = useAfterPrimary(['dashboard', 'summary'])
  const spending = useQuery({
    queryKey: ['dashboard', 'spending', scope.month, scope.activeAccountIds],
    queryFn: () => dashboard.spendingByCategory(`${scope.month}-01`, accountIds),
    enabled: !scope.noAccounts,
  })
  const averages = useQuery({
    queryKey: ['dashboard', 'category-average', scope.month, scope.activeAccountIds],
    queryFn: () => dashboard.categoryAverage(`${scope.month}-01`, accountIds),
    enabled: !scope.noAccounts && afterSummary,
  })
  const failed = spending.isError || averages.isError
  const loading = !scope.noAccounts && !failed && (!spending.data || !averages.data)
  const { compared, fresh, others } = compareWithAverage(spending.data ?? [], averages.data?.items ?? [])
  const months = averages.data?.months_analyzed ?? 0
  const largest = Math.max(0, ...fresh.map((row) => row.total))

  return (
    <WidgetCard title={t('widgets.categoryAverage.title')} action={<CardLink to="/reports" label={t('widgets.insights.reports')} />}>
      {loading ? (
        <Skeleton className="h-40 w-full" />
      ) : failed ? (
        <Failed onRetry={() => { void spending.refetch(); void averages.refetch() }} />
      ) : compared.length === 0 && fresh.length === 0 ? (
        <Empty>{t('widgets.insights.empty')}</Empty>
      ) : (
        <div className="space-y-4">
          {compared.length > 0 && (
            <div className="space-y-3">
              <p className="text-xs text-muted-foreground">{t('widgets.categoryAverage.caption', { n: months })}</p>
              <ul className="space-y-2">
                {compared.map((row) => <AverageRow key={row.id} row={row} months={months} money={money} whole={whole} />)}
              </ul>
            </div>
          )}
          {fresh.length > 0 && (
            <div className="space-y-2">
              <p className="text-xs font-semibold text-muted-foreground">{t('widgets.categoryAverage.noAverage')}</p>
              <ul className="space-y-2">
                {fresh.map((row) => (
                  <li key={row.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 @md:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_7rem]">
                    <span className="truncate text-sm" title={row.name}>{row.name}</span>
                    <div className="order-last col-span-2 h-2 rounded-full bg-muted @md:order-none @md:col-span-1" aria-hidden="true">
                      <div
                        className="h-full rounded-full bg-muted-foreground/30"
                        style={{
                          width: `${largest > 0 ? (row.total / largest) * 100 : 0}%`,
                          backgroundImage: 'repeating-linear-gradient(45deg, transparent 0 4px, var(--card) 4px 7px)',
                        }}
                      />
                    </div>
                    <div className="text-end">
                      <p className="text-sm font-semibold tabular-nums"><span dir="ltr">{money(row.total)}</span></p>
                      <span className="mt-0.5 inline-block whitespace-nowrap rounded-full border border-border bg-muted px-2 text-[11px] text-muted-foreground">
                        {row.monthsWithSpend === 0
                          ? t('widgets.categoryAverage.noHistory')
                          : t('widgets.categoryAverage.months', { n: row.monthsWithSpend, total: months })}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {others > 0 && <p className="text-xs text-muted-foreground">{t('widgets.categoryAverage.others', { n: others })}</p>}
        </div>
      )}
    </WidgetCard>
  )
}
