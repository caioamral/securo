import { useState } from 'react'
import { type Scope } from '@/components/reports/scope-select'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ArrowRightToLine, ChevronLeft, ChevronRight, Layers, Repeat, ShoppingBag, Undo2 } from 'lucide-react'
import { toast } from 'sonner'

import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useWorkspace } from '@/contexts/workspace-context'
import { categories as categoriesApi, recurring as recurringApi } from '@/lib/api'
import { todayInTimezone } from '@/lib/date-utils'
import { formatCurrency } from '@/lib/format'
import { invalidateFinancialQueries } from '@/lib/invalidate-queries'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Hint } from '@/components/ui/tooltip'
import type { CardBillKinds, CardBillLine, CardBillLineKind, CardBillStatus, CardBillSummary } from '@/types'
import { OrderToggle, type Order } from '@/components/order-toggle'
import { cn } from '@/lib/utils'
import { LoadingRegion, SkeletonRows } from '@/components/loading-skeleton'
import { Skeleton } from '@/components/ui/skeleton'

const asDate = (iso: string) => new Date(iso.slice(0, 10) + 'T00:00:00')
const daysBetween = (fromIso: string, toIso: string) =>
  Math.round((asDate(toIso).getTime() - asDate(fromIso).getTime()) / 86_400_000)

type KindKey = keyof Omit<CardBillKinds, 'total'>

const KINDS: KindKey[] = [
  'installments_charged',
  'installments_upcoming',
  'subscriptions_charged',
  'subscriptions_upcoming',
  'one_off',
  'credits',
]
const LINE_KINDS: CardBillLineKind[] = ['installment', 'subscription', 'one_off', 'credit']

/** One colour per family (installments, subscriptions, one-off, credits); a
 *  charge still to come is the same colour, hatched. */
const KIND_COLOR: Record<KindKey, string> = {
  installments_charged: 'var(--chart-1)',
  installments_upcoming: 'var(--chart-1)',
  subscriptions_charged: 'var(--chart-5)',
  subscriptions_upcoming: 'var(--chart-5)',
  one_off: 'var(--chart-2)',
  credits: 'var(--chart-3)',
}
const LINE_ICON = { installment: Layers, subscription: Repeat, one_off: ShoppingBag, credit: Undo2 } as const
const LINE_COLOR: Record<CardBillLineKind, string> = {
  installment: 'var(--chart-1)',
  subscription: 'var(--chart-5)',
  one_off: 'var(--chart-2)',
  credit: 'var(--chart-3)',
}

const hatched = (color: string) => ({
  backgroundColor: `color-mix(in srgb, ${color} 30%, transparent)`,
  backgroundImage: `repeating-linear-gradient(135deg, ${color} 0 2px, transparent 2px 6px)`,
})
const swatch = (kind: KindKey): React.CSSProperties =>
  kind.endsWith('_upcoming') ? hatched(KIND_COLOR[kind]) : { backgroundColor: KIND_COLOR[kind] }

const STATUS_STYLE: Record<CardBillStatus, string> = {
  closed: 'bg-muted text-muted-foreground',
  open: 'bg-primary/10 text-primary',
  future: 'border border-border text-muted-foreground',
}

const WINDOW = 7

const byDueDate = (a: CardBillSummary, b: CardBillSummary) => a.due_date.localeCompare(b.due_date)

/** The bill a card is about right now: the one still taking purchases, else
 *  the next to come, else the last that closed. */
function currentBillOf(bills: CardBillSummary[]): CardBillSummary | undefined {
  const sorted = [...bills].sort(byDueDate)
  return sorted.find((b) => b.status === 'open') ?? sorted.find((b) => b.status === 'future') ?? sorted[sorted.length - 1]
}

/** Each credit card bill opened: installments and subscriptions charged and
 *  still to come, one-off purchases and refunds, by category, card by card. */
export function CardBillsOverview({ scope = 'all' }: { scope?: Scope } = {}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { current } = useWorkspace()
  const [accountId, setAccountId] = useState<string | undefined>()
  const [dueDate, setDueDate] = useState<string | undefined>()
  const [lineOrder, setLineOrder] = useState<Order>('default')
  const [lineFilter, setLineFilter] = useState<'all' | CardBillLineKind>('all')

  const { data, isPending } = useQuery({
    queryKey: ['card-bills', current?.id, accountId, dueDate, scope],
    queryFn: () => recurringApi.cardBills(accountId, dueDate, scope),
    placeholderData: keepPreviousData,
  })
  const { data: categories = [] } = useQuery({ queryKey: ['categories'], queryFn: categoriesApi.list })

  if (!data) return isPending ? <CardBillsSkeleton /> : null
  const currency = data.currency
  const money = (v: string | number) => mask(formatCurrency(Number(v), currency, locale))
  const day = (iso: string) => asDate(iso).toLocaleDateString(dateLocale, { day: '2-digit', month: 'short' })
  const fullDay = (iso: string) =>
    asDate(iso).toLocaleDateString(dateLocale, { day: '2-digit', month: 'short', year: 'numeric' })
  const monthOf = (iso: string) => asDate(iso).toLocaleDateString(dateLocale, { month: 'short' }).replace('.', '')
  const categoryName = (id: string | null) =>
    categories.find((c) => c.id === id)?.name ?? t('recurringOverview.noCategory')

  if (data.cards.length === 0) {
    return (
      <div className="rounded-xl border border-border bg-card p-5 text-sm text-muted-foreground">
        {t('cardBills.noCards')}
      </div>
    )
  }

  const today = todayInTimezone(current?.timezone)
  const card = data.cards.find((c) => c.account_id === data.account_id) ?? data.cards[0]
  const bill = data.bill
  const sortedBills = [...card.bills].sort(byDueDate)
  const selectedIndex = bill ? sortedBills.findIndex((b) => b.due_date === bill.due_date) : -1
  const previousBill = selectedIndex > 0 ? sortedBills[selectedIndex - 1] : undefined
  const nextBill = selectedIndex >= 0 ? sortedBills[selectedIndex + 1] : undefined
  const goToBill = (b: CardBillSummary | undefined) => {
    if (!b) return
    setAccountId(card.account_id)
    setDueDate(b.due_date)
  }

  // The seven bills around the one on screen, so the strip stays short however
  // long the history is.
  const windowStart = Math.max(0, Math.min(selectedIndex - Math.floor(WINDOW / 2), sortedBills.length - WINDOW))
  const windowBills = sortedBills.slice(windowStart, windowStart + WINDOW)
  const windowMax = Math.max(1, ...windowBills.map((b) => Math.max(0, Number(b.projected_total))))

  const shownKinds = bill ? KINDS.filter((k) => Number(bill.totals[k]) !== 0) : []
  const barKinds = shownKinds.filter((k) => Number(bill?.totals[k]) > 0)
  const barTotal = barKinds.reduce((s, k) => s + Number(bill?.totals[k]), 0)

  const projected = bill ? Number(bill.projected_total) : 0
  const previousTotal = previousBill ? Number(previousBill.projected_total) : 0
  const deltaPct = previousBill && previousTotal > 0 ? ((projected - previousTotal) / previousTotal) * 100 : null
  const daysLeft = bill && bill.status !== 'closed' ? daysBetween(today, bill.due_date) : null

  const lineCounts = bill
    ? LINE_KINDS.map((k) => ({ kind: k, count: bill.lines.filter((l) => l.kind === k).length })).filter((k) => k.count > 0)
    : []
  const activeFilter = lineFilter !== 'all' && lineCounts.some((k) => k.kind === lineFilter) ? lineFilter : 'all'
  const visibleLines = bill ? bill.lines.filter((l) => activeFilter === 'all' || l.kind === activeFilter) : []
  const lineGroups = (['charged', 'upcoming'] as const)
    .map((status) => {
      const lines = visibleLines.filter((l) => l.status === status)
      if (lineOrder === 'date') lines.sort((a, b) => a.date.localeCompare(b.date))
      if (lineOrder === 'value') lines.sort((a, b) => Number(b.amount) - Number(a.amount))
      return { status, lines, total: lines.reduce((s, l) => s + Number(l.amount), 0) }
    })
    .filter((g) => g.lines.length > 0)

  const categoryRows = bill
    ? [...bill.categories].sort((a, b) => Number(b.total) - Number(a.total)).filter((c) => Number(c.total) !== 0)
    : []
  const categoryMax = Math.max(1, ...categoryRows.map((c) => Number(c.total)))
  const bankGap = bill?.bank_total != null ? Number(bill.bank_total) - Number(bill.charged_total) : null

  return (
    <div className="space-y-4">
      {data.unconverted_currencies.length > 0 && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-2 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
          {t('cardBills.unconverted', { currencies: data.unconverted_currencies.join(', ') })}
        </p>
      )}

      <div role="group" aria-label={t('cardBills.cards')} className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {data.cards.map((c) => {
          const cardBill = currentBillOf(c.bills)
          const selected = c.account_id === card.account_id
          const left = cardBill && cardBill.status !== 'closed' ? daysBetween(today, cardBill.due_date) : null
          return (
            <button
              key={c.account_id}
              type="button"
              aria-pressed={selected}
              onClick={() => {
                setAccountId(c.account_id)
                setDueDate(undefined)
              }}
              className={cn(
                'rounded-xl border bg-card p-4 text-start transition-colors',
                selected ? 'border-primary ring-4 ring-primary/10' : 'border-border hover:border-primary/40',
              )}
            >
              <span className="block truncate text-sm font-semibold">{c.name}</span>
              {cardBill ? (
                <>
                  <span className="mt-2 block text-xl font-bold tabular-nums">{money(cardBill.projected_total)}</span>
                  <span
                    className={cn(
                      'mt-0.5 block text-xs font-medium',
                      left != null && left >= 0 && left <= 3 ? 'text-rose-600 dark:text-rose-400' : 'text-muted-foreground',
                    )}
                  >
                    {t('cardBills.tileDue', { date: day(cardBill.due_date) })}
                    {left != null && left >= 0 && ` · ${left === 0 ? t('cardBills.dueToday') : t('cardBills.dueInDays', { days: left })}`}
                  </span>
                </>
              ) : null}
            </button>
          )
        })}
      </div>

      {card.assumed_cycle && (
        <p className="text-xs text-muted-foreground">{t('cardBills.assumedCycle')}</p>
      )}

      {sortedBills.length > 0 && (
        <div className="rounded-xl border border-border bg-card p-4">
          <div className="mb-2 flex items-center justify-between gap-3">
            <h2 className="truncate text-sm font-semibold">{t('cardBills.timelineTitle', { card: card.name })}</h2>
            <div className="flex gap-1.5">
              <button
                type="button"
                aria-label={t('cardBills.previousBill')}
                disabled={!previousBill}
                onClick={() => goToBill(previousBill)}
                className="flex h-8 w-8 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40 disabled:hover:bg-transparent"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <button
                type="button"
                aria-label={t('cardBills.nextBill')}
                disabled={!nextBill}
                onClick={() => goToBill(nextBill)}
                className="flex h-8 w-8 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40 disabled:hover:bg-transparent"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          </div>
          <div className="flex gap-1.5 overflow-x-auto pb-1" role="group" aria-label={t('cardBills.bill')}>
            {windowBills.map((b) => {
              const active = b.due_date === bill?.due_date
              const height = Math.max(6, (Math.max(0, Number(b.projected_total)) / windowMax) * 100)
              return (
                <button
                  key={b.due_date}
                  type="button"
                  aria-pressed={active}
                  aria-label={t('cardBills.billOption', {
                    date: fullDay(b.due_date),
                    status: t(`cardBills.status_${b.status}`),
                    amount: money(b.projected_total),
                  })}
                  onClick={() => goToBill(b)}
                  className={cn(
                    'group flex min-w-[64px] flex-1 flex-col items-center gap-1 rounded-lg px-1 py-2 transition-colors',
                    active ? 'bg-primary/10' : 'hover:bg-muted',
                  )}
                >
                  <span className="flex h-16 w-full items-end justify-center" aria-hidden="true">
                    <span
                      className={cn(
                        'w-6 rounded-md transition-colors',
                        b.status === 'future' ? '' : active ? 'bg-primary' : 'bg-primary/30 group-hover:bg-primary/50',
                      )}
                      style={{ height: `${height}%`, ...(b.status === 'future' ? hatched('var(--primary)') : {}) }}
                    />
                  </span>
                  <span className={cn('text-xs font-semibold capitalize', active ? 'text-primary' : 'text-muted-foreground')}>
                    {monthOf(b.due_date)}
                  </span>
                  <span className="text-xs font-semibold tabular-nums">{money(b.projected_total)}</span>
                  <span className="text-[10px] font-medium text-muted-foreground">{t(`cardBills.status_${b.status}`)}</span>
                </button>
              )
            })}
          </div>
        </div>
      )}

      {bill && (
        <>
          <div className="space-y-5 rounded-xl border border-border bg-card p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm text-muted-foreground">{t('cardBills.dueOn', { date: fullDay(bill.due_date) })}</p>
                  <span className={cn('rounded-full px-2.5 py-0.5 text-xs font-medium', STATUS_STYLE[bill.status])}>
                    {t(`cardBills.status_${bill.status}`)}
                  </span>
                </div>
                <p className="mt-1 text-4xl font-bold tracking-tight tabular-nums">{money(bill.projected_total)}</p>
                <p className="mt-1 flex flex-wrap gap-x-3 text-xs text-muted-foreground">
                  {deltaPct != null && previousBill && (
                    <span className="tabular-nums">
                      <span className={cn('font-semibold', deltaPct > 0 ? 'text-rose-600 dark:text-rose-400' : 'text-emerald-600 dark:text-emerald-400')}>
                        {mask(`${deltaPct > 0 ? '+' : ''}${deltaPct.toFixed(0)}%`)}
                      </span>{' '}
                      {t('cardBills.vsBill', { month: monthOf(previousBill.due_date), amount: money(previousBill.projected_total) })}
                    </span>
                  )}
                  <span>
                    {t('cardBills.period', { start: day(bill.period_start), end: day(bill.period_end), close: day(bill.close_date) })}
                  </span>
                </p>
              </div>
              {daysLeft != null && daysLeft >= 0 && (
                <p
                  className={cn(
                    'text-end text-sm font-semibold',
                    daysLeft <= 3 ? 'text-rose-600 dark:text-rose-400' : daysLeft <= 7 ? 'text-amber-600' : 'text-muted-foreground',
                  )}
                >
                  {daysLeft === 0 ? t('cardBills.dueToday') : t('cardBills.dueInDays', { days: daysLeft })}
                </p>
              )}
            </div>

            <div>
              <div className="mb-2 flex justify-between gap-3 text-xs text-muted-foreground">
                <span>
                  {t('cardBills.charged')} <b className="font-semibold tabular-nums text-foreground">{money(bill.charged_total)}</b>
                </span>
                <span>
                  {t('cardBills.upcoming')} <b className="font-semibold tabular-nums text-foreground">{money(bill.upcoming_total)}</b>
                </span>
              </div>
              {barTotal > 0 && (
                <div className="flex h-3.5 gap-0.5 overflow-hidden rounded-full" aria-hidden="true">
                  {barKinds.map((k) => (
                    <div key={k} style={{ width: `${(Number(bill.totals[k]) / barTotal) * 100}%`, ...swatch(k) }} />
                  ))}
                </div>
              )}
              {shownKinds.length > 0 && (
                <ul className="mt-3.5 grid grid-cols-1 gap-x-8 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
                  {shownKinds.map((k) => (
                    <li key={k} className="flex items-center justify-between gap-3">
                      <span className="flex min-w-0 items-center gap-2 text-muted-foreground">
                        <i className="h-2.5 w-2.5 shrink-0 rounded-[3px]" style={swatch(k)} aria-hidden="true" />
                        <span className="truncate">{t(`cardBills.kind_${k}`)}</span>
                      </span>
                      <span className="font-medium tabular-nums">{money(bill.totals[k])}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {categoryRows.length > 0 && (
              <div className="border-t border-border pt-4">
                <h2 className="mb-3 text-sm font-semibold">{t('cardBills.byCategory')}</h2>
                <ul className="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
                  {categoryRows.map((c) => (
                    <li key={c.category_id ?? 'none'}>
                      <div className="flex justify-between gap-2 text-sm">
                        <span className="truncate">{categoryName(c.category_id)}</span>
                        <span className="whitespace-nowrap font-semibold tabular-nums">
                          {money(c.total)}
                          {projected > 0 && (
                            <span className="ms-1.5 font-normal text-muted-foreground">
                              {mask(`${Math.round((Number(c.total) / projected) * 100)}%`)}
                            </span>
                          )}
                        </span>
                      </div>
                      <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted">
                        <div
                          className="h-full rounded-full bg-primary/70"
                          style={{ width: `${Math.max(2, (Number(c.total) / categoryMax) * 100)}%` }}
                        />
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {bill.bank_total != null && bankGap != null && (
              <p className="rounded-lg border border-border bg-muted/40 px-3 py-2.5 text-xs text-muted-foreground">
                {Math.abs(bankGap) < 0.005
                  ? t('cardBills.bankMatches', { amount: money(bill.bank_total) })
                  : t('cardBills.bankDiffers', { amount: money(bill.bank_total), diff: money(Math.abs(bankGap)) })}
              </p>
            )}
          </div>

          {bill.lines.length === 0 ? (
            <div className="rounded-xl border border-border bg-card p-5 text-sm text-muted-foreground">
              {t('cardBills.empty')}
            </div>
          ) : (
            <div className="rounded-xl border border-border bg-card">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-4">
                <h2 className="text-sm font-semibold">
                  {t('cardBills.entries')} <span className="font-normal tabular-nums text-muted-foreground">· {bill.lines.length}</span>
                </h2>
                <div role="group" aria-label={t('cardBills.entries')} className="flex flex-wrap gap-1.5">
                  {[{ kind: 'all' as const, count: bill.lines.length }, ...lineCounts].map(({ kind, count }) => (
                    <button
                      key={kind}
                      type="button"
                      aria-pressed={activeFilter === kind}
                      onClick={() => setLineFilter(kind)}
                      className={cn(
                        'h-8 rounded-full border px-3 text-xs',
                        activeFilter === kind
                          ? 'border-foreground bg-foreground font-semibold text-background'
                          : 'border-border text-foreground hover:bg-muted',
                      )}
                    >
                      {kind === 'all' ? t('cardBills.filterAll') : t(`cardBills.lines_${kind}`)}{' '}
                      <span className="tabular-nums opacity-70">{count}</span>
                    </button>
                  ))}
                </div>
                <OrderToggle value={lineOrder} onChange={setLineOrder} dateLabel="common.orderDate" testId="bill-lines-order" />
              </div>
              {lineGroups.map((group) => (
                <section key={group.status} aria-label={t(group.status === 'charged' ? 'cardBills.charged' : 'cardBills.upcoming')}>
                  <p className="flex justify-between border-b border-border bg-muted/50 px-5 py-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                    {t(group.status === 'charged' ? 'cardBills.charged' : 'cardBills.upcoming')}
                    <span className="tabular-nums">{money(group.total)}</span>
                  </p>
                  <ul className="divide-y divide-border">
                    {group.lines.map((line, n) => (
                      <BillLine
                        key={line.transaction_id ?? `${group.status}-${n}`}
                        line={line}
                        day={day}
                        money={money}
                        category={categoryName(line.category_id)}
                      />
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  )
}

function BillLine({
  line,
  day,
  money,
  category,
}: {
  line: CardBillLine
  day: (iso: string) => string
  money: (v: string) => string
  category: string
}) {
  const { t } = useTranslation()
  const { canWrite } = useWorkspace()
  const queryClient = useQueryClient()
  const [confirming, setConfirming] = useState(false)
  const move = useMutation({
    mutationFn: () => recurringApi.moveToNextBill(line.transaction_id as string),
    onSuccess: (result) => {
      setConfirming(false)
      toast.success(t('cardBills.moveToNextDone', { date: result.due_date, moved: result.moved }))
      invalidateFinancialQueries(queryClient)
      for (const key of ['card-bills', 'cash-plan', 'forecast', 'debts', 'budget-report']) {
        queryClient.invalidateQueries({ queryKey: [key] })
      }
    },
    onError: () => toast.error(t('cardBills.moveToNextError')),
  })
  const canMove = canWrite && line.transaction_id != null && line.status === 'charged'
  const Icon = LINE_ICON[line.kind]
  return (
    <li className="flex items-center gap-3 px-5 py-2.5 hover:bg-muted/40">
      <span className="w-11 shrink-0 text-xs tabular-nums text-muted-foreground">{day(line.date)}</span>
      <span
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg"
        style={{ backgroundColor: `color-mix(in srgb, ${LINE_COLOR[line.kind]} 16%, transparent)`, color: LINE_COLOR[line.kind] }}
        aria-hidden="true"
      >
        <Icon className="h-4 w-4" />
      </span>
      <div className={cn('min-w-0 flex-1', line.status === 'upcoming' && 'text-muted-foreground')}>
        <p className="flex items-center gap-2 text-sm font-medium">
          <span className="truncate">{line.display_name || line.description}</span>
          {line.installment_number != null && line.total_installments != null && (
            <span className="shrink-0 rounded-md bg-primary/10 px-1.5 py-px text-[11px] font-semibold tabular-nums text-primary">
              {t('cardBills.installmentOf', { number: line.installment_number, total: line.total_installments })}
            </span>
          )}
          {line.status === 'upcoming' && (
            <span className="shrink-0 rounded-md border border-dashed border-border px-1.5 py-px text-[11px] font-normal">{t('cardBills.expected')}</span>
          )}
        </p>
        <p className="truncate text-xs text-muted-foreground">
          {category} · {t(`cardBills.lines_${line.kind}`)}
        </p>
      </div>
      <p
        className={cn(
          'whitespace-nowrap text-sm font-semibold tabular-nums',
          line.kind === 'credit' ? 'text-emerald-600 dark:text-emerald-400' : line.status === 'upcoming' && 'text-muted-foreground',
        )}
      >
        {money(line.amount)}
      </p>
      {canMove ? (
        <Hint label={t('cardBills.moveToNext')}>
          <button
            type="button"
            aria-label={t('cardBills.moveToNext')}
            onClick={() => setConfirming(true)}
            className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
          >
            <ArrowRightToLine className="h-4 w-4" />
          </button>
        </Hint>
      ) : (
        <span className="h-6 w-6 shrink-0" aria-hidden="true" />
      )}
      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>{t('cardBills.moveToNext')}</DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">{t('cardBills.moveToNextConfirm')}</p>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setConfirming(false)} disabled={move.isPending}>
              {t('common.cancel')}
            </Button>
            <Button type="button" onClick={() => move.mutate()} disabled={move.isPending}>
              {t('cardBills.moveToNext')}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </li>
  )
}

/** The tab's shape while the bills load: the card switch and the bill
 *  picker, the bill's total with its parts, then its purchases. */
function CardBillsSkeleton() {
  return (
    <LoadingRegion className="space-y-4" testId="card-bills-skeleton">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Skeleton className="h-9 w-56 rounded-lg" />
        <Skeleton className="h-9 w-56 rounded-md" />
      </div>
      <div className="space-y-4 rounded-xl border border-border bg-card p-5">
        <div className="flex items-start justify-between gap-3">
          <div className="space-y-2">
            <Skeleton className="h-3.5 w-36" />
            <Skeleton className="h-9 w-44" />
            <Skeleton className="h-3 w-52" />
          </div>
          <Skeleton className="h-6 w-16 rounded-full" />
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          <Skeleton className="h-14 rounded-lg" />
          <Skeleton className="h-14 rounded-lg" />
          <Skeleton className="hidden h-14 rounded-lg sm:block" />
        </div>
      </div>
      <div className="rounded-xl border border-border bg-card">
        <SkeletonRows rows={5} icon={false} />
      </div>
    </LoadingRegion>
  )
}
