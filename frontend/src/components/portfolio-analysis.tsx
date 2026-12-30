// The portfolio's Analysis tab (ADR 0133): what it is made of, by class and
// by liquidity, its return month by month against the CDI, and what the
// assets being paid off ask for against the liquid reserve (ADR 0134), and the
// distance from the person's target allocation (ADR 0135), and what the holdings
// paid out (ADR 0139), counted in the return.
import { useId, useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { getAssetDisplayName } from '@/lib/asset-label'
import { useTranslation } from 'react-i18next'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { assets } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { axisMonthLabel } from '@/lib/date-utils'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { Skeleton } from '@/components/ui/skeleton'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Button } from '@/components/ui/button'
import { Hint } from '@/components/ui/tooltip'
import { Segmented } from '@/components/segmented'
import { LoadInSequence } from '@/components/load-in-sequence'
import { InvestmentCommitmentsCard } from '@/components/investment-commitments'
import { AllocationTargetsCard } from '@/components/allocation-targets'
import { AssetIncomesCard } from '@/components/asset-incomes'
import { IlliquidReturnsCard } from '@/components/illiquid-returns'
import { EvolutionCard } from '@/components/portfolio-evolution'
import { BenchmarkPicker } from '@/components/benchmark-picker'
import { SavedViews } from '@/components/portfolio-saved-views'
import { useWorkspace } from '@/contexts/workspace-context'
import { readBenchmarkSelections, writeBenchmarkSelections } from '@/lib/portfolio-performance-utils'
import { ScrollableChart } from '@/components/scrollable-chart'
import type { AllocationHolding, AllocationSlice, AllocationView, BenchmarkMatch, MonthlyReturn, ReturnScope } from '@/types'

// The performance screen's own colors: the portfolio green, the first index indigo.
const PORTFOLIO_COLOR = '#10B981'
const CDI_COLOR = '#6366F1'
const IPCA_COLOR = '#F59E0B'
const RETURNS_AXIS_WIDTH = 44
const RETURNS_MARGIN = { top: 4, right: 0, bottom: 0, left: 0 }

const PERIODS = [3, 6, 12, 24, 36, 60]
type Method = 'twr' | 'mwr'
const SCOPES: ReturnScope[] = ['liquid', 'all', 'illiquid']
const ILLIQUID_CLASSES = ['real_estate', 'in_payment']

type Scope = 'portfolio' | 'wealth' | 'exposure'

type HoldingLine = { key: string; holding: AllocationHolding; total: string; paid?: string; owed?: string }

// One line per asset: an asset being paid off comes as two rows (what was paid
// and what its contract still owes, ADR 0141) that are shown as one, its total
// with the two parts under it.
function linesOf(items: AllocationHolding[]): HoldingLine[] {
  const lines: HoldingLine[] = []
  const owing = new Map<string, HoldingLine>()
  for (const [i, h] of items.entries()) {
    const key = `${h.asset_id ?? h.kind}-${i}`
    const merged = h.asset_id ? owing.get(h.asset_id) : undefined
    if (h.kind === 'contract') {
      if (merged) {
        merged.owed = h.value
        merged.total = (Number(merged.total) + Number(h.value)).toFixed(2)
      } else {
        const line: HoldingLine = { key, holding: h, total: h.value, owed: h.value }
        lines.push(line)
        if (h.asset_id) owing.set(h.asset_id, line)
      }
    } else if (merged) {
      merged.paid = h.value
      merged.holding = h
      merged.total = (Number(merged.total) + Number(h.value)).toFixed(2)
    } else {
      const line: HoldingLine = { key, holding: h, total: h.value }
      lines.push(line)
      if (h.asset_id) owing.set(h.asset_id, line)
    }
  }
  return lines.sort((a, b) => Number(b.total) - Number(a.total) || a.holding.name.localeCompare(b.holding.name))
}

function SliceList({
  title,
  slices,
  labelOf,
  money,
  locale,
}: {
  locale: string
  title: string
  slices: AllocationSlice[]
  labelOf: (key: string) => string
  money: (value: string) => string
}) {
  const { t } = useTranslation()
  const [open, setOpen] = useState<string | null>(null)
  // The contracted rate, when there is one: the only part of a row that the
  // group it sits in does not already say.
  const rateOf = (h: AllocationHolding) => {
    if (h.indexer && h.indexer_pct != null)
      return t('assets.analysis.rate', { pct: h.indexer_pct, indexer: h.indexer.toUpperCase() })
    if (h.fixed_rate != null) return t('assets.analysis.fixedRate', { pct: h.fixed_rate })
    return null
  }
  // The full reading of a row (class, liquidity, rate and where it came from),
  // kept in the hint so the list itself stays short.
  const detailOf = (h: AllocationHolding) => {
    if (h.kind === 'cash') return t('assets.analysis.cash')
    const parts = [t(`assets.classes.${h.asset_class}`), t(`assets.analysis.liquidity.${h.liquidity}`)]
    const rate = rateOf(h)
    if (rate) parts.push(rate)
    if (h.source) parts.push(t(`assets.analysis.source.${h.source}`))
    return parts.join(' · ')
  }
  return (
    <div className="space-y-2">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{title}</h3>
      <ul className="space-y-2">
        {slices.map(slice => {
          const items = slice.holdings ?? []
          const isOpen = open === slice.key
          const label = labelOf(slice.key)
          return (
            <li key={slice.key} className="space-y-1">
              <button
                type="button"
                className="flex w-full items-baseline justify-between gap-3 text-left text-sm"
                aria-expanded={isOpen}
                aria-label={t(isOpen ? 'assets.analysis.holdingsHide' : 'assets.analysis.holdingsToggle', { name: label })}
                onClick={() => setOpen(isOpen ? null : slice.key)}
              >
                <span className="flex min-w-0 items-center gap-1 text-foreground">
                  {isOpen ? <ChevronDown className="h-3.5 w-3.5 shrink-0" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0" />}
                  <span className="truncate">{label}</span>
                </span>
                <span className="shrink-0 tabular-nums text-muted-foreground">
                  <span className="text-foreground">{money(slice.value)}</span> ·{' '}
                  {slice.share.toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%
                </span>
              </button>
              <div className="h-1.5 rounded-full bg-muted" aria-hidden="true">
                <div className="h-1.5 rounded-full bg-primary" style={{ width: `${Math.max(slice.share, 0.5)}%` }} />
              </div>
              {isOpen && (
                <ul className="space-y-1 pl-5 pt-1 text-xs">
                  {linesOf(items).map(line => (
                    <li key={line.key} className="flex items-baseline justify-between gap-3">
                      <span className="min-w-0 flex-1">
                        <Hint label={detailOf(line.holding)}>
                          <span className="block truncate text-foreground">
                            {line.holding.kind === 'cash' ? t('assets.analysis.cash') : line.holding.name}
                            {rateOf(line.holding) && (
                              <span className="text-muted-foreground"> · {rateOf(line.holding)}</span>
                            )}
                          </span>
                        </Hint>
                        {line.owed != null && (
                          <span className="block truncate text-muted-foreground">
                            {line.paid != null
                              ? t('assets.analysis.paidAndOwed', { paid: money(line.paid), owed: money(line.owed) })
                              : t('assets.analysis.owedOnly', { owed: money(line.owed) })}
                          </span>
                        )}
                      </span>
                      <span className="shrink-0 tabular-nums text-foreground">{money(line.total)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function AllocationCard() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const [scope, setScope] = useState<Scope>('portfolio')
  const { data, isLoading, isError } = useQuery({
    queryKey: ['assets', 'analysis', 'allocation'],
    queryFn: assets.analysisAllocation,
  })
  const money = (value: string) => mask(formatCurrency(Number(value), data?.currency ?? 'BRL', locale))
  const hasContracts = Number(data?.contracts_owed ?? 0) > 0 && data?.exposure != null
  const shown: Scope = scope === 'exposure' && !hasContracts ? 'wealth' : scope
  const view: AllocationView | undefined = data ? (data[shown] ?? undefined) : undefined
  const classLabel = (key: string) => (key === 'cash' ? t('assets.analysis.cash') : t(`assets.classes.${key}`))
  const liquidityLabel = (key: string) => t(`assets.analysis.liquidity.${key}`)

  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-foreground">{t('assets.analysis.allocationTitle')}</h2>
          {view && (
            <p className="text-sm text-muted-foreground">
              {t('assets.analysis.total')}: <span className="tabular-nums text-foreground">{money(view.total)}</span>
            </p>
          )}
        </div>
        <Segmented
          label={t('assets.analysis.allocationTitle')}
          value={shown}
          onChange={setScope}
          options={[
            { value: 'portfolio', label: t('assets.analysis.scopePortfolio') },
            { value: 'wealth', label: t('assets.analysis.scopeWealth') },
            ...(hasContracts ? [{ value: 'exposure' as const, label: t('assets.analysis.scopeExposure') }] : []),
          ]}
        />
      </div>
      {isLoading && <Skeleton className="h-40 w-full" />}
      {isError && <p className="text-sm text-destructive">{t('assets.analysis.failed')}</p>}
      {view && view.by_class.length === 0 && (
        <p className="text-sm text-muted-foreground">{t('assets.analysis.noHoldings')}</p>
      )}
      {view && view.by_class.length > 0 && (
        <div className="grid gap-6 md:grid-cols-2">
          <SliceList title={t('assets.analysis.byClass')} slices={view.by_class} labelOf={classLabel} money={money} locale={locale} />
          <SliceList title={t('assets.analysis.byLiquidity')} slices={view.by_liquidity} labelOf={liquidityLabel} money={money} locale={locale} />
        </div>
      )}
      {data && (
        <div className="space-y-1 text-xs text-muted-foreground">
          <p>
            {shown === 'portfolio'
              ? t('assets.analysis.scopePortfolioHint')
              : shown === 'wealth'
                ? t('assets.analysis.scopeWealthHint')
                : t('assets.analysis.scopeExposureHint', { owed: money(data.contracts_owed ?? '0') })}
          </p>
          {data.unclassified_count > 0 && (
            <p>{t('assets.analysis.unclassified', { count: data.unclassified_count })}</p>
          )}
          {data.unpriced.length > 0 && (
            <p>{t('assets.analysis.unpriced', { names: data.unpriced.map(h => h.name).join(', ') })}</p>
          )}
        </div>
      )}
    </section>
  )
}

function pct(value: number | null | undefined, locale: string, signed = false): string {
  if (value == null) return '—'
  const text = value.toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return `${signed && value > 0 ? '+' : ''}${text}%`
}

function monthLabel(iso: string, locale: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { month: 'short', year: '2-digit' })
}

function dayLabel(iso: string, locale: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { day: '2-digit', month: 'short', year: 'numeric' })
}

function ReturnsControls({
  months,
  setMonths,
  method,
  setMethod,
  scope,
  setScope,
  picked,
  setPicked,
  showCdi,
  setShowCdi,
  showIpca,
  setShowIpca,
  extras,
  setExtras,
  workspaceId,
}: {
  extras: BenchmarkMatch[]
  setExtras: (value: BenchmarkMatch[]) => void
  workspaceId: string
  months: number
  setMonths: (value: number) => void
  method: Method
  setMethod: (value: Method) => void
  scope: ReturnScope
  setScope: (value: ReturnScope) => void
  picked: string[]
  setPicked: (value: string[] | ((current: string[]) => string[])) => void
  showCdi: boolean
  setShowCdi: (value: boolean) => void
  showIpca: boolean
  setShowIpca: (value: boolean) => void
}) {
  const { t } = useTranslation()

  // The holdings that can be picked: what the return reads (no property, vehicle,
  // thing being paid off, nor a holding valued at what was paid into it).
  const inventory = useQuery({ queryKey: ['assets', 'list'], queryFn: () => assets.list() })
  const pickable = (inventory.data ?? []).filter(asset => {
    if (asset.valuation_method === 'contributions') return false
    const assetClass = asset.classification?.asset_class ?? 'other'
    const illiquid = ILLIQUID_CLASSES.includes(assetClass)
    const liquid = !['real_estate', 'vehicle', 'in_payment', 'other'].includes(assetClass)
    return scope === 'illiquid' ? illiquid : scope === 'all' ? illiquid || liquid : liquid
  })
  const chip = (on: boolean, toggle: () => void, label: string, color: string) => (
    <button
      type="button"
      aria-pressed={on}
      onClick={toggle}
      className={`inline-flex h-8 items-center gap-2 rounded-lg border px-3 text-xs font-semibold transition-colors ${on ? 'border-primary/40 bg-accent text-foreground' : 'border-border bg-card text-muted-foreground hover:text-foreground'}`}
    >
      <span className="size-2.5 rounded-full" style={{ backgroundColor: on ? color : 'var(--chart-muted)' }} />
      {label}
    </button>
  )
  return (
    <section className="space-y-3 rounded-xl border border-border bg-card p-5">
      <h2 className="text-base font-semibold text-foreground">{t('assets.analysis.controlsTitle')}</h2>
        <div className="flex flex-wrap items-center gap-2">
          <Segmented
            label={t('assets.analysis.methodLabel')}
            value={method}
            onChange={setMethod}
            options={[
              { value: 'twr', label: t('assets.analysis.methodTwr') },
              { value: 'mwr', label: t('assets.analysis.methodMwr') },
            ]}
          />
          <Segmented
            label={t('assets.analysis.scopeLabel')}
            value={scope}
            onChange={value => {
              setScope(value)
              setPicked([])
            }}
            options={SCOPES.map(value => ({ value, label: t(`assets.analysis.scope.${value}`) }))}
          />
          <Segmented
            label={t('assets.analysis.periodLabel')}
            value={months}
            onChange={setMonths}
            options={PERIODS.map(value => ({
              value,
              label: value % 12 === 0 && value >= 36
                ? t('assets.analysis.periodYears', { count: value / 12 })
                : t('assets.analysis.periodMonths', { count: value }),
            }))}
          />
          <Popover>
            <PopoverTrigger asChild>
              <Button variant="outline" size="sm" className="h-8 text-xs">
                {picked.length === 0
                  ? t('assets.analysis.holdingsAll')
                  : t('assets.analysis.holdingsSome', { count: picked.length, total: pickable.length })}
              </Button>
            </PopoverTrigger>
            <PopoverContent align="end" className="w-72 space-y-2 p-3" aria-label={t('assets.analysis.holdingsLabel')}>
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold text-foreground">{t('assets.analysis.holdingsLabel')}</p>
                {picked.length > 0 && (
                  <Button variant="ghost" size="sm" className="h-6 px-2 text-xs" onClick={() => setPicked([])}>
                    {t('assets.analysis.holdingsClear')}
                  </Button>
                )}
              </div>
              <SavedViews workspaceId={workspaceId} pickable={pickable} picked={picked} setPicked={setPicked} />
              {pickable.length === 0 && (
                <p className="text-xs text-muted-foreground">{t('assets.analysis.holdingsNone')}</p>
              )}
              <ul className="max-h-64 space-y-1 overflow-y-auto">
                {pickable.map(asset => (
                  <li key={asset.id}>
                    <label className="flex cursor-pointer items-center gap-2 rounded-md px-1.5 py-1 text-sm hover:bg-muted/60">
                      <input
                        type="checkbox"
                        checked={picked.includes(asset.id)}
                        onChange={event =>
                          setPicked(current =>
                            event.target.checked ? [...current, asset.id] : current.filter(id => id !== asset.id),
                          )
                        }
                      />
                      <span className="truncate">{getAssetDisplayName(asset)}</span>
                    </label>
                  </li>
                ))}
              </ul>
            </PopoverContent>
          </Popover>
        </div>

        <div className="flex items-center gap-2" role="group" aria-label={t('assets.analysis.compareWith')}>
          {chip(showCdi, () => setShowCdi(!showCdi), 'CDI', CDI_COLOR)}
          {chip(showIpca, () => setShowIpca(!showIpca), 'IPCA', IPCA_COLOR)}
        </div>
        <BenchmarkPicker workspaceId={workspaceId} selected={extras} onChange={setExtras} />
    </section>
  )
}

function useMonthlyReturns(months: number, method: Method, scope: ReturnScope, picked: string[]) {
  return useQuery({
    queryKey: ['assets', 'analysis', 'monthly-returns', months, method, scope, [...picked].sort()],
    queryFn: () => assets.analysisMonthlyReturns(months, { assetIds: picked, method, scope }),
  })
}

function MonthlyReturnsCard({ months, method, scope, picked, index }: { months: number; method: Method; scope: ReturnScope; picked: string[]; index: 'cdi' | 'ipca' }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const { data, isLoading, isError } = useMonthlyReturns(months, method, scope, picked)
  const measured = (data?.items ?? []).filter(item => item.portfolio != null)
  const [open, setOpen] = useState(false)
  const [pickedMonth, setPickedMonth] = useState<string | null>(null)
  const detailId = useId()
  const newestFirst = [...measured].reverse()
  // What was left out: the month clicked, else the latest one with something out.
  const detail = newestFirst.find(item => item.month === pickedMonth)
    ?? newestFirst.find(item => (item.left_out ?? []).length > 0)
    ?? newestFirst[0]
  const share = (value: number) => `${value.toLocaleString(locale, { maximumFractionDigits: 1 })}%`
  const coverageButton = (item: MonthlyReturn, covered: number) => ({
    'aria-label': t('assets.analysis.coverageOf', { month: monthLabel(item.month, locale), pct: share(covered) }),
    'aria-pressed': detail?.month === item.month,
    onClick: () => setPickedMonth(item.month),
  })
  const ipca = index === 'ipca'
  const indexName = ipca ? 'IPCA' : 'CDI'
  const indexColor = ipca ? IPCA_COLOR : CDI_COLOR
  const indexAvailable = data ? (ipca ? data.ipca_available : data.cdi_available) : false
  const indexOf = (item: MonthlyReturn) => (ipca ? item.ipca ?? null : item.cdi)
  const excessOf = (item: MonthlyReturn) => (ipca ? item.ipca_excess ?? null : item.excess)
  const chartData = measured.map((item: MonthlyReturn) => ({
    month: monthLabel(item.month, locale),
    axis: axisMonthLabel(item.month, locale),
    portfolio: item.portfolio,
    bench: indexOf(item),
  }))
  const portfolioName = t('assets.analysis.portfolio')
  const returnsYAxis = {
    tick: { fontSize: 11, fill: 'var(--muted-foreground)' },
    tickLine: false,
    axisLine: false,
    width: RETURNS_AXIS_WIDTH,
    tickFormatter: (value: number) => `${value.toLocaleString(locale, { maximumFractionDigits: 1 })}%`,
  }
  const paid = (value: string) =>
    Number(value) === 0 ? '—' : mask(formatCurrency(Number(value), data?.currency ?? 'BRL', locale))

  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-foreground">{t('assets.analysis.monthlyTitle')}</h2>
          <p className="text-sm text-muted-foreground">{t('assets.analysis.monthlyHint')}</p>
        </div>
      </div>
      {isLoading && <Skeleton className="h-56 w-full" />}
      {isError && <p className="text-sm text-destructive">{t('assets.analysis.failed')}</p>}
      {data && measured.length === 0 && (
        <p className="text-sm text-muted-foreground">{t('assets.analysis.noReturns')}</p>
      )}
      {data && measured.length > 0 && (
        <>
          <dl className="grid grid-cols-2 gap-4 sm:grid-cols-5">
            <div>
              <dt className="text-xs text-muted-foreground">{portfolioName}</dt>
              <dd className="text-lg font-semibold tabular-nums text-foreground">{pct(data.portfolio_return, locale, true)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">{indexName}</dt>
              <dd className="text-lg font-semibold tabular-nums text-foreground">
                {pct(ipca ? data.ipca_return : data.cdi_return, locale, true)}
              </dd>
            </div>
            {ipca ? (
              <div>
                <dt className="text-xs text-muted-foreground">{t('assets.analysis.realReturn')}</dt>
                <dd className="text-lg font-semibold tabular-nums text-foreground">{pct(data.real_return, locale, true)}</dd>
              </div>
            ) : (
              <div>
                <dt className="text-xs text-muted-foreground">{t('assets.analysis.pctOfCdi')}</dt>
                <dd className="text-lg font-semibold tabular-nums text-foreground">
                  {data.pct_of_cdi != null ? `${data.pct_of_cdi.toLocaleString(locale, { maximumFractionDigits: 1 })}%` : '—'}
                </dd>
              </div>
            )}
            <div>
              <dt className="text-xs text-muted-foreground">
                {ipca ? t('assets.analysis.monthsAboveIpca') : t('assets.analysis.monthsAbove')}
              </dt>
              <dd className="text-lg font-semibold tabular-nums text-foreground">
                {ipca
                  ? (data.months_compared_ipca ?? 0) > 0
                    ? `${data.months_above_ipca ?? 0} / ${data.months_compared_ipca}`
                    : '—'
                  : data.months_compared > 0
                    ? `${data.months_above_cdi} / ${data.months_compared}`
                    : '—'}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">{t('assets.analysis.lowestCoverage')}</dt>
              <dd className="text-lg font-semibold tabular-nums text-foreground">
                {data.coverage_percent != null ? share(data.coverage_percent) : '—'}
              </dd>
            </div>
          </dl>
          <p className="text-xs text-muted-foreground">{t('assets.analysis.coverageHint')}</p>
          {Number(data.incomes_total) > 0 && (
            <p className="text-xs text-muted-foreground">
              {t('assets.analysis.incomesIncluded', { total: paid(data.incomes_total) })}
            </p>
          )}
          {data.observed_from && (
            <p className="text-xs text-muted-foreground">
              {t('assets.analysis.observedFrom', { date: dayLabel(data.observed_from, locale) })}
            </p>
          )}
          {(data.excluded_count ?? 0) > 0 && (
            <p className="text-xs text-muted-foreground">
              {t('assets.analysis.excludedFromReturns', { count: data.excluded_count })}
            </p>
          )}
          {ipca && data.ipca_available && (
            <p className="text-xs text-muted-foreground">{t('assets.analysis.ipcaLag')}</p>
          )}
          {!indexAvailable && (
            <p className="text-xs text-muted-foreground">
              {ipca ? t('assets.analysis.ipcaUnavailable') : t('assets.analysis.cdiUnavailable')}
            </p>
          )}
          <ScrollableChart
            points={chartData.length}
            axisWidth={RETURNS_AXIS_WIDTH}
            axis={
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={RETURNS_MARGIN}>
                  <XAxis dataKey="axis" tick={{ fontSize: 11, fill: 'transparent' }} tickLine={false} axisLine={false} />
                  <YAxis {...returnsYAxis} />
                  <Bar dataKey="portfolio" fill="transparent" isAnimationActive={false} />
                  {indexAvailable && <Bar dataKey="bench" fill="transparent" isAnimationActive={false} />}
                </BarChart>
              </ResponsiveContainer>
            }
          >
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} barGap={2} margin={{ ...RETURNS_MARGIN, right: 16 }}>
                <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 3" />
                <XAxis
                  dataKey="axis"
                  tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }}
                  tickLine={false}
                  axisLine={false}
                  interval="preserveStartEnd"
                  minTickGap={8}
                />
                <YAxis {...returnsYAxis} hide />
                <Tooltip
                  cursor={{ fill: 'var(--muted)', opacity: 0.4 }}
                  labelFormatter={(_label, payload) => payload?.[0]?.payload?.month ?? _label}
                  formatter={(value) => pct(typeof value === 'number' ? value : null, locale)}
                  contentStyle={{ background: 'var(--card)', border: '1px solid var(--border)', borderRadius: 8, fontSize: 12 }}
                />
                <Bar dataKey="portfolio" name={portfolioName} fill={PORTFOLIO_COLOR} radius={[4, 4, 0, 0]} maxBarSize={18} />
                {indexAvailable && (
                  <Bar dataKey="bench" name={indexName} fill={indexColor} radius={[4, 4, 0, 0]} maxBarSize={18} />
                )}
              </BarChart>
            </ResponsiveContainer>
          </ScrollableChart>
          <ul className="flex flex-wrap justify-center gap-4 text-xs text-muted-foreground" aria-hidden="true">
            <li className="flex items-center gap-1.5">
              <span className="size-2.5 rounded-sm" style={{ background: PORTFOLIO_COLOR }} />
              {portfolioName}
            </li>
            {indexAvailable && (
              <li className="flex items-center gap-1.5">
                <span className="size-2.5 rounded-sm" style={{ background: indexColor }} />
                {indexName}
              </li>
            )}
          </ul>
          <Button variant="outline" size="sm" className="h-11 sm:h-8" aria-expanded={open} aria-controls={detailId} onClick={() => setOpen(!open)}>
            <ChevronDown aria-hidden="true" className={`transition-transform ${open ? 'rotate-180' : ''}`} />
            {open
              ? t('assets.analysis.hideMonthly')
              : t('assets.analysis.showMonthly', { months: t('assets.analysis.months', { count: measured.length }) })}
          </Button>
          <div id={detailId} hidden={!open}>
            {open && (
            <div className="flex flex-wrap items-start gap-6">
              <div className="min-w-0 flex-[3_1_520px] overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-xs text-muted-foreground">
                    <th scope="col" className="py-2 text-left font-medium">{t('assets.analysis.month')}</th>
                    <th scope="col" className="py-2 pl-3 text-right font-medium">{portfolioName}</th>
                    <th scope="col" className="py-2 pl-3 text-right font-medium">{indexName}</th>
                    <th scope="col" className="py-2 pl-3 text-right font-medium">{t('assets.analysis.difference')}</th>
                    <th scope="col" className="py-2 pl-3 text-right font-medium">{t('assets.incomes.title')}</th>
                    <th scope="col" className="hidden py-2 pl-3 text-right font-medium sm:table-cell">{t('assets.analysis.coverage')}</th>
                  </tr>
                </thead>
                <tbody>
                  {newestFirst.map(item => (
                    <tr key={item.month} className="border-b border-border/60 last:border-0">
                      <td className="whitespace-nowrap py-1.5 pr-3 text-foreground">
                        {monthLabel(item.month, locale)}
                        {item.measured_from ? (
                          <span className="ml-1 text-xs text-muted-foreground">
                            ({t('assets.analysis.measuredFrom', { date: dayLabel(item.measured_from, locale) })})
                          </span>
                        ) : (
                          item.partial && <span className="ml-1 text-xs text-muted-foreground">({t('assets.analysis.partial')})</span>
                        )}
                        {/* On a phone the last column would be off the screen: the coverage sits under the month. */}
                        {item.coverage_percent != null && (
                          <button
                            type="button"
                            className="flex min-h-11 items-center gap-1 text-xs text-muted-foreground sm:hidden"
                            {...coverageButton(item, item.coverage_percent)}
                          >
                            {t('assets.analysis.coverage')}
                            <span className="tabular-nums text-foreground underline decoration-muted-foreground underline-offset-4">{share(item.coverage_percent)}</span>
                          </button>
                        )}
                      </td>
                      <td className="whitespace-nowrap py-1.5 pl-3 text-right tabular-nums text-foreground">{pct(item.portfolio, locale)}</td>
                      <td className="whitespace-nowrap py-1.5 pl-3 text-right tabular-nums text-muted-foreground">{pct(indexOf(item), locale)}</td>
                      <td className={`whitespace-nowrap py-1.5 pl-3 text-right tabular-nums ${excessOf(item) == null ? 'text-muted-foreground' : (excessOf(item) ?? 0) >= 0 ? 'text-emerald-600' : 'text-rose-600'}`}>
                        {excessOf(item) == null ? '—' : `${pct(excessOf(item), locale, true).replace('%', '')} p.p.`}
                      </td>
                      <td className="whitespace-nowrap py-1.5 pl-3 text-right tabular-nums text-muted-foreground">{paid(item.incomes)}</td>
                      <td className="hidden whitespace-nowrap py-1.5 pl-3 text-right tabular-nums text-foreground sm:table-cell">
                        {item.coverage_percent == null ? '—' : (
                          <button
                            type="button"
                            className="inline-flex items-center gap-2 rounded py-1 hover:text-primary focus-visible:outline-2 focus-visible:outline-ring"
                            {...coverageButton(item, item.coverage_percent)}
                          >
                            <span aria-hidden="true" className="hidden h-1.5 w-14 overflow-hidden rounded-full bg-muted sm:block">
                              <span className="block h-full rounded-full bg-primary" style={{ width: `${item.coverage_percent}%` }} />
                            </span>
                            <span className="min-w-12 underline decoration-muted-foreground underline-offset-4">{share(item.coverage_percent)}</span>
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
              {detail?.coverage_percent != null && (
                <section aria-live="polite" className="flex-[1_1_240px] rounded-xl border border-border p-4">
                  <h3 className="text-sm font-semibold text-foreground">
                    {t('assets.analysis.leftOutTitle', { month: monthLabel(detail.month, locale) })}
                  </h3>
                  <p className="text-xs text-muted-foreground">
                    {(detail.left_out ?? []).length > 0
                      ? t('assets.analysis.leftOutNote', { pct: share(detail.coverage_percent) })
                      : t('assets.analysis.leftOutNone')}
                  </p>
                  <ul className="mt-3 max-h-80 space-y-2 overflow-y-auto text-sm">
                    {(detail.left_out ?? []).map(holding => (
                      <li key={holding.asset_id}>
                        <span className="block font-medium text-foreground">{holding.name}</span>
                        <span className="block text-xs text-muted-foreground">
                          {holding.first_value_on
                            ? t('assets.analysis.firstValueOn', { date: dayLabel(holding.first_value_on, locale) })
                            : t('assets.analysis.neverValued')}
                        </span>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </div>
            )}
          </div>
        </>
      )}
    </section>
  )
}

function ReturnsSection() {
  const [months, setMonths] = useState<number>(12)
  const [method, setMethod] = useState<Method>('twr')
  const [scope, setScope] = useState<ReturnScope>('liquid')
  const [picked, setPicked] = useState<string[]>([])
  const [showCdi, setShowCdi] = useState(true)
  const [showIpca, setShowIpca] = useState(true)
  const workspaceId = useWorkspace().current?.id ?? ''
  // The CDI has its own switch: it is not one of the extra indices.
  const [extras, setExtrasState] = useState<BenchmarkMatch[]>(() =>
    readBenchmarkSelections(workspaceId).filter(item => item.symbol !== 'B3:DI').slice(0, 4),
  )
  const setExtras = (next: BenchmarkMatch[]) => {
    setExtrasState(next)
    writeBenchmarkSelections(workspaceId, next)
  }
  // The monthly table reads one index at a time: the IPCA only when it is the only one on.
  const index = showIpca && !showCdi ? 'ipca' : 'cdi'
  return (
    <>
      <ReturnsControls
        months={months}
        setMonths={setMonths}
        method={method}
        setMethod={setMethod}
        scope={scope}
        setScope={setScope}
        picked={picked}
        setPicked={setPicked}
        showCdi={showCdi}
        setShowCdi={setShowCdi}
        showIpca={showIpca}
        setShowIpca={setShowIpca}
        extras={extras}
        setExtras={setExtras}
        workspaceId={workspaceId}
      />
      <EvolutionCard months={months} method={method} scope={scope} picked={picked} showCdi={showCdi} showIpca={showIpca} extras={extras} />
      <MonthlyReturnsCard months={months} method={method} scope={scope} picked={picked} index={index} />
    </>
  )
}

export function PortfolioAnalysis() {
  return (
    <div className="space-y-4">
      <AllocationCard />
      <LoadInSequence keys={[['assets', 'analysis'], ['assets', 'incomes']]}>
        {[
          <AllocationTargetsCard key="targets" />,
          <ReturnsSection key="returns" />,
          <IlliquidReturnsCard key="illiquid" />,
          <AssetIncomesCard key="incomes" />,
          <InvestmentCommitmentsCard key="commitments" />,
        ]}
      </LoadInSequence>
    </div>
  )
}
