import { Fragment, useContext, useMemo, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronUp } from 'lucide-react'
import { Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { WorkspaceContext } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { recurring as recurringApi } from '@/lib/api'
import { balanceSeries } from '@/lib/cash-plan-balance'
import { axisMonthLabel } from '@/lib/date-utils'
import { formatCurrency } from '@/lib/format'
import { cn } from '@/lib/utils'
import { CashPlanBalanceChart, CashPlanInOutChart } from '@/components/reports/cash-plan-charts'
import { CashPlanDays } from '@/components/reports/cash-plan-days'
import { CashPlanSheet, DoneList } from '@/components/reports/cash-plan-sheet'
import { LoadingRegion, SkeletonReport } from '@/components/loading-skeleton'
import type { CashPlanMonth } from '@/types'

type View = 'daily' | 'monthly'
// How far the monthly view looks: ahead (6 is the one the screen opens on) and back (none, to start).
const AHEAD_OPTIONS = [6, 12, 24, 36] as const
const PAST_OPTIONS = [0, 6, 12, 24] as const

const asDate = (iso: string) => new Date(iso.slice(0, 10) + 'T00:00:00')

/** The money in the accounts to pay what is due: now, day by day this month
 *  and month by month ahead, with each card arriving as its bill. */
export function CashPlanView() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  // Read through the context object, as the reports page does, so it renders outside a provider.
  const current = useContext(WorkspaceContext)?.current
  const [view, setView] = useState<View>('daily')
  const [months, setMonths] = useState<number>(6)
  const [past, setPast] = useState<number>(0)
  const [openMonth, setOpenMonth] = useState<string | null>(null)

  // The day view reads only this month, so it keeps the default read; a longer horizon is asked for in the monthly view.
  const ahead = view === 'monthly' ? months : 6
  const { data, isLoading, isError, isFetching } = useQuery({
    queryKey: ['cash-plan', current?.id, ahead],
    queryFn: () => recurringApi.cashPlan(ahead),
    placeholderData: keepPreviousData,
  })
  const history = useQuery({
    queryKey: ['cash-plan-history', current?.id, past],
    queryFn: () => recurringApi.cashPlanHistory(past),
    enabled: view === 'monthly' && past > 0,
    placeholderData: keepPreviousData,
  })
  const pastRows = past > 0 && view === 'monthly' ? (history.data?.months ?? []) : []

  const currency = data?.currency ?? 'BRL'
  const money = (v: string | number | null | undefined) => mask(formatCurrency(Number(v ?? 0), currency, locale))
  // A result says which way it went.
  const signed = (v: string | number | null | undefined) => (Number(v ?? 0) > 0 ? `+${money(v)}` : money(v))
  const dayOf = (iso: string) => asDate(iso).toLocaleDateString(dateLocale, { day: 'numeric', month: 'short' })
  const monthOf = (iso: string, opts: Intl.DateTimeFormatOptions = { month: 'short' }) =>
    asDate(iso).toLocaleDateString(dateLocale, opts)

  const dayPoints = useMemo(() => {
    // A coming day with something on it is marked: red when more goes out, green when more comes in.
    const net = new Map<string, number>()
    for (const e of data?.agenda ?? []) {
      if (e.done || !data || e.date <= data.today) continue
      net.set(e.date, (net.get(e.date) ?? 0) + (e.direction === 'inflow' ? 1 : -1) * Number(e.amount))
    }
    return (data?.days ?? []).map((d) => ({
      day: Number(d.date.slice(8, 10)),
      // The day of today belongs to both lines, so they meet.
      actual: d.actual ? Number(d.balance) : null,
      projected: !d.actual || d.date === data?.today ? Number(d.balance) : null,
      mark: net.has(d.date) ? ((net.get(d.date) ?? 0) < 0 ? 'out' : 'in') : null,
    }))
  }, [data])

  const balancePoints = useMemo(
    () => (data ? balanceSeries(data, past > 0 ? history.data : undefined) : []),
    [data, history.data, past],
  )

  if (isLoading) {
    return (
      <LoadingRegion testId="cash-plan-skeleton">
        <SkeletonReport figures={3} chart />
      </LoadingRegion>
    )
  }
  if (isError || !data) {
    return <p className="py-10 text-center text-sm text-muted-foreground">{t('reports.loadError')}</p>
  }

  const negative = data.first_negative_date
  // The month under way: what is still due in and out of the accounts, and its tightest day from today on.
  const monthDue = (data.months[0]?.sheet ?? []).reduce(
    (sum, line) => ({ ...sum, [line.direction]: sum[line.direction] + Number(line.due) }),
    { inflow: 0, outflow: 0 } as Record<'inflow' | 'outflow', number>,
  )
  const monthLowest = data.days
    .filter((d) => d.date >= data.today)
    .reduce<(typeof data.days)[number] | null>((low, d) => (low === null || Number(d.balance) < Number(low.balance) ? d : low), null)

  const thisMonth = data.months[0]
  const movedText = (moved: string | undefined) => {
    const value = Number(moved ?? 0)
    if (value === 0) return undefined
    return t(value > 0 ? 'cashPlan.movedIn' : 'cashPlan.movedOut', { amount: money(Math.abs(value)) })
  }
  // In and out of a whole month: in the one under way, what happened and what is still due.
  const flowOf = (m: CashPlanMonth) => ({
    month: m.month,
    inflow: Number(m.inflow) + (m.partial ? Number(m.done_inflow ?? 0) : 0),
    outflow: Number(m.outflow) + (m.partial ? Number(m.done_outflow ?? 0) : 0),
  })
  const flows = [
    ...pastRows.map((m) => ({ month: m.month, inflow: Number(m.inflow), outflow: Number(m.outflow) })),
    ...data.months.map(flowOf),
  ]

  return (
    <div className="space-y-5" data-testid="cash-plan">
      {view === 'daily' ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5" data-testid="cash-plan-month-stats">
          {thisMonth && (
            <Stat
              label={t('cashPlan.monthResult')}
              value={signed(thisMonth.result)}
              negative={Number(thisMonth.result ?? 0) < 0}
              positive={Number(thisMonth.result ?? 0) > 0}
              sub={movedText(thisMonth.moved)}
              testId="cash-plan-month-result"
            />
          )}
          <Stat label={t('cashPlan.inAccountsNow')} value={money(data.available_now)} testId="cash-plan-available" />
          <div className="rounded-xl border border-border bg-card p-4" data-testid="cash-plan-month-due">
            <p className="text-xs text-muted-foreground">{t('cashPlan.dueThisMonth')}</p>
            <p className="mt-1 flex flex-wrap items-baseline gap-x-1.5 text-xl font-bold tabular-nums">
              <span className="text-emerald-700 dark:text-emerald-400">{money(monthDue.inflow)}</span>
              <span className="font-normal text-muted-foreground">/</span>
              <span>{money(monthDue.outflow)}</span>
            </p>
          </div>
          {monthLowest && (
            <Stat
              label={t('cashPlan.lowestThisMonth')}
              value={money(monthLowest.balance)}
              negative={Number(monthLowest.balance) < 0}
              sub={t('cashPlan.onDay', { date: dayOf(monthLowest.date) })}
              testId="cash-plan-month-lowest"
            />
          )}
          <Stat label={t('cashPlan.leftAtMonthEnd')} value={money(data.end_of_month)} negative={Number(data.end_of_month) < 0} />
        </div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-3">
          <Stat label={t('cashPlan.availableNow')} value={money(data.available_now)} testId="cash-plan-available" />
          <Stat label={t('cashPlan.endOfMonth')} value={money(data.end_of_month)} negative={Number(data.end_of_month) < 0} />
          <Stat
            label={t('cashPlan.lowest', { date: dayOf(data.lowest_date) })}
            value={money(data.lowest_balance)}
            negative={Number(data.lowest_balance) < 0}
          />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span
          className={cn(
            'rounded-full px-3 py-1 font-medium',
            negative
              ? 'bg-rose-100 text-rose-800 dark:bg-rose-500/15 dark:text-rose-300'
              : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300',
          )}
          data-testid="cash-plan-verdict"
        >
          {negative ? t('cashPlan.goesNegative', { date: dayOf(negative) }) : t('cashPlan.staysPositive', { count: ahead })}
        </span>
        {Number(data.card_debt) !== 0 && (
          <span className="text-muted-foreground">{t('cashPlan.cardDebt', { amount: money(Math.abs(Number(data.card_debt))) })}</span>
        )}
      </div>

      {(data.receivables_without_date ?? []).length > 0 && (
        <div className="rounded-xl border border-dashed border-border p-4 text-sm" data-testid="cash-plan-awaiting">
          <p className="font-medium">{t('cashPlan.awaitingTitle')}</p>
          <p className="mt-0.5 text-xs text-muted-foreground">{t('cashPlan.awaitingHint')}</p>
          <ul className="mt-2 space-y-1">
            {(data.receivables_without_date ?? []).map((r) => (
              <li key={r.name} className="flex items-center justify-between gap-3">
                <span>{r.name}</span>
                <span className="font-semibold tabular-nums">{money(r.amount)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {data.cards_without_cycle.length > 0 && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-2 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
          {t('cashPlan.cardsWithoutCycle', { cards: data.cards_without_cycle.join(', ') })}
        </p>
      )}
      {data.unconverted_currencies.length > 0 && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-2 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
          {t('cashPlan.unconverted', { currencies: data.unconverted_currencies.join(', ') })}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <Segmented
          options={[
            { key: 'daily', label: t('cashPlan.daily') },
            { key: 'monthly', label: t('cashPlan.monthly') },
          ]}
          value={view}
          onChange={(v) => setView(v as View)}
        />
        {view === 'monthly' && (
          <>
            <span className="text-xs text-muted-foreground">{t('cashPlan.past')}</span>
            <Segmented
              options={PAST_OPTIONS.map((m) => ({ key: String(m), label: m === 0 ? t('cashPlan.none') : t('cashPlan.monthsShort', { count: m }) }))}
              value={String(past)}
              onChange={(v) => setPast(Number(v))}
            />
            <span className="text-xs text-muted-foreground">{t('cashPlan.ahead')}</span>
            <Segmented
              options={AHEAD_OPTIONS.map((m) => ({ key: String(m), label: t('cashPlan.monthsShort', { count: m }) }))}
              value={String(months)}
              onChange={(v) => setMonths(Number(v))}
            />
          </>
        )}
      </div>

      {view === 'daily' ? (
        <div className="space-y-5">
          <div className="rounded-xl border border-border bg-card p-5">
            <p className="text-sm text-muted-foreground">{t('cashPlan.thisMonth', { month: monthOf(data.today, { month: 'long' }) })}</p>
            <div className="mt-3 h-64" data-testid="cash-plan-daily-chart">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={dayPoints} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                  <XAxis dataKey="day" tickLine={false} axisLine={false} fontSize={11} />
                  <YAxis hide domain={['auto', 'auto']} />
                  <ReferenceLine y={0} stroke="var(--border)" />
                  <ReferenceLine
                    x={Number(data.today.slice(8, 10))}
                    stroke="var(--muted-foreground)"
                    strokeDasharray="2 2"
                    label={{ value: t('cashPlan.today'), position: 'insideTopRight', fontSize: 10, fill: 'var(--muted-foreground)' }}
                  />
                  <Tooltip
                    formatter={(value) => money(Number(value))}
                    labelFormatter={(day) => t('cashPlan.dayLabel', { day })}
                  />
                  <Line type="stepAfter" dataKey="actual" name={t('cashPlan.actual')} stroke="var(--foreground)" strokeWidth={2} dot={false} connectNulls={false} />
                  <Line
                    type="stepAfter"
                    dataKey="projected"
                    name={t('cashPlan.projected')}
                    stroke="var(--foreground)"
                    strokeWidth={2}
                    strokeDasharray="5 4"
                    connectNulls={false}
                    isAnimationActive={false}
                    dot={(props: { cx?: number; cy?: number; index?: number; payload?: { mark: string | null; day: number } }) =>
                      props.payload?.mark ? (
                        <g key={props.index}>
                          <circle
                            cx={props.cx}
                            cy={props.cy}
                            r={4}
                            fill={props.payload.mark === 'out' ? 'var(--chart-expense)' : 'var(--chart-income)'}
                          />
                          <text x={props.cx} y={(props.cy ?? 0) - 9} textAnchor="middle" fontSize={10} fill="var(--muted-foreground)">
                            {props.payload.day}
                          </text>
                        </g>
                      ) : (
                        <g key={props.index} />
                      )
                    }
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">{t('cashPlan.dailyHint', { amount: money(data.daily_typical_spending) })}</p>
          </div>
          <div className="rounded-xl border border-border bg-card p-5">
            <CashPlanDays plan={data} money={money} dayOf={dayOf} />
          </div>
          {(data.months[0]?.done_lines ?? []).length > 0 && (
            <div className="rounded-xl border border-border bg-card p-5">
              <DoneList month={data.months[0]} money={money} dayOf={dayOf} size="md" />
            </div>
          )}
        </div>
      ) : (
        <div className="rounded-xl border border-border bg-card p-3 sm:p-5" aria-busy={isFetching || history.isFetching}>
          {history.isLoading && (
            <LoadingRegion testId="cash-plan-history-skeleton">
              <SkeletonReport figures={0} rows={3} />
            </LoadingRegion>
          )}
          <div className="space-y-6">
            <CashPlanInOutChart
              months={flows}
              currency={currency}
              money={money}
              // More months behind than ahead: open on the latest, else on this month.
              start={pastRows.length > data.months.length ? 'end' : 'start'}
            />
            <CashPlanBalanceChart points={balancePoints} today={data.today} currency={currency} money={money} />
          </div>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-xs sm:text-sm">
              <thead>
                <tr className="text-xs text-muted-foreground">
                  <th className="py-2 text-start font-medium">{t('cashPlan.month')}</th>
                  <th className="py-2 ps-1.5 sm:ps-2 text-end font-medium">{t('cashPlan.inTitle')}</th>
                  <th className="py-2 ps-1.5 sm:ps-2 text-end font-medium">{t('cashPlan.outTitle')}</th>
                  <th className="hidden py-2 ps-1.5 sm:ps-2 text-end font-medium sm:table-cell">{t('cashPlan.result')}</th>
                  <th className="py-2 ps-1.5 sm:ps-2 text-end font-medium">{t('cashPlan.left')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {pastRows.map((m) => {
                  const open = openMonth === m.month
                  return (
                    <Fragment key={m.month}>
                      <tr data-testid="cash-plan-past-month" className="align-top text-muted-foreground">
                        <td className="py-2">
                          <button
                            type="button"
                            className="inline-flex items-center gap-1 whitespace-nowrap font-medium"
                            aria-expanded={open}
                            onClick={() => setOpenMonth(open ? null : m.month)}
                          >
                            {axisMonthLabel(m.month, dateLocale)}
                            {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                          </button>
                          <span className="block text-[11px]">{t('cashPlan.doneMonth')}</span>
                        </td>
                        <td className="py-2 ps-1.5 sm:ps-2 text-end tabular-nums text-emerald-700 dark:text-emerald-400">{money(m.inflow)}</td>
                        <td className="py-2 ps-1.5 sm:ps-2 text-end tabular-nums">{money(m.outflow)}</td>
                        <ResultCell result={m.result} text={signed(m.result)} moved={movedText(m.moved)} />
                        <td className={cn('py-2 ps-1.5 sm:ps-2 text-end font-semibold tabular-nums', Number(m.balance) < 0 && 'text-rose-600 dark:text-rose-400')}>
                          {money(m.balance)}
                          <PhoneResult result={m.result} text={signed(m.result)} />
                        </td>
                      </tr>
                      {open && (
                        <tr>
                          <td colSpan={5} className="bg-muted/40 px-3 py-3">
                            <DoneList month={{ done_lines: m.lines } as CashPlanMonth} money={money} dayOf={dayOf} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
                {data.months.map((m) => {
                  const open = openMonth === m.month
                  const flow = flowOf(m)
                  return (
                    <Fragment key={m.month}>
                      <tr className="align-top">
                        <td className="py-2">
                          <button
                            type="button"
                            className="inline-flex items-center gap-1 whitespace-nowrap font-medium"
                            aria-expanded={open}
                            onClick={() => setOpenMonth(open ? null : m.month)}
                          >
                            {axisMonthLabel(m.month, dateLocale)}
                            {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                          </button>
                        </td>
                        <td className="py-2 ps-1.5 sm:ps-2 text-end tabular-nums text-emerald-700 dark:text-emerald-400">
                          {Number(m.typical_income) > 0 && '~'}{money(flow.inflow)}
                          {m.partial && Number(m.done_inflow ?? 0) > 0 && (
                            <span className="block text-[11px] font-normal text-muted-foreground">
                              {t('cashPlan.doneAndDueIn', { done: money(m.done_inflow), due: money(m.inflow) })}
                            </span>
                          )}
                          {Number(m.from_people ?? 0) > 0 && (
                            <span className="block text-[11px] font-normal text-muted-foreground" data-testid="cash-plan-from-people">
                              {t('cashPlan.includesPeople', { amount: money(m.from_people ?? '0') })}
                            </span>
                          )}
                        </td>
                        <td className="py-2 ps-1.5 sm:ps-2 text-end tabular-nums">
                          ~{money(flow.outflow)}
                          {m.partial && Number(m.done_outflow ?? 0) > 0 && (
                            <span className="block text-[11px] text-muted-foreground">
                              {t('cashPlan.doneAndDueOut', { done: money(m.done_outflow), due: money(m.outflow) })}
                            </span>
                          )}
                        </td>
                        <ResultCell result={m.result} text={signed(m.result)} moved={movedText(m.moved)} />
                        <td className={cn('py-2 ps-1.5 sm:ps-2 text-end font-semibold tabular-nums', Number(m.balance) < 0 && 'text-rose-600 dark:text-rose-400')}>
                          {money(m.balance)}
                          <PhoneResult result={m.result} text={signed(m.result)} />
                        </td>
                      </tr>
                      {open && (
                        <tr>
                          <td colSpan={5} className="bg-muted/40 px-3 py-3">
                            <CashPlanSheet month={m} plan={data} money={money} dayOf={dayOf} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs text-muted-foreground">{t('cashPlan.monthlyHint')}</p>
        </div>
      )}
    </div>
  )
}

const resultColor = (value: number) =>
  cn(value < 0 && 'text-rose-600 dark:text-rose-400', value > 0 && 'text-emerald-700 dark:text-emerald-400')

/** On a phone the result has no column of its own: it sits under what is left. */
function PhoneResult({ result, text }: { result: string | undefined; text: string }) {
  return (
    <span className={cn('block text-[11px] sm:hidden', resultColor(Number(result ?? 0)))} data-testid="cash-plan-result-phone">
      {text}
    </span>
  )
}

/** A month's result, with the part of it that came from or went to investments below. */
function ResultCell({ result, text, moved }: { result: string | undefined; text: string; moved: string | undefined }) {
  const value = Number(result ?? 0)
  return (
    <td className="hidden py-2 ps-2 text-end font-semibold tabular-nums sm:table-cell" data-testid="cash-plan-result">
      <span className={resultColor(value)}>{text}</span>
      {moved && <span className="block text-[11px] font-normal text-muted-foreground">{moved}</span>}
    </td>
  )
}

function Stat({ label, value, negative, positive, sub, testId }: { label: string; value: string; negative?: boolean; positive?: boolean; sub?: string; testId?: string }) {
  return (
    <div className="rounded-xl border border-border bg-card p-4" data-testid={testId}>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={cn('mt-1 text-2xl font-bold tabular-nums', negative && 'text-rose-600 dark:text-rose-400', positive && 'text-emerald-700 dark:text-emerald-400')}>{value}</p>
      {sub && <p className="mt-0.5 text-xs text-muted-foreground">{sub}</p>}
    </div>
  )
}

function Segmented({
  options,
  value,
  onChange,
}: {
  options: { key: string; label: string }[]
  value: string
  onChange: (key: string) => void
}) {
  return (
    <div className="flex rounded-lg bg-muted p-0.5 text-xs" role="group">
      {options.map((o) => (
        <button
          key={o.key}
          type="button"
          aria-pressed={value === o.key}
          onClick={() => onChange(o.key)}
          className={cn('rounded-md px-3 py-1', value === o.key && 'bg-card font-medium shadow-sm')}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}
