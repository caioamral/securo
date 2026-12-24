import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ArrowRight, History } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { useAuth } from '@/contexts/auth-context'
import { useWorkspace } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { numberHistory } from '@/lib/api'
import { percentMoved } from '@/lib/number-history'
import { formatCurrency } from '@/lib/format'

/** Figures that are amounts of money; the others are counts. */
const MONEY = new Set([
  'habits_monthly_active',
  'habits_spent_12m',
  'subscriptions_monthly',
  'subscriptions_annual',
  'remaining_total',
  'next_month_committed',
  'available_now',
  'month_inflow',
  'month_outflow',
  'lowest_balance',
  'end_of_month',
  'planned_outflow',
  'actual_outflow',
  'unbudgeted_outflow',
  'planned_inflow',
  'actual_inflow',
  'income',
  'expenses',
  'consumption',
  'net',
  'surplus',
  'total_debt',
  'total_commitments',
  'grand_total',
  'monthly_cost',
  'interest_next_12m',
  'current_bills',
  'next_bills',
  'budgeted',
  'spent',
])

/** The reads that keep a history. */
export type HistoryView =
  | 'get_card_recurring'
  | 'get_installments'
  | 'get_cash_plan'
  | 'get_budget_report'
  | 'get_income_consumption'
  | 'get_category_statement'
  | 'get_money_map'
  | 'get_debt_overview'
  | 'get_card_bills'
  | 'budget_comparison'

/**
 * The "History" button of a screen (ADR 0198, 0204): opens the kept top figures
 * of the screen. Nothing is requested until it opens, so the screen itself asks
 * for nothing more. `view` is the read's name; `only` keeps the figures whose
 * name starts with it.
 */
export function NumberHistoryButton(props: HistoryProps) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="ghost" size="sm" onClick={() => setOpen(true)} data-testid="number-history-button">
        <History className="mr-1.5 h-4 w-4" />
        {t('numberHistory.button')}
      </Button>
      {/* Mounted only once opened: nothing is read, and no hook runs, before that. */}
      {open && <HistoryDialog {...props} onClose={() => setOpen(false)} />}
    </>
  )
}

interface HistoryProps {
  view: HistoryView
  scope?: string
  only?: string
}

function HistoryDialog({ view, scope = 'all', only, onClose }: HistoryProps & { onClose: () => void }) {
  const { t } = useTranslation()
  const { current } = useWorkspace()
  const { user } = useAuth()
  const { mask } = usePrivacyMode()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const currency = user?.preferences?.currency_display ?? 'USD'

  const { data, isPending, isError } = useQuery({
    queryKey: ['number-history', current?.id, view],
    queryFn: () => numberHistory.list(view),
    staleTime: 60_000,
  })
  const say = (name: string, value: string) =>
    MONEY.has(name) ? mask(formatCurrency(Number(value), currency, locale)) : value
  const when = (iso: string) =>
    new Date(iso).toLocaleString(dateLocale, { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })

  // The month, day or range the figures belong to, written as the person reads dates.
  const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(dateLocale)
  const period = (value: unknown) => {
    if (typeof value !== 'string') return null
    if (/^\d{4}-\d{2}$/.test(value)) {
      return new Date(`${value}-01T12:00:00`).toLocaleDateString(dateLocale, { month: 'short', year: 'numeric' })
    }
    return value.split('..').map(day).join(' – ')
  }

  // Each record shows what moved against the one before it; the first of a
  // series has nothing to compare with and is left out.
  const records = (data?.records ?? [])
    .filter((r) => (r.question.scope ?? 'all') === scope)
    .map((r) => ({ ...r, changes: (r.changes ?? []).filter((c) => !only || c.name.startsWith(only)) }))
    .filter((r) => r.changes.length > 0)
  const limit = data?.variation_percent ?? 0

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{t('numberHistory.title')}</DialogTitle>
          <DialogDescription>{t('numberHistory.description')}</DialogDescription>
        </DialogHeader>
        <div className="max-h-[60vh] space-y-3 overflow-y-auto" data-testid="number-history-list">
          {isPending ? (
            <div className="space-y-2">
              <Skeleton className="h-12 w-full" />
              <Skeleton className="h-12 w-full" />
            </div>
          ) : isError ? (
            <p className="text-sm text-destructive">{t('numberHistory.loadError')}</p>
          ) : records.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('numberHistory.empty')}</p>
          ) : (
            records.map((r) => (
              <div key={`${r.question_key}-${r.recorded_at}`} className="space-y-1.5 rounded-lg border border-border p-3">
                <p className="text-xs text-muted-foreground">
                  {[when(r.recorded_at), period(r.question.period)].filter(Boolean).join(' · ')}
                </p>
                {r.changes.map((c) => {
                  const moved = percentMoved(c)
                  const big = limit > 0 && moved !== null && Math.abs(moved) >= limit
                  return (
                    <div key={c.name} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                      <span className="font-medium">{t(`numberHistory.figures.${c.name}`, { defaultValue: c.name })}</span>
                      <span className="inline-flex items-center gap-1 tabular-nums text-muted-foreground">
                        {say(c.name, c.before)}
                        <ArrowRight className="h-3 w-3" />
                        <span className="text-foreground">{say(c.name, c.after)}</span>
                      </span>
                      {big && moved !== null && (
                        <Badge variant="outline" className="border-amber-400 text-amber-700 dark:text-amber-300">
                          {t('numberHistory.variation', { percent: `${moved > 0 ? '+' : ''}${moved}` })}
                        </Badge>
                      )}
                    </div>
                  )
                })}
                {r.code_changed && <p className="text-xs text-muted-foreground">{t('numberHistory.deploy')}</p>}
              </div>
            ))
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
