import { Fragment, useContext, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronUp } from 'lucide-react'
import { Bar, BarChart, Cell, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { WorkspaceContext } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { recurring as recurringApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { CashPlanBill, CashPlanCategoryAmount, CashPlanEvent } from '@/types'

type View = 'daily' | 'monthly'
const MONTH_OPTIONS = [3, 6, 12] as const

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
  const [openMonth, setOpenMonth] = useState<string | null>(null)

  const { data, isLoading, isError } = useQuery({
    queryKey: ['cash-plan', current?.id, months],
    queryFn: () => recurringApi.cashPlan(months),
  })

  const currency = data?.currency ?? 'BRL'
  const money = (v: string | number | null | undefined) => mask(formatCurrency(Number(v ?? 0), currency, locale))
  const dayOf = (iso: string) => asDate(iso).toLocaleDateString(dateLocale, { day: 'numeric', month: 'short' })
  const monthOf = (iso: string, opts: Intl.DateTimeFormatOptions = { month: 'short' }) =>
    asDate(iso).toLocaleDateString(dateLocale, opts)

  const dayPoints = useMemo(
    () =>
      (data?.days ?? []).map((d) => ({
        day: Number(d.date.slice(8, 10)),
        // The day of today belongs to both lines, so they meet.
        actual: d.actual ? Number(d.balance) : null,
        projected: !d.actual || d.date === data?.today ? Number(d.balance) : null,
      })),
    [data],
  )

  if (isLoading) return <div className="h-64 animate-pulse rounded-xl border border-border bg-card" />
  if (isError || !data) {
    return <p className="py-10 text-center text-sm text-muted-foreground">{t('reports.loadError')}</p>
  }

  const negative = data.first_negative_date
  const billsOf = (month: string) => data.bills.filter((b) => b.due_date.slice(0, 7) === month.slice(0, 7))

  return (
    <div className="space-y-5" data-testid="cash-plan">
      <div className="grid gap-3 sm:grid-cols-3">
        <Stat label={t('cashPlan.availableNow')} value={money(data.available_now)} testId="cash-plan-available" />
        <Stat label={t('cashPlan.endOfMonth')} value={money(data.end_of_month)} negative={Number(data.end_of_month) < 0} />
        <Stat
          label={t('cashPlan.lowest', { date: dayOf(data.lowest_date) })}
          value={money(data.lowest_balance)}
          negative={Number(data.lowest_balance) < 0}
        />
      </div>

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
          {negative ? t('cashPlan.goesNegative', { date: dayOf(negative) }) : t('cashPlan.staysPositive', { count: months })}
        </span>
        {Number(data.card_debt) !== 0 && (
          <span className="text-muted-foreground">{t('cashPlan.cardDebt', { amount: money(Math.abs(Number(data.card_debt))) })}</span>
        )}
      </div>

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
          <Segmented
            options={MONTH_OPTIONS.map((m) => ({ key: String(m), label: t('cashPlan.monthsShort', { count: m }) }))}
            value={String(months)}
            onChange={(v) => setMonths(Number(v))}
          />
        )}
      </div>

      {view === 'daily' ? (
        <div className="grid gap-5 lg:grid-cols-5">
          <div className="rounded-xl border border-border bg-card p-5 lg:col-span-3">
            <p className="text-sm text-muted-foreground">{t('cashPlan.thisMonth', { month: monthOf(data.today, { month: 'long' }) })}</p>
            <div className="mt-3 h-64" data-testid="cash-plan-daily-chart">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={dayPoints} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                  <XAxis dataKey="day" tickLine={false} axisLine={false} fontSize={11} />
                  <YAxis hide domain={['auto', 'auto']} />
                  <ReferenceLine y={0} stroke="var(--border)" />
                  <ReferenceLine x={Number(data.today.slice(8, 10))} stroke="var(--muted-foreground)" strokeDasharray="2 2" />
                  <Tooltip
                    formatter={(value) => money(Number(value))}
                    labelFormatter={(day) => t('cashPlan.dayLabel', { day })}
                  />
                  <Line type="stepAfter" dataKey="actual" name={t('cashPlan.actual')} stroke="var(--foreground)" strokeWidth={2} dot={false} connectNulls={false} />
                  <Line type="stepAfter" dataKey="projected" name={t('cashPlan.projected')} stroke="var(--foreground)" strokeWidth={2} strokeDasharray="5 4" dot={false} connectNulls={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">{t('cashPlan.dailyHint', { amount: money(data.daily_typical_spending) })}</p>
          </div>
          <Agenda events={data.agenda} money={money} dayOf={dayOf} className="lg:col-span-2" />
        </div>
      ) : (
        <div className="rounded-xl border border-border bg-card p-5">
          <div className="h-48" data-testid="cash-plan-monthly-chart">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.months.map((m) => ({ month: monthOf(m.month), balance: Number(m.balance) }))}>
                <XAxis dataKey="month" tickLine={false} axisLine={false} fontSize={11} />
                <YAxis hide />
                <ReferenceLine y={0} stroke="var(--border)" />
                <Tooltip formatter={(value) => money(Number(value))} />
                <Bar dataKey="balance" name={t('cashPlan.stays')} radius={4}>
                  {data.months.map((m) => (
                    <Cell key={m.month} fill={Number(m.balance) < 0 ? 'var(--chart-expense)' : 'var(--chart-income)'} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <table className="mt-4 w-full text-sm">
            <thead>
              <tr className="text-xs text-muted-foreground">
                <th className="py-2 text-start font-medium">{t('cashPlan.month')}</th>
                <th className="py-2 text-end font-medium">{t('cashPlan.in')}</th>
                <th className="py-2 text-end font-medium">{t('cashPlan.out')}</th>
                <th className="py-2 text-end font-medium">{t('cashPlan.stays')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {data.months.map((m) => {
                const open = openMonth === m.month
                const bills = billsOf(m.month)
                return (
                  <Fragment key={m.month}>
                    <tr>
                      <td className="py-2">
                        <button
                          type="button"
                          className="inline-flex items-center gap-1 font-medium"
                          aria-expanded={open}
                          onClick={() => setOpenMonth(open ? null : m.month)}
                        >
                          {monthOf(m.month, { month: 'short', year: '2-digit' })}
                          {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                        </button>
                      </td>
                      <td className="py-2 text-end tabular-nums text-emerald-700 dark:text-emerald-400">
                        {Number(m.typical_income) > 0 && '~'}{money(m.inflow)}
                        {m.partial && Number(m.done_inflow ?? 0) > 0 && (
                          <span className="block text-[11px] font-normal text-muted-foreground">{t('cashPlan.alreadyIn', { amount: money(m.done_inflow ?? '0') })}</span>
                        )}
                      </td>
                      <td className="py-2 text-end tabular-nums">
                        ~{money(m.outflow)}
                        {m.partial && Number(m.done_outflow ?? 0) > 0 && (
                          <span className="block text-[11px] text-muted-foreground">{t('cashPlan.alreadyOut', { amount: money(m.done_outflow ?? '0') })}</span>
                        )}
                      </td>
                      <td className={cn('py-2 text-end font-semibold tabular-nums', Number(m.balance) < 0 && 'text-rose-600 dark:text-rose-400')}>
                        {money(m.balance)}
                      </td>
                    </tr>
                    {open && (
                      <tr>
                        <td colSpan={4} className="bg-muted/40 px-3 py-3">
                          <div className="space-y-3 text-xs">
                            {(m.done_lines ?? []).length > 0 && (
                              <div data-testid="cash-plan-done">
                                <p className="font-medium">{t('cashPlan.soFar')}</p>
                                <ul className="mt-1 space-y-0.5 ps-3 text-muted-foreground">
                                  {(m.done_lines ?? []).map((line) => (
                                    <li key={`${line.direction}-${line.kind}-${line.name}`} className="flex justify-between">
                                      <span>
                                        {line.kind === 'bill'
                                          ? t('cashPlan.billPaid', { card: line.name ?? '' })
                                          : (line.name ?? t('cashPlan.uncategorized'))}
                                      </span>
                                      <span className={cn('tabular-nums', line.direction === 'inflow' && 'text-emerald-700 dark:text-emerald-400')}>
                                        {line.direction === 'inflow' ? '+' : '−'}{money(line.amount)}
                                      </span>
                                    </li>
                                  ))}
                                </ul>
                                <p className="mt-1 text-[11px] text-muted-foreground">{t('cashPlan.soFarHint')}</p>
                              </div>
                            )}
                            {bills.map((b) => (
                              <BillBreakdown key={`${b.account_id}-${b.due_date}`} bill={b} money={money} dayOf={dayOf} />
                            ))}
                            {(m.budget_lines ?? []).length > 0 && (
                              <div data-testid="cash-plan-budget">
                                <p className="font-medium">{t('cashPlan.fromBudget')}</p>
                                <ul className="mt-1 space-y-1 ps-3 text-muted-foreground">
                                  {(m.budget_lines ?? []).map((line) => (
                                    <li key={line.category_id}>
                                      <p className="flex justify-between">
                                        <span>
                                          {line.category_name}{' '}
                                          <span className="text-[11px]">
                                            ({line.direction === 'inflow' ? t('cashPlan.budgetIncome') : t('cashPlan.budgetSpending')})
                                          </span>
                                        </span>
                                        <span className="tabular-nums">{money(line.planned)}</span>
                                      </p>
                                      <p className="text-[11px]">
                                        {t('cashPlan.budgetLine', {
                                          dated: money(line.dated),
                                          actual: money(line.actual),
                                          remaining: money(line.remaining),
                                        })}
                                      </p>
                                    </li>
                                  ))}
                                </ul>
                              </div>
                            )}
                            {Number(m.typical_income) > 0 && (
                              <p className="flex justify-between text-muted-foreground">
                                <span>{t('cashPlan.typicalIncome')}</span>
                                <span className="tabular-nums">~{money(m.typical_income)}</span>
                              </p>
                            )}
                            <p className="flex justify-between text-muted-foreground">
                              <span>{t('cashPlan.typicalAccounts')}</span>
                              <span className="tabular-nums">~{money(m.typical_spending)}</span>
                            </p>
                            {Number(m.typical_spending) > 0 && (
                              <>
                                <CategoryLines lines={m.typical_lines} money={money} testId="cash-plan-typical-lines" />
                                <p className="ps-3 text-[11px] text-muted-foreground">{t('cashPlan.typicalHow')}</p>
                              </>
                            )}
                            {(data.one_off_categories ?? []).length > 0 && (
                              <p className="text-muted-foreground" data-testid="cash-plan-one-offs">
                                {t('cashPlan.oneOffs', {
                                  names: data.one_off_lines?.length
                                    ? data.one_off_lines
                                        .map((line) => `${line.category_name ?? t('cashPlan.uncategorized')} (${money(line.amount)})`)
                                        .join(', ')
                                    : data.one_off_categories?.join(', '),
                                })}
                              </p>
                            )}
                            {m.partial && <p className="text-muted-foreground">{t('cashPlan.partialMonth')}</p>}
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
          <p className="mt-3 text-xs text-muted-foreground">{t('cashPlan.monthlyHint')}</p>
        </div>
      )}
    </div>
  )
}

function Stat({ label, value, negative, testId }: { label: string; value: string; negative?: boolean; testId?: string }) {
  return (
    <div className="rounded-xl border border-border bg-card p-4" data-testid={testId}>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={cn('mt-1 text-2xl font-bold tabular-nums', negative && 'text-rose-600 dark:text-rose-400')}>{value}</p>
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

function BillBreakdown({
  bill,
  money,
  dayOf,
}: {
  bill: CashPlanBill
  money: (v: string) => string
  dayOf: (iso: string) => string
}) {
  const { t } = useTranslation()
  const parts: [string, string, CashPlanCategoryAmount[]?][] = [
    [t('cashPlan.billPosted'), bill.posted],
    [t('cashPlan.billInstallments'), bill.installments],
    [t('cashPlan.billSubscriptions'), bill.subscriptions],
    [t('cashPlan.billTypical'), bill.typical, bill.typical_lines],
    [t('cashPlan.billBudgeted'), bill.budgeted ?? '0', bill.budgeted_lines],
  ]
  return (
    <div data-testid="cash-plan-bill">
      <p className="flex justify-between font-medium">
        <span>{t('cashPlan.billOf', { card: bill.account_name, date: dayOf(bill.due_date) })}</span>
        <span className="tabular-nums">{bill.estimated ? '~' : ''}{money(bill.amount)}</span>
      </p>
      <ul className="mt-1 space-y-0.5 ps-3 text-muted-foreground">
        {parts
          .filter(([, value]) => Number(value) !== 0)
          .map(([label, value, lines]) => (
            <li key={label}>
              <p className="flex justify-between">
                <span>{label}</span>
                <span className="tabular-nums">{money(value)}</span>
              </p>
              <CategoryLines lines={lines} money={money} />
            </li>
          ))}
      </ul>
    </div>
  )
}

// What an estimated figure is made of, category by category.
function CategoryLines({
  lines,
  money,
  testId,
}: {
  lines?: CashPlanCategoryAmount[]
  money: (v: string) => string
  testId?: string
}) {
  const { t } = useTranslation()
  if (!lines?.length) return null
  return (
    <ul className="ps-3 text-[11px] text-muted-foreground" data-testid={testId}>
      {lines.map((line) => (
        <li key={line.category_id ?? 'none'} className="flex justify-between">
          <span>{line.category_name ?? t('cashPlan.uncategorized')}</span>
          <span className="tabular-nums">{money(line.amount)}</span>
        </li>
      ))}
    </ul>
  )
}

function Agenda({
  events,
  money,
  dayOf,
  className,
}: {
  events: CashPlanEvent[]
  money: (v: string) => string
  dayOf: (iso: string) => string
  className?: string
}) {
  const { t } = useTranslation()
  const done = events.filter((e) => e.done).length
  return (
    <div className={cn('rounded-xl border border-border bg-card', className)} data-testid="cash-plan-agenda">
      <div className="px-5 pt-4">
        <p className="text-sm font-medium">{t('cashPlan.agenda')}</p>
        <p className="text-xs text-muted-foreground">{t('cashPlan.agendaCount', { done, left: events.length - done })}</p>
      </div>
      {events.length === 0 ? (
        <p className="px-5 py-4 text-sm text-muted-foreground">{t('cashPlan.agendaEmpty')}</p>
      ) : (
        <ul className="mt-2 divide-y divide-border">
          {events.map((e, n) => (
            <li key={`${e.date}-${e.name}-${n}`} className={cn('flex items-center gap-3 px-5 py-2.5', e.done && 'opacity-60')}>
              <span className="w-12 shrink-0 text-xs text-muted-foreground">{dayOf(e.date)}</span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm">{e.name}</p>
                <p className="text-xs text-muted-foreground">
                  {t(`cashPlan.kind_${e.kind}`)}
                  {' · '}
                  {e.done ? t('cashPlan.done') : e.estimated ? t('cashPlan.estimated') : t('cashPlan.upcoming')}
                </p>
              </div>
              <span
                className={cn(
                  'shrink-0 text-sm font-semibold tabular-nums',
                  e.direction === 'inflow' && 'text-emerald-700 dark:text-emerald-400',
                )}
              >
                {e.direction === 'inflow' ? '+' : '−'}
                {e.estimated ? '~' : ''}
                {money(e.amount)}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="px-5 py-3 text-xs text-muted-foreground">{t('cashPlan.agendaHint')}</p>
    </div>
  )
}
