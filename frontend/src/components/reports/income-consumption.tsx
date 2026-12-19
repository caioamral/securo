import { useContext, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'

import { BudgetCategoryDetailDialog } from '@/components/reports/budget-category-detail'
import { ScopeSelect, type Scope } from '@/components/reports/scope-select'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { recurring as recurringApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { cn, upperFirst } from '@/lib/utils'
import { SPENDING_TYPES, SPENDING_TYPE_COLOR, SPENDING_TYPE_KEY } from '@/lib/spending-types'
import type { IncomeConsumption, IncomeConsumptionDriver, IncomeConsumptionMonth, SpendingType } from '@/types'
import { LoadingRegion, SkeletonReport } from '@/components/loading-skeleton'

type Money = (v: string | number | null | undefined) => string
type MonthOf = (iso: string, opts?: Intl.DateTimeFormatOptions) => string

const asDate = (iso: string) => new Date(iso.slice(0, 10) + 'T00:00:00')
const LONG: Intl.DateTimeFormatOptions = { month: 'long', year: 'numeric' }
const NAME: Intl.DateTimeFormatOptions = { month: 'long' }
const SHORT: Intl.DateTimeFormatOptions = { month: 'short' }
// A share of the typical month from which a month is said to weigh.
const HEAVY = 0.1
const VERY_HEAVY = 0.25
// Within this share of the average, a month is "about the same".
const SAME = 0.03

/** Shift a `YYYY-MM-01` month by `n` months. */
function shift(month: string, n: number): string {
  const [y, m] = month.split('-').map(Number)
  const d = new Date(y, m - 1 + n, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`
}

/** Income against consumption (ADR 0082): am I living within what I earn,
 *  and is that getting better or worse? It looks back, a card purchase on the
 *  day it was made; the cash plan looks ahead at the money in the accounts. */
export function IncomeConsumptionView() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const current = useContext(WorkspaceContext)?.current
  const [month, setMonth] = useState<string | null>(null)
  const [opened, setOpened] = useState<string | null>(null)
  const [scope, setScope] = useState<Scope>('mine')

  const { data, isLoading, isError } = useQuery({
    queryKey: ['income-consumption', current?.id, month, scope],
    queryFn: () => recurringApi.incomeConsumption(month ?? undefined, scope),
    placeholderData: (previous) => previous,
  })

  const currency = data?.currency ?? 'BRL'
  const money: Money = (v) => mask(formatCurrency(Number(v ?? 0), currency, locale))
  const monthOf: MonthOf = (iso, opts = LONG) => asDate(iso).toLocaleDateString(dateLocale, opts)
  const shown = month ?? data?.month ?? null
  const thisMonth = data ? `${data.today.slice(0, 7)}-01` : null
  const arrow = 'h-8 w-8 rounded-lg border border-border bg-card text-muted-foreground hover:text-foreground disabled:opacity-40'

  return (
    <div className="space-y-5" data-testid="income-consumption">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-sm text-muted-foreground">
          {t('incomeConsumption.intro')}{' '}
          <Link to="/reports?tab=cash_plan" className="font-medium text-primary hover:underline">
            {t('incomeConsumption.seeCashPlan')}
          </Link>
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <ScopeSelect value={scope} onChange={setScope} />
        <div className="flex items-center gap-1">
          <button
            type="button"
            className={arrow}
            aria-label={t('budgets.previousMonth')}
            disabled={!shown}
            onClick={() => shown && setMonth(shift(shown, -1))}
          >
            ‹
          </button>
          <span className="min-w-[10rem] text-center text-sm font-medium" data-testid="income-consumption-month">
            {shown ? upperFirst(monthOf(shown)) : ''}
          </span>
          <button
            type="button"
            className={arrow}
            aria-label={t('budgets.nextMonth')}
            disabled={!shown || !thisMonth || shown >= thisMonth}
            onClick={() => shown && setMonth(shift(shown, 1))}
          >
            ›
          </button>
        </div>
        </div>
      </div>
      {scope !== 'mine' && (
        <p className="rounded-lg border border-amber-300/60 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-950/40 dark:text-amber-200" data-testid="income-consumption-scope-note">
          {t(scope === 'all' ? 'incomeConsumption.scopeAllNote' : 'incomeConsumption.scopeOthersNote')}
        </p>
      )}

      {isLoading ? (
        (
        <LoadingRegion testId="income-consumption-skeleton">
          <SkeletonReport figures={3} chart rows={3} />
        </LoadingRegion>
      )
      ) : isError || !data ? (
        <p className="py-10 text-center text-sm text-muted-foreground">{t('reports.loadError')}</p>
      ) : !data.first_month ? (
        <p className="rounded-xl border border-border bg-card py-10 text-center text-sm text-muted-foreground">
          {t('incomeConsumption.empty')}
        </p>
      ) : (
        <>
          <div className="grid gap-5 lg:grid-cols-[5fr_7fr]">
            <SavingsCard data={data} money={money} monthOf={monthOf} />
            <ComparisonCard data={data} money={money} monthOf={monthOf} onOpen={setOpened} />
          </div>
          {data.new_installments && (
            <NewInstallmentsCard data={data} money={money} monthOf={monthOf} />
          )}
          {data.spending_types && <SpendingTypesCard data={data} money={money} monthOf={monthOf} />}
          <TrendCard data={data} money={money} monthOf={monthOf} />
          <div className="grid gap-5 lg:grid-cols-[7fr_4fr]">
            <SeasonCard data={data} money={money} monthOf={monthOf} />
            {data.bridge && <BridgeCard bridge={data.bridge} money={money} monthOf={monthOf} />}
          </div>
        </>
      )}
      {opened && data && (
        <BudgetCategoryDetailDialog
          key={`${opened}-${data.month}`}
          categoryId={opened}
          month={data.month}
          money={money}
          dateLocale={dateLocale}
          onClose={() => setOpened(null)}
        />
      )}
      <p className="text-xs text-muted-foreground">{t('incomeConsumption.how')}</p>
    </div>
  )
}

function Card({ title, aside, children, testId }: { title: string; aside?: string; children: React.ReactNode; testId?: string }) {
  return (
    <section className="flex min-w-0 flex-col gap-4 rounded-xl border border-border bg-card p-5 shadow-sm" data-testid={testId}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold">{title}</h2>
        {aside && <span className="text-xs text-muted-foreground">{aside}</span>}
      </div>
      {children}
    </section>
  )
}

type Pct = (v: string | number | null | undefined, digits?: number) => string

/** Shares as percentages in the reader's locale ("13,2%" in Portuguese). */
function usePct(): Pct {
  const locale = useDisplayLocale()
  return (v, digits = 1) =>
    v === null || v === undefined
      ? '–'
      : new Intl.NumberFormat(locale, { style: 'percent', minimumFractionDigits: digits, maximumFractionDigits: digits }).format(Number(v))
}

/** Money in a few characters for a bar's label ("R$ 4,8 mil"). */
function useCompact(currency: string): (v: string | number) => string {
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  return (v) =>
    mask(new Intl.NumberFormat(locale, { style: 'currency', currency, notation: 'compact', maximumFractionDigits: 1 }).format(Number(v)))
}

function Legend({ items }: { items: { color: string; label: string; round?: boolean; dashed?: boolean }[] }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {items.map((item) => (
        <span key={item.label} className="flex items-center gap-1.5">
          {item.dashed ? (
            <span className="w-4 border-t-2 border-dashed" style={{ borderColor: item.color }} />
          ) : (
            <span className={cn('h-2.5 w-2.5', item.round ? 'rounded-full' : 'rounded-sm')} style={{ backgroundColor: item.color }} />
          )}
          {item.label}
        </span>
      ))}
    </div>
  )
}

/** Signed bars around a zero line, with a label on each. */
function Bars({
  months,
  value,
  label,
  color,
  height,
  marker,
  line,
  monthOf,
}: {
  months: IncomeConsumptionMonth[]
  value: (m: IncomeConsumptionMonth) => number | null
  label: (m: IncomeConsumptionMonth) => string
  color: (m: IncomeConsumptionMonth, v: number) => string
  height: number
  marker?: (m: IncomeConsumptionMonth) => number | null
  line?: number | null
  monthOf: MonthOf
}) {
  const values = months.flatMap((m) => [value(m) ?? 0, marker?.(m) ?? 0, line ?? 0])
  const top = Math.max(...values, 0)
  const bottom = Math.min(...values, 0)
  const span = top - bottom || 1
  const y = (v: number) => ((top - v) / span) * height
  const zero = y(0)
  // A label sits above its bar, or below it when negative; when the marker
  // would land on it, the label moves above the marker instead.
  const labelTop = (v: number, mark: number | null | undefined) => {
    if (v < 0) return zero + Math.abs(y(v) - zero) + 2
    const above = y(v) - 15
    if (mark === null || mark === undefined) return above
    const dot = y(mark)
    return Math.abs(dot - (above + 7)) < 14 ? Math.min(above, dot) - 20 : above
  }
  return (
    <div className="space-y-1.5">
      <div className="relative mt-8 mb-5 flex gap-1.5" style={{ height }}>
        <div className="absolute inset-x-0 border-t border-border" style={{ top: zero }} />
        {line !== null && line !== undefined && (
          <div className="absolute inset-x-0 z-10 border-t-2 border-dashed border-primary" style={{ top: y(line) }} />
        )}
        {months.map((m) => {
          const v = value(m)
          const mark = marker?.(m)
          return (
            <div key={m.month} className="relative flex-1" data-testid="bar">
              {v !== null && (
                <>
                  <div
                    className="absolute inset-x-[15%]"
                    style={{
                      top: v >= 0 ? y(v) : zero,
                      height: Math.max(Math.abs(y(v) - zero), 1),
                      backgroundColor: color(m, v),
                      borderRadius: v >= 0 ? '3px 3px 0 0' : '0 0 3px 3px',
                    }}
                  />
                  <span
                    className="absolute -inset-x-2 text-center text-[10px] font-medium tabular-nums text-muted-foreground"
                    style={{ top: labelTop(v, mark) }}
                  >
                    {label(m)}
                  </span>
                </>
              )}
              {mark !== null && mark !== undefined && (
                <span
                  className="absolute left-1/2 z-20 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-card bg-primary"
                  style={{ top: y(mark) }}
                />
              )}
            </div>
          )
        })}
      </div>
      <div className="flex gap-1.5">
        {months.map((m, i) => (
          <span
            key={m.month}
            className={cn('flex-1 text-center text-[11px] text-muted-foreground', i === months.length - 1 && 'font-semibold text-foreground')}
          >
            {monthOf(m.month, SHORT).replace('.', '')}
          </span>
        ))}
      </div>
    </div>
  )
}

function SavingsCard({ data, money, monthOf }: { data: IncomeConsumption; money: Money; monthOf: MonthOf }) {
  const { t } = useTranslation()
  const pct = usePct()
  const { savings } = data
  const shown = data.months[data.months.length - 1]
  const low = savings.rate !== null && savings.average_6 !== null && Number(savings.rate) < Number(savings.average_6)
  return (
    <Card title={t('incomeConsumption.savings.title')} aside={t('incomeConsumption.savings.subtitle')} testId="income-consumption-savings">
      <div className="flex flex-wrap items-end gap-6">
        <div>
          <p className="text-xs text-muted-foreground">{upperFirst(monthOf(data.month, NAME))}</p>
          <p
            className={cn(
              'text-5xl font-bold tabular-nums tracking-tight',
              savings.rate !== null && Number(savings.rate) < 0 ? 'text-rose-600 dark:text-rose-400' : low ? 'text-amber-700 dark:text-amber-400' : 'text-emerald-700 dark:text-emerald-400',
            )}
            data-testid="savings-rate"
          >
            {savings.rate === null ? '–' : pct(savings.rate)}
          </p>
          <p className="text-xs text-muted-foreground tabular-nums">
            {Number(shown.income) > 0
              ? t('incomeConsumption.savings.of', { net: money(shown.net), income: money(shown.income) })
              : t('incomeConsumption.savings.noIncome')}
          </p>
        </div>
        <div className="space-y-1 pb-1 text-sm">
          <p>
            <span className="text-lg font-semibold tabular-nums">{pct(savings.average_6)}</span>{' '}
            <span className="text-muted-foreground">{t('incomeConsumption.savings.average', { n: savings.months_6 })}</span>
          </p>
          {savings.months_12 > savings.months_6 && (
            <p>
              <span className="text-lg font-semibold tabular-nums text-muted-foreground">{pct(savings.average_12)}</span>{' '}
              <span className="text-muted-foreground">{t('incomeConsumption.savings.average', { n: savings.months_12 })}</span>
            </p>
          )}
        </div>
      </div>
      <Bars
        months={data.months}
        height={120}
        monthOf={monthOf}
        value={(m) => (m.savings_rate === null ? null : Number(m.savings_rate))}
        label={(m) => pct(m.savings_rate, 0)}
        line={savings.average_6 === null ? null : Number(savings.average_6)}
        color={(m, v) => (v < 0 ? 'var(--chart-expense)' : m.month === data.month ? 'var(--chart-1)' : 'color-mix(in srgb, var(--chart-1), transparent 60%)')}
      />
      <Legend
        items={[
          { color: 'var(--primary)', label: t('incomeConsumption.savings.legendAverage', { n: savings.months_6 }), dashed: true },
          { color: 'color-mix(in srgb, var(--chart-1), transparent 60%)', label: t('incomeConsumption.savings.legendBefore') },
        ]}
      />
    </Card>
  )
}

const TYPE_COLOR = SPENDING_TYPE_COLOR
const STACK: (SpendingType | 'untyped')[] = [...SPENDING_TYPES, 'untyped']
// From this share of the consumption without a type, the card asks to classify.
const UNTYPED_WARNING = 0.1

function Figure({ label, value, children, testId }: { label: string; value: string; children?: React.ReactNode; testId?: string }) {
  return (
    <div className="min-w-0 space-y-0.5" data-testid={testId}>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-2xl font-semibold tabular-nums tracking-tight">{value}</p>
      <div className="space-y-0.5 text-xs text-muted-foreground tabular-nums">{children}</div>
    </div>
  )
}

/** The consumption by how flexible it is (ADR 0119): what essential living
 *  costs, what could be cut, and, apart, what was set aside. */
function SpendingTypesCard({ data, money, monthOf }: { data: IncomeConsumption; money: Money; monthOf: MonthOf }) {
  const { t } = useTranslation()
  const pct = usePct()
  const locale = useDisplayLocale()
  const compact = useCompact(data.currency)
  const st = data.spending_types!
  const saved = data.saved
  const months = data.months.filter((m) => !m.before_history && m.by_spending_type)
  const total = (m: IncomeConsumptionMonth) => STACK.reduce((sum, k) => sum + Math.max(Number(m.by_spending_type![k]), 0), 0)
  const top = Math.max(...months.map(total), 1)
  const height = 140
  const label = (k: SpendingType | 'untyped') => (k === 'untyped' ? t('spendingType.none') : t(`spendingType.${SPENDING_TYPE_KEY[k]}`))
  const untypedShare = st.untyped_share === null ? 0 : Number(st.untyped_share)
  return (
    <Card title={t('incomeConsumption.types.title')} aside={t('incomeConsumption.types.subtitle')} testId="income-consumption-types">
      <div className="grid gap-5 sm:grid-cols-3">
        <Figure label={t('incomeConsumption.types.essential')} value={money(st.essential)} testId="essential-cost">
          {st.essential_average !== null && (
            <p>{t('incomeConsumption.types.average', { amount: money(st.essential_average), n: st.months })}</p>
          )}
          {st.essential_share !== null && <p>{t('incomeConsumption.types.share', { percent: pct(st.essential_share, 0) })}</p>}
          {st.emergency_months !== null && (
            <p className="font-medium text-foreground" data-testid="emergency-months">
              {t('incomeConsumption.types.emergency', { months: Number(st.emergency_months).toLocaleString(locale, { maximumFractionDigits: 1 }) })}
            </p>
          )}
        </Figure>
        <Figure label={t('incomeConsumption.types.cutPotential')} value={money(st.cut_potential)} testId="cut-potential">
          {st.cut_potential_average !== null && (
            <p>{t('incomeConsumption.types.average', { amount: money(st.cut_potential_average), n: st.months })}</p>
          )}
          {st.cut_potential_share !== null && <p>{t('incomeConsumption.types.share', { percent: pct(st.cut_potential_share, 0) })}</p>}
        </Figure>
        {saved && (
          <Figure label={t('incomeConsumption.types.saved')} value={money(saved.amount)} testId="saved">
            {saved.average !== null && <p>{t('incomeConsumption.types.average', { amount: money(saved.average), n: saved.months })}</p>}
            {saved.share_of_net !== null && (
              // With a loan paid down, the share reads over what was left plus that principal
              // (ADR 0130), a base the card does not show: say so, so the percentage can be checked.
              <p data-testid="saved-share">
                {t(Number(saved.into_loans ?? 0) > 0 ? 'incomeConsumption.types.savedShareWithLoans' : 'incomeConsumption.types.savedShare', {
                  percent: pct(saved.share_of_net, 0),
                })}
              </p>
            )}
            {Number(saved.into_assets) > 0 && <p>{t('incomeConsumption.types.intoAssets', { amount: money(saved.into_assets) })}</p>}
            {Number(saved.into_loans ?? 0) > 0 && (
              <p data-testid="saved-into-loans">{t('incomeConsumption.types.intoLoans', { amount: money(saved.into_loans!) })}</p>
            )}
          </Figure>
        )}
      </div>
      <div className="space-y-1.5">
        <div className="relative mt-2 flex gap-1.5" style={{ height }}>
          <div className="absolute inset-x-0 bottom-0 border-t border-border" />
          {months.map((m, i) => {
            const sum = total(m)
            const tip = [
              upperFirst(monthOf(m.month)),
              ...STACK.filter((k) => Number(m.by_spending_type![k]) > 0).map((k) => `${label(k)}: ${money(m.by_spending_type![k])}`),
              `${t('incomeConsumption.types.saved')}: ${money(m.saved ?? 0)}`,
            ].join('\n')
            return (
              <div key={m.month} className="group relative flex-1" data-testid="type-bar" aria-label={tip.replace(/\n/g, '; ')} role="img">
                <div
                  className="absolute inset-x-[15%] bottom-0 flex flex-col-reverse gap-[2px] overflow-hidden rounded-t"
                  style={{ height: Math.max((sum / top) * (height - 18), sum > 0 ? 2 : 0) }}
                >
                  {STACK.map((k) => {
                    const v = Math.max(Number(m.by_spending_type![k]), 0)
                    return v > 0 ? <div key={k} style={{ flex: `${v} 1 0`, backgroundColor: TYPE_COLOR[k] }} /> : null
                  })}
                </div>
                <span
                  className="absolute -inset-x-2 text-center text-[10px] font-medium tabular-nums text-muted-foreground"
                  style={{ bottom: Math.max((sum / top) * (height - 18), 0) + 2 }}
                >
                  {sum > 0 ? compact(sum) : ''}
                </span>
                <div
                  className={cn(
                    'pointer-events-none absolute bottom-full z-30 hidden whitespace-pre group-hover:block',
                    // The tooltips at the ends stay inside the card.
                    i === 0 ? 'left-0' : i >= months.length - 2 ? 'right-0' : 'left-1/2 -translate-x-1/2',
                  )}
                >
                  <div className="rounded-md border border-border bg-popover px-2 py-1.5 text-xs text-popover-foreground shadow-md">
                    {tip}
                  </div>
                </div>
              </div>
            )
          })}
        </div>
        <div className="flex gap-1.5">
          {months.map((m, i) => (
            <span
              key={m.month}
              className={cn('flex-1 text-center text-[11px] text-muted-foreground', i === months.length - 1 && 'font-semibold text-foreground')}
            >
              {monthOf(m.month, SHORT).replace('.', '')}
            </span>
          ))}
        </div>
      </div>
      <Legend items={STACK.map((k) => ({ color: TYPE_COLOR[k], label: label(k) }))} />
      {untypedShare >= UNTYPED_WARNING && (
        <p className="rounded-lg bg-muted/60 px-3 py-2 text-xs" data-testid="untyped-warning">
          {t('incomeConsumption.types.untyped', { percent: pct(untypedShare, 0) })}{' '}
          <Link to="/categories?classify=1" className="font-medium text-primary hover:underline">
            {t('spendingType.classifyButton')}
          </Link>
        </p>
      )}
    </Card>
  )
}

function driverNote(t: ReturnType<typeof useTranslation>['t'], d: IncomeConsumptionDriver, money: Money): string {
  const diff = Number(d.difference)
  if (d.top && diff > 0 && Number(d.top.amount) >= diff / 2) {
    return d.top.installments
      ? t('incomeConsumption.comparison.topInstallments', {
          name: d.top.name,
          amount: money(d.top.amount),
          number: d.top.installment_number ?? 1,
          n: d.top.installments,
        })
      : t('incomeConsumption.comparison.top', { name: d.top.name, amount: money(d.top.amount) })
  }
  const more = Math.round(d.count - Number(d.average_count))
  if (more >= 2 && diff > 0) return t('incomeConsumption.comparison.moreItems', { n: more })
  if (more <= -2 && diff < 0) return t('incomeConsumption.comparison.fewerItems', { n: -more })
  return diff > 0 ? t('incomeConsumption.comparison.higher') : t('incomeConsumption.comparison.lower')
}

function ComparisonCard({
  data,
  money,
  monthOf,
  onOpen,
}: {
  data: IncomeConsumption
  money: Money
  monthOf: MonthOf
  onOpen: (categoryId: string) => void
}) {
  const { t } = useTranslation()
  const c = data.comparison
  if (!c) {
    return (
      <Card title={t('incomeConsumption.comparison.title')}>
        <p className="text-sm text-muted-foreground">{t('incomeConsumption.comparison.firstMonth')}</p>
      </Card>
    )
  }
  const share = c.share === null ? null : Number(c.share)
  const name = monthOf(data.month, NAME)
  const sentence =
    share === null || Math.abs(share) < SAME
      ? t('incomeConsumption.comparison.same', { month: name, n: c.months })
      : share > 0
        ? t('incomeConsumption.comparison.above', { month: name, percent: Math.round(share * 100), n: c.months })
        : t('incomeConsumption.comparison.below', { month: name, percent: Math.round(-share * 100), n: c.months })
  const diff = Number(c.difference)
  const widest = Math.max(...c.drivers.map((d) => Math.abs(Number(d.difference))), 1)
  return (
    <Card
      title={t('incomeConsumption.comparison.title')}
      aside={t('incomeConsumption.comparison.subtitle', { n: c.months })}
      testId="income-consumption-comparison"
    >
      <div className="space-y-1">
        <p className={cn('text-xl font-semibold leading-snug', share !== null && share >= SAME && 'text-rose-700 dark:text-rose-400')}>
          {sentence}
        </p>
        <p className="text-sm text-muted-foreground tabular-nums">
          {diff >= 0
            ? t('incomeConsumption.comparison.amountsMore', { actual: money(c.actual), average: money(c.average), difference: money(Math.abs(diff)) })
            : t('incomeConsumption.comparison.amountsLess', { actual: money(c.actual), average: money(c.average), difference: money(Math.abs(diff)) })}
        </p>
      </div>
      {c.drivers.length > 0 && (
        <div>
          <div className="flex justify-between border-b border-border pb-1.5 text-xs text-muted-foreground">
            <span>{t('incomeConsumption.comparison.drivers')}</span>
            <span>{t('incomeConsumption.comparison.columns')}</span>
          </div>
          <ul className="divide-y divide-border/60">
            {c.drivers.map((d) => {
              const v = Number(d.difference)
              const width = `${(Math.abs(v) / widest) * 50}%`
              const label = d.category_id ? d.category_name : t('incomeConsumption.comparison.others')
              const body = (
                <>
                  <span className="min-w-0 flex-[1_1_13rem]">
                    <span className="block truncate text-sm font-medium">{label}</span>
                    {d.category_id && <span className="block text-xs text-muted-foreground">{driverNote(t, d, money)}</span>}
                  </span>
                  <span className="relative hidden h-3 flex-[1_1_6rem] sm:block" aria-hidden="true">
                    <span className="absolute inset-y-[-4px] left-1/2 border-l border-border" />
                    <span
                      className="absolute top-0 h-3 rounded-sm"
                      style={
                        v > 0
                          ? { left: '50%', width, backgroundColor: 'var(--chart-expense)' }
                          : { right: '50%', width, backgroundColor: 'var(--chart-income)' }
                      }
                    />
                  </span>
                  <span className="flex-[0_0_9rem] text-right text-xs text-muted-foreground tabular-nums">
                    {money(d.actual)} · {money(d.average)}
                  </span>
                  <span
                    className={cn(
                      'flex-[0_0_5.5rem] text-right text-sm font-semibold tabular-nums',
                      v > 0 ? 'text-rose-700 dark:text-rose-400' : 'text-emerald-700 dark:text-emerald-400',
                    )}
                  >
                    {v > 0 ? '+' : '−'}
                    {money(Math.abs(v))}
                  </span>
                </>
              )
              return (
                <li key={d.category_id ?? 'others'}>
                  {d.category_id ? (
                    <button
                      type="button"
                      className="flex w-full items-center gap-3 py-2 text-left hover:bg-muted/50"
                      onClick={() => onOpen(d.category_id as string)}
                    >
                      {body}
                    </button>
                  ) : (
                    <div className="flex items-center gap-3 py-2">{body}</div>
                  )}
                </li>
              )
            })}
          </ul>
          <p className="pt-2 text-xs text-muted-foreground">{t('incomeConsumption.comparison.openHint')}</p>
        </div>
      )}
    </Card>
  )
}

function TrendCard({ data, money, monthOf }: { data: IncomeConsumption; money: Money; monthOf: MonthOf }) {
  const { t } = useTranslation()
  const pct = usePct()
  const compact = useCompact(data.currency)
  const trend = data.trend
  const streakFrom = trend?.streak_start ?? null
  const inStreak = (m: IncomeConsumptionMonth) =>
    trend?.direction === 'falling' && streakFrom !== null && m.month > streakFrom
  const headline = !trend
    ? t('incomeConsumption.trend.notEnough')
    : trend.direction === 'falling'
      ? t('incomeConsumption.trend.falling', {
          n: trend.streak,
          from: money(trend.streak_from),
          start: monthOf(trend.streak_start ?? data.month, NAME),
          now: money(trend.net_now),
          month: monthOf(data.month, NAME),
        })
      : trend.direction === 'rising'
        ? t('incomeConsumption.trend.rising', {
            n: trend.streak,
            from: money(trend.streak_from),
            start: monthOf(trend.streak_start ?? data.month, NAME),
            now: money(trend.net_now),
            month: monthOf(data.month, NAME),
          })
        : t('incomeConsumption.trend.steady', { now: money(trend.net_now), month: monthOf(data.month, NAME) })
  const change = (v: string | null) => (v === null ? '–' : `${Number(v) > 0 ? '+' : ''}${pct(v)}`)
  return (
    <Card title={t('incomeConsumption.trend.title')} testId="income-consumption-trend">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <p
          className={cn(
            'max-w-2xl text-lg font-semibold leading-snug',
            trend?.direction === 'falling' && 'text-rose-700 dark:text-rose-400',
            trend?.direction === 'rising' && 'text-emerald-700 dark:text-emerald-400',
          )}
          data-testid="trend-headline"
        >
          {headline}
        </p>
        {trend?.consumption_change !== null && trend?.consumption_change !== undefined && (
          <div className="flex flex-wrap gap-2">
            <div className="rounded-lg border border-border px-4 py-2">
              <p className="text-xs text-muted-foreground">{t('incomeConsumption.trend.consumption3')}</p>
              <p className="text-lg font-semibold tabular-nums">{change(trend.consumption_change)}</p>
              <p className="text-xs text-muted-foreground tabular-nums">
                {t('incomeConsumption.trend.from', { from: money(trend.consumption_prev_3), to: money(trend.consumption_3) })}
              </p>
            </div>
            <div className="rounded-lg border border-border px-4 py-2">
              <p className="text-xs text-muted-foreground">{t('incomeConsumption.trend.income3')}</p>
              <p className="text-lg font-semibold tabular-nums">{change(trend.income_change)}</p>
              <p className="text-xs text-muted-foreground">{t('incomeConsumption.trend.versus')}</p>
            </div>
          </div>
        )}
      </div>
      <Bars
        months={data.months}
        height={160}
        monthOf={monthOf}
        value={(m) => (m.before_history ? null : Number(m.net))}
        label={(m) => compact(m.net)}
        marker={(m) => (m.net_trend === null ? null : Number(m.net_trend))}
        color={(m, v) =>
          v < 0 ? 'var(--chart-expense)' : inStreak(m) ? 'color-mix(in srgb, var(--chart-expense), white 45%)' : 'var(--chart-income)'
        }
      />
      <Legend
        items={[
          { color: 'var(--chart-income)', label: t('incomeConsumption.trend.legendLeft') },
          { color: 'var(--chart-expense)', label: t('incomeConsumption.trend.legendShort') },
          { color: 'var(--primary)', label: t('incomeConsumption.trend.legendTrend'), round: true },
          ...(trend?.direction === 'falling'
            ? [{ color: 'color-mix(in srgb, var(--chart-expense), white 45%)', label: t('incomeConsumption.trend.legendFalling') }]
            : []),
        ]}
      />
    </Card>
  )
}

function SeasonCard({ data, money, monthOf }: { data: IncomeConsumption; money: Money; monthOf: MonthOf }) {
  const { t } = useTranslation()
  const s = data.seasonality
  const nameOf = (n: number, opts: Intl.DateTimeFormatOptions = SHORT) =>
    monthOf(`2000-${String(n).padStart(2, '0')}-01`, opts).replace('.', '')
  const title =
    s.state === 'waiting'
      ? t('incomeConsumption.season.titleWaiting')
      : s.state === 'one_year'
        ? t('incomeConsumption.season.titleOneYear')
        : t('incomeConsumption.season.titleYears')
  const aside =
    s.state === 'waiting'
      ? t('incomeConsumption.season.subtitleWaiting', { n: s.required_months })
      : t('incomeConsumption.season.subtitle', { typical: money(s.typical) })

  if (s.state === 'waiting') {
    const missing = s.required_months - s.history_months
    return (
      <Card title={title} aside={aside} testId="income-consumption-season">
        <div className="grid grid-cols-4 gap-1.5 sm:grid-cols-6 xl:grid-cols-12">
          {s.months.map((m) => (
            <div
              key={m.month}
              className={cn(
                'flex min-h-14 flex-col gap-1 rounded-lg p-2 text-xs',
                m.recorded ? 'bg-primary/10 text-foreground' : 'border-2 border-dashed border-border text-muted-foreground',
              )}
            >
              <span className="font-semibold">{nameOf(m.month)}</span>
              <span className="text-[11px] leading-tight xl:sr-only">
                {m.recorded ? t('incomeConsumption.season.recorded') : t('incomeConsumption.season.missing')}
              </span>
            </div>
          ))}
        </div>
        <div className="hidden gap-4 text-xs text-muted-foreground xl:flex" aria-hidden="true">
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm bg-primary/20" />
            {t('incomeConsumption.season.recorded')}
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm border border-dashed border-muted-foreground" />
            {t('incomeConsumption.season.missing')}
          </span>
        </div>
        <div className="flex items-center gap-3">
          <div className="h-2 flex-1 overflow-hidden rounded-full bg-muted">
            <div className="h-2 bg-primary" style={{ width: `${(s.history_months / s.required_months) * 100}%` }} />
          </div>
          <span className="text-sm font-semibold tabular-nums">
            {t('incomeConsumption.season.progress', { n: s.history_months, total: s.required_months })}
          </span>
        </div>
        <p className="text-sm text-muted-foreground" data-testid="season-waiting">
          {t('incomeConsumption.season.waiting', {
            n: missing,
            date: s.shown_from ? monthOf(s.shown_from) : '',
          })}
        </p>
      </Card>
    )
  }

  // What weighs now and next: the month under way and the one after it.
  const now = Number(data.today.slice(5, 7))
  const ahead = [now, (now % 12) + 1]
    .map((n) => s.months.find((m) => m.month === n))
    .filter((m): m is NonNullable<typeof m> => !!m && m.share !== null && Number(m.share) >= HEAVY)
  return (
    <Card title={title} aside={aside} testId="income-consumption-season">
      <div className="grid grid-cols-4 gap-1.5 sm:grid-cols-6 lg:grid-cols-12">
        {s.months.map((m) => {
          const share = Number(m.share ?? 0)
          return (
            <div
              key={m.month}
              className={cn(
                'flex min-h-24 flex-col gap-1 rounded-lg p-2 text-xs',
                share >= VERY_HEAVY
                  ? 'bg-rose-700 text-white'
                  : share >= HEAVY
                    ? 'bg-rose-100 text-rose-900 dark:bg-rose-500/20 dark:text-rose-200'
                    : share < 0
                      ? 'bg-emerald-50 text-emerald-900 dark:bg-emerald-500/10 dark:text-emerald-200'
                      : 'bg-muted text-muted-foreground',
              )}
            >
              <span className="font-semibold">{nameOf(m.month)}</span>
              <span className="text-sm font-semibold tabular-nums">
                {share > 0 ? '+' : share < 0 ? '−' : ''}
                {Math.abs(Math.round(share * 100))}%
              </span>
              {share >= HEAVY && <span className="text-[11px] leading-tight">{m.categories.join(', ')}</span>}
            </div>
          )
        })}
      </div>
      {ahead.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2">
          {ahead.map((m) => {
            const name = upperFirst(nameOf(m.month, NAME))
            const values = {
              month: name,
              amount: money(m.extra),
              percent: Math.round(Number(m.share) * 100),
              categories: m.categories.join(', '),
            }
            const incomeUp = m.income_share !== null && Number(m.income_share) >= HEAVY
            return (
              <div key={m.month} className="rounded-lg border border-rose-200 bg-rose-50 p-3 dark:border-rose-500/30 dark:bg-rose-500/10">
                <p className="text-xs font-semibold text-rose-800 dark:text-rose-300">
                  {m.month === now ? t('incomeConsumption.season.underWay', { month: name }) : t('incomeConsumption.season.coming', { month: name })}
                </p>
                <p className="mt-1 text-sm">
                  {s.state === 'years' ? t('incomeConsumption.season.usually', values) : t('incomeConsumption.season.lastYear', values)}
                  {incomeUp && ` ${t('incomeConsumption.season.incomeToo', { percent: Math.round(Number(m.income_share) * 100) })}`}
                </p>
              </div>
            )
          })}
        </div>
      )}
      {s.state === 'one_year' && <p className="text-xs text-muted-foreground">{t('incomeConsumption.season.oneYearNote')}</p>}
    </Card>
  )
}

function NewInstallmentsCard({ data, money, monthOf }: { data: IncomeConsumption; money: Money; monthOf: MonthOf }) {
  const { t } = useTranslation()
  const n = data.new_installments!
  const shown = n.purchases.slice(0, 5)
  return (
    <Card
      title={t('incomeConsumption.newInstallments.title', { month: monthOf(data.month, NAME) })}
      aside={t('incomeConsumption.newInstallments.subtitle')}
      testId="income-consumption-new-installments"
    >
      <div className="grid gap-4 sm:grid-cols-3">
        <div>
          <p className="text-3xl font-bold tabular-nums tracking-tight">{money(n.total)}</p>
          <p className="text-sm text-muted-foreground">{t('incomeConsumption.newInstallments.total')}</p>
        </div>
        <div>
          <p className="text-xl font-semibold tabular-nums">{money(n.this_month)}</p>
          <p className="text-sm text-muted-foreground">{t('incomeConsumption.newInstallments.thisMonth')}</p>
        </div>
        <div>
          <p className="text-xl font-semibold tabular-nums">{money(n.later)}</p>
          <p className="text-sm text-muted-foreground">{t('incomeConsumption.newInstallments.later')}</p>
        </div>
      </div>
      <ul className="divide-y divide-border border-t border-border">
        {shown.map((p, i) => (
          <li key={`${p.name}-${p.date}-${i}`} className="flex items-center justify-between gap-3 py-2.5">
            <span className="min-w-0">
              <span className="block truncate text-sm font-medium">{p.name}</span>
              <span className="block text-xs text-muted-foreground">
                {t('incomeConsumption.newInstallments.item', { n: p.installments, amount: money(p.installment_amount) })}
              </span>
            </span>
            <span className="text-sm font-semibold tabular-nums">{money(p.total)}</span>
          </li>
        ))}
      </ul>
      {n.purchases.length > shown.length && (
        <p className="text-xs text-muted-foreground">
          {t('incomeConsumption.newInstallments.more', { n: n.purchases.length - shown.length })}
        </p>
      )}
    </Card>
  )
}

function BridgeCard({ bridge, money, monthOf }: { bridge: NonNullable<IncomeConsumption['bridge']>; money: Money; monthOf: MonthOf }) {
  const { t } = useTranslation()
  const day = (iso: string) => monthOf(iso, { day: '2-digit', month: '2-digit' })
  return (
    <Card title={t('incomeConsumption.bridge.title')} aside={t('incomeConsumption.bridge.subtitle')} testId="income-consumption-bridge">
      <div>
        <p className="text-3xl font-bold tabular-nums tracking-tight">{money(bridge.total)}</p>
        <p className="text-sm text-muted-foreground">{t('incomeConsumption.bridge.total')}</p>
      </div>
      <ul className="divide-y divide-border border-t border-border">
        {bridge.bills.map((b) => (
          <li key={b.account_id} className="flex items-center justify-between gap-3 py-2.5">
            <span className="min-w-0">
              <span className="block truncate text-sm font-medium">
                {t('incomeConsumption.bridge.bill', { card: b.account_name, date: day(b.due_date) })}
              </span>
              <span className="block text-xs text-muted-foreground">
                {b.estimated
                  ? t('incomeConsumption.bridge.billOpen', { amount: money(b.amount) })
                  : t('incomeConsumption.bridge.billClosed')}
              </span>
            </span>
            <span className="text-sm font-semibold tabular-nums">{money(b.bought)}</span>
          </li>
        ))}
        {Number(bridge.later_installments) > 0 && (
          <li className="flex items-center justify-between gap-3 py-2.5">
            <span className="min-w-0">
              <span className="block text-sm font-medium">{t('incomeConsumption.bridge.later')}</span>
              <span className="block text-xs text-muted-foreground">
                {t('incomeConsumption.bridge.laterUntil', { date: bridge.later_until ? monthOf(bridge.later_until, { month: 'short', year: 'numeric' }) : '' })}
              </span>
            </span>
            <span className="text-sm font-semibold tabular-nums">{money(bridge.later_installments)}</span>
          </li>
        )}
      </ul>
      <Link
        to="/reports?tab=cash_plan"
        className="flex h-11 items-center justify-center rounded-lg bg-primary/10 text-sm font-semibold text-primary hover:bg-primary/15"
      >
        {t('incomeConsumption.bridge.open')}
      </Link>
    </Card>
  )
}
