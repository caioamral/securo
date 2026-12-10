import { useContext, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { BudgetCategoryDetailDialog } from '@/components/reports/budget-category-detail'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { recurring as recurringApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { cn, upperFirst } from '@/lib/utils'
import type { BudgetReportLine, BudgetReportMonth } from '@/types'

type View = 'month' | 'months'
type Money = (v: string | number | null | undefined) => string
type Open = (categoryId: string, month: string) => void

const asDate = (iso: string) => new Date(iso.slice(0, 10) + 'T00:00:00')

/** Shift a `YYYY-MM-01` month by `n` months. */
function shift(month: string, n: number): string {
  const [y, m] = month.split('-').map(Number)
  const d = new Date(y, m - 1 + n, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`
}

/** Budgeted against actual (ADR 0081): what the budget planned for each
 *  category, from the accounts and on a card, and what was done, the card
 *  counted on the day of the purchase. Only for comparing: the budget is
 *  set on the budgets page. */
export function BudgetReportView() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const current = useContext(WorkspaceContext)?.current
  const [view, setView] = useState<View>('month')
  const [month, setMonth] = useState<string | null>(null)
  const [opened, setOpened] = useState<{ categoryId: string; month: string } | null>(null)
  const open: Open = (categoryId, m) => setOpened({ categoryId, month: m })

  const months = view === 'month' ? 1 : 6
  const { data, isLoading, isError } = useQuery({
    queryKey: ['budget-report', current?.id, month, months],
    queryFn: () => recurringApi.budgetReport(month ?? undefined, months),
  })

  const currency = data?.currency ?? 'BRL'
  const money: Money = (v) => mask(formatCurrency(Number(v ?? 0), currency, locale))
  const monthOf = (iso: string, opts: Intl.DateTimeFormatOptions = { month: 'long', year: 'numeric' }) =>
    asDate(iso).toLocaleDateString(dateLocale, opts)
  const shown = month ?? (data ? `${data.today.slice(0, 7)}-01` : null)

  return (
    <div className="space-y-5" data-testid="budget-report">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1">
          <button
            type="button"
            className="h-8 w-8 rounded-lg border border-border bg-card text-muted-foreground hover:text-foreground"
            aria-label={t('budgets.previousMonth')}
            disabled={!shown}
            onClick={() => shown && setMonth(shift(shown, -1))}
          >
            ‹
          </button>
          <span className="min-w-[10rem] text-center text-sm font-medium" data-testid="budget-report-month">
            {shown ? upperFirst(monthOf(shown)) : ''}
          </span>
          <button
            type="button"
            className="h-8 w-8 rounded-lg border border-border bg-card text-muted-foreground hover:text-foreground"
            aria-label={t('budgets.nextMonth')}
            disabled={!shown}
            onClick={() => shown && setMonth(shift(shown, 1))}
          >
            ›
          </button>
        </div>
        <div className="inline-flex rounded-lg bg-muted p-0.5 text-xs">
          {(['month', 'months'] as const).map((v) => (
            <button
              key={v}
              type="button"
              aria-pressed={view === v}
              onClick={() => setView(v)}
              className={cn('rounded-md px-3 py-1.5', view === v ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground')}
            >
              {v === 'month' ? t('budgetReport.viewMonth') : t('budgetReport.viewMonths')}
            </button>
          ))}
        </div>
      </div>

      {isLoading ? (
        <div className="h-64 animate-pulse rounded-xl border border-border bg-card" />
      ) : isError || !data ? (
        <p className="py-10 text-center text-sm text-muted-foreground">{t('reports.loadError')}</p>
      ) : view === 'month' ? (
        <MonthView month={data.months[data.months.length - 1]} money={money} today={data.today} dateLocale={dateLocale} onOpen={open} />
      ) : (
        <MonthsView months={data.months} money={money} monthOf={(iso) => monthOf(iso, { month: 'short' })} onOpen={open} />
      )}
      {opened && (
        <BudgetCategoryDetailDialog
          key={`${opened.categoryId}-${opened.month}`}
          categoryId={opened.categoryId}
          month={opened.month}
          money={money}
          dateLocale={dateLocale}
          onClose={() => setOpened(null)}
        />
      )}
      <p className="text-xs text-muted-foreground">
        {t('budgetReport.how')} {t('budgetReport.openHint')}
      </p>
    </div>
  )
}

function Stat({
  label,
  value,
  hint,
  negative,
  testId,
}: {
  label: string
  value: string
  hint?: string
  negative?: boolean
  testId?: string
}) {
  return (
    <div className="rounded-xl border border-border bg-card px-4 py-3" data-testid={testId}>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={cn('text-lg font-semibold tabular-nums', negative && 'text-rose-600 dark:text-rose-400')}>{value}</p>
      {hint && <p className={cn('text-[11px]', negative ? 'text-rose-600 dark:text-rose-400' : 'text-muted-foreground')}>{hint}</p>}
    </div>
  )
}

function MonthView({
  month,
  money,
  today,
  dateLocale,
  onOpen,
}: {
  month: BudgetReportMonth
  money: Money
  today: string
  dateLocale: string
  onOpen: Open
}) {
  const { t } = useTranslation()
  const planned = month.lines.filter((line) => line.planned !== null)
  const inflow = planned.filter((line) => line.direction === 'inflow')
  const outflow = planned.filter((line) => line.direction === 'outflow')
  const unbudgeted = month.lines.filter((line) => line.planned === null)
  const used = Number(month.planned_outflow) > 0 ? Math.round((Number(month.actual_outflow) / Number(month.planned_outflow)) * 100) : null
  const day = asDate(today).toLocaleDateString(dateLocale, { day: 'numeric', month: 'short' })
  // The month under way reads at its pace (ADR 0084): where it is headed, not only where it is.
  const pace = month.partial && month.projected_outflow != null && month.days_left != null
  const daysInMonth = month.days_in_month ?? 30
  const elapsed = pace ? Math.round(((daysInMonth - (month.days_left ?? 0)) / daysInMonth) * 100) : null
  const projectedOver = pace ? Number(month.projected_outflow) - Number(month.planned_outflow) : 0
  const open = (id: string) => onOpen(id, month.month)
  return (
    <div className="space-y-5">
      <div className={cn('grid gap-3', pace ? 'sm:grid-cols-2 lg:grid-cols-4' : 'sm:grid-cols-3')}>
        <Stat label={t('budgetReport.plannedOut')} value={money(month.planned_outflow)} />
        <Stat
          label={month.partial ? t('budgetReport.actualUntil', { date: day }) : t('budgetReport.actual')}
          value={money(month.actual_outflow)}
          hint={
            used === null
              ? undefined
              : elapsed !== null
                ? t('budgetReport.usedOfMonth', { percent: used, elapsed })
                : t('budgetReport.usedShare', { percent: used })
          }
          negative={used !== null && used > 100}
        />
        {pace && (
          <Stat
            label={t('budgetReport.closesAt')}
            value={`~${money(month.projected_outflow)}`}
            hint={
              projectedOver > 0
                ? t('budgetReport.closesOver', { amount: money(projectedOver) })
                : t('budgetReport.closesUnder', { amount: money(-projectedOver) })
            }
            negative={projectedOver > 0}
            testId="budget-report-closes"
          />
        )}
        <Stat label={t('budgetReport.unbudgeted')} value={money(month.unbudgeted_outflow)} hint={t('budgetReport.unbudgetedHint')} />
      </div>
      <div className="rounded-xl border border-border bg-card p-4 text-sm">
        {month.lines.length === 0 ? (
          <p className="py-6 text-center text-muted-foreground">{t('budgetReport.empty')}</p>
        ) : (
          <div className="space-y-5">
            {inflow.length > 0 && <Table title={t('budgetReport.inflow')} restLabel={t('budgetReport.restIn')} lines={inflow} money={money} onOpen={open} />}
            {outflow.length > 0 &&
              (pace ? (
                <PaceTable lines={outflow} money={money} onOpen={open} />
              ) : month.partial ? (
                <Table title={t('budgetReport.outflow')} restLabel={t('budgetReport.restOut')} lines={outflow} money={money} onOpen={open} />
              ) : (
                <Table
                  title={t('budgetReport.outflowByOverrun')}
                  restLabel={t('budgetReport.colDifference')}
                  lines={byOverrun(outflow)}
                  money={money}
                  onOpen={open}
                  difference
                />
              ))}
            {unbudgeted.length > 0 && <Table title={t('budgetReport.unbudgetedTitle')} lines={unbudgeted} money={money} onOpen={open} />}
          </div>
        )}
      </div>
      {pace && <PaceLegend />}
    </div>
  )
}

/** A closed month's spending, the biggest overrun first. */
function byOverrun(lines: BudgetReportLine[]): BudgetReportLine[] {
  const overrun = (line: BudgetReportLine) => Number(line.actual) - Number(line.planned ?? 0)
  return [...lines].sort((a, b) => overrun(b) - overrun(a))
}

/** The month under way's spending, the categories headed past their budget first. */
function byRisk(lines: BudgetReportLine[]): BudgetReportLine[] {
  const over = (line: BudgetReportLine) => Number(line.projected ?? line.actual) - Number(line.planned ?? 0)
  return [...lines].sort((a, b) => {
    const ra = over(a) > 0
    const rb = over(b) > 0
    if (ra !== rb) return ra ? -1 : 1
    return ra ? over(b) - over(a) : Number(b.planned ?? 0) - Number(a.planned ?? 0)
  })
}

const STRIPES = {
  pace: 'repeating-linear-gradient(135deg, rgb(99 102 241 / 0.45) 0 3px, rgb(99 102 241 / 0.15) 3px 6px)',
  over: 'repeating-linear-gradient(135deg, rgb(225 29 72 / 0.55) 0 3px, rgb(225 29 72 / 0.18) 3px 6px)',
}

/** Spent so far, solid; the projection to the end of the month, striped; the budget, a mark. */
function PaceBar({ actual, projected, planned }: { actual: number; projected: number; planned: number }) {
  const scale = Math.max(planned, projected, actual, 1)
  const done = (Math.max(actual, 0) / scale) * 100
  const ahead = (Math.max(projected - actual, 0) / scale) * 100
  const mark = Math.min((planned / scale) * 100, 100)
  return (
    <div className="relative mt-1.5 h-2 max-w-sm rounded-full bg-muted" aria-hidden="true">
      <i className="absolute inset-y-0 start-0 rounded-s-full bg-primary" style={{ width: `${done}%` }} />
      <i
        className="absolute inset-y-0 rounded-e-full"
        style={{ insetInlineStart: `${done}%`, width: `${ahead}%`, backgroundImage: projected > planned ? STRIPES.over : STRIPES.pace }}
      />
      <i className="absolute -inset-y-1 w-0.5 bg-foreground" style={{ insetInlineStart: `calc(${mark}% - 1px)` }} />
    </div>
  )
}

function PaceLegend() {
  const { t } = useTranslation()
  const swatch = 'inline-block h-2 w-3.5 rounded-sm'
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground" data-testid="budget-pace-legend">
      <span className="inline-flex items-center gap-1.5"><i className={cn(swatch, 'bg-primary')} />{t('budgetReport.legendDone')}</span>
      <span className="inline-flex items-center gap-1.5"><i className={swatch} style={{ backgroundImage: STRIPES.pace }} />{t('budgetReport.legendPace')}</span>
      <span className="inline-flex items-center gap-1.5"><i className={swatch} style={{ backgroundImage: STRIPES.over }} />{t('budgetReport.legendOver')}</span>
      <span className="inline-flex items-center gap-1.5"><i className="inline-block h-3.5 w-0.5 bg-foreground" />{t('budgetReport.legendBudget')}</span>
    </div>
  )
}

const PACE_COLS = 'grid grid-cols-2 gap-x-3 gap-y-1 sm:grid-cols-[1fr_6.5rem_6.5rem_8rem_7.5rem] sm:gap-2'

/** The month under way's budgeted spending (ADR 0084): budget, spent so far,
 *  where it closes at its pace, and what can still be spent a day. */
function PaceTable({ lines, money, onOpen }: { lines: BudgetReportLine[]; money: Money; onOpen: (categoryId: string) => void }) {
  const { t } = useTranslation()
  const mobileLabel = 'text-[11px] text-muted-foreground sm:hidden'
  return (
    <div data-testid="budget-report-table">
      <div className={cn(PACE_COLS, 'hidden pb-1 text-[11px] uppercase tracking-wide text-muted-foreground sm:grid')}>
        <span>{t('budgetReport.outflowAtRisk')}</span>
        <span className="text-end">{t('budgetReport.colPlanned')}</span>
        <span className="text-end">{t('budgetReport.colActual')}</span>
        <span className="text-end">{t('budgetReport.colCloses')}</span>
        <span className="text-end">{t('budgetReport.colPerDay')}</span>
      </div>
      <p className="pb-1 text-[11px] uppercase tracking-wide text-muted-foreground sm:hidden">{t('budgetReport.outflowAtRisk')}</p>
      <ul className="divide-y divide-dashed divide-border">
        {byRisk(lines).map((line) => {
          const planned = Number(line.planned ?? 0)
          const actual = Number(line.actual)
          const projected = Number(line.projected ?? line.actual)
          const diff = projected - planned
          const kind = line.projection_kind ?? 'none'
          const allowance = line.daily_allowance == null ? null : Number(line.daily_allowance)
          return (
            <li key={line.category_id} data-testid="budget-pace-row">
              <button
                type="button"
                onClick={() => onOpen(line.category_id)}
                className={cn(
                  PACE_COLS,
                  '-mx-2 w-[calc(100%+1rem)] items-start rounded-md px-2 py-2 text-start hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none',
                )}
              >
                <div className="col-span-2 min-w-0 sm:col-span-1">
                  <p className="font-medium">{line.category_name}</p>
                  <p className="text-[11px] text-muted-foreground" data-testid="budget-report-sources">
                    {sources(line, money, t)}
                  </p>
                  <PaceBar actual={actual} projected={projected} planned={planned} />
                </div>
                <div className="sm:text-end">
                  <p className={mobileLabel}>{t('budgetReport.colPlanned')}</p>
                  <p className="tabular-nums">{money(planned)}</p>
                </div>
                <div className="text-end">
                  <p className={mobileLabel}>{t('budgetReport.colActual')}</p>
                  <p className={cn('font-semibold tabular-nums', actual > planned && 'text-rose-600 dark:text-rose-400')}>{money(actual)}</p>
                </div>
                <div className="sm:text-end" data-testid="budget-pace-closes">
                  <p className={mobileLabel}>{t('budgetReport.colCloses')}</p>
                  {kind === 'none' && projected === actual && actual < planned ? (
                    <>
                      <p className="text-muted-foreground">{t('budgetReport.noProjection')}</p>
                      <p className="text-[11px] text-muted-foreground">{t('budgetReport.noProjectionHint')}</p>
                    </>
                  ) : (
                    <>
                      <p
                        className={cn(
                          'font-semibold tabular-nums',
                          diff > 0 ? 'text-rose-600 dark:text-rose-400' : kind === 'pace' && 'text-emerald-700 dark:text-emerald-400',
                        )}
                      >
                        {kind === 'pace' ? '~' : ''}
                        {money(projected)}
                      </p>
                      <p className={cn('text-[11px] tabular-nums', diff > 0 ? 'text-rose-600 dark:text-rose-400' : 'text-muted-foreground')}>
                        {diff > 0
                          ? `+${money(diff)}`
                          : kind === 'scheduled'
                            ? t('budgetReport.scheduledHint', { amount: money(line.scheduled ?? 0) })
                            : t('budgetReport.leftOver', { amount: money(-diff) })}
                      </p>
                    </>
                  )}
                </div>
                <div className="text-end" data-testid="budget-pace-day">
                  <p className={mobileLabel}>{t('budgetReport.colPerDay')}</p>
                  {kind === 'pace' && allowance !== null ? (
                    <>
                      <p className={cn('font-semibold tabular-nums', allowance === 0 && 'text-rose-600 dark:text-rose-400')}>
                        {allowance > 0 ? t('budgetReport.perDayUpTo', { amount: money(allowance) }) : t('budgetReport.perDayNone')}
                      </p>
                      <p className="text-[11px] tabular-nums text-muted-foreground">
                        {t('budgetReport.atPace', { amount: money(line.daily_typical) })}
                      </p>
                    </>
                  ) : (
                    <p className="text-muted-foreground">—</p>
                  )}
                </div>
              </button>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function Table({
  title,
  restLabel,
  lines,
  money,
  onOpen,
  difference = false,
}: {
  title: string
  restLabel?: string
  lines: BudgetReportLine[]
  money: Money
  onOpen: (categoryId: string) => void
  /** A closed month: what was done minus the budget, an overrun with its sign. */
  difference?: boolean
}) {
  const { t } = useTranslation()
  return (
    <div data-testid="budget-report-table">
      <div className="grid grid-cols-[1fr_6.5rem_6.5rem_6.5rem_3rem] gap-2 pb-1 text-[11px] uppercase tracking-wide text-muted-foreground">
        <span>{title}</span>
        <span className="text-end">{t('budgetReport.colPlanned')}</span>
        <span className="text-end">{t('budgetReport.colActual')}</span>
        <span className="text-end">{restLabel ?? ''}</span>
        <span className="text-end">%</span>
      </div>
      <ul className="divide-y divide-dashed divide-border">
        {lines.map((line) => {
          const planned = line.planned === null ? null : Number(line.planned)
          const actual = Number(line.actual)
          const percent = planned ? Math.round((actual / planned) * 100) : null
          const over = percent !== null && percent > 100 && line.direction === 'outflow'
          return (
            <li key={line.category_id}>
              <button
                type="button"
                onClick={() => onOpen(line.category_id)}
                className="-mx-2 grid w-[calc(100%+1rem)] grid-cols-[1fr_6.5rem_6.5rem_6.5rem_3rem] items-start gap-2 rounded-md px-2 py-1.5 text-start hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
              >
              <div className="min-w-0">
                <p className="font-medium">{line.category_name}</p>
                <p className="text-[11px] text-muted-foreground" data-testid="budget-report-sources">
                  {sources(line, money, t)}
                </p>
                {planned !== null && Number(line.card_planned) > 0 && (
                  <p className="text-[11px] text-muted-foreground">
                    {t('budgetReport.plannedSplit', {
                      accounts: money(planned - Number(line.card_planned)),
                      card: money(line.card_planned),
                    })}
                  </p>
                )}
                {percent !== null && (
                  <div className="mt-1 h-1.5 max-w-sm overflow-hidden rounded bg-muted">
                    <i
                      className={cn('block h-full', over ? 'bg-rose-500' : 'bg-emerald-500')}
                      style={{ width: `${Math.min(percent, 100)}%` }}
                    />
                  </div>
                )}
              </div>
              <span className="text-end tabular-nums">{planned === null ? '—' : money(planned)}</span>
              <span className={cn('text-end font-semibold tabular-nums', over && 'text-rose-600 dark:text-rose-400')}>{money(actual)}</span>
              {difference && planned !== null ? (
                <span
                  className={cn(
                    'text-end tabular-nums',
                    actual > planned ? 'font-semibold text-rose-600 dark:text-rose-400' : actual < planned ? 'text-emerald-700 dark:text-emerald-400' : 'text-muted-foreground',
                  )}
                >
                  {actual > planned ? '+' : ''}
                  {money(actual - planned)}
                </span>
              ) : (
                <span className="text-end tabular-nums text-muted-foreground">
                  {planned === null ? '' : money(planned - actual)}
                </span>
              )}
              <span className="text-end tabular-nums text-muted-foreground">{percent === null ? '—' : `${percent}%`}</span>
              </button>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function sources(line: BudgetReportLine, money: Money, t: (key: string, opts?: Record<string, unknown>) => string): string {
  const parts: string[] = []
  if (Number(line.actual_accounts) !== 0) parts.push(t('budgetReport.fromAccounts', { amount: money(line.actual_accounts) }))
  if (Number(line.actual_card) !== 0) parts.push(t('budgetReport.onCard', { amount: money(line.actual_card) }))
  return parts.length ? parts.join(' · ') : t('budgetReport.nothingYet')
}

/** Six months side by side: each category's actual over its budget, month by month. */
function MonthsView({
  months,
  money,
  monthOf,
  onOpen,
}: {
  months: BudgetReportMonth[]
  money: Money
  monthOf: (iso: string) => string
  onOpen: Open
}) {
  const { t } = useTranslation()
  const rows = new Map<string, { name: string; direction: string; budgeted: boolean; cells: Map<string, BudgetReportLine> }>()
  for (const m of months) {
    for (const line of m.lines) {
      const row = rows.get(line.category_id) ?? { name: line.category_name, direction: line.direction, budgeted: false, cells: new Map() }
      row.budgeted ||= line.planned !== null
      row.cells.set(m.month, line)
      rows.set(line.category_id, row)
    }
  }
  // The month under way is left out of the average: it is not over.
  const closed = months.filter((m) => !m.partial)
  const ordered = [...rows.entries()].sort(([, a], [, b]) =>
    a.direction === b.direction ? (a.budgeted === b.budgeted ? a.name.localeCompare(b.name) : a.budgeted ? -1 : 1) : a.direction === 'inflow' ? -1 : 1,
  )
  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card p-4 text-sm" data-testid="budget-report-months">
      <table className="w-full min-w-[40rem]">
        <thead>
          <tr className="text-[11px] uppercase tracking-wide text-muted-foreground">
            <th className="pb-2 text-start font-normal">{t('budgetReport.category')}</th>
            {months.map((m) => (
              <th key={m.month} className="pb-2 text-end font-normal">
                {upperFirst(monthOf(m.month))}
                {m.partial ? '*' : ''}
              </th>
            ))}
            <th className="pb-2 ps-3 text-end font-normal">{t('budgetReport.colAverage')}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-dashed divide-border">
          <tr className="font-semibold">
            <td className="py-1.5">{t('budgetReport.totalOut')}</td>
            {months.map((m) => (
              <td key={m.month} className="py-1.5 text-end tabular-nums">
                {money(Number(m.actual_outflow) + Number(m.unbudgeted_outflow))}
                <span className="block text-[11px] font-normal text-muted-foreground">{t('budgetReport.of', { amount: money(m.planned_outflow) })}</span>
              </td>
            ))}
            <td className="py-1.5 ps-3 text-end tabular-nums">
              {closed.length > 0
                ? money(closed.reduce((sum, m) => sum + Number(m.actual_outflow) + Number(m.unbudgeted_outflow), 0) / closed.length)
                : '—'}
            </td>
          </tr>
          {ordered.map(([id, row]) => {
            const average = closed.length
              ? closed.reduce((sum, m) => sum + Number(row.cells.get(m.month)?.actual ?? 0), 0) / closed.length
              : null
            const latest = [...months].reverse().map((m) => row.cells.get(m.month)?.planned).find((p) => p != null)
            const averageOver = average !== null && latest != null && row.direction === 'outflow' && average > Number(latest)
            return (
            <tr key={id}>
              <td className="py-1.5">
                {row.name}
                {row.direction === 'inflow' && <span className="ms-1.5 text-[10px] text-muted-foreground">{t('budgetReport.inTag')}</span>}
              </td>
              {months.map((m) => {
                const line = row.cells.get(m.month)
                const planned = line?.planned === null || line?.planned === undefined ? null : Number(line.planned)
                const over = planned !== null && row.direction === 'outflow' && Number(line?.actual ?? 0) > planned
                const heat = over && !m.partial && planned ? overrunHeat((Number(line?.actual ?? 0) - planned) / planned) : null
                return (
                  <td key={m.month} className="py-1 text-end tabular-nums">
                    <button
                      type="button"
                      onClick={() => onOpen(id, m.month)}
                      aria-label={t('budgetReport.detail.openMonth', { category: row.name, month: monthOf(m.month) })}
                      data-heat={heat ?? undefined}
                      className={cn(
                        'w-full rounded-md px-1 py-0.5 text-end hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none',
                        heat && HEAT_CLASS[heat],
                        m.partial && 'text-muted-foreground',
                      )}
                    >
                      <span className={cn(over && !heat && 'text-rose-600 dark:text-rose-400')}>{line ? money(line.actual) : '—'}</span>
                      <span className={cn('block text-[11px]', heat ? 'opacity-75' : 'text-muted-foreground')}>
                        {planned === null ? t('budgetReport.noBudget') : t('budgetReport.of', { amount: money(planned) })}
                      </span>
                    </button>
                  </td>
                )
              })}
              <td
                className={cn('py-1.5 ps-3 text-end font-semibold tabular-nums', averageOver && 'text-rose-600 dark:text-rose-400')}
                data-testid="budget-report-average"
              >
                {average === null ? '—' : money(average)}
              </td>
            </tr>
            )
          })}
        </tbody>
      </table>
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span>{t('budgetReport.heatLegend')}</span>
        {(['low', 'mid', 'high'] as const).map((level) => (
          <span key={level} className="inline-flex items-center gap-1.5">
            <i className={cn('inline-block h-3.5 w-3.5 rounded', HEAT_CLASS[level])} />
            {t(`budgetReport.heat.${level}`)}
          </span>
        ))}
        <span>{t('budgetReport.averageHint')}</span>
      </div>
    </div>
  )
}

type Heat = 'low' | 'mid' | 'high'
const HEAT_CLASS: Record<Heat, string> = {
  low: 'bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200',
  mid: 'bg-rose-200 text-rose-950 dark:bg-rose-900 dark:text-rose-100',
  high: 'bg-rose-300 font-semibold text-rose-950 dark:bg-rose-800 dark:text-white',
}

/** How far past its budget a closed month went: up to 5%, up to 20%, beyond. */
function overrunHeat(share: number): Heat {
  return share <= 0.05 ? 'low' : share <= 0.2 ? 'mid' : 'high'
}
