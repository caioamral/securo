// The Analysis tab's commitments (ADR 0134): what the assets being paid off
// ask for, month by month, against the money that can be used today.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { ScrollableChart } from '@/components/scrollable-chart'
import { axisMonthLabel } from '@/lib/date-utils'

import { assets } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useWorkspace } from '@/contexts/workspace-context'
import { Skeleton } from '@/components/ui/skeleton'
import { Segmented } from '@/components/segmented'

const COMMITTED_COLOR = '#0EA5E9'
const AXIS_WIDTH = 64
const MARGIN = { top: 16, right: 0, bottom: 0, left: 0 }

type Range = 12 | 24 | 36 | 60

function monthLabel(iso: string, locale: string, long = false): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { month: long ? 'long' : 'short', year: long ? 'numeric' : '2-digit' })
}

function dayLabel(iso: string, locale: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { day: '2-digit', month: 'short', year: 'numeric' })
}

export function InvestmentCommitmentsCard() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const { hasModule } = useWorkspace()
  const [months, setMonths] = useState<Range>(36)
  const { data, isLoading, isError } = useQuery({
    queryKey: ['assets', 'analysis', 'commitments', months],
    queryFn: () => assets.analysisCommitments(months),
  })
  const currency = data?.currency ?? 'BRL'
  const money = (value: string | number | null | undefined) =>
    value == null ? '—' : mask(formatCurrency(Number(value), currency, locale))
  const reserve = data ? Number(data.reserve.total) : 0
  const yAxis = {
    tick: { fontSize: 11, fill: 'var(--muted-foreground)' },
    tickLine: false,
    axisLine: false,
    width: AXIS_WIDTH,
    tickFormatter: (value: number) => mask(value.toLocaleString(locale, { notation: 'compact', maximumFractionDigits: 1 })),
  }
  const chartData = (data?.items ?? []).map(item => ({
    month: monthLabel(item.month, locale),
    axis: axisMonthLabel(item.month, locale),
    amount: Number(item.amount),
    cumulative: Number(item.cumulative),
  }))

  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-foreground">{t('assets.analysis.commitments.title')}</h2>
          <p className="text-sm text-muted-foreground">{t('assets.analysis.commitments.hint')}</p>
        </div>
        <Segmented
          label={t('assets.analysis.commitments.title')}
          value={months}
          onChange={setMonths}
          options={([12, 24, 36, 60] as Range[]).map(value => ({
            value,
            label: t('assets.analysis.months', { count: value }),
          }))}
        />
      </div>
      {isLoading && <Skeleton className="h-56 w-full" />}
      {isError && <p className="text-sm text-destructive">{t('assets.analysis.failed')}</p>}
      {data && data.assets.length === 0 && (
        <p className="text-sm text-muted-foreground">{t('assets.analysis.commitments.none')}</p>
      )}
      {data && data.assets.length > 0 && (
        <>
          <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
            <div>
              <dt className="text-xs text-muted-foreground">{t('assets.analysis.commitments.inRange', { months: data.months })}</dt>
              <dd className="text-lg font-semibold tabular-nums text-foreground">{money(data.total_in_horizon)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">{t('assets.analysis.commitments.reserve')}</dt>
              <dd className="text-lg font-semibold tabular-nums text-foreground">{money(data.reserve.total)}</dd>
              <dd className="text-xs text-muted-foreground">
                {t('assets.analysis.commitments.reserveParts', {
                  cash: money(data.reserve.cash),
                  holdings: money(data.reserve.liquid_holdings),
                })}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">{t('assets.analysis.commitments.passes')}</dt>
              <dd className="text-lg font-semibold text-foreground">
                {data.exceeds_reserve_month
                  ? monthLabel(data.exceeds_reserve_month, locale, true)
                  : t('assets.analysis.commitments.covered')}
              </dd>
            </div>
          </dl>
          <ScrollableChart
            points={chartData.length}
            axisWidth={AXIS_WIDTH}
            start="start"
            axis={
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={chartData} margin={MARGIN}>
                  <XAxis dataKey="axis" tick={{ fontSize: 11, fill: 'transparent' }} tickLine={false} axisLine={false} />
                  <YAxis {...yAxis} />
                  <ReferenceLine y={reserve} ifOverflow="extendDomain" stroke="transparent" />
                  <Area dataKey="cumulative" stroke="none" fill="none" isAnimationActive={false} />
                </AreaChart>
              </ResponsiveContainer>
            }
          >
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData} margin={{ ...MARGIN, right: 16 }}>
                <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 3" />
                <XAxis dataKey="axis" tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }} tickLine={false} axisLine={false} minTickGap={16} />
                <YAxis {...yAxis} hide />
                <Tooltip
                  cursor={{ stroke: 'var(--muted-foreground)', strokeDasharray: '3 3' }}
                  labelFormatter={(label, payload) => payload?.[0]?.payload?.month ?? label}
                  formatter={(value, name) => [money(typeof value === 'number' ? value : null), name]}
                  contentStyle={{ background: 'var(--card)', border: '1px solid var(--border)', borderRadius: 8, fontSize: 12 }}
                />
                <ReferenceLine
                  y={reserve}
                  ifOverflow="extendDomain"
                  stroke="var(--foreground)"
                  strokeDasharray="4 4"
                  label={{ value: t('assets.analysis.commitments.reserve'), position: 'insideTopLeft', fontSize: 11, fill: 'var(--muted-foreground)' }}
                />
                <Area
                  type="monotone"
                  dataKey="cumulative"
                  name={t('assets.analysis.commitments.cumulative')}
                  stroke={COMMITTED_COLOR}
                  strokeWidth={2}
                  fill={COMMITTED_COLOR}
                  fillOpacity={0.12}
                />
                <Area type="monotone" dataKey="amount" name={t('assets.analysis.commitments.month')} stroke="none" fill="none" activeDot={false} />
              </AreaChart>
            </ResponsiveContainer>
          </ScrollableChart>
          <p className="text-xs text-muted-foreground">
            {t('assets.analysis.commitments.noIncome')}{' '}
            {hasModule('reports') && (
              <Link to="/reports?tab=cash_plan" className="font-medium text-primary hover:underline">
                {t('assets.analysis.commitments.openCashPlan')}
              </Link>
            )}
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-muted-foreground">
                  <th scope="col" className="py-2 text-left font-medium">{t('assets.analysis.commitments.asset')}</th>
                  <th scope="col" className="py-2 text-right font-medium">{t('assets.analysis.commitments.next')}</th>
                  <th scope="col" className="py-2 text-right font-medium">{t('assets.analysis.commitments.inRange', { months: data.months })}</th>
                  <th scope="col" className="py-2 text-right font-medium">{t('assets.analysis.commitments.remaining')}</th>
                  <th scope="col" className="py-2 text-right font-medium">{t('assets.analysis.commitments.uncovered')}</th>
                </tr>
              </thead>
              <tbody>
                {data.assets.map(item => (
                  <tr key={item.asset_id} className="border-b border-border/60 last:border-0">
                    <td className="py-1.5 text-foreground">
                      {item.name}
                      {item.asset_class && (
                        <span className="ml-1 text-xs text-muted-foreground">· {t(`assets.classes.${item.asset_class}`)}</span>
                      )}
                    </td>
                    <td className="py-1.5 text-right tabular-nums text-foreground">
                      {item.next_date ? (
                        <>
                          {money(item.next_amount)}
                          <span className="block text-xs text-muted-foreground">{dayLabel(item.next_date, locale)}</span>
                        </>
                      ) : '—'}
                    </td>
                    <td className="py-1.5 text-right tabular-nums text-foreground">{money(item.in_horizon)}</td>
                    <td className="py-1.5 text-right tabular-nums text-foreground">
                      {item.open_ended ? (
                        <span className="text-xs text-muted-foreground">{t('assets.analysis.commitments.openEnded')}</span>
                      ) : (
                        <>
                          {money(item.remaining)}
                          {item.last_date && (
                            <span className="block text-xs text-muted-foreground">
                              {t('assets.analysis.commitments.until', { date: monthLabel(item.last_date, locale, true) })}
                            </span>
                          )}
                        </>
                      )}
                    </td>
                    <td className="py-1.5 text-right tabular-nums text-muted-foreground">
                      {item.uncovered != null && Number(item.uncovered) !== 0 ? money(item.uncovered) : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.unconverted_currencies.length > 0 && (
            <p className="text-xs text-muted-foreground">
              {t('assets.analysis.commitments.unconverted', { currencies: data.unconverted_currencies.join(', ') })}
            </p>
          )}
        </>
      )}
    </section>
  )
}
