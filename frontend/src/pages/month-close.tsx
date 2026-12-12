import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { ArrowDownRight, ArrowUpRight, Check } from 'lucide-react'

import { budgets as budgetsApi, categories as categoriesApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { formatAmountInput, formatCurrency, parseAmountInput } from '@/lib/format'
import { monthLabel } from '@/lib/month-utils'
import { cn } from '@/lib/utils'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useWorkspace } from '@/contexts/workspace-context'
import { PageHeader } from '@/components/page-header'
import { CategoryIcon } from '@/components/category-icon'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { MonthClose, MonthCloseAchievement, MonthCloseBudgetRow, MonthClosePriceChange } from '@/types'

const STEPS = ['summary', 'deviations', 'recurring', 'next'] as const
const CENTS = 100

type Side = 'accounts' | 'card'
type Plan = Record<string, { accounts: number; card: number }>

const n = (value: number | string | null | undefined) => Number(value ?? 0)
const round = (value: number) => Math.round(value * CENTS) / CENTS

function Card({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn('rounded-xl border border-border bg-card p-4 sm:p-5 shadow-sm', className)}>{children}</div>
}

function Choice({ options, value, onChange, label }: {
  options: { value: string; label: string }[]
  value: string
  onChange: (value: string) => void
  label: string
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-border p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={cn(
            'rounded-md px-3 py-1.5 text-xs font-medium transition-colors',
            value === o.value ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

type SubscriptionAction = 'keep' | 'cancel' | 'lower'

const ACHIEVED_KEY = {
  cancelled: 'monthClose.achievedCancelled',
  cheaper: 'monthClose.achievedCheaper',
  saved: 'monthClose.achievedSaved',
} as const

/** A dearer subscription is kept unless marked; a cheaper one's budget follows its new price. */
/** A price change's id: its recurring transaction, or a card subscription's key. */
const changeId = (change: MonthClosePriceChange) => change.recurring_id ?? `card:${change.key}`

function actionOf(change: MonthClosePriceChange, chosen: Record<string, SubscriptionAction>): SubscriptionAction {
  return chosen[changeId(change)] ?? (change.direction === 'down' ? 'lower' : 'keep')
}

/** What a decision on a price change saves a month: the price cancelled, or the drop. */
function savedBy(change: MonthClosePriceChange, action: SubscriptionAction): number {
  if (change.direction === 'down') return n(change.monthly_saving)
  return action === 'cancel' ? n(change.monthly_amount) : 0
}

/** A row's key: the category, and its side when it keeps money in and out apart (ADR 0107). */
function rowKey(row: Pick<MonthCloseBudgetRow, 'category_id' | 'direction'>): string {
  return row.direction === 'auto' ? row.category_id : `${row.category_id}:${row.direction}`
}

/**
 * The next month's budget as the closing decisions leave it: each category
 * at what it resolves to, less the subscriptions to cancel, the price drop
 * of the cheaper ones whose budget follows them, and the installments that
 * ended and are kept, which leave the budget of the category they fell on.
 */
function planFrom(
  data: MonthClose,
  subscriptions: Record<string, SubscriptionAction>,
  installments: Record<string, 'save' | 'free'>,
): Plan {
  const plan: Plan = {}
  for (const row of data.budgets) {
    plan[rowKey(row)] = { accounts: round(n(row.amount) - n(row.card_amount)), card: n(row.card_amount) }
  }
  // What a subscription or an installment frees comes off what the category
  // pays: its own row, or its spending side when it keeps them apart.
  const take = (categoryId: string | null, side: Side, amount: number) => {
    if (!categoryId) return
    const key = plan[categoryId] ? categoryId : `${categoryId}:outflow`
    if (!plan[key]) return
    plan[key][side] = round(Math.max(0, plan[key][side] - amount))
  }
  for (const change of data.price_changes) {
    const side = change.on_card ? 'card' : 'accounts'
    const action = actionOf(change, subscriptions)
    if (action === 'cancel') take(change.category_id, side, n(change.monthly_amount))
    if (action === 'lower') take(change.category_id, side, n(change.monthly_saving))
  }
  for (const item of data.ended_installments) {
    if (installments[item.key] === 'save') take(item.category_id, item.on_card ? 'card' : 'accounts', n(item.monthly_amount))
  }
  return plan
}

/** Closing a month (ADR 0086): how it went, what changed, and the next month's budget. */
export default function MonthClosePage() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const { canWrite } = useWorkspace()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { month: monthParam = '' } = useParams()
  const valid = /^\d{4}-(0[1-9]|1[0-2])$/.test(monthParam)
  const monthStart = `${monthParam}-01`

  const { data, isLoading, isError } = useQuery({
    queryKey: ['budgets', 'close', monthStart],
    queryFn: () => budgetsApi.closeData(monthStart),
    enabled: valid,
  })
  const { data: categoryList } = useQuery({ queryKey: ['categories'], queryFn: () => categoriesApi.list() })

  const [step, setStep] = useState(0)
  const [subscriptions, setSubscriptions] = useState<Record<string, SubscriptionAction>>({})
  const [installments, setInstallments] = useState<Record<string, 'save' | 'free'>>({})
  const [edits, setEdits] = useState<Record<string, Partial<Record<Side, string>>>>({})

  const plan = useMemo(
    () => (data ? planFrom(data, subscriptions, installments) : {}),
    [data, subscriptions, installments],
  )

  const money = (value: number | string | null | undefined, currency = data?.currency ?? 'BRL') =>
    mask(formatCurrency(n(value), currency, locale))
  const name = valid ? monthLabel(monthParam, locale) : ''
  const nextName = data ? monthLabel(data.next_month.slice(0, 7), locale) : ''

  const rowsById = new Map((data?.budgets ?? []).map((r) => [rowKey(r), r]))
  const categoryById = new Map((categoryList ?? []).map((c) => [c.id, c]))
  const rows: MonthCloseBudgetRow[] = Object.keys(plan).map((id) => rowsById.get(id) ?? {
    category_id: id,
    category_name: categoryById.get(id)?.name ?? '',
    category_icon: categoryById.get(id)?.icon ?? null,
    category_color: categoryById.get(id)?.color ?? null,
    group_name: null,
    direction: 'auto',
    amount: 0,
    card_amount: 0,
    last_amount: null,
    last_card_amount: 0,
    last_actual: 0,
  })

  const valueOf = (id: string, side: Side): number => {
    const typed = edits[id]?.[side]
    if (typed !== undefined) return parseAmountInput(typed, locale) ?? NaN
    return plan[id]?.[side] ?? 0
  }
  const invalid = rows.some((r) => (['accounts', 'card'] as Side[]).some((s) => !(valueOf(rowKey(r), s) >= 0)))
  // What the next month plans to spend: money to receive is not added in.
  const total = rows
    .filter((r) => r.direction !== 'inflow')
    .reduce((sum, r) => sum + (valueOf(rowKey(r), 'accounts') || 0) + (valueOf(rowKey(r), 'card') || 0), 0)

  const savingsFound = data
    ? round(
        data.price_changes.reduce((s, c) => s + savedBy(c, actionOf(c, subscriptions)), 0) +
          data.ended_installments.filter((i) => installments[i.key] === 'save').reduce((s, i) => s + n(i.monthly_amount), 0),
      )
    : 0

  const save = useMutation({
    mutationFn: () =>
      budgetsApi.close(monthStart, {
        budgets: rows.map((r) => {
          const card = round(valueOf(rowKey(r), 'card'))
          return {
            category_id: r.category_id,
            direction: r.direction,
            amount: round(valueOf(rowKey(r), 'accounts') + card),
            card_amount: card,
          }
        }),
        decisions: {
          subscriptions: data!.price_changes.map((c) => {
            const action = actionOf(c, subscriptions)
            return {
              recurring_id: c.recurring_id,
              ...(c.recurring_id ? {} : { key: c.key }),
              kind: c.direction === 'down' ? ('cheaper' as const) : ('dearer' as const),
              action,
              description: c.description,
              monthly_amount: c.direction === 'down' ? c.monthly_saving : c.monthly_amount,
            }
          }),
          installments: data!.ended_installments.map((i) => {
            const action = installments[i.key] === 'save' ? ('save' as const) : ('free' as const)
            return {
              key: i.key,
              action,
              category_id: i.category_id,
              description: i.display_name || i.description,
              monthly_amount: i.monthly_amount,
            }
          }),
          savings_found_monthly: savingsFound,
        },
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['budgets'] })
      toast.success(t('monthClose.saved', { month: name, next: nextName }))
      navigate(`/budgets?month=${data?.next_month.slice(0, 7) ?? ''}`)
    },
    onError: (error) => toast.error(extractApiError(error, t('monthClose.saveError'))),
  })

  const header = (
    <PageHeader
      section={t('nav.groupPlanning')}
      title={t('monthClose.title', { month: name })}
      action={<Link to={`/budgets?month=${monthParam}`} className="text-sm text-primary hover:underline">{t('monthClose.backToBudgets')}</Link>}
    />
  )

  if (!valid || isError) {
    return <div>{header}<Card><p className="text-sm text-muted-foreground">{t('monthClose.loadError')}</p></Card></div>
  }
  if (isLoading || !data) {
    return <div>{header}<Skeleton className="h-64 w-full rounded-xl" /></div>
  }

  const dearer = data.price_changes.filter((c) => c.direction !== 'down')
  const cheaper = data.price_changes.filter((c) => c.direction === 'down')
  const statusOf = (item: MonthCloseAchievement) => {
    if (item.kind === 'cancelled') {
      return item.held ? t('monthClose.statusStopped') : t('monthClose.statusStillCharged', { month: name })
    }
    return item.kind === 'cheaper' ? t('monthClose.statusCheaper') : t('monthClose.statusSaved')
  }
  const pct = (value: number | string | null) => (value === null ? '—' : `${Math.round(n(value) * 100)}%`)

  return (
    <div className="pb-24">
      {header}
      {data.closed_at && (
        <p role="status" className="mb-4 flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-sm text-emerald-700 dark:text-emerald-300">
          <Check size={16} aria-hidden /> {t('monthClose.alreadyClosed', { date: new Date(data.closed_at).toLocaleDateString(locale) })}
        </p>
      )}
      {!data.closable && (
        <p role="status" className="mb-4 rounded-lg border border-border bg-muted/50 px-4 py-2 text-sm text-muted-foreground">
          {t('monthClose.notOver', { month: name })}
        </p>
      )}

      <ol className="mb-5 flex flex-wrap gap-2" aria-label={t('monthClose.stepsLabel')}>
        {STEPS.map((key, index) => (
          <li key={key}>
            <button
              type="button"
              aria-current={index === step ? 'step' : undefined}
              onClick={() => setStep(index)}
              className={cn(
                'flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm transition-colors',
                index === step ? 'border-primary bg-primary/10 text-primary font-medium' : 'border-border text-muted-foreground hover:text-foreground',
              )}
            >
              <span className="flex size-5 items-center justify-center rounded-full bg-muted text-xs">{index + 1}</span>
              {t(`monthClose.step.${key}`)}
            </button>
          </li>
        ))}
      </ol>

      {step === 0 && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {[
              { label: t('monthClose.planned'), value: money(data.summary.planned_outflow) },
              { label: t('monthClose.spentBudgeted'), value: money(data.summary.actual_outflow) },
              { label: t('monthClose.unbudgeted'), value: money(data.summary.unbudgeted_outflow) },
              {
                label: t('monthClose.savingsRate'),
                value: pct(data.summary.savings_rate),
                hint: data.summary.savings_average_6 !== null ? t('monthClose.savingsAverage', { rate: pct(data.summary.savings_average_6) }) : undefined,
              },
            ].map((tile) => (
              <Card key={tile.label}>
                <p className="text-xs text-muted-foreground">{tile.label}</p>
                <p className="mt-1 text-xl font-semibold tabular-nums">{tile.value}</p>
                {tile.hint && <p className="mt-0.5 text-xs text-muted-foreground">{tile.hint}</p>}
              </Card>
            ))}
          </div>
          <p className="text-sm text-muted-foreground">
            {n(data.summary.actual_outflow) <= n(data.summary.planned_outflow)
              ? t('monthClose.withinBudget', { amount: money(n(data.summary.planned_outflow) - n(data.summary.actual_outflow)) })
              : t('monthClose.overBudget', { amount: money(n(data.summary.actual_outflow) - n(data.summary.planned_outflow)) })}{' '}
            <Link to="/reports?tab=budget_report" className="text-primary hover:underline">{t('monthClose.openReport')}</Link>
          </p>
          {data.savings.items.length > 0 && data.savings.since && (
            <Card className="border-emerald-500/40 bg-emerald-500/5">
              <h2 className="text-sm font-semibold">{t('monthClose.achievedTitle')}</h2>
              <div className="mt-2 flex flex-wrap gap-x-10 gap-y-2">
                <div>
                  <p className="text-2xl font-bold tabular-nums text-emerald-700 dark:text-emerald-400">{money(data.savings.accumulated)}</p>
                  <p className="text-xs text-muted-foreground">{t('monthClose.achievedSince', { month: monthLabel(data.savings.since.slice(0, 7), locale) })}</p>
                </div>
                <div>
                  <p className="text-2xl font-bold tabular-nums">{t('monthClose.perMonth', { amount: money(data.savings.monthly) })}</p>
                  <p className="text-xs text-muted-foreground">{t('monthClose.achievedYear', { amount: money(n(data.savings.monthly) * 12) })}</p>
                </div>
              </div>
              <p className="mt-4 text-xs font-medium">{t('monthClose.achievedListTitle')}</p>
              <ul className="divide-y divide-border">
                {data.savings.items.map((item, index) => (
                  <li key={`${item.kind}-${item.description}-${index}`} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{item.description}</p>
                      <p className="text-xs text-muted-foreground">
                        {t(ACHIEVED_KEY[item.kind], { month: monthLabel(item.decided_in.slice(0, 7), locale), amount: money(item.monthly_amount) })}
                        {' · '}{t('monthClose.achievedSoFar', { amount: money(item.accumulated) })}
                      </p>
                    </div>
                    <span
                      className={cn(
                        'rounded-full px-2.5 py-0.5 text-xs font-semibold',
                        item.held ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300' : 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
                      )}
                    >
                      {statusOf(item)}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-xs text-muted-foreground">{t('monthClose.achievedRule')}</p>
            </Card>
          )}
        </div>
      )}

      {step === 1 && (
        <div className="grid gap-4 lg:grid-cols-2">
          {([['over', data.over], ['under', data.under]] as const).map(([kind, list]) => (
            <Card key={kind}>
              <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold">
                {kind === 'over' ? <ArrowUpRight size={16} className="text-destructive" aria-hidden /> : <ArrowDownRight size={16} className="text-emerald-600" aria-hidden />}
                {t(`monthClose.${kind}Title`)}
              </h2>
              {list.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t(`monthClose.${kind}Empty`)}</p>
              ) : (
                <ul className="divide-y divide-border">
                  {list.map((d) => (
                    <li key={d.category_id} className="flex items-center justify-between gap-3 py-2.5">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium">{d.category_name}</p>
                        <p className="text-xs text-muted-foreground">{t('monthClose.plannedVsActual', { planned: money(d.planned), actual: money(d.actual) })}</p>
                      </div>
                      <span className={cn('text-sm font-semibold tabular-nums', kind === 'over' ? 'text-destructive' : 'text-emerald-600')}>
                        {kind === 'over' ? '+' : '−'}{money(Math.abs(n(d.difference)))}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          ))}
          <p className="text-sm text-muted-foreground lg:col-span-2">
            <Link to="/reports?tab=budget_report" className="text-primary hover:underline">{t('monthClose.openCategories')}</Link>
          </p>
        </div>
      )}

      {step === 2 && (
        <div className="space-y-4">
          <Card>
            <h2 className="text-sm font-semibold">{t('monthClose.dearerTitle')}</h2>
            <p className="mb-3 text-xs text-muted-foreground">{t('monthClose.dearerHint')}</p>
            {dearer.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('monthClose.dearerEmpty')}</p>
            ) : (
              <ul className="divide-y divide-border">
                {dearer.map((c) => (
                  <li key={changeId(c)} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{c.description}</p>
                      <p className="text-xs text-muted-foreground">
                        {t('monthClose.priceFromTo', { from: money(c.previous_amount, c.currency), to: money(c.current_amount, c.currency) })}
                      </p>
                    </div>
                    <Choice
                      label={c.description}
                      value={actionOf(c, subscriptions)}
                      onChange={(v) => setSubscriptions((s) => ({ ...s, [changeId(c)]: v as SubscriptionAction }))}
                      options={[{ value: 'keep', label: t('monthClose.keep') }, { value: 'cancel', label: t('monthClose.willCancel') }]}
                    />
                  </li>
                ))}
              </ul>
            )}
          </Card>
          {cheaper.length > 0 && (
            <Card>
              <h2 className="text-sm font-semibold">{t('monthClose.cheaperTitle')}</h2>
              <p className="mb-3 text-xs text-muted-foreground">{t('monthClose.cheaperHint')}</p>
              <ul className="divide-y divide-border">
                {cheaper.map((c) => (
                  <li key={changeId(c)} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{c.description}</p>
                      <p className="text-xs text-muted-foreground">
                        {t('monthClose.priceFromTo', { from: money(c.previous_amount, c.currency), to: money(c.current_amount, c.currency) })}
                        {c.monthly_saving !== null && <span className="text-emerald-600"> · {t('monthClose.lessPerMonth', { amount: money(c.monthly_saving) })}</span>}
                      </p>
                    </div>
                    <Choice
                      label={c.description}
                      value={actionOf(c, subscriptions)}
                      onChange={(v) => setSubscriptions((s) => ({ ...s, [changeId(c)]: v as SubscriptionAction }))}
                      options={[{ value: 'lower', label: t('monthClose.lowerBudget') }, { value: 'keep', label: t('monthClose.keepBudget') }]}
                    />
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <Card>
            <h2 className="text-sm font-semibold">{t('monthClose.endedTitle')}</h2>
            <p className="mb-3 text-xs text-muted-foreground">{t('monthClose.endedHint', { next: nextName })}</p>
            {data.ended_installments.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('monthClose.endedEmpty')}</p>
            ) : (
              <ul className="divide-y divide-border">
                {data.ended_installments.map((i) => (
                  <li key={i.key} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{i.display_name || i.description}</p>
                      <p className="text-xs text-muted-foreground">
                        {t('monthClose.endedLine', { total: i.total_installments, amount: money(i.monthly_amount) })}
                      </p>
                    </div>
                    <Choice
                      label={i.display_name || i.description}
                      value={installments[i.key] ?? 'free'}
                      onChange={(v) => setInstallments((s) => ({ ...s, [i.key]: v as 'save' | 'free' }))}
                      options={[{ value: 'save', label: t('monthClose.toSavings') }, { value: 'free', label: t('monthClose.leaveFree') }]}
                    />
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}

      {step === 3 && (
        <div className="space-y-4">
          {savingsFound > 0 && (
            <p role="status" className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-sm text-emerald-700 dark:text-emerald-300">
              {t('monthClose.savingsFound', { year: money(savingsFound * 12), month: money(savingsFound) })}
            </p>
          )}
          <Card className="p-0 sm:p-0">
            <div className="border-b border-border px-4 py-3 sm:px-5">
              <h2 className="text-sm font-semibold">{t('monthClose.nextTitle', { next: nextName })}</h2>
              <p className="text-xs text-muted-foreground">{t('monthClose.nextHint')}</p>
            </div>
            {rows.length === 0 ? (
              <p className="px-5 py-4 text-sm text-muted-foreground">{t('monthClose.nextEmpty')}</p>
            ) : (
              <ul className="divide-y divide-border">
                {rows.map((r) => {
                  const key = rowKey(r)
                  const base = rowsById.get(key)
                  const sideLabel = r.direction === 'auto' ? null : t(r.direction === 'inflow' ? 'budgets.sideInflow' : 'budgets.sideOutflow')
                  const rowLabel = sideLabel ? `${r.category_name} · ${sideLabel}` : r.category_name
                  return (
                    <li key={key} className="flex flex-wrap items-center gap-3 px-4 py-3 sm:px-5">
                      <CategoryIcon icon={r.category_icon ?? undefined} color={r.category_color ?? undefined} size="sm" />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium">
                          {r.category_name}
                          {sideLabel && (
                            <span className="ml-2 rounded bg-muted px-1.5 py-0.5 text-[11px] font-normal text-muted-foreground">
                              {sideLabel}
                            </span>
                          )}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          {t(r.direction === 'inflow' ? 'monthClose.lastMonthLineInflow' : 'monthClose.lastMonthLine', { month: name, planned: r.last_amount === null ? '—' : money(r.last_amount), actual: money(r.last_actual) })}
                        </p>
                      </div>
                      {(['accounts', 'card'] as Side[]).map((side) => {
                        const original = base ? (side === 'card' ? n(base.card_amount) : round(n(base.amount) - n(base.card_amount))) : 0
                        const value = valueOf(key, side)
                        const changed = !(Math.abs(value - original) < 0.005)
                        const bad = !(value >= 0)
                        return (
                          <div
                            key={side}
                            className={cn(
                              'flex w-36 items-center gap-1 rounded-lg border bg-card px-2.5 focus-within:ring-2 focus-within:ring-primary',
                              bad ? 'border-destructive' : changed ? 'border-emerald-500 bg-emerald-500/5' : 'border-border',
                            )}
                          >
                            <span className="text-[11px] text-muted-foreground">{t(side === 'card' ? 'monthClose.card' : 'monthClose.accounts')}</span>
                            <input
                              type="text"
                              inputMode="decimal"
                              aria-label={t(side === 'card' ? 'monthClose.cardOf' : 'monthClose.accountsOf', { category: rowLabel })}
                              aria-invalid={bad}
                              disabled={!canWrite}
                              className="h-9 w-full min-w-0 bg-transparent text-right text-sm tabular-nums outline-none"
                              value={edits[key]?.[side] ?? formatAmountInput(plan[key]?.[side] ?? 0, locale)}
                              onChange={(e) => setEdits((s) => ({ ...s, [key]: { ...s[key], [side]: e.target.value } }))}
                            />
                          </div>
                        )
                      })}
                    </li>
                  )
                })}
              </ul>
            )}
          </Card>
        </div>
      )}

      <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
        <Button variant="outline" disabled={step === 0} onClick={() => setStep((s) => s - 1)}>{t('monthClose.back')}</Button>
        {step < STEPS.length - 1 ? (
          <Button onClick={() => setStep((s) => s + 1)}>{t('monthClose.next')}</Button>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-sm text-muted-foreground">{t('monthClose.total', { amount: money(total) })}</span>
            <Button disabled={!canWrite || !data.closable || invalid || save.isPending} onClick={() => save.mutate()}>
              {t('monthClose.save', { next: nextName, month: name })}
            </Button>
          </div>
        )}
      </div>
    </div>
  )
}
