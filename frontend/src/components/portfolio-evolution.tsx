// The portfolio's return over time on the Analysis tab (ADR 0164): the daily
// cumulative line of the portfolio against the CDI and the IPCA, over the period,
// holdings and method the controls above pick. The IPCA is published once a
// month, so its line joins the monthly points.
import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { assets } from '@/lib/api'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { Skeleton } from '@/components/ui/skeleton'
import { ipcaCumulative } from '@/lib/ipca-cumulative'
import { EXTRA_COLORS, keyOf } from '@/lib/benchmark-keys'
import type { BenchmarkMatch, PortfolioPerformancePeriod, ReturnScope } from '@/types'

const PORTFOLIO_COLOR = '#10B981'
const CDI_COLOR = '#6366F1'
const IPCA_COLOR = '#F59E0B'
const CDI_BENCHMARK = { provider: 'b3', symbol: 'B3:DI', name: 'CDI', exchange: null } as const

const PERIOD_OF_MONTHS: Record<number, PortfolioPerformancePeriod> = {
  3: '3m',
  6: '6m',
  12: '1y',
  24: '2y',
  36: '3y',
  60: '5y',
}

export function EvolutionCard({
  months,
  method,
  picked,
  scope,
  showCdi,
  showIpca,
  extras,
}: {
  extras: BenchmarkMatch[]
  months: number
  method: 'twr' | 'mwr'
  picked: string[]
  scope: ReturnScope
  showCdi: boolean
  showIpca: boolean
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const period = PERIOD_OF_MONTHS[months] ?? '1y'
  const performance = useQuery({
    queryKey: ['assets', 'analysis', 'evolution', period, method, scope, [...picked].sort(), extras.map(keyOf)],
    queryFn: () => assets.performance([CDI_BENCHMARK, ...extras], period, null, undefined, picked, null, method, scope),
  })
  const monthly = useQuery({
    queryKey: ['assets', 'analysis', 'monthly-returns', months, method, scope, [...picked].sort()],
    queryFn: () => assets.analysisMonthlyReturns(months, { assetIds: picked, method, scope }),
  })
  const data = performance.data
  const cdiKey = `${CDI_BENCHMARK.provider}:${CDI_BENCHMARK.symbol}`
  const rows = useMemo(() => {
    if (!data) return []
    const days = data.points.map(point => point.date)
    const inflation = ipcaCumulative(monthly.data?.items ?? [], data.start_date, days)
    return data.points.map((point, index) => ({
      date: point.date,
      portfolio: point.portfolio,
      cdi: point.benchmarks[cdiKey] ?? null,
      ipca: inflation[index],
      ...Object.fromEntries(extras.map(item => [keyOf(item), point.benchmarks[keyOf(item)] ?? null])),
    }))
  }, [data, monthly.data, cdiKey, extras])
  const label = (iso: string) =>
    new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { day: '2-digit', month: 'short', year: '2-digit' })
  const pct = (value: number | null | undefined) =>
    value == null ? '—' : `${value > 0 ? '+' : ''}${value.toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`
  const risk = data?.risk
  const portfolioName = t('assets.analysis.portfolio')

  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-5">
      <div>
        <h2 className="text-base font-semibold text-foreground">{t('assets.analysis.evolutionTitle')}</h2>
        <p className="text-sm text-muted-foreground">{t('assets.analysis.evolutionHint')}</p>
        {scope !== 'liquid' && (
          <p className="text-xs text-muted-foreground">{t('assets.analysis.scopeNote')}</p>
        )}
      </div>
      {data?.coverage_percent != null && data.coverage_percent < 100 && (
        <p className="text-xs text-muted-foreground">
          {t('assets.analysis.lowestCoverage')}: {data.coverage_percent.toLocaleString(locale, { maximumFractionDigits: 1 })}%
        </p>
      )}
      {performance.isLoading && <Skeleton className="h-64 w-full" />}
      {performance.isError && <p className="text-sm text-destructive">{t('assets.analysis.failed')}</p>}
      {data && rows.length < 2 && <p className="text-sm text-muted-foreground">{t('assets.performanceNoData')}</p>}
      {data && rows.length >= 2 && (
        <>
          <ul className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
            <li className="tabular-nums">
              <span className="text-muted-foreground">{portfolioName}: </span>
              <span className="font-semibold text-foreground">{pct(data.portfolio_return)}</span>
            </li>
            {showCdi && (
              <li className="tabular-nums">
                <span className="text-muted-foreground">CDI: </span>
                <span className="font-semibold text-foreground">{pct(data.benchmark_return)}</span>
              </li>
            )}
            {extras.map(item => (
              <li key={keyOf(item)} className="tabular-nums">
                <span className="text-muted-foreground">{item.name}: </span>
                <span className="font-semibold text-foreground">
                  {pct(data.benchmarks.find(metric => metric.key === keyOf(item))?.benchmark_return)}
                </span>
              </li>
            ))}
            {showIpca && (
              <li className="tabular-nums">
                <span className="text-muted-foreground">IPCA: </span>
                <span className="font-semibold text-foreground">{pct(monthly.data?.ipca_return)}</span>
              </li>
            )}
          </ul>
          <div className="h-64 w-full" role="img" aria-label={t('assets.analysis.evolutionTitle')}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={rows} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="var(--border)" vertical={false} />
                <XAxis
                  dataKey="date"
                  tickFormatter={label}
                  tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }}
                  tickLine={false}
                  axisLine={false}
                  minTickGap={48}
                />
                <YAxis
                  tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }}
                  tickLine={false}
                  axisLine={false}
                  width={44}
                  tickFormatter={(value: number) => `${value.toLocaleString(locale, { maximumFractionDigits: 1 })}%`}
                />
                <Tooltip
                  labelFormatter={(value) => label(String(value))}
                  formatter={(value, name) => [pct(typeof value === 'number' ? value : null), String(name)]}
                />
                <Line type="monotone" dataKey="portfolio" name={portfolioName} stroke={PORTFOLIO_COLOR} strokeWidth={2.5} dot={false} />
                {showCdi && <Line type="monotone" dataKey="cdi" name="CDI" stroke={CDI_COLOR} strokeWidth={2} dot={false} connectNulls />}
                {extras.map((item, index) => (
                  <Line key={keyOf(item)} type="monotone" dataKey={keyOf(item)} name={item.name} stroke={EXTRA_COLORS[index]} strokeWidth={2} dot={false} connectNulls />
                ))}
                {showIpca && (
                  <Line type="linear" dataKey="ipca" name="IPCA" stroke={IPCA_COLOR} strokeWidth={2} strokeDasharray="5 4" dot={false} connectNulls />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>
          {risk && (
            <details className="rounded-lg border border-border p-3">
              <summary className="cursor-pointer text-sm font-semibold text-foreground">{t('assets.performanceRisk')}</summary>
              <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                {[
                  ['performanceRiskAnnualizedReturn', pct(risk.annualized_return)],
                  ['performanceRiskVolatility', risk.annualized_volatility == null ? '—' : `${risk.annualized_volatility.toLocaleString(locale, { maximumFractionDigits: 2 })}%`],
                  ['performanceRiskMaxDrawdown', pct(risk.max_drawdown)],
                  ['performanceRiskSharpe', risk.sharpe == null ? '—' : risk.sharpe.toLocaleString(locale, { maximumFractionDigits: 2 })],
                  ['performanceRiskSortino', risk.sortino == null ? '—' : risk.sortino.toLocaleString(locale, { maximumFractionDigits: 2 })],
                  ['performanceRiskCalmar', risk.calmar == null ? '—' : risk.calmar.toLocaleString(locale, { maximumFractionDigits: 2 })],
                ].map(([key, value]) => (
                  <div key={key}>
                    <dt className="text-xs text-muted-foreground">{t(`assets.${key}`)}</dt>
                    <dd className="text-base font-semibold tabular-nums text-foreground">{value}</dd>
                  </div>
                ))}
              </dl>
            </details>
          )}
        </>
      )}
    </section>
  )
}
