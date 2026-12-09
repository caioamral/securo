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

function Stat({ label, value, hint, negative }: { label: string; value: string; hint?: string; negative?: boolean }) {
  return (
    <div className="rounded-xl border border-border bg-card px-4 py-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={cn('text-lg font-semibold tabular-nums', negative && 'text-rose-600 dark:text-rose-400')}>{value}</p>
      {hint && <p className="text-[11px] text-muted-foreground">{hint}</p>}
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
      <div className="rounded-xl border border-border bg-card p-4 text-sm">
        {month.lines.length === 0 ? (
          <p className="py-6 text-center text-muted-foreground">{t('budgetReport.empty')}</p>
        ) : (
          <div className="space-y-5">
            {inflow.length > 0 && (
              <Table title={t('budgetReport.inflow')} restLabel={t('budgetReport.restIn')} lines={inflow} money={money} onOpen={(id) => onOpen(id, month.month)} />
            )}
            {outflow.length > 0 && (
              <Table title={t('budgetReport.outflow')} restLabel={t('budgetReport.restOut')} lines={outflow} money={money} onOpen={(id) => onOpen(id, month.month)} />
            )}
            {unbudgeted.length > 0 && (
              <Table title={t('budgetReport.unbudgetedTitle')} lines={unbudgeted} money={money} onOpen={(id) => onOpen(id, month.month)} />
            )}
          </div>
        )}
      </div>
    </div>
  )
}

function Table({
  title,
  restLabel,
  lines,
  money,
  onOpen,
}: {
  title: string
  restLabel?: string
  lines: BudgetReportLine[]
  money: Money
  onOpen: (categoryId: string) => void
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
              <span className="text-end tabular-nums text-muted-foreground">
                {planned === null ? '' : money(planned - actual)}
              </span>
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
              <th key={m.month} className="pb-2 text-end font-normal">{upperFirst(monthOf(m.month))}</th>
            ))}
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
          </tr>
          {ordered.map(([id, row]) => (
            <tr key={id}>
              <td className="py-1.5">
                {row.name}
                {row.direction === 'inflow' && <span className="ms-1.5 text-[10px] text-muted-foreground">{t('budgetReport.inTag')}</span>}
              </td>
              {months.map((m) => {
                const line = row.cells.get(m.month)
                const planned = line?.planned === null || line?.planned === undefined ? null : Number(line.planned)
                const over = planned !== null && row.direction === 'outflow' && Number(line?.actual ?? 0) > planned
                return (
                  <td key={m.month} className="py-1 text-end tabular-nums">
                    <button
                      type="button"
                      onClick={() => onOpen(id, m.month)}
                      aria-label={t('budgetReport.detail.openMonth', { category: row.name, month: monthOf(m.month) })}
                      className="w-full rounded-md px-1 py-0.5 text-end hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
                    >
                      <span className={cn(over && 'text-rose-600 dark:text-rose-400')}>{line ? money(line.actual) : '—'}</span>
                      <span className="block text-[11px] text-muted-foreground">
                        {planned === null ? t('budgetReport.noBudget') : t('budgetReport.of', { amount: money(planned) })}
                      </span>
                    </button>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
