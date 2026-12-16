import { useState } from 'react'
import { type Scope } from '@/components/reports/scope-select'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ArrowRightToLine } from 'lucide-react'
import { toast } from 'sonner'

import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useWorkspace } from '@/contexts/workspace-context'
import { categories as categoriesApi, recurring as recurringApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { invalidateFinancialQueries } from '@/lib/invalidate-queries'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Hint } from '@/components/ui/tooltip'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import type { CardBillKinds, CardBillLine, CardBillLineKind, CardBillStatus } from '@/types'
import { cn } from '@/lib/utils'
import { LoadingRegion, SkeletonRows } from '@/components/loading-skeleton'
import { Skeleton } from '@/components/ui/skeleton'

const asDate = (iso: string) => new Date(iso.slice(0, 10) + 'T00:00:00')

const KINDS: (keyof Omit<CardBillKinds, 'total'>)[] = [
  'installments_charged',
  'installments_upcoming',
  'subscriptions_charged',
  'subscriptions_upcoming',
  'one_off',
  'credits',
]
const LINE_KINDS: CardBillLineKind[] = ['installment', 'subscription', 'one_off', 'credit']

const STATUS_STYLE: Record<CardBillStatus, string> = {
  closed: 'bg-muted text-muted-foreground',
  open: 'bg-primary/10 text-primary',
  future: 'border border-border text-muted-foreground',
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
  const categoryName = (id: string | null) =>
    categories.find((c) => c.id === id)?.name ?? t('recurringOverview.noCategory')

  if (data.cards.length === 0) {
    return (
      <div className="rounded-xl border border-border bg-card p-5 text-sm text-muted-foreground">
        {t('cardBills.noCards')}
      </div>
    )
  }

  const card = data.cards.find((c) => c.account_id === data.account_id) ?? data.cards[0]
  const bill = data.bill
  const shownKinds = bill ? KINDS.filter((k) => Number(bill.totals[k]) !== 0) : []

  return (
    <div className="space-y-4">
      {data.unconverted_currencies.length > 0 && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-2 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
          {t('cardBills.unconverted', { currencies: data.unconverted_currencies.join(', ') })}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap rounded-lg bg-muted p-0.5 text-sm" role="group" aria-label={t('cardBills.cards')}>
          {data.cards.map((c) => (
            <button
              key={c.account_id}
              type="button"
              aria-pressed={c.account_id === card.account_id}
              onClick={() => {
                setAccountId(c.account_id)
                setDueDate(undefined)
              }}
              className={cn('rounded-md px-3 py-1.5', c.account_id === card.account_id && 'bg-card font-medium shadow-sm')}
            >
              {c.name}
            </button>
          ))}
        </div>
        {bill && (
          <Select value={bill.due_date} onValueChange={(v) => { setAccountId(card.account_id); setDueDate(v) }}>
            <SelectTrigger className="w-auto min-w-56" aria-label={t('cardBills.bill')}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {card.bills.map((b) => (
                <SelectItem key={b.due_date} value={b.due_date}>
                  {t('cardBills.billOption', {
                    date: fullDay(b.due_date),
                    status: t(`cardBills.status_${b.status}`),
                    amount: money(b.projected_total),
                  })}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </div>

      {card.assumed_cycle && (
        <p className="text-xs text-muted-foreground">{t('cardBills.assumedCycle')}</p>
      )}

      {bill && (
        <>
          <div className="rounded-xl border border-border bg-card p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="text-sm text-muted-foreground">{t('cardBills.dueOn', { date: fullDay(bill.due_date) })}</p>
                <p className="text-4xl font-bold tabular-nums">{money(bill.projected_total)}</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {t('cardBills.period', { start: day(bill.period_start), end: day(bill.period_end), close: day(bill.close_date) })}
                </p>
              </div>
              <span className={cn('rounded-full px-2.5 py-1 text-xs font-medium', STATUS_STYLE[bill.status])}>
                {t(`cardBills.status_${bill.status}`)}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <div className="rounded-lg bg-muted/60 p-3">
                <p className="text-xs text-muted-foreground">{t('cardBills.charged')}</p>
                <p className="text-lg font-semibold tabular-nums">{money(bill.charged_total)}</p>
              </div>
              <div className="rounded-lg bg-muted/60 p-3">
                <p className="text-xs text-muted-foreground">{t('cardBills.upcoming')}</p>
                <p className="text-lg font-semibold tabular-nums">{money(bill.upcoming_total)}</p>
              </div>
              {bill.bank_total != null && (
                <div className="rounded-lg bg-muted/60 p-3">
                  <p className="text-xs text-muted-foreground">{t('cardBills.bankTotal')}</p>
                  <p className="text-lg font-semibold tabular-nums">{money(bill.bank_total)}</p>
                </div>
              )}
            </div>
            {shownKinds.length > 0 && (
              <ul className="grid grid-cols-1 gap-x-6 gap-y-1.5 text-sm sm:grid-cols-2">
                {shownKinds.map((k) => (
                  <li key={k} className="flex justify-between gap-3">
                    <span className="text-muted-foreground">{t(`cardBills.kind_${k}`)}</span>
                    <span className="font-medium tabular-nums">{money(bill.totals[k])}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {bill.lines.length === 0 ? (
            <div className="rounded-xl border border-border bg-card p-5 text-sm text-muted-foreground">
              {t('cardBills.empty')}
            </div>
          ) : (
            <>
              <div className="rounded-xl border border-border bg-card">
                <p className="px-5 pt-4 pb-2 text-sm font-medium">{t('cardBills.byCategory')}</p>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-y border-border text-xs text-muted-foreground">
                        <th scope="col" className="px-5 py-2 text-left font-medium">{t('cardBills.category')}</th>
                        {shownKinds.map((k) => (
                          <th key={k} scope="col" className="px-3 py-2 text-right font-medium">{t(`cardBills.kind_${k}`)}</th>
                        ))}
                        <th scope="col" className="px-5 py-2 text-right font-medium">{t('cardBills.total')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {bill.categories.map((c) => (
                        <tr key={c.category_id ?? 'none'}>
                          <th scope="row" className="px-5 py-2 text-left font-normal">{categoryName(c.category_id)}</th>
                          {shownKinds.map((k) => (
                            <td key={k} className="px-3 py-2 text-right tabular-nums whitespace-nowrap text-muted-foreground">
                              {Number(c[k]) !== 0 ? money(c[k]) : '—'}
                            </td>
                          ))}
                          <td className="px-5 py-2 text-right font-medium tabular-nums whitespace-nowrap">{money(c.total)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {LINE_KINDS.map((kind) => {
                const lines = bill.lines.filter((l) => l.kind === kind)
                if (lines.length === 0) return null
                return (
                  <div key={kind} className="rounded-xl border border-border bg-card">
                    <p className="flex justify-between px-5 pt-4 pb-2 text-sm font-medium">
                      {t(`cardBills.lines_${kind}`)}
                      <span className="tabular-nums">{money(lines.reduce((s, l) => s + Number(l.amount), 0))}</span>
                    </p>
                    <ul className="divide-y divide-border border-t border-border">
                      {lines.map((line, n) => (
                        <BillLine key={line.transaction_id ?? `${kind}-${n}`} line={line} day={day} money={money} category={categoryName(line.category_id)} />
                      ))}
                    </ul>
                  </div>
                )
              })}
            </>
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
      for (const key of ['card-bills', 'forecast', 'debts', 'budget-report']) {
        queryClient.invalidateQueries({ queryKey: [key] })
      }
    },
    onError: () => toast.error(t('cardBills.moveToNextError')),
  })
  const canMove = canWrite && line.transaction_id != null && line.status === 'charged'
  return (
    <li className={cn('flex items-center justify-between gap-4 px-5 py-2.5', line.status === 'upcoming' && 'text-muted-foreground')}>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">
          {line.display_name || line.description}
          {line.installment_number != null && line.total_installments != null && (
            <span className="ml-1.5 text-xs font-normal text-muted-foreground">
              {t('cardBills.installmentOf', { number: line.installment_number, total: line.total_installments })}
            </span>
          )}
        </p>
        <p className="text-xs text-muted-foreground">
          {day(line.date)} · {category}
          {line.status === 'upcoming' && (
            <span className="ml-1.5 rounded-full border border-border px-1.5 py-px">{t('cardBills.expected')}</span>
          )}
        </p>
      </div>
      <p className="text-sm font-semibold tabular-nums whitespace-nowrap">{money(line.amount)}</p>
      {canMove && (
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
