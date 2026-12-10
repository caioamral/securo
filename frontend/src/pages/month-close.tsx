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
import type { MonthClose, MonthCloseBudgetRow } from '@/types'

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

/**
 * The next month's budget as the closing decisions leave it: each category
 * at what it resolves to, less the subscriptions to cancel and the
 * installments that ended and go to savings, which are added to the savings
 * category.
 */
function planFrom(
  data: MonthClose,
  subscriptions: Record<string, 'keep' | 'cancel'>,
  installments: Record<string, 'save' | 'free'>,
  savingsCategory: string | null,
): Plan {
  const plan: Plan = {}
  for (const row of data.budgets) {
    plan[row.category_id] = { accounts: round(n(row.amount) - n(row.card_amount)), card: n(row.card_amount) }
  }
  const take = (categoryId: string | null, side: Side, amount: number) => {
    if (!categoryId || !plan[categoryId]) return
    plan[categoryId][side] = round(Math.max(0, plan[categoryId][side] - amount))
  }
  for (const change of data.price_changes) {
    if (subscriptions[change.recurring_id] === 'cancel') {
      take(change.category_id, change.on_card ? 'card' : 'accounts', n(change.monthly_amount))
    }
  }
  for (const item of data.ended_installments) {
    if (installments[item.key] === 'save' && savingsCategory) {
      take(item.category_id, item.on_card ? 'card' : 'accounts', n(item.monthly_amount))
      const target = (plan[savingsCategory] ??= { accounts: 0, card: 0 })
      target.accounts = round(target.accounts + n(item.monthly_amount))
    }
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
  const [subscriptions, setSubscriptions] = useState<Record<string, 'keep' | 'cancel'>>({})
  const [installments, setInstallments] = useState<Record<string, 'save' | 'free'>>({})
  const [savingsChoice, setSavingsChoice] = useState<string | null>(null)
  const [edits, setEdits] = useState<Record<string, Partial<Record<Side, string>>>>({})

  const savingsCategory = savingsChoice ?? data?.savings_category_id ?? null
  const plan = useMemo(
    () => (data ? planFrom(data, subscriptions, installments, savingsCategory) : {}),
    [data, subscriptions, installments, savingsCategory],
  )

  const money = (value: number | string | null | undefined, currency = data?.currency ?? 'BRL') =>
    mask(formatCurrency(n(value), currency, locale))
  const name = valid ? monthLabel(monthParam, locale) : ''
  const nextName = data ? monthLabel(data.next_month.slice(0, 7), locale) : ''

  const rowsById = new Map((data?.budgets ?? []).map((r) => [r.category_id, r]))
  const categoryById = new Map((categoryList ?? []).map((c) => [c.id, c]))
  const rows: MonthCloseBudgetRow[] = Object.keys(plan).map((id) => rowsById.get(id) ?? {
    category_id: id,
    category_name: categoryById.get(id)?.name ?? '',
    category_icon: categoryById.get(id)?.icon ?? null,
    category_color: categoryById.get(id)?.color ?? null,
    group_name: null,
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
  const invalid = rows.some((r) => (['accounts', 'card'] as Side[]).some((s) => !(valueOf(r.category_id, s) >= 0)))
  const total = rows.reduce((sum, r) => sum + (valueOf(r.category_id, 'accounts') || 0) + (valueOf(r.category_id, 'card') || 0), 0)

  const savingsFound = data
    ? round(
        data.price_changes.filter((c) => subscriptions[c.recurring_id] === 'cancel').reduce((s, c) => s + n(c.monthly_amount), 0) +
          (savingsCategory
            ? data.ended_installments.filter((i) => installments[i.key] === 'save').reduce((s, i) => s + n(i.monthly_amount), 0)
            : 0),
      )
    : 0

  const save = useMutation({
    mutationFn: () =>
      budgetsApi.close(monthStart, {
        budgets: rows.map((r) => {
          const card = round(valueOf(r.category_id, 'card'))
          return { category_id: r.category_id, amount: round(valueOf(r.category_id, 'accounts') + card), card_amount: card }
        }),
        decisions: {
          subscriptions: Object.entries(subscriptions).map(([recurring_id, action]) => ({ recurring_id, action })),
          installments: Object.entries(installments).map(([key, action]) => ({
            key,
            action,
            category_id: action === 'save' ? savingsCategory : null,
          })),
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

  const savingsOptions = (categoryList ?? []).filter((c) => !c.is_hidden)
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
            {data.price_changes.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('monthClose.dearerEmpty')}</p>
            ) : (
              <ul className="divide-y divide-border">
                {data.price_changes.map((c) => (
                  <li key={c.recurring_id} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{c.description}</p>
                      <p className="text-xs text-muted-foreground">
                        {t('monthClose.priceFromTo', { from: money(c.previous_amount, c.currency), to: money(c.current_amount, c.currency) })}
                      </p>
                    </div>
                    <Choice
                      label={c.description}
                      value={subscriptions[c.recurring_id] ?? 'keep'}
                      onChange={(v) => setSubscriptions((s) => ({ ...s, [c.recurring_id]: v as 'keep' | 'cancel' }))}
                      options={[{ value: 'keep', label: t('monthClose.keep') }, { value: 'cancel', label: t('monthClose.willCancel') }]}
                    />
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card>
            <h2 className="text-sm font-semibold">{t('monthClose.endedTitle')}</h2>
            <p className="mb-3 text-xs text-muted-foreground">{t('monthClose.endedHint', { next: nextName })}</p>
            {data.ended_installments.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('monthClose.endedEmpty')}</p>
            ) : (
              <>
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
                <label className="mt-3 flex flex-wrap items-center gap-2 text-sm">
                  <span className="text-muted-foreground">{t('monthClose.savingsCategory')}</span>
                  <select
                    className="h-9 rounded-lg border border-border bg-card px-2 text-sm"
                    value={savingsCategory ?? ''}
                    onChange={(e) => setSavingsChoice(e.target.value || null)}
                  >
                    <option value="">{t('monthClose.savingsNone')}</option>
                    {savingsOptions.map((c) => (
                      <option key={c.id} value={c.id}>{c.name}</option>
                    ))}
                  </select>
                </label>
              </>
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
                  const base = rowsById.get(r.category_id)
                  return (
                    <li key={r.category_id} className="flex flex-wrap items-center gap-3 px-4 py-3 sm:px-5">
                      <CategoryIcon icon={r.category_icon ?? undefined} color={r.category_color ?? undefined} size="sm" />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium">{r.category_name}</p>
                        <p className="text-xs text-muted-foreground">
                          {t('monthClose.lastMonthLine', { month: name, planned: r.last_amount === null ? '—' : money(r.last_amount), actual: money(r.last_actual) })}
                        </p>
                      </div>
                      {(['accounts', 'card'] as Side[]).map((side) => {
                        const original = base ? (side === 'card' ? n(base.card_amount) : round(n(base.amount) - n(base.card_amount))) : 0
                        const value = valueOf(r.category_id, side)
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
                              aria-label={t(side === 'card' ? 'monthClose.cardOf' : 'monthClose.accountsOf', { category: r.category_name })}
                              aria-invalid={bad}
                              disabled={!canWrite}
                              className="h-9 w-full min-w-0 bg-transparent text-right text-sm tabular-nums outline-none"
                              value={edits[r.category_id]?.[side] ?? formatAmountInput(plan[r.category_id]?.[side] ?? 0, locale)}
                              onChange={(e) => setEdits((s) => ({ ...s, [r.category_id]: { ...s[r.category_id], [side]: e.target.value } }))}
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
