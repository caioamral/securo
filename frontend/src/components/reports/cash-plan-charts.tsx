import { useTranslation } from 'react-i18next'
import {
  Bar, BarChart, CartesianGrid, Line, LineChart, Rectangle, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
  type BarShapeProps,
} from 'recharts'

import { ScrollableChart } from '@/components/scrollable-chart'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { cashFlowBar, cashFlowTopSeries, type CashFlowSeries } from '@/lib/cash-flow-bars'
import type { BalancePoint } from '@/lib/cash-plan-balance'
import { axisMonthLabel } from '@/lib/date-utils'
import { formatCompactCurrency } from '@/lib/format'

type Money = (v: string | number | null | undefined) => string

export interface MonthFlow {
  month: string
  inflow: number
  outflow: number
}

const tooltipBox = 'rounded-xl border border-border bg-card px-3 py-2 text-xs shadow-md'
const tick = { fontSize: 10, fill: 'var(--muted-foreground)' }
const margin = { top: 8, right: 8, left: 0, bottom: 0 }
const AXIS_WIDTH = 68
const SERIES: { key: CashFlowSeries; color: string }[] = [
  { key: 'inflow', color: 'var(--chart-income)' },
  { key: 'outflow', color: 'var(--chart-expense)' },
]

const netColor = (net: number) =>
  net === 0 ? 'var(--muted-foreground)' : net > 0 ? 'var(--chart-income)' : 'var(--chart-expense)'

function useAxisMoney(currency: string) {
  const locale = useDisplayLocale()
  const { privacyMode } = usePrivacyMode()
  return (value: number) => (privacyMode ? '' : value === 0 ? '0' : formatCompactCurrency(value, currency, locale))
}

/** What came in and went out month by month, each column ending at the month's
 *  net (see `cashFlowBar`). */
export function CashPlanInOutChart({
  months, currency, money, start,
}: {
  months: MonthFlow[]
  currency: string
  money: Money
  start: 'start' | 'end'
}) {
  const { t } = useTranslation()
  const dateLocale = useDateLocale()
  const axisMoney = useAxisMoney(currency)
  const data = months.map((m) => ({ month: m.month, ...cashFlowBar(m.inflow, m.outflow) }))
  const yAxis = <YAxis tickFormatter={axisMoney} tick={tick} axisLine={false} tickLine={false} width={AXIS_WIDTH} />
  const xAxis = (
    <XAxis dataKey="month" tickFormatter={(iso) => axisMonthLabel(String(iso), dateLocale)} tick={tick} axisLine={false} tickLine={false} />
  )
  return (
    <div data-testid="cash-plan-in-out">
      <p className="text-sm font-medium">{t('cashPlan.chartInOut')}</p>
      <ScrollableChart
        points={data.length}
        start={start}
        axisWidth={AXIS_WIDTH}
        className="mt-2 h-56"
        axis={
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ ...margin, right: 0 }} stackOffset="none">
              {/* Drawn for its height alone, so both charts keep the same plot area. */}
              <XAxis dataKey="month" tick={{ ...tick, fill: 'transparent' }} axisLine={false} tickLine={false} />
              {yAxis}
              {/* The same series, drawing nothing: the scale then matches the plot's, round ticks and zero included. */}
              {SERIES.map(({ key }) => (
                <Bar key={key} dataKey={key} stackId="flow" shape={() => <g />} isAnimationActive={false} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        }
      >
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={margin} stackOffset="none">
            <CartesianGrid vertical={false} stroke="var(--border)" />
            {xAxis}
            <YAxis hide />
            <ReferenceLine y={0} stroke="var(--muted-foreground)" />
            <Tooltip
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const point = payload[0].payload as (typeof data)[number]
                return (
                  <div className={tooltipBox}>
                    <p className="mb-1 font-medium">{axisMonthLabel(point.month, dateLocale)}</p>
                    <p style={{ color: 'var(--chart-income)' }}>{t('cashPlan.inTitle')}: {money(point.inflowAmount)}</p>
                    <p style={{ color: 'var(--chart-expense)' }}>{t('cashPlan.outTitle')}: {money(point.outflowAmount)}</p>
                    <p className="font-medium" style={{ color: netColor(point.netFlow) }}>{t('cashPlan.result')}: {money(point.netFlow)}</p>
                  </div>
                )
              }}
            />
            {SERIES.map(({ key, color }) => (
              <Bar
                key={key}
                dataKey={key}
                stackId="flow"
                fill={color}
                maxBarSize={28}
                isAnimationActive={false}
                shape={(props: BarShapeProps) => (
                  <Rectangle {...props} radius={cashFlowTopSeries(props.payload) === key ? [4, 4, 0, 0] : 0} />
                )}
              />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </ScrollableChart>
      <div className="mt-1 flex justify-center gap-4 text-xs text-muted-foreground">
        {SERIES.map(({ key, color }) => (
          <span key={key} className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
            {t(key === 'inflow' ? 'cashPlan.inTitle' : 'cashPlan.outTitle')}
          </span>
        ))}
      </div>
    </div>
  )
}

/** The money in the accounts day by day: solid up to today, dashed ahead. */
export function CashPlanBalanceChart({
  points, today, currency, money,
}: {
  points: BalancePoint[]
  today: string
  currency: string
  money: Money
}) {
  const { t } = useTranslation()
  const dateLocale = useDateLocale()
  const axisMoney = useAxisMoney(currency)
  return (
    <div data-testid="cash-plan-balance">
      <p className="text-sm font-medium">{t('cashPlan.chartBalance')}</p>
      <div className="mt-2 h-56">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={margin}>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis
              dataKey="date"
              // One label per month at most: the first day of each.
              ticks={points.filter((p) => p.date.endsWith('-01')).map((p) => p.date)}
              tickFormatter={(iso) => axisMonthLabel(String(iso), dateLocale)}
              minTickGap={12}
              tick={tick}
              axisLine={false}
              tickLine={false}
            />
            <YAxis tickFormatter={axisMoney} tick={tick} axisLine={false} tickLine={false} width={AXIS_WIDTH} />
            <ReferenceLine y={0} stroke="var(--muted-foreground)" />
            <ReferenceLine x={today} stroke="var(--muted-foreground)" strokeDasharray="2 2" />
            <Tooltip
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const point = payload[0].payload as BalancePoint
                const day = new Date(`${point.date}T00:00:00`).toLocaleDateString(dateLocale, {
                  day: 'numeric', month: 'short', year: 'numeric',
                })
                return (
                  <div className={tooltipBox}>
                    <p className="mb-1 font-medium">{day}</p>
                    <p>
                      {point.actual !== null ? t('cashPlan.actual') : t('cashPlan.projected')}:{' '}
                      {money(point.actual ?? point.projected)}
                    </p>
                  </div>
                )
              }}
            />
            {/* No dots and no animation: a few years of days are some two thousand points. */}
            <Line type="stepAfter" dataKey="actual" stroke="var(--foreground)" strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line type="stepAfter" dataKey="projected" stroke="var(--foreground)" strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}
