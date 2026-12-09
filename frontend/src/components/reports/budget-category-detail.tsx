import { useContext, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { recurring as recurringApi, transactions as transactionsApi } from '@/lib/api'
import { cn, upperFirst } from '@/lib/utils'
import type { BudgetDetailExpected, BudgetReportCategoryDetail } from '@/types'

type Money = (v: string | number | null | undefined) => string
type Sort = 'date' | 'amount'

/** Guesses the person said were wrong, kept in this browser: a guess is a
 *  reading aid, so turning one down does not need to reach the server. */
const DISMISSED_KEY = 'budget-report-dismissed-guesses'
const guessKey = (e: BudgetDetailExpected) => `${e.recurring_id}:${e.date}:${e.guess?.transaction_id ?? ''}`
function loadDismissed(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(DISMISSED_KEY) ?? '[]') as string[])
  } catch {
    return new Set()
  }
}
function saveDismissed(keys: Set<string>) {
  try {
    localStorage.setItem(DISMISSED_KEY, JSON.stringify([...keys].slice(-500)))
  } catch {
    // Private mode or full storage: the guess comes back next time.
  }
}

const asDate = (iso: string) => new Date(iso.slice(0, 10) + 'T00:00:00')

/** Shift a `YYYY-MM-01` month by `n` months. */
function shiftMonth(month: string, n: number): string {
  const [y, m] = month.split('-').map(Number)
  const d = new Date(y, m - 1 + n, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`
}

/** Last day of the `YYYY-MM-01` month, as `YYYY-MM-DD`. */
function monthEnd(month: string): string {
  const [y, m] = month.split('-').map(Number)
  const d = new Date(y, m, 0)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** One category of the budget report opened (ADR 0081): the budget and where
 *  it came from, the recurring transactions it expected and whether they
 *  came, the transactions that make up what was done, and the months before,
 *  so the gap between budget and actual can be traced to its rows. */
export function BudgetCategoryDetailDialog({
  categoryId,
  month,
  money,
  dateLocale,
  onClose,
}: {
  categoryId: string | null
  month: string
  money: Money
  dateLocale: string
  onClose: () => void
}) {
  const { t } = useTranslation()
  // The month shown can move from the one opened: the arrows, or a past month clicked.
  const [shown, setShown] = useState(month)
  const { data, isLoading, isError } = useQuery({
    queryKey: ['budget-report', 'category', categoryId, shown],
    queryFn: () => recurringApi.budgetReportCategory(categoryId as string, shown),
    enabled: !!categoryId,
    placeholderData: (previous) => previous,
  })
  const monthLabel = upperFirst(asDate(shown).toLocaleDateString(dateLocale, { month: 'long', year: 'numeric' }))

  return (
    <Dialog open={!!categoryId} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl" data-testid="budget-category-detail">
        <DialogHeader>
          <DialogTitle>{data?.category_name ?? t('budgetReport.detail.loading')}</DialogTitle>
          <DialogDescription data-testid="budget-detail-month">
            {monthLabel}
            {data && data.month === shown && <> · {budgetOrigin(data, dateLocale, t)}</>}
          </DialogDescription>
        </DialogHeader>
        {isLoading ? (
          <div className="h-48 animate-pulse rounded-lg bg-muted" />
        ) : isError || !data ? (
          <p className="py-6 text-center text-sm text-muted-foreground">{t('reports.loadError')}</p>
        ) : (
          <Detail data={data} money={money} dateLocale={dateLocale} onOpenMonth={setShown} onShift={(n) => setShown(shiftMonth(shown, n))} />
        )}
      </DialogContent>
    </Dialog>
  )
}

/** The month under way at its pace (ADR 0084): where the category closes,
 *  how that was reckoned, and what can still be spent a day. */
function PaceSummary({ data, money }: { data: BudgetReportCategoryDetail; money: Money }) {
  const { t } = useTranslation()
  const projected = Number(data.projected)
  const planned = data.planned === null ? null : Number(data.planned)
  const diff = planned === null ? null : projected - planned
  const allowance = data.daily_allowance == null ? null : Number(data.daily_allowance)
  const days = data.days_left ?? 0
  const kind = data.projection_kind
  if (kind === 'none') return null
  return (
    <section
      className={cn(
        'rounded-lg border p-3',
        diff !== null && diff > 0 ? 'border-rose-200 bg-rose-50 dark:border-rose-900 dark:bg-rose-950/40' : 'border-border',
      )}
      data-testid="budget-detail-pace"
    >
      <p className="font-semibold">
        {t(kind === 'pace' ? 'budgetReport.detail.paceCloses' : 'budgetReport.detail.scheduledCloses', {
          amount: `${kind === 'pace' ? '~' : ''}${money(projected)}`,
        })}
        {diff !== null && diff > 0 && (
          <span className="text-rose-600 dark:text-rose-400"> ({t('budgetReport.closesOver', { amount: money(diff) })})</span>
        )}
      </p>
      <p className="mt-0.5 text-xs text-muted-foreground">
        {kind === 'pace'
          ? t(Number(data.scheduled ?? 0) > 0 ? 'budgetReport.detail.paceHow' : 'budgetReport.detail.paceHowNoScheduled', {
              actual: money(data.actual),
              daily: money(data.daily_typical),
              days,
              scheduled: money(data.scheduled ?? 0),
            })
          : t('budgetReport.detail.scheduledHow', { actual: money(data.actual), scheduled: money(data.scheduled ?? 0) })}
      </p>
      {kind === 'pace' && allowance !== null && planned !== null && days > 0 && (
        <p className={cn('mt-1.5 font-medium', allowance === 0 && 'text-rose-600 dark:text-rose-400')}>
          {allowance > 0
            ? t('budgetReport.detail.allowance', { amount: money(allowance), days })
            : t('budgetReport.detail.noRoom', { days })}
        </p>
      )}
    </section>
  )
}

function budgetOrigin(data: BudgetReportCategoryDetail, dateLocale: string, t: (key: string, opts?: Record<string, unknown>) => string): string {
  if (data.budget_kind === 'month') return t('budgetReport.detail.budgetMonth')
  if (data.budget_kind === 'recurring' && data.budget_since) {
    return t('budgetReport.detail.budgetRecurring', {
      since: asDate(data.budget_since).toLocaleDateString(dateLocale, { month: 'short', year: 'numeric' }),
    })
  }
  return t('budgetReport.detail.noBudget')
}

function Detail({
  data,
  money,
  dateLocale,
  onOpenMonth,
  onShift,
}: {
  data: BudgetReportCategoryDetail
  money: Money
  dateLocale: string
  onOpenMonth: (month: string) => void
  onShift: (n: number) => void
}) {
  const { t } = useTranslation()
  const [sort, setSort] = useState<Sort>('date')
  const [showDone, setShowDone] = useState(false)
  const day = (iso: string) => asDate(iso).toLocaleDateString(dateLocale, { day: '2-digit', month: 'short' })
  const income = data.direction === 'inflow'
  const arrow = 'w-8 shrink-0 rounded-lg border border-border text-lg text-muted-foreground hover:bg-muted/50 hover:text-foreground'

  const workspace = useContext(WorkspaceContext)
  const canLink = (workspace?.canWrite ?? false) && (workspace?.hasModule('recurring') ?? false)
  const queryClient = useQueryClient()
  const [dismissed, setDismissed] = useState<Set<string>>(loadDismissed)
  const toggleDismissed = (e: BudgetDetailExpected, on: boolean) => {
    const next = new Set(dismissed)
    if (on) next.add(guessKey(e))
    else next.delete(guessKey(e))
    saveDismissed(next)
    setDismissed(next)
  }
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['budget-report'] })
  const link = useMutation({
    mutationFn: (e: BudgetDetailExpected) => recurringApi.linkTransaction(e.recurring_id, e.guess!.transaction_id, e.date),
    onSuccess: () => {
      toast.success(t('budgetReport.detail.linked'))
      refresh()
    },
    onError: () => toast.error(t('budgetReport.detail.linkError')),
  })
  const unlink = useMutation({
    mutationFn: (ids: string[]) => Promise.all(ids.map((id) => transactionsApi.unlinkRecurring(id))),
    onSuccess: () => {
      toast.success(t('budgetReport.detail.unlinked'))
      refresh()
    },
    onError: () => toast.error(t('budgetReport.detail.linkError')),
  })

  // A dismissed guess leaves the occurrence as if no guess was made.
  const expected = useMemo(
    () =>
      data.expected.map((e): BudgetDetailExpected & { dismissedGuess: boolean } => {
        if (e.guess && dismissed.has(guessKey(e))) {
          return { ...e, status: e.date < data.today ? 'late' : 'upcoming', dismissedGuess: true }
        }
        return { ...e, dismissedGuess: false }
      }),
    [data.expected, data.today, dismissed],
  )
  const linked = useMemo(() => new Set(expected.flatMap((e) => e.transaction_ids)), [expected])
  // What still asks for something stays in view; what came in folds away.
  const open = expected.filter((e) => e.status !== 'done')
  const done = expected.filter((e) => e.status === 'done')
  const probableOf = useMemo(
    () => new Map(expected.filter((e) => e.status === 'probable' && e.guess).map((e) => [e.guess!.transaction_id, e.description])),
    [expected],
  )
  const byId = useMemo(() => new Map(data.transactions.map((tx) => [tx.id, tx])), [data.transactions])
  // With recurring ones expected, what was not expected comes first: it is
  // what explains the gap. Then the guessed, then the linked.
  const transactions = useMemo(() => {
    const rank = (id: string) => (data.expected.length === 0 ? 0 : linked.has(id) ? 2 : probableOf.has(id) ? 1 : 0)
    return [...data.transactions].sort(
      (a, b) =>
        rank(a.id) - rank(b.id) ||
        (sort === 'amount' ? Number(b.amount) - Number(a.amount) : a.date.localeCompare(b.date)),
    )
  }, [data.transactions, data.expected.length, linked, probableOf, sort])

  const expectedTotal = expected.reduce((sum, e) => sum + Number(e.amount), 0)
  const expectedDone = data.transactions.filter((tx) => linked.has(tx.id)).reduce((sum, tx) => sum + Number(tx.amount), 0)
  const probableTotal = data.transactions.filter((tx) => probableOf.has(tx.id)).reduce((sum, tx) => sum + Number(tx.amount), 0)
  const pending = expected.filter((e) => e.status !== 'done' && e.status !== 'probable')
  const pendingTotal = pending.reduce((sum, e) => sum + Number(e.amount), 0)
  const others = data.transactions.filter((tx) => !linked.has(tx.id) && !probableOf.has(tx.id))
  const othersTotal = others.reduce((sum, tx) => sum + Number(tx.amount), 0)

  const planned = data.planned === null ? null : Number(data.planned)
  const cardPlanned = Number(data.card_planned)
  const showCard = !income && (cardPlanned > 0 || Number(data.actual_card) !== 0)
  const pastActual = data.history.filter((h) => Number(h.actual) !== 0)
  const average = pastActual.length ? pastActual.reduce((s, h) => s + Number(h.actual), 0) / pastActual.length : null

  const rows: { label: string; planned: number | null; actual: number }[] = showCard
    ? [
        { label: t('budgetReport.detail.accounts'), planned: planned === null ? null : planned - cardPlanned, actual: Number(data.actual_accounts) },
        { label: t('budgetReport.detail.card'), planned: planned === null ? null : cardPlanned, actual: Number(data.actual_card) },
        { label: t('budgetReport.detail.total'), planned, actual: Number(data.actual) },
      ]
    : [{ label: t('budgetReport.detail.total'), planned, actual: Number(data.actual) }]

  const to = data.partial ? data.today : monthEnd(data.month)
  const statementLink = `/transactions?category_id=${data.category_id}&from=${data.month}&to=${to}`

  return (
    <div className="space-y-5 text-sm">
      <section>
        <table className="w-full" data-testid="budget-detail-compare">
          <thead>
            <tr className="text-[11px] uppercase tracking-wide text-muted-foreground">
              <th className="pb-1 text-start font-normal">
                <span className="sr-only">{t('budgetReport.detail.source')}</span>
              </th>
              <th className="pb-1 text-end font-normal">{t('budgetReport.colPlanned')}</th>
              <th className="pb-1 text-end font-normal">
                {data.partial ? t('budgetReport.actualUntil', { date: day(data.today) }) : t('budgetReport.colActual')}
              </th>
              <th className="pb-1 text-end font-normal">{t('budgetReport.detail.difference')}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-dashed divide-border">
            {rows.map((row, i) => {
              const diff = row.planned === null ? null : row.actual - row.planned
              const bad = diff !== null && (income ? diff < 0 : diff > 0)
              return (
                <tr key={row.label} className={cn(i === rows.length - 1 && 'font-semibold')}>
                  <td className="py-1.5">{row.label}</td>
                  <td className="py-1.5 text-end tabular-nums">{row.planned === null ? '—' : money(row.planned)}</td>
                  <td className="py-1.5 text-end tabular-nums">{money(row.actual)}</td>
                  <td className={cn('py-1.5 text-end tabular-nums', bad ? 'text-rose-600 dark:text-rose-400' : 'text-muted-foreground')}>
                    {diff === null ? '—' : `${diff > 0 ? '+' : ''}${money(diff)}`}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </section>

      {data.partial && !income && data.projected != null && data.projection_kind && data.days_left != null && (
        <PaceSummary data={data} money={money} />
      )}

      <section className="rounded-lg bg-muted/50 p-3" data-testid="budget-detail-breakdown">
        <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t('budgetReport.detail.whereFrom')}</h3>
        <ul className="space-y-1">
          {data.expected.length > 0 && (
            <>
              <Fact label={t('budgetReport.detail.expectedTotal', { count: data.expected.length })} value={money(expectedTotal)} />
              <Fact label={t('budgetReport.detail.expectedDone')} value={money(expectedDone)} />
              {probableOf.size > 0 && <Fact label={t('budgetReport.detail.probableTotal')} value={money(probableTotal)} />}
              {pending.length > 0 && (
                <Fact label={t('budgetReport.detail.expectedPending', { count: pending.length })} value={money(pendingTotal)} />
              )}
            </>
          )}
          <Fact
            label={
              data.expected.length > 0
                ? t('budgetReport.detail.othersTotal', { count: others.length })
                : t('budgetReport.detail.transactionsTotal', { count: others.length })
            }
            value={money(othersTotal)}
          />
          {planned !== null && data.expected.length > 0 && planned - expectedTotal > 0 && (
            <Fact label={t('budgetReport.detail.plannedBeyond')} value={money(planned - expectedTotal)} />
          )}
          {average !== null && (
            <Fact label={t('budgetReport.detail.average', { count: pastActual.length, total: data.history.length })} value={money(average)} />
          )}
        </ul>
      </section>

      {data.expected.length > 0 && (
        <section>
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t('budgetReport.detail.expected')}</h3>
          <ul className="divide-y divide-dashed divide-border" data-testid="budget-detail-expected">
            {open.map((e) => (
              <ExpectedRow
                key={`${e.recurring_id}-${e.date}`}
                item={e}
                money={money}
                day={day}
                paid={e.transaction_ids.flatMap((id) => byId.get(id) ?? [])}
                canLink={canLink}
                busy={link.isPending || unlink.isPending}
                onConfirm={() => link.mutate(e)}
                onDismiss={() => toggleDismissed(e, true)}
                onRestore={() => toggleDismissed(e, false)}
                onUnlink={() => unlink.mutate(e.transaction_ids)}
              />
            ))}
          </ul>
          {done.length > 0 && (
            <div className={cn(open.length > 0 && 'mt-1 border-t border-dashed border-border pt-1.5')}>
              <button
                type="button"
                aria-expanded={showDone}
                onClick={() => setShowDone(!showDone)}
                className="flex w-full items-center gap-2 rounded-md py-1 text-start text-emerald-700 hover:bg-muted/50 dark:text-emerald-400"
              >
                <span aria-hidden="true">{showDone ? '▾' : '▸'}</span>
                <span className="font-medium">{t('budgetReport.detail.doneTitle', { count: done.length })}</span>
                <span className="ms-auto tabular-nums">{money(expectedDone)}</span>
              </button>
              {showDone && (
                <ul className="divide-y divide-dashed divide-border" data-testid="budget-detail-done">
                  {done.map((e) => (
                    <ExpectedRow
                      key={`${e.recurring_id}-${e.date}`}
                      item={e}
                      money={money}
                      day={day}
                      paid={e.transaction_ids.flatMap((id) => byId.get(id) ?? [])}
                      canLink={canLink}
                      busy={link.isPending || unlink.isPending}
                      onConfirm={() => link.mutate(e)}
                      onDismiss={() => toggleDismissed(e, true)}
                      onRestore={() => toggleDismissed(e, false)}
                      onUnlink={() => unlink.mutate(e.transaction_ids)}
                    />
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>
      )}

      <section>
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            {t('budgetReport.detail.transactions', { count: data.transactions.length })}
          </h3>
          {data.transactions.length > 1 && (
            <div className="inline-flex rounded-md bg-muted p-0.5 text-[11px]">
              {(['date', 'amount'] as const).map((s) => (
                <button
                  key={s}
                  type="button"
                  aria-pressed={sort === s}
                  onClick={() => setSort(s)}
                  className={cn('rounded px-2 py-0.5', sort === s ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground')}
                >
                  {s === 'date' ? t('budgetReport.detail.byDate') : t('budgetReport.detail.byAmount')}
                </button>
              ))}
            </div>
          )}
        </div>
        {transactions.length === 0 ? (
          <p className="py-3 text-muted-foreground">{t('budgetReport.detail.noTransactions')}</p>
        ) : (
          <ul className="divide-y divide-dashed divide-border" data-testid="budget-detail-transactions">
            {transactions.map((tx) => (
              <li key={tx.id} className="grid grid-cols-[3.5rem_1fr_auto] items-start gap-2 py-1.5">
                <span className="tabular-nums text-muted-foreground">{day(tx.date)}</span>
                <div className="min-w-0">
                  <p className="truncate">{tx.description}</p>
                  <p className="text-[11px] text-muted-foreground">
                    {tx.account_name}
                    {tx.on_card && ` · ${t('budgetReport.detail.cardTag')}`}
                    {tx.bill_date &&
                      ` · ${t('budgetReport.detail.billOf', { month: asDate(tx.bill_date).toLocaleDateString(dateLocale, { month: 'short', year: '2-digit' }) })}`}
                    {tx.reporting_date &&
                      ` · ${t('budgetReport.detail.reportingDate', { date: asDate(tx.reporting_date).toLocaleDateString(dateLocale, { day: '2-digit', month: 'short' }) })}`}
                    {tx.total_installments && tx.installment_number
                      ? ` · ${t('budgetReport.detail.installment', { n: tx.installment_number, total: tx.total_installments })}`
                      : ''}
                    {data.expected.length > 0 &&
                      ` · ${
                        linked.has(tx.id)
                          ? t('budgetReport.detail.fromRecurring')
                          : probableOf.has(tx.id)
                            ? t('budgetReport.detail.probableOf', { name: probableOf.get(tx.id) })
                            : t('budgetReport.detail.notExpected')
                      }`}
                    {tx.original_currency !== data.currency && ` · ${tx.original_amount} ${tx.original_currency}`}
                  </p>
                </div>
                <span className={cn('text-end tabular-nums', Number(tx.amount) < 0 && 'text-emerald-600 dark:text-emerald-400')}>
                  {money(tx.amount)}
                </span>
              </li>
            ))}
          </ul>
        )}
        <Link to={statementLink} className="mt-2 inline-block text-xs text-primary hover:underline">
          {t('budgetReport.detail.openStatement')}
        </Link>
      </section>

      {data.history.length > 0 && (
        <section>
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t('budgetReport.detail.history')}</h3>
          <p className="mb-1.5 text-[11px] text-muted-foreground">{t('budgetReport.detail.historyHint')}</p>
          <div className="flex items-stretch gap-2">
            <button type="button" className={arrow} aria-label={t('budgets.previousMonth')} onClick={() => onShift(-1)}>
              ‹
            </button>
            <ul className="grid min-w-0 flex-1 grid-cols-3 gap-2 sm:grid-cols-6" data-testid="budget-detail-history">
            {data.history.map((h) => {
              const over = h.planned !== null && !income && Number(h.actual) > Number(h.planned)
              return (
                <li key={h.month}>
                  <button
                    type="button"
                    onClick={() => onOpenMonth(h.month)}
                    className="w-full rounded-lg border border-border px-2 py-1.5 text-center hover:bg-muted/50"
                  >
                    <span className="block text-[11px] text-muted-foreground">
                      {upperFirst(asDate(h.month).toLocaleDateString(dateLocale, { month: 'short', year: '2-digit' }))}
                    </span>
                    <span className={cn('block tabular-nums', over && 'text-rose-600 dark:text-rose-400')}>{money(h.actual)}</span>
                    <span className="block text-[10px] text-muted-foreground">
                      {h.planned === null ? t('budgetReport.noBudget') : t('budgetReport.of', { amount: money(h.planned) })}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
            <button type="button" className={arrow} aria-label={t('budgets.nextMonth')} onClick={() => onShift(1)}>
              ›
            </button>
          </div>
        </section>
      )}
    </div>
  )
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <li className="flex items-baseline justify-between gap-3">
      <span className="text-muted-foreground">{label}</span>
      <span className="tabular-nums">{value}</span>
    </li>
  )
}

function ExpectedRow({
  item,
  money,
  day,
  paid,
  canLink,
  busy,
  onConfirm,
  onDismiss,
  onRestore,
  onUnlink,
}: {
  item: BudgetDetailExpected & { dismissedGuess: boolean }
  money: Money
  day: (iso: string) => string
  paid: { amount: string; date: string }[]
  canLink: boolean
  busy: boolean
  onConfirm: () => void
  onDismiss: () => void
  onRestore: () => void
  onUnlink: () => void
}) {
  const { t } = useTranslation()
  const guess = item.guess
  const paidTotal =
    item.status === 'done' ? paid.reduce((sum, tx) => sum + Number(tx.amount), 0) : item.status === 'probable' && guess ? Number(guess.amount) : 0
  const status =
    item.status === 'done'
      ? t('budgetReport.detail.statusDone', { date: day(paid[0]?.date ?? item.date) })
      : item.status === 'probable' && guess
        ? t('budgetReport.detail.statusProbable', { date: day(guess.date) })
        : item.status === 'scheduled' && guess
          ? t('budgetReport.detail.statusScheduled', { account: guess.account_name, amount: money(guess.amount) })
          : item.status === 'late'
            ? t('budgetReport.detail.statusLate')
            : t('budgetReport.detail.statusUpcoming')
  const gap = paidTotal ? paidTotal - Number(item.amount) : 0
  const button = 'rounded-md px-2.5 py-1 text-[11px] font-medium disabled:opacity-50'
  return (
    <li className="grid grid-cols-[3.5rem_1fr_auto] items-start gap-2 py-1.5" data-status={item.status}>
      <span className="tabular-nums text-muted-foreground">{day(item.date)}</span>
      <div className="min-w-0">
        <p className="truncate">{item.description}</p>
        <p className="text-[11px]">
          <span
            className={cn(
              item.status === 'done' && 'text-emerald-600 dark:text-emerald-400',
              item.status === 'probable' && 'font-medium text-violet-700 dark:text-violet-300',
              item.status === 'scheduled' && 'text-sky-700 dark:text-sky-300',
              item.status === 'late' && 'text-amber-600 dark:text-amber-400',
              item.status === 'upcoming' && 'text-muted-foreground',
            )}
          >
            {status}
          </span>
          {item.on_card && <span className="text-muted-foreground"> · {t('budgetReport.detail.cardTag')}</span>}
          {Math.abs(gap) >= 0.01 && (
            <span className="text-muted-foreground"> · {t('budgetReport.detail.paidDifferent', { amount: money(paidTotal) })}</span>
          )}
          {item.status === 'probable' && guess && (
            <span className="block truncate text-muted-foreground">{guess.description}</span>
          )}
          {item.dismissedGuess && <span className="text-muted-foreground"> · {t('budgetReport.detail.guessDismissed')}</span>}
        </p>
        {canLink && item.status === 'probable' && (
          <div className="mt-1 flex flex-wrap gap-1.5">
            <button type="button" disabled={busy} onClick={onConfirm} className={cn(button, 'bg-primary text-primary-foreground hover:bg-primary/90')}>
              {t('budgetReport.detail.confirm')}
            </button>
            <button type="button" disabled={busy} onClick={onDismiss} className={cn(button, 'border border-border hover:bg-muted')}>
              {t('budgetReport.detail.dismiss')}
            </button>
          </div>
        )}
        {item.dismissedGuess && (
          <button type="button" onClick={onRestore} className={cn(button, 'mt-1 border border-border hover:bg-muted')}>
            {t('budgetReport.detail.restoreGuess')}
          </button>
        )}
        {canLink && item.status === 'done' && item.transaction_ids.length > 0 && (
          <button
            type="button"
            disabled={busy}
            onClick={onUnlink}
            className="text-[11px] text-muted-foreground underline underline-offset-2 hover:text-foreground disabled:opacity-50"
          >
            {t('budgetReport.detail.unlink')}
          </button>
        )}
      </div>
      <span className="text-end tabular-nums">{money(item.amount)}</span>
    </li>
  )
}
