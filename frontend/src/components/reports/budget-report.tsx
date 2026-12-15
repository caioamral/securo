import { useContext, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { BudgetCategoryDetailDialog } from '@/components/reports/budget-category-detail'
import { BudgetReportSettlements } from '@/components/reports/budget-report-settlements'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { recurring as recurringApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { cn, upperFirst } from '@/lib/utils'
import { SPENDING_TYPES, SPENDING_TYPE_COLOR, spendingTypeLabelKey } from '@/lib/spending-types'
import type { BudgetReportLine, BudgetReportMonth, BudgetTypeSubtotal } from '@/types'
import { LoadingRegion, SkeletonReport } from '@/components/loading-skeleton'

type View = 'month' | 'months'
type Money = (v: string | number | null | undefined) => string
/** Opens a category in a month; `direction` names the side of one with separate directions (ADR 0107). */
type Open = (categoryId: string, month: string, direction?: 'inflow' | 'outflow') => void
/** A line's identity: a category with separate directions has one per side. */
const lineKey = (line: BudgetReportLine) => (line.separate_directions ? `${line.category_id}:${line.direction}` : line.category_id)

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
  const [opened, setOpened] = useState<{ categoryId: string; month: string; direction?: 'inflow' | 'outflow' } | null>(null)
  const open: Open = (categoryId, m, direction) => setOpened({ categoryId, month: m, direction })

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
        (
        <LoadingRegion testId="budget-report-skeleton">
          <SkeletonReport figures={3} rows={6} />
        </LoadingRegion>
      )
      ) : isError || !data ? (
        <p className="py-10 text-center text-sm text-muted-foreground">{t('reports.loadError')}</p>
      ) : view === 'month' ? (
        <MonthView month={data.months[data.months.length - 1]} money={money} today={data.today} dateLocale={dateLocale} onOpen={open} />
      ) : (
        <MonthsView months={data.months} money={money} monthOf={(iso) => monthOf(iso, { month: 'short' })} onOpen={open} />
      )}
      {data && !isLoading && !isError && (
        <BudgetReportSettlements
          settlements={data.settlements ?? []}
          money={money}
          monthOf={(iso) => monthOf(iso, { month: 'short' })}
          dayOf={(iso) => asDate(iso).toLocaleDateString(dateLocale, { day: 'numeric', month: 'short' })}
        />
      )}
      {opened && (
        <BudgetCategoryDetailDialog
          key={`${opened.categoryId}-${opened.month}-${opened.direction ?? ''}`}
          categoryId={opened.categoryId}
          direction={opened.direction}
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
  const used = Number(month.planned_outflow) > 0 ? Math.round((Number(month.actual_outflow) / Number(month.planned_outflow)) * 100) : null
  const day = asDate(today).toLocaleDateString(dateLocale, { day: 'numeric', month: 'short' })
  // Money invested and back from investments is a section of its own (ADR 0107).
  const income = month.lines.filter((line) => line.direction === 'inflow' && !line.investment)
  const expense = month.lines.filter((line) => line.direction === 'outflow' && !line.investment)
  const invested = month.lines.filter((line) => line.investment && line.direction === 'outflow')
  const redeemed = month.lines.filter((line) => line.investment && line.direction === 'inflow')
  const openLine = (line: BudgetReportLine) => onOpen(line.category_id, month.month, line.separate_directions ? line.direction : undefined)
  // The spending table, whole or one per spending type (ADR 0123).
  const [byType, setByType] = useState(false)
  const types = month.by_spending_type ?? []
  const typed = types.some((sub) => sub.spending_type !== 'untyped')
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-3">
        <Stat label={t('budgetReport.plannedOut')} value={money(month.planned_outflow)} />
        <Stat
          label={month.partial ? t('budgetReport.actualUntil', { date: day }) : t('budgetReport.actual')}
          value={money(month.actual_outflow)}
          hint={used !== null ? t('budgetReport.usedShare', { percent: used }) : undefined}
          negative={used !== null && used > 100}
        />
        <Stat label={t('budgetReport.unbudgeted')} value={money(month.unbudgeted_outflow)} hint={t('budgetReport.unbudgetedHint')} />
      </div>
      {month.lines.length === 0 ? (
        <div className="rounded-xl border border-border bg-card p-4 text-sm">
          <p className="py-6 text-center text-muted-foreground">{t('budgetReport.empty')}</p>
        </div>
      ) : (
        <>
          {income.length > 0 && <Table kind="income" lines={income} money={money} onOpen={openLine} />}
          {typed && <TypeSubtotals subtotals={types} own={month.own_spending_types ?? 0} money={money} byType={byType} onByType={setByType} />}
          {expense.length > 0 &&
            (byType && typed ? (
              [...SPENDING_TYPES, 'untyped' as const].map((type) => {
                const of = expense.filter((line) => (line.spending_type ?? 'untyped') === type)
                return of.length > 0 ? (
                  <Table key={type} kind="expense" title={t(spendingTypeLabelKey(type))} lines={of} money={money} onOpen={openLine} />
                ) : null
              })
            ) : (
              <Table kind="expense" lines={expense} money={money} onOpen={openLine} />
            ))}
          {invested.length > 0 && <Table kind="invested" lines={invested} money={money} onOpen={openLine} />}
          {redeemed.length > 0 && <Table kind="redeemed" lines={redeemed} money={money} onOpen={openLine} />}
        </>
      )}
    </div>
  )
}

/** The month's spending added up by how flexible it is (ADR 0123): what the
 *  budgets of each type planned, what was done in them, and what was spent
 *  with no budget. */
function TypeSubtotals({
  subtotals,
  own,
  money,
  byType,
  onByType,
}: {
  subtotals: BudgetTypeSubtotal[]
  /** Spending this month with a type of its own, not read here (ADR 0124). */
  own: number
  money: Money
  byType: boolean
  onByType: (on: boolean) => void
}) {
  const { t } = useTranslation()
  return (
    <div className="rounded-xl border border-border bg-card p-4 text-sm" data-testid="budget-report-types">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h3 className="text-[15px] font-semibold">{t('budgetReport.types.title')}</h3>
        <label className="ms-auto flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
          <input type="checkbox" checked={byType} onChange={(event) => onByType(event.target.checked)} className="rounded border-border" />
          {t('budgetReport.types.group')}
        </label>
      </div>
      <div className="grid grid-cols-[1fr_6.5rem_6.5rem_7rem_4rem] gap-2 pb-1 text-[11px] uppercase tracking-wide text-muted-foreground">
        <span>{t('spendingType.label')}</span>
        <span className="text-end">{t('budgetReport.colPlanned')}</span>
        <span className="text-end">{t('budgetReport.colActual')}</span>
        <span className="text-end">{t('budgetReport.unbudgeted')}</span>
        <span className="text-end">%</span>
      </div>
      <ul className="divide-y divide-dashed divide-border">
        {subtotals.map((sub) => {
          const planned = Number(sub.planned)
          const actual = Number(sub.actual)
          const percent = planned > 0 ? Math.round((actual / planned) * 100) : null
          const over = percent !== null && percent > 100
          return (
            <li key={sub.spending_type} className="grid grid-cols-[1fr_6.5rem_6.5rem_7rem_4rem] items-center gap-2 py-1.5" data-testid="budget-report-type">
              <span className="flex min-w-0 items-center gap-2 font-medium">
                <i className="inline-block h-2.5 w-2.5 shrink-0 rounded-sm" style={{ backgroundColor: SPENDING_TYPE_COLOR[sub.spending_type] }} aria-hidden="true" />
                <span className="truncate">{t(spendingTypeLabelKey(sub.spending_type))}</span>
              </span>
              <span className="text-end tabular-nums">{planned > 0 ? money(planned) : '—'}</span>
              <span className={cn('text-end font-semibold tabular-nums', over && 'text-rose-600 dark:text-rose-400')}>{planned > 0 ? money(actual) : '—'}</span>
              <span className="text-end tabular-nums text-muted-foreground">{Number(sub.unbudgeted) > 0 ? money(sub.unbudgeted) : '—'}</span>
              <span className={cn('text-end tabular-nums', over ? 'font-semibold text-rose-600 dark:text-rose-400' : 'text-muted-foreground')}>
                {percent === null ? '—' : `${percent}%`}
              </span>
            </li>
          )
        })}
      </ul>
      {own > 0 && (
        <p className="mt-2 text-xs text-muted-foreground" data-testid="budget-report-own-types">
          {t('budgetReport.types.ownNote', { count: own })}
        </p>
      )}
    </div>
  )
}

const COLS = 'grid grid-cols-[1fr_6.5rem_6.5rem_8rem_4rem] gap-2'

/** One side of the month in its own table (ADR 0090): the income, where going
 *  past what was expected is good news, or the spending, where it is over the
 *  budget. Both show what was planned, what was done, what is left and the
 *  share, with the bar showing that share. Spending with no budget is over it. */
function Table({
  kind,
  title: heading,
  lines,
  money,
  onOpen,
}: {
  /** A title of its own, for the spending of one type. */
  title?: string
  /** `invested` and `redeemed`: money into and back from investments, neither spending nor income (ADR 0107). */
  kind: 'income' | 'expense' | 'invested' | 'redeemed'
  lines: BudgetReportLine[]
  money: Money
  onOpen: (line: BudgetReportLine) => void
}) {
  const { t } = useTranslation()
  // Investing more than planned, like receiving more, is not over a budget.
  const income = kind !== 'expense'
  const receives = kind === 'income' || kind === 'redeemed'
  const title = { income: 'budgetReport.incomeTitle', expense: 'budgetReport.expenseTitle', invested: 'budgetReport.investedTitle', redeemed: 'budgetReport.redeemedTitle' }[kind]
  const investing = kind === 'invested' || kind === 'redeemed'
  const sum = (pick: (line: BudgetReportLine) => string | null) => lines.reduce((total, line) => total + Number(pick(line) ?? 0), 0)
  return (
    <div
      className={cn('rounded-xl border border-border border-t-[3px] bg-card p-4 text-sm', investing ? 'border-t-violet-500' : income ? 'border-t-blue-500' : 'border-t-rose-500')}
      data-testid={`budget-report-${kind}`}
    >
      <div className="mb-1 flex flex-wrap items-center gap-x-2 gap-y-0.5">
        <i className={cn('inline-block h-2.5 w-2.5 rounded-full', investing ? 'bg-violet-500' : income ? 'bg-blue-500' : 'bg-rose-500')} aria-hidden="true" />
        <h3 className="text-[15px] font-semibold">{heading ?? t(title)}</h3>
        <p className="ms-auto text-xs text-muted-foreground tabular-nums">
          {t(receives ? 'budgetReport.colExpected' : 'budgetReport.colPlanned')} <b className="text-foreground">{money(sum((l) => l.planned))}</b>
          {' · '}
          {t(receives ? 'budgetReport.colReceived' : 'budgetReport.colActual')} <b className="text-foreground">{money(sum((l) => l.actual))}</b>
        </p>
      </div>
      <div data-testid="budget-report-table">
        <div className={cn(COLS, 'pb-1 text-[11px] uppercase tracking-wide text-muted-foreground')}>
          <span>{t('budgetReport.category')}</span>
          <span className="text-end">{t(receives ? 'budgetReport.colExpected' : 'budgetReport.colPlanned')}</span>
          <span className="text-end">{t(receives ? 'budgetReport.colReceived' : 'budgetReport.colActual')}</span>
          <span className="text-end">{t(receives ? 'budgetReport.colToReceive' : 'budgetReport.colLeft')}</span>
          <span className="text-end">%</span>
        </div>
        <ul className="divide-y divide-dashed divide-border">
          {lines.map((line) => {
            const planned = line.planned === null ? null : Number(line.planned)
            const actual = Number(line.actual)
            const budgeted = planned !== null && planned > 0
            const percent = budgeted ? Math.round((actual / planned) * 100) : null
            // Spending past its budget, or with none, is over it; income past what was expected is just more.
            const over = !income && (budgeted ? actual > planned : actual > 0)
            const above = income && budgeted && actual > planned
            const left = (planned ?? 0) - actual
            const average = line.average == null ? null : Number(line.average)
            const notes = [
              average === null ? null : t('budgets.average', { amount: money(average) }),
              sources(line, money, t),
              planned !== null && Number(line.card_planned) > 0
                ? t('budgetReport.plannedSplit', { accounts: money(planned - Number(line.card_planned)), card: money(line.card_planned) })
                : null,
            ].filter(Boolean)
            const tone = over ? 'text-rose-600 dark:text-rose-400' : above ? 'text-blue-600 dark:text-blue-400' : 'text-muted-foreground'
            return (
              <li key={lineKey(line)}>
                <button
                  type="button"
                  onClick={() => onOpen(line)}
                  className={cn(
                    COLS,
                    '-mx-2 w-[calc(100%+1rem)] items-start rounded-md px-2 py-1.5 text-start hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none',
                  )}
                >
                  <div className="min-w-0">
                    <p className="font-medium">{line.category_name}</p>
                    <p className="text-[11px] text-muted-foreground" data-testid="budget-report-sources">
                      {notes.join(' · ')}
                    </p>
                    {(percent !== null || over) && (
                      <div className="mt-1 h-1.5 max-w-sm overflow-hidden rounded bg-muted" aria-hidden="true">
                        <i
                          className={cn('block h-full', over ? 'bg-rose-500' : income ? 'bg-blue-500' : 'bg-emerald-500')}
                          style={{ width: `${over ? 100 : Math.min(percent ?? 0, 100)}%` }}
                        />
                      </div>
                    )}
                  </div>
                  <span className="text-end tabular-nums">{planned === null ? '—' : money(planned)}</span>
                  <span className={cn('text-end font-semibold tabular-nums', over && 'text-rose-600 dark:text-rose-400')}>{money(actual)}</span>
                  <span className={cn('text-end tabular-nums', tone)}>
                    {above ? (
                      <>
                        <b className="block font-semibold">+{money(-left)}</b>
                        <span className="block text-[11px]">{t('budgetReport.aboveExpected')}</span>
                      </>
                    ) : over ? (
                      <>
                        <b className="block font-semibold">{money(left)}</b>
                        <span className="block text-[11px]">{t('budgetReport.overBudget')}</span>
                      </>
                    ) : planned === null ? (
                      ''
                    ) : (
                      money(left)
                    )}
                  </span>
                  <span
                    className={cn('text-end tabular-nums', tone, over && 'font-semibold')}
                    data-testid={over && percent === null ? 'budget-report-over' : undefined}
                  >
                    {percent !== null ? `${percent}%` : over ? t('budgetReport.overBudget') : '—'}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      </div>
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
  const rows = new Map<string, { categoryId: string; name: string; direction: 'inflow' | 'outflow'; separate: boolean; budgeted: boolean; cells: Map<string, BudgetReportLine> }>()
  for (const m of months) {
    for (const line of m.lines) {
      const key = lineKey(line)
      const row = rows.get(key) ?? {
        categoryId: line.category_id,
        name: line.category_name,
        direction: line.direction,
        separate: !!line.separate_directions,
        budgeted: false,
        cells: new Map(),
      }
      row.budgeted ||= line.planned !== null
      row.cells.set(m.month, line)
      rows.set(key, row)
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
                      onClick={() => onOpen(row.categoryId, m.month, row.separate ? row.direction : undefined)}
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
