import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowRight, Check, Landmark, Loader2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/contexts/auth-context'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { accounts as accountsApi, assets as assetsApi, transactions as transactionsApi } from '@/lib/api'
import { demoTourSeen, markDemoTourSeen } from '@/lib/demo-session'
import { formatCurrency } from '@/lib/format'
import { cn } from '@/lib/utils'

const DEMO_TOUR_STEPS = ['accounts', 'transactions', 'categories', 'assets'] as const
type Step = (typeof DEMO_TOUR_STEPS)[number]

function reducedMotion(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

/** Counts from 0 up to `target` in `ms`, or jumps there when motion is reduced. */
function useCountUp(target: number, ms: number, active: boolean): number {
  const [value, setValue] = useState(0)
  const instant = reducedMotion() || target === 0
  useEffect(() => {
    if (!active || instant) return
    const start = performance.now()
    let frame = requestAnimationFrame(function tick(now) {
      const progress = Math.min(1, (now - start) / ms)
      setValue(Math.round(target * progress))
      if (progress < 1) frame = requestAnimationFrame(tick)
    })
    return () => cancelAnimationFrame(frame)
  }, [target, ms, active, instant])
  return instant ? target : value
}

/** Reveals `count` items one after another; all at once when motion is reduced. */
function useReveal(count: number, every: number, active: boolean): number {
  const [shown, setShown] = useState(0)
  const instant = reducedMotion()
  useEffect(() => {
    if (!active || instant) return
    const timer = setInterval(() => setShown((n) => (n >= count ? n : n + 1)), every)
    return () => clearInterval(timer)
  }, [count, every, active, instant])
  return instant ? count : shown
}

/** A short pause that stands for the work a real connection would do. */
function useWorking(ms: number): boolean {
  const [working, setWorking] = useState(() => !reducedMotion())
  useEffect(() => {
    if (!working) return
    const timer = setTimeout(() => setWorking(false), ms)
    return () => clearTimeout(timer)
  }, [working, ms])
  return working
}

/**
 * The public demo's pretend first run (ADR 0112): the demo's data is already
 * there, so this walks the onboarding trail as if the visitor had just
 * connected the accounts, pulled the transactions, let the rules sort them and
 * added the assets, with the real numbers of the demo. Shown once per browser.
 */
export default function DemoTourPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { user } = useAuth()
  const [index, setIndex] = useState(0)
  const step: Step = DEMO_TOUR_STEPS[index]

  if (!user?.is_demo || demoTourSeen()) return <Navigate to="/" replace />

  const finish = () => {
    markDemoTourSeen()
    navigate('/', { replace: true })
  }

  return (
    <div className="mx-auto w-full max-w-4xl pb-16">
      <header className="mb-8 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <ol className="flex flex-wrap gap-2 text-xs sm:text-sm" aria-label={t('trail.stepsLabel')}>
            {DEMO_TOUR_STEPS.map((s, i) => (
              <li
                key={s}
                aria-current={i === index ? 'step' : undefined}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 font-medium',
                  i === index
                    ? 'bg-primary text-primary-foreground'
                    : i < index
                      ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                      : 'bg-muted text-muted-foreground',
                )}
              >
                {i < index ? <Check size={13} strokeWidth={3} aria-hidden /> : <span aria-hidden>{i + 1}</span>}
                {t(`demoTour.steps.${s}.short`)}
              </li>
            ))}
          </ol>
          <Button variant="ghost" size="sm" onClick={finish}>
            {t('demoTour.skip')}
          </Button>
        </div>
        <div>
          <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-primary">
            {t('trail.stepOf', { step: index + 1, total: DEMO_TOUR_STEPS.length })}
          </p>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{t(`demoTour.steps.${step}.title`)}</h1>
          <p className="mt-2 max-w-2xl text-muted-foreground">{t(`demoTour.steps.${step}.desc`)}</p>
        </div>
      </header>

      {/* Remounted per step so each one plays its own animation. */}
      {step === 'accounts' && <Accounts key={step} onNext={() => setIndex(1)} />}
      {step === 'transactions' && <Transactions key={step} onNext={() => setIndex(2)} />}
      {step === 'categories' && <Categories key={step} onNext={() => setIndex(3)} />}
      {step === 'assets' && <Assets key={step} onNext={finish} />}
    </div>
  )
}

function useMoney() {
  const { user } = useAuth()
  const locale = useDisplayLocale()
  const currency = user?.preferences?.currency_display ?? 'BRL'
  return (value: number | string) => formatCurrency(Number(value), currency, locale)
}

function Next({ onNext, ready, label }: { onNext: () => void; ready: boolean; label?: string }) {
  const { t } = useTranslation()
  return (
    <div className="mt-8 flex justify-end">
      <Button onClick={onNext} disabled={!ready}>
        {label ?? t('trail.continue')}
        <ArrowRight size={14} className="ms-1.5 rtl:rotate-180" aria-hidden />
      </Button>
    </div>
  )
}

function Accounts({ onNext }: { onNext: () => void }) {
  const { t } = useTranslation()
  const money = useMoney()
  const working = useWorking(1400)
  const { data = [] } = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const shown = useReveal(data.length, 450, !working)
  const done = !working && data.length > 0 && shown >= data.length

  return (
    <section className="rounded-xl border bg-card p-6" aria-live="polite">
      <p className="flex items-center gap-2 font-medium">
        {done ? (
          <Check size={18} className="text-emerald-600" aria-hidden />
        ) : (
          <Loader2 size={18} className="animate-spin text-primary" aria-hidden />
        )}
        {done ? t('demoTour.accounts.done', { n: data.length }) : t('demoTour.accounts.connecting')}
      </p>
      <ul className="mt-4 divide-y">
        {data.slice(0, shown).map((account) => (
          <li key={account.id} className="flex items-center gap-3 py-3 animate-in fade-in slide-in-from-bottom-1">
            <Landmark size={18} className="text-muted-foreground" aria-hidden />
            <span className="flex-1 font-medium">{account.display_name ?? account.name}</span>
            <span className="text-sm tabular-nums text-muted-foreground">{money(account.balance)}</span>
            <Check size={16} className="text-emerald-600" aria-label={t('demoTour.accounts.connected')} />
          </li>
        ))}
      </ul>
      <Next onNext={onNext} ready={done} />
    </section>
  )
}

function Transactions({ onNext }: { onNext: () => void }) {
  const { t } = useTranslation()
  const working = useWorking(900)
  const { data } = useQuery({ queryKey: ['demo-tour', 'total'], queryFn: () => transactionsApi.list({ limit: 1 }) })
  const total = data?.total ?? 0
  const counted = useCountUp(total, 1800, !working && !!data)
  const done = !working && !!data && counted >= total

  return (
    <section className="rounded-xl border bg-card p-6 text-center" aria-live="polite">
      <p className="text-6xl font-semibold tabular-nums tracking-tight text-primary">{counted}</p>
      <p className="mt-3 flex items-center justify-center gap-2 font-medium">
        {done ? (
          <Check size={18} className="text-emerald-600" aria-hidden />
        ) : (
          <Loader2 size={18} className="animate-spin text-primary" aria-hidden />
        )}
        {done ? t('demoTour.transactions.done') : t('demoTour.transactions.pulling')}
      </p>
      <Next onNext={onNext} ready={done} />
    </section>
  )
}

function Categories({ onNext }: { onNext: () => void }) {
  const { t } = useTranslation()
  const working = useWorking(1200)
  const { data: all } = useQuery({ queryKey: ['demo-tour', 'total'], queryFn: () => transactionsApi.list({ limit: 1 }) })
  const { data: left } = useQuery({
    queryKey: ['demo-tour', 'uncategorized'],
    queryFn: () => transactionsApi.list({ limit: 1, uncategorized: true }),
  })
  const total = all?.total ?? 0
  const manual = left?.total ?? 0
  const sorted = Math.max(0, total - manual)
  const ready = !working && !!all && !!left
  const percent = total ? Math.round((sorted / total) * 100) : 0
  const shownSorted = useCountUp(sorted, 1500, ready)
  const done = ready && shownSorted >= sorted

  return (
    <section className="rounded-xl border bg-card p-6" aria-live="polite">
      <div className="h-3 w-full overflow-hidden rounded-full bg-muted" role="progressbar" aria-label={t('demoTour.categories.sorting', { sorted: shownSorted })} aria-valuenow={ready ? percent : 0} aria-valuemin={0} aria-valuemax={100}>
        <div
          className="h-full rounded-full bg-primary transition-[width] duration-[1500ms] ease-out motion-reduce:transition-none"
          style={{ width: ready ? `${percent}%` : '0%' }}
        />
      </div>
      {done ? (
        <div className="mt-5 space-y-2">
          <p className="flex items-center gap-2 font-medium">
            <Check size={18} className="text-emerald-600" aria-hidden />
            {t('demoTour.categories.sorted', { sorted, total })}
          </p>
          <p className="rounded-lg bg-primary/5 px-4 py-3 text-sm">
            {t('demoTour.categories.left', { n: manual })}{' '}
            <Link to="/transactions?uncategorized=1" className="font-medium underline underline-offset-2" onClick={markDemoTourSeen}>
              {t('demoTour.categories.review')}
            </Link>
          </p>
        </div>
      ) : (
        <p className="mt-5 flex items-center gap-2 font-medium">
          <Loader2 size={18} className="animate-spin text-primary" aria-hidden />
          {t('demoTour.categories.sorting', { sorted: shownSorted })}
        </p>
      )}
      <Next onNext={onNext} ready={done} />
    </section>
  )
}

function Assets({ onNext }: { onNext: () => void }) {
  const { t } = useTranslation()
  const money = useMoney()
  const { data = [] } = useQuery({ queryKey: ['assets'], queryFn: () => assetsApi.list() })
  const shown = useReveal(data.length, 400, true)

  return (
    <section className="rounded-xl border bg-card p-6">
      {data.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('demoTour.assets.none')}</p>
      ) : (
        <ul className="divide-y">
          {data.slice(0, shown).map((asset) => (
            <li key={asset.id} className="flex items-center gap-3 py-3 animate-in fade-in slide-in-from-bottom-1">
              <span className="flex-1 font-medium">{asset.name}</span>
              <span className="text-sm tabular-nums text-muted-foreground">
                {asset.current_value != null ? money(asset.current_value) : '—'}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-4 text-sm text-muted-foreground">{t('demoTour.assets.hint')}</p>
      <Next onNext={onNext} ready label={t('demoTour.finish')} />
    </section>
  )
}
