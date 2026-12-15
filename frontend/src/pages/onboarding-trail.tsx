import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { ArrowLeft, ArrowRight, Check, Landmark, Loader2, Sparkles, Upload } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { CategorySelect } from '@/components/category-select'
import { CategoryIcon } from '@/components/category-icon'
import { useAuth } from '@/contexts/auth-context'
import { useWorkspace } from '@/contexts/workspace-context'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { demoTourSeen, markDemoTourSeen } from '@/lib/demo-session'
import {
  accounts as accountsApi,
  assets as assetsApi,
  budgets as budgetsApi,
  categories as categoriesApi,
  categoryGroups as groupsApi,
  dashboard,
  onboarding as onboardingApi,
  recurring as recurringApi,
  reports as reportsApi,
  rules as rulesApi,
  transactions as transactionsApi,
} from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { formatCurrency, parseAmountInput } from '@/lib/format'
import {
  TRAIL_STEPS,
  isTrailStep,
  nextTrailStep,
  stepAfter,
  stepBefore,
  trailDone,
  trailPath,
  type TrailStep,
} from '@/lib/onboarding-trail'
import { cn } from '@/lib/utils'
import type { GettingStartedProgress, TrailBudget } from '@/types'

const PROGRESS_KEY = ['dashboard', 'getting-started']

/**
 * The guided trail after the first-run conversation (ADR 0104): bring the
 * transactions in, review what the rules did, create the suggested budget,
 * see the recurring charges, add the assets. Each step reads only its own
 * data and the next one is fetched while this one is open.
 */
export default function OnboardingTrailPage() {
  const { step: param } = useParams()
  const { canWrite } = useWorkspace()
  const { user } = useAuth()
  // In the public demo the data is already there; the first visit of a browser
  // plays the trail as if the bank had just been connected (ADR 0112).
  const [pretend] = useState(() => Boolean(user?.is_demo) && !demoTourSeen())
  const [synced, setSynced] = useState(() => !pretend || prefersReducedMotion())
  useEffect(() => {
    if (synced) return
    const timer = setTimeout(() => setSynced(true), PRETEND_SYNC_MS)
    return () => clearTimeout(timer)
  }, [synced])
  const { data: progress } = useQuery({
    queryKey: PROGRESS_KEY,
    queryFn: dashboard.gettingStarted,
    staleTime: 0,
    // While a bank's first sync runs, its transactions arrive on their own.
    refetchInterval: (query) => {
      const p = query.state.data
      return p && !p.transactions && p.bank_connection ? 5000 : false
    },
  })
  usePrefetchNext(isTrailStep(param) ? param : null, progress)

  if (!canWrite) return <Navigate to="/" replace />
  if (!progress) return <TrailSkeleton />
  if (!isTrailStep(param)) return <Navigate to={trailPath(nextTrailStep(progress) ?? 'transactions')} replace />

  // The pretend run shows the first step syncing, then done; the others read the demo's own rows.
  const shown = pretend && param === 'transactions' ? { ...progress, transactions: synced, bank_connection: !synced } : progress
  const leave = () => {
    markDemoTourSeen()
  }

  return (
    <div className="mx-auto w-full max-w-4xl pb-16">
      <TrailHeader step={param} progress={shown} pretend={pretend} onLeave={leave} />
      {param === 'transactions' && <StepTransactions progress={shown} pretend={pretend} />}
      {param === 'rules' && <StepRules />}
      {param === 'budget' && <StepBudget />}
      {param === 'insight' && <StepInsight />}
      {param === 'assets' && <StepAssets onFinish={pretend ? leave : undefined} />}
    </div>
  )
}

const PRETEND_SYNC_MS = 3500

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

function usePrefetchNext(step: TrailStep | null, progress: GettingStartedProgress | undefined) {
  const queryClient = useQueryClient()
  useEffect(() => {
    if (!step || !progress?.transactions) return
    const next = stepAfter(step)
    if (next === 'rules') void queryClient.prefetchQuery({ queryKey: ['onboarding', 'trail', 'uncategorized'], queryFn: onboardingApi.trailUncategorized })
    if (next === 'budget') void queryClient.prefetchQuery({ queryKey: ['onboarding', 'trail', 'budget'], queryFn: onboardingApi.trailBudget })
    if (next === 'insight') void queryClient.prefetchQuery({ queryKey: ['recurring', 'card-detected'], queryFn: () => recurringApi.cardDetected() })
  }, [step, progress?.transactions, queryClient])
}

function TrailSkeleton() {
  return (
    <div className="mx-auto w-full max-w-4xl space-y-4">
      <Skeleton className="h-10 w-full" />
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="h-64 w-full" />
    </div>
  )
}

function TrailHeader({ step, progress, pretend, onLeave }: {
  step: TrailStep
  progress: GettingStartedProgress
  pretend?: boolean
  onLeave: () => void
}) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const index = TRAIL_STEPS.indexOf(step)
  // The pretend run marks the steps before this one as done, whatever the demo's rows say.
  const done = pretend
    ? (Object.fromEntries(TRAIL_STEPS.map((s, i) => [s, i < index])) as Record<TrailStep, boolean>)
    : trailDone(progress)
  const dismiss = useMutation({
    mutationFn: async () => {
      if (!pretend) await onboardingApi.trailMark('dismissed')
    },
    onSettled: () => {
      if (pretend) onLeave()
      void queryClient.invalidateQueries({ queryKey: PROGRESS_KEY })
      navigate('/')
    },
  })
  return (
    <header className="mb-8 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav aria-label={t('trail.stepsLabel')}>
          <ol className="flex flex-wrap gap-2 text-xs sm:text-sm">
            {TRAIL_STEPS.map((s, i) => (
              <li key={s}>
                <Link
                  to={trailPath(s)}
                  aria-current={s === step ? 'step' : undefined}
                  className={cn(
                    'inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 font-medium transition-colors',
                    s === step
                      ? 'bg-primary text-primary-foreground'
                      : done[s]
                        ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                        : 'bg-muted text-muted-foreground hover:bg-muted/70',
                  )}
                >
                  {done[s] && s !== step ? <Check size={13} strokeWidth={3} aria-hidden /> : <span aria-hidden>{i + 1}</span>}
                  {t(`trail.steps.${s}.short`)}
                </Link>
              </li>
            ))}
          </ol>
        </nav>
        <Button variant="ghost" size="sm" onClick={() => dismiss.mutate()} disabled={dismiss.isPending}>
          {t('trail.later')}
        </Button>
      </div>
      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-primary">
          {t('trail.stepOf', { step: index + 1, total: TRAIL_STEPS.length })}
        </p>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{t(`trail.steps.${step}.title`)}</h1>
        <p className="mt-2 max-w-2xl text-muted-foreground">{t(`trail.steps.${step}.desc`)}</p>
      </div>
    </header>
  )
}

function TrailNav({ step, onNext, nextLabel, busy, skippable }: {
  step: TrailStep
  onNext: () => void
  nextLabel?: string
  busy?: boolean
  skippable?: boolean
}) {
  const { t } = useTranslation()
  const before = stepBefore(step)
  const after = stepAfter(step)
  return (
    <div className="mt-8 flex flex-wrap items-center justify-between gap-3">
      {before ? (
        <Button variant="ghost" asChild>
          <Link to={trailPath(before)}>
            <ArrowLeft size={14} className="me-1.5 rtl:rotate-180" aria-hidden />
            {t('trail.back')}
          </Link>
        </Button>
      ) : (
        <span />
      )}
      <div className="flex items-center gap-2">
        {skippable && after && (
          <Button variant="ghost" asChild>
            <Link to={trailPath(after)}>{t('trail.skip')}</Link>
          </Button>
        )}
        <Button onClick={onNext} disabled={busy}>
          {busy && <Loader2 size={14} className="me-1.5 animate-spin" aria-hidden />}
          {nextLabel ?? t('trail.continue')}
          <ArrowRight size={14} className="ms-1.5 rtl:rotate-180" aria-hidden />
        </Button>
      </div>
    </div>
  )
}

function useMoney() {
  const { user } = useAuth()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const currency = user?.preferences?.currency_display ?? 'USD'
  return { currency, money: (value: number | string) => mask(formatCurrency(Number(value), currency, locale)) }
}

// --- 1. Transactions ------------------------------------------------------------------

function StepTransactions({ progress, pretend }: { progress: GettingStartedProgress; pretend?: boolean }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { hasModule } = useWorkspace()

  if (progress.transactions) {
    return (
      <section className="rounded-xl border bg-card p-6">
        <p className="flex items-center gap-2 font-medium">
          <Check size={18} className="text-emerald-600" aria-hidden />
          {t('trail.transactions.in')}
        </p>
        <p className="mt-2 text-sm text-muted-foreground">{t('trail.transactions.inDesc')}</p>
        {pretend && <PretendSummary />}
        <TrailNav step="transactions" onNext={() => navigate(trailPath('rules'))} />
      </section>
    )
  }

  if (progress.bank_connection) {
    return (
      <section className="rounded-xl border bg-card p-6" aria-live="polite">
        <p className="flex items-center gap-2 font-medium">
          <Loader2 size={18} className="animate-spin text-primary" aria-hidden />
          {t('trail.transactions.syncing')}
        </p>
        <p className="mt-3 rounded-lg bg-primary/5 px-4 py-3 text-sm">{t('trail.transactions.syncingDesc')}</p>
      </section>
    )
  }

  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {hasModule('accounts') && (
        <TrailOption
          icon={Landmark}
          title={t('trail.transactions.connect')}
          desc={t('trail.transactions.connectDesc')}
          action={t('trail.transactions.connectAction')}
          to="/accounts"
          primary
        />
      )}
      {hasModule('import') && (
        <TrailOption
          icon={Upload}
          title={t('trail.transactions.import')}
          desc={t('trail.transactions.importDesc')}
          action={t('trail.transactions.importAction')}
          to="/import"
        />
      )}
    </div>
  )
}

/** What the pretend connection brought in: the demo's own accounts and rows. */
function PretendSummary() {
  const { t } = useTranslation()
  const { data: accounts = [] } = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const { data } = useQuery({ queryKey: ['demo-tour', 'total'], queryFn: () => transactionsApi.list({ limit: 1 }) })
  if (!data) return null
  return (
    <p className="mt-3 rounded-lg bg-primary/5 px-4 py-3 text-sm font-medium">
      {t('trail.transactions.pretendSummary', { accounts: accounts.length, n: data.total })}
    </p>
  )
}

function TrailOption({ icon: Icon, title, desc, action, to, primary }: {
  icon: typeof Landmark
  title: string
  desc: string
  action: string
  to: string
  primary?: boolean
}) {
  return (
    <div className={cn('flex flex-col gap-3 rounded-xl border bg-card p-6', primary && 'border-primary/60 ring-1 ring-primary/20')}>
      <Icon size={26} className={primary ? 'text-primary' : 'text-muted-foreground'} aria-hidden />
      <h2 className="text-lg font-semibold">{title}</h2>
      <p className="text-sm text-muted-foreground">{desc}</p>
      <Button asChild variant={primary ? 'default' : 'outline'} className="mt-auto">
        <Link to={to} state={{ fromTrail: true }}>{action}</Link>
      </Button>
    </div>
  )
}

// --- 2. Rules -------------------------------------------------------------------------

function StepRules() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { money } = useMoney()
  const { data, isLoading } = useQuery({
    queryKey: ['onboarding', 'trail', 'uncategorized'],
    queryFn: onboardingApi.trailUncategorized,
  })
  const { data: categories = [] } = useQuery({ queryKey: ['categories'], queryFn: () => categoriesApi.list() })
  const { data: groups = [] } = useQuery({ queryKey: ['categoryGroups'], queryFn: () => groupsApi.list() })
  const [picked, setPicked] = useState<Record<string, string>>({})
  const [created, setCreated] = useState<Record<string, boolean>>({})
  const [busy, setBusy] = useState(false)

  const choice = (label: string, suggested: string | null) => picked[label] ?? suggested ?? ''

  const accept = async (group: NonNullable<typeof data>['groups'][number]) => {
    const categoryId = choice(group.label, group.suggested_category_id)
    if (!categoryId) return
    await rulesApi.create({
      name: group.label,
      conditions_op: 'and',
      conditions: [{ field: 'description', op: 'regex', value: group.pattern }],
      actions: [{ op: 'set_category', value: categoryId }],
      priority: 0,
      is_active: true,
      apply_to_existing: true,
    })
    setCreated((c) => ({ ...c, [group.label]: true }))
  }

  const run = async (targets: NonNullable<typeof data>['groups']) => {
    setBusy(true)
    try {
      for (const group of targets) await accept(group)
      await queryClient.invalidateQueries({ queryKey: ['onboarding', 'trail', 'uncategorized'] })
      void queryClient.invalidateQueries({ queryKey: ['rules'] })
      void queryClient.invalidateQueries({ queryKey: ['transactions'] })
    } catch (error) {
      toast.error(extractApiError(error, t('trail.rules.failed')))
    } finally {
      setBusy(false)
    }
  }

  const finish = useMutation({
    mutationFn: () => onboardingApi.trailMark('rules'),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: PROGRESS_KEY })
      navigate(trailPath('budget'))
    },
  })

  if (isLoading || !data) return <Skeleton className="h-80 w-full" />

  const coverage = data.total ? Math.round((data.categorized / data.total) * 100) : 0
  const open = data.groups.filter((g) => !created[g.label])
  const ready = open.filter((g) => choice(g.label, g.suggested_category_id))

  return (
    <>
      <section className="rounded-xl border bg-card p-6">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <p className="text-4xl font-bold tabular-nums">
            {coverage}%
            <span className="ms-2 text-base font-medium text-muted-foreground">
              {t('trail.rules.coverage', { total: data.total })}
            </span>
          </p>
          <p className="text-sm text-muted-foreground">{t('trail.rules.active', { count: data.active_rules })}</p>
        </div>
        <div
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={coverage}
          aria-label={t('trail.rules.coverageLabel')}
          className="mt-4 h-2.5 overflow-hidden rounded-full bg-primary/10"
        >
          <div className="h-full rounded-full bg-primary transition-all duration-500" style={{ width: `${coverage}%` }} />
        </div>
        {data.top_categories.length > 0 && (
          <ul className="mt-4 flex flex-wrap gap-2 text-sm">
            {data.top_categories.map((c) => (
              <li key={c.category_id} className="rounded-full bg-muted px-3 py-1">
                {c.name} <span className="tabular-nums text-muted-foreground">{c.count}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="mt-6 overflow-hidden rounded-xl border bg-card">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold">{t('trail.rules.leftTitle')}</h2>
            <p className="text-sm text-muted-foreground">{t('trail.rules.leftDesc')}</p>
          </div>
          {ready.length > 0 && (
            <Button onClick={() => void run(ready)} disabled={busy}>
              {busy && <Loader2 size={14} className="me-1.5 animate-spin" aria-hidden />}
              {t('trail.rules.acceptAll')}
            </Button>
          )}
        </div>
        {data.groups.length === 0 ? (
          <p className="px-6 py-8 text-center text-sm text-muted-foreground">{t('trail.rules.nothingLeft')}</p>
        ) : (
          <ul>
            {data.groups.map((group) => (
              <li key={group.label} className="grid gap-3 border-b px-6 py-4 last:border-b-0 sm:grid-cols-[minmax(0,2fr)_minmax(0,1.5fr)_auto] sm:items-center">
                <div className="min-w-0">
                  <p className="truncate font-mono text-sm font-semibold" title={group.sample}>{group.label}</p>
                  <p className="text-xs text-muted-foreground">
                    {t('trail.rules.groupCount', { count: group.count, total: money(Math.abs(Number(group.total))) })}
                  </p>
                </div>
                <CategorySelect
                  value={choice(group.label, group.suggested_category_id)}
                  onChange={(id) => setPicked((p) => ({ ...p, [group.label]: id }))}
                  categories={categories}
                  groups={groups}
                  placeholder={t('trail.rules.pickCategory')}
                  disabled={busy || Boolean(created[group.label])}
                />
                {created[group.label] ? (
                  <span className="text-sm font-medium text-emerald-700 dark:text-emerald-400">{t('trail.rules.created')}</span>
                ) : (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={busy || !choice(group.label, group.suggested_category_id)}
                    onClick={() => void run([group])}
                  >
                    {t('trail.rules.accept')}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
      <TrailNav step="rules" onNext={() => finish.mutate()} busy={finish.isPending} nextLabel={t('trail.rules.next')} />
    </>
  )
}

// --- 3. Budget ------------------------------------------------------------------------

interface Draft {
  on: boolean
  accounts: string
  card: string
}

function StepBudget() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const locale = useDisplayLocale()
  const { money, currency } = useMoney()
  const { data, isLoading } = useQuery({ queryKey: ['onboarding', 'trail', 'budget'], queryFn: onboardingApi.trailBudget })
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})

  const lines = useMemo(() => (data?.lines ?? []).filter((l) => !l.existing_budget), [data])
  const draft = (line: TrailBudget['lines'][number]): Draft =>
    drafts[line.category_id] ?? {
      on: line.flexible,
      accounts: Number(line.accounts_amount).toLocaleString(locale),
      card: Number(line.card_amount).toLocaleString(locale),
    }
  const amount = (value: string) => Math.max(parseAmountInput(value, locale) ?? 0, 0)
  const set = (line: TrailBudget['lines'][number], change: Partial<Draft>) =>
    setDrafts((d) => ({ ...d, [line.category_id]: { ...draft(line), ...change } }))

  const included = lines.map((l) => ({ line: l, d: draft(l) })).filter(({ d }) => d.on)
  const totalAccounts = included.reduce((s, { d }) => s + amount(d.accounts), 0)
  const totalCard = included.reduce((s, { d }) => s + amount(d.card), 0)
  const total = totalAccounts + totalCard
  const income = data?.average_income ? Number(data.average_income) : null

  const create = useMutation({
    mutationFn: () =>
      budgetsApi.createBatch({
        month: data!.month,
        is_recurring: true,
        items: included
          .map(({ line, d }) => ({ category_id: line.category_id, card: amount(d.card), sum: amount(d.accounts) + amount(d.card) }))
          .filter((i) => i.sum > 0)
          .map((i) => ({ category_id: i.category_id, amount: i.sum, card_amount: i.card })),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: PROGRESS_KEY })
      void queryClient.invalidateQueries({ queryKey: ['budgets'] })
      navigate(trailPath('insight'))
    },
    onError: (error) => toast.error(extractApiError(error, t('trail.budget.failed'))),
  })

  if (isLoading || !data) return <Skeleton className="h-96 w-full" />

  if (lines.length === 0) {
    return (
      <>
        <p className="rounded-xl border bg-card px-6 py-8 text-center text-sm text-muted-foreground">
          {data.months_analyzed === 0 ? t('trail.budget.noHistory') : t('trail.budget.nothing')}
        </p>
        <TrailNav step="budget" onNext={() => navigate(trailPath('insight'))} />
      </>
    )
  }

  return (
    <>
      <p className="mb-4 text-sm text-muted-foreground">{t('trail.budget.basis', { count: data.months_analyzed })}</p>
      <section className="overflow-hidden rounded-xl border bg-card">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] text-sm">
            <thead className="bg-muted/50 text-start text-muted-foreground">
              <tr>
                <th scope="col" className="px-6 py-3 text-start font-medium">{t('trail.budget.category')}</th>
                <th scope="col" className="px-3 py-3 text-end font-medium">{t('trail.budget.average')}</th>
                <th scope="col" className="px-3 py-3 text-end font-medium">{t('trail.budget.accounts')}</th>
                <th scope="col" className="px-3 py-3 text-end font-medium">{t('trail.budget.card')}</th>
                <th scope="col" className="px-6 py-3 text-end font-medium">{t('trail.budget.include')}</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((line) => {
                const d = draft(line)
                const share = Number(line.card_share)
                return (
                  <tr key={line.category_id} className={cn('border-t', !d.on && 'text-muted-foreground')}>
                    <td className="px-6 py-2.5">
                      <span className="flex items-center gap-2">
                        <CategoryIcon icon={line.icon} color={line.color} size="sm" />
                        <span>
                          <span className="block">{line.name}</span>
                          <span className="block text-xs text-muted-foreground">
                            {share >= 0.99
                              ? t('trail.budget.paidCard')
                              : share <= 0.01
                                ? t('trail.budget.paidAccounts')
                                : t('trail.budget.paidMix', { share: Math.round(share * 100) })}
                            {!line.flexible && ` · ${t('trail.budget.fixed')}`}
                          </span>
                        </span>
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-end tabular-nums text-muted-foreground">{money(line.suggested)}</td>
                    <td className="px-3 py-2.5 text-end">
                      <Input
                        inputMode="decimal"
                        aria-label={t('trail.budget.accountsFor', { category: line.name })}
                        value={d.accounts}
                        disabled={!d.on}
                        onChange={(e) => set(line, { accounts: e.target.value })}
                        className="ms-auto h-9 w-28 text-end tabular-nums"
                      />
                    </td>
                    <td className="px-3 py-2.5 text-end">
                      <Input
                        inputMode="decimal"
                        aria-label={t('trail.budget.cardFor', { category: line.name })}
                        value={d.card}
                        disabled={!d.on}
                        onChange={(e) => set(line, { card: e.target.value })}
                        className="ms-auto h-9 w-28 text-end tabular-nums"
                      />
                    </td>
                    <td className="px-6 py-2.5 text-end">
                      <Switch
                        checked={d.on}
                        onCheckedChange={(on) => set(line, { on })}
                        aria-label={t('trail.budget.includeFor', { category: line.name })}
                      />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-5 border-t bg-muted/30 px-6 py-4">
          <dl className="flex flex-wrap gap-6">
            <div>
              <dt className="text-xs text-muted-foreground">{t('trail.budget.total')}</dt>
              <dd className="text-2xl font-bold tabular-nums">{money(total)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">{t('trail.budget.fromAccounts')}</dt>
              <dd className="pt-1.5 font-semibold tabular-nums">{money(totalAccounts)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">{t('trail.budget.onCard')}</dt>
              <dd className="pt-1.5 font-semibold tabular-nums">{money(totalCard)}</dd>
            </div>
          </dl>
          {income !== null && income > 0 && (
            <div className="min-w-[220px] flex-1 sm:max-w-xs">
              <div className="mb-1.5 flex justify-between text-xs text-muted-foreground">
                <span>{t('trail.budget.ofIncome', { share: Math.round((total / income) * 100) })}</span>
                <span>{t('trail.budget.income', { amount: money(income) })}</span>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-muted">
                <div className="h-full rounded-full bg-primary" style={{ width: `${Math.min((total / income) * 100, 100)}%` }} />
              </div>
            </div>
          )}
        </div>
        <p className="border-t px-6 py-3 text-xs text-muted-foreground">{t('trail.budget.note', { currency })}</p>
      </section>
      <TrailNav
        step="budget"
        onNext={() => create.mutate()}
        busy={create.isPending}
        nextLabel={t('trail.budget.create')}
        skippable
      />
    </>
  )
}

// --- 4. Insight: recurring ------------------------------------------------------------

function StepInsight() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const locale = useDisplayLocale()
  const { money } = useMoney()
  const { data: detected, isLoading } = useQuery({ queryKey: ['recurring', 'card-detected'], queryFn: () => recurringApi.cardDetected() })
  const { data: scheduled = [] } = useQuery({ queryKey: ['recurring'], queryFn: recurringApi.list })
  const { data: flow } = useQuery({ queryKey: ['forecast', 'income-consumption'], queryFn: () => recurringApi.incomeConsumption() })

  const marked = useRef(false)
  useEffect(() => {
    if (marked.current) return
    marked.current = true
    void onboardingApi.trailMark('insight').then(() => queryClient.invalidateQueries({ queryKey: PROGRESS_KEY }))
  }, [queryClient])

  if (isLoading) return <Skeleton className="h-96 w-full" />

  const subscriptions = (detected?.items ?? [])
    .filter((i) => i.kind === 'subscription' && i.is_active)
    .sort((a, b) => Number(b.monthly_cost) - Number(a.monthly_cost))
  const top = subscriptions.slice(0, 5)
  const rest = subscriptions.slice(5)
  const monthly = Number(detected?.active_subscriptions_monthly ?? 0)
  const bills = scheduled.filter((r) => r.is_active && r.type === 'debit')
  const billsMonthly = bills.reduce((s, r) => s + (r.frequency === 'monthly' ? Number(r.amount) : 0), 0)
  const savings = flow?.savings
  const pct = (v: string | null | undefined) =>
    v === null || v === undefined ? '–' : new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 0 }).format(Number(v))

  return (
    <>
      {subscriptions.length > 0 ? (
        <h2 className="mb-1 text-xl font-semibold">
          {t('trail.insight.headline', { amount: money(monthly), count: subscriptions.length })}
        </h2>
      ) : (
        <h2 className="mb-1 text-xl font-semibold">{t('trail.insight.none')}</h2>
      )}
      {subscriptions.length > 0 && (
        <p className="mb-6 text-sm text-muted-foreground">{t('trail.insight.perYear', { amount: money(Number(detected?.active_subscriptions_annual ?? 0)) })}</p>
      )}
      <div className="flex flex-wrap items-start gap-5">
        {subscriptions.length > 0 && (
          <section className="min-w-0 flex-[999_1_480px] overflow-hidden rounded-xl border bg-card">
            <h3 className="border-b px-6 py-4 font-semibold">{t('trail.insight.top')}</h3>
            <ul>
              {top.map((item) => {
                const rose = item.previous_amount && Number(item.previous_amount) < Number(item.last_amount)
                return (
                  <li key={item.key} className="flex items-center justify-between gap-3 border-b px-6 py-3.5">
                    <div className="min-w-0">
                      <p className="flex flex-wrap items-center gap-2 font-medium">
                        <span className="truncate">{item.display_name ?? item.brand}</span>
                        {rose && (
                          <span className="rounded-full bg-orange-100 px-2 py-0.5 text-xs font-semibold text-orange-800 dark:bg-orange-950 dark:text-orange-300">
                            {t('trail.insight.rose', {
                              share: Math.round(((Number(item.last_amount) - Number(item.previous_amount)) / Number(item.previous_amount)) * 100),
                            })}
                          </span>
                        )}
                      </p>
                      {rose && (
                        <p className="text-xs text-muted-foreground">{t('trail.insight.was', { amount: money(item.previous_amount!) })}</p>
                      )}
                    </div>
                    <span className="shrink-0 font-semibold tabular-nums">{money(item.monthly_cost)}</span>
                  </li>
                )
              })}
              {rest.length > 0 && (
                <li className="flex items-center justify-between gap-3 px-6 py-3.5 text-muted-foreground">
                  <span>{t('trail.insight.more', { count: rest.length })}</span>
                  <span className="font-semibold tabular-nums">{money(rest.reduce((s, i) => s + Number(i.monthly_cost), 0))}</span>
                </li>
              )}
            </ul>
            <div className="flex flex-wrap items-center justify-between gap-3 border-t bg-muted/30 px-6 py-3">
              <p className="text-sm text-muted-foreground">{t('trail.insight.review')}</p>
              <Button variant="outline" size="sm" asChild>
                <Link to="/recurring">{t('trail.insight.reviewAction')}</Link>
              </Button>
            </div>
          </section>
        )}
        <aside className="flex flex-[1_1_260px] flex-col gap-5">
          {bills.length > 0 && (
            <div className="rounded-xl border bg-card p-5">
              <p className="text-sm text-muted-foreground">{t('trail.insight.bills')}</p>
              <p className="mt-1 text-2xl font-bold tabular-nums">{money(billsMonthly)}</p>
              <p className="mt-1 text-xs text-muted-foreground">{t('trail.insight.billsDesc', { count: bills.length })}</p>
            </div>
          )}
          {savings?.average_6 != null && (
            <div className="rounded-xl border bg-card p-5">
              <p className="text-sm text-muted-foreground">{t('trail.insight.savings', { count: savings.months_6 })}</p>
              <p className="mt-1 text-2xl font-bold tabular-nums">{pct(savings.average_6)}</p>
              <p className="mt-1 text-xs text-muted-foreground">{t('trail.insight.savingsDesc')}</p>
            </div>
          )}
        </aside>
      </div>
      <TrailNav step="insight" onNext={() => navigate(trailPath('assets'))} />
    </>
  )
}

// --- 5. Assets and net worth ----------------------------------------------------------

const QUICK_ASSETS = ['real_estate', 'vehicle', 'investment', 'other'] as const

function StepAssets({ onFinish }: { onFinish?: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const locale = useDisplayLocale()
  const { money, currency } = useMoney()
  const { data: owned = [] } = useQuery({ queryKey: ['assets', false], queryFn: () => assetsApi.list(false) })
  const { data: worth } = useQuery({ queryKey: ['reports', 'net-worth', 'trail'], queryFn: () => reportsApi.netWorth(1) })
  const [kind, setKind] = useState<(typeof QUICK_ASSETS)[number] | null>(null)
  const [name, setName] = useState('')
  const [value, setValue] = useState('')

  const add = useMutation({
    mutationFn: () =>
      assetsApi.create({
        name: name.trim() || t(`trail.assets.kinds.${kind}.name`),
        type: kind!,
        currency,
        current_value: parseAmountInput(value, locale) ?? 0,
      }),
    onSuccess: () => {
      setKind(null)
      setName('')
      setValue('')
      void queryClient.invalidateQueries({ queryKey: ['assets'] })
      void queryClient.invalidateQueries({ queryKey: ['reports', 'net-worth'] })
      void queryClient.invalidateQueries({ queryKey: PROGRESS_KEY })
    },
    onError: (error) => toast.error(extractApiError(error, t('trail.assets.failed'))),
  })

  const valid = kind !== null && (parseAmountInput(value, locale) ?? 0) > 0
  const breakdown = (worth?.composition ?? []).filter((c) => c.value !== 0)

  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {QUICK_ASSETS.map((k) => {
          const count = owned.filter((a) => (k === 'other' ? !QUICK_ASSETS.includes(a.type as never) || a.type === 'other' : a.type === k)).length
          return (
            <button
              key={k}
              type="button"
              onClick={() => setKind(k)}
              aria-pressed={kind === k}
              className={cn(
                'flex min-h-28 flex-col gap-1.5 rounded-xl border bg-card p-4 text-start transition-colors hover:border-primary/50',
                kind === k && 'border-primary ring-1 ring-primary/30',
                count > 0 && kind !== k && 'border-emerald-200 bg-emerald-50/50 dark:border-emerald-900 dark:bg-emerald-950/30',
              )}
            >
              <span className="font-semibold">{t(`trail.assets.kinds.${k}.title`)}</span>
              <span className="text-xs text-muted-foreground">{t(`trail.assets.kinds.${k}.hint`)}</span>
              <span className={cn('mt-auto text-sm font-medium', count > 0 ? 'text-emerald-700 dark:text-emerald-400' : 'text-primary')}>
                {count > 0 ? t('trail.assets.added', { count }) : t('trail.assets.add')}
              </span>
            </button>
          )
        })}
      </div>

      {kind && (
        <form
          className="mt-4 grid gap-3 rounded-xl border bg-card p-5 sm:grid-cols-[1fr_200px_auto] sm:items-end"
          onSubmit={(e) => {
            e.preventDefault()
            if (valid) add.mutate()
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="trail-asset-name">{t('trail.assets.name')}</Label>
            <Input
              id="trail-asset-name"
              value={name}
              placeholder={t(`trail.assets.kinds.${kind}.name`)}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="trail-asset-value">{t('trail.assets.value', { currency })}</Label>
            <Input id="trail-asset-value" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} />
          </div>
          <Button type="submit" disabled={!valid || add.isPending}>
            {add.isPending && <Loader2 size={14} className="me-1.5 animate-spin" aria-hidden />}
            {t('trail.assets.save')}
          </Button>
        </form>
      )}

      {worth && (
        <section className="mt-6 flex flex-wrap items-center gap-8 rounded-xl border bg-card p-6">
          <div className="flex-[1_1_220px]">
            <p className="text-sm text-muted-foreground">{t('trail.assets.netWorth')}</p>
            <p className="mt-1 text-4xl font-bold tabular-nums">{money(worth.summary.primary_value)}</p>
          </div>
          {breakdown.length > 0 && (
            <ul className="grid flex-[2_1_360px] gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
              {breakdown.map((c) => (
                <li key={c.key} className="flex items-center justify-between gap-2">
                  <span className="flex min-w-0 items-center gap-2">
                    <span className="size-2.5 shrink-0 rounded-sm" style={{ background: c.color }} aria-hidden />
                    <span className="truncate">{c.label}</span>
                  </span>
                  <span className={cn('font-semibold tabular-nums', c.value < 0 && 'text-rose-700 dark:text-rose-400')}>{money(c.value)}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <div className="mt-8 flex flex-wrap items-center justify-between gap-3">
        <Button variant="ghost" asChild>
          <Link to={trailPath('insight')}>
            <ArrowLeft size={14} className="me-1.5 rtl:rotate-180" aria-hidden />
            {t('trail.back')}
          </Link>
        </Button>
        <Button
          onClick={() => {
            onFinish?.()
            navigate('/')
          }}
        >
          <Sparkles size={14} className="me-1.5" aria-hidden />
          {t('trail.assets.finish')}
        </Button>
      </div>
    </>
  )
}
