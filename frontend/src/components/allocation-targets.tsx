// The Analysis tab's target allocation (ADR 0135): the share of the portfolio
// the person means to keep in each class, and how far today is from it.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, CheckCircle2 } from 'lucide-react'
import { toast } from 'sonner'

import { assets } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { TARGET_CLASSES } from '@/lib/asset-classes'
import { formatCurrency, parseAmountInput } from '@/lib/format'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useWorkspace } from '@/contexts/workspace-context'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import type { AllocationTargets } from '@/types'

function pp(value: number, locale: string): string {
  const text = value.toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })
  return `${value > 0 ? '+' : ''}${text} p.p.`
}

function pct(value: number, locale: string): string {
  return `${value.toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`
}

function TargetsEditor({
  data,
  onDone,
}: {
  data: AllocationTargets
  onDone: () => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const queryClient = useQueryClient()
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      data.targets.map(item => [item.asset_class, Number(item.target_pct).toLocaleString(locale, { maximumFractionDigits: 2 })]),
    ),
  )
  const parsed = TARGET_CLASSES.map(key => ({ key, value: parseAmountInput(values[key] ?? '', locale) }))
  const chosen = parsed.filter(item => item.value != null && item.value > 0)
  const sum = Math.round(chosen.reduce((total, item) => total + (item.value ?? 0), 0) * 100) / 100
  const invalid = parsed.some(item => (values[item.key] ?? '').trim() !== '' && (item.value == null || item.value < 0 || item.value > 100))
  const save = useMutation({
    mutationFn: (targets: { asset_class: string; target_pct: number }[]) => assets.setAnalysisTargets(targets),
    onSuccess: result => {
      queryClient.setQueryData(['assets', 'analysis', 'targets'], result)
      toast.success(t('assets.analysis.targets.saved'))
      onDone()
    },
    onError: error => toast.error(extractApiError(error, t('assets.analysis.targets.saveError'))),
  })

  return (
    <div className="space-y-3">
      <div className="grid gap-x-6 gap-y-2 sm:grid-cols-2">
        {TARGET_CLASSES.map(key => (
          <label key={key} className="flex items-center justify-between gap-3 text-sm">
            <span className="text-foreground">{t(`assets.classes.${key}`)}</span>
            <span className="flex items-center gap-1">
              <Input
                inputMode="decimal"
                className="h-8 w-20 text-right tabular-nums"
                value={values[key] ?? ''}
                placeholder="0"
                onChange={event => setValues(current => ({ ...current, [key]: event.target.value }))}
              />
              <span className="text-muted-foreground">%</span>
            </span>
          </label>
        ))}
      </div>
      <p className={`text-sm tabular-nums ${sum === 100 && !invalid ? 'text-muted-foreground' : 'text-destructive'}`}>
        {t('assets.analysis.targets.sum', { sum: sum.toLocaleString(locale, { maximumFractionDigits: 2 }) })}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          disabled={sum !== 100 || invalid || save.isPending}
          onClick={() => save.mutate(chosen.map(item => ({ asset_class: item.key, target_pct: item.value as number })))}
        >
          {t('assets.analysis.targets.save')}
        </Button>
        <Button size="sm" variant="outline" onClick={onDone} disabled={save.isPending}>
          {t('assets.analysis.targets.cancel')}
        </Button>
        {data.targets.length > 0 && (
          <Button size="sm" variant="ghost" onClick={() => save.mutate([])} disabled={save.isPending}>
            {t('assets.analysis.targets.clear')}
          </Button>
        )}
      </div>
    </div>
  )
}

export function AllocationTargetsCard() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const { canWrite } = useWorkspace()
  const [editing, setEditing] = useState(false)
  const { data, isLoading, isError } = useQuery({
    queryKey: ['assets', 'analysis', 'targets'],
    queryFn: assets.analysisTargets,
  })
  const money = (value: string | number) => mask(formatCurrency(Number(value), data?.currency ?? 'BRL', locale))

  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-foreground">{t('assets.analysis.targets.title')}</h2>
          <p className="text-sm text-muted-foreground">
            {data && data.targets.length > 0
              ? t('assets.analysis.targets.hint', { tolerance: data.tolerance_pp.toLocaleString(locale) })
              : t('assets.analysis.targets.empty')}
          </p>
        </div>
        {canWrite && data && !editing && (
          <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
            {data.targets.length > 0 ? t('assets.analysis.targets.edit') : t('assets.analysis.targets.set')}
          </Button>
        )}
      </div>
      {isLoading && <Skeleton className="h-32 w-full" />}
      {isError && <p className="text-sm text-destructive">{t('assets.analysis.failed')}</p>}
      {data && editing && <TargetsEditor data={data} onDone={() => setEditing(false)} />}
      {data && !editing && data.rows.length > 0 && (
        <>
          <p className="flex items-center gap-1.5 text-sm text-foreground">
            {data.out_of_plan_count > 0 ? (
              <AlertTriangle className="h-4 w-4 text-amber-600" aria-hidden="true" />
            ) : (
              <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden="true" />
            )}
            {data.out_of_plan_count > 0
              ? t('assets.analysis.targets.outOfPlan', { n: data.out_of_plan_count })
              : t('assets.analysis.targets.onPlan')}
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-muted-foreground">
                  <th scope="col" className="py-2 text-left font-medium">{t('assets.analysis.targets.class')}</th>
                  <th scope="col" className="py-2 text-right font-medium">{t('assets.analysis.targets.current')}</th>
                  <th scope="col" className="py-2 text-right font-medium">{t('assets.analysis.targets.target')}</th>
                  <th scope="col" className="py-2 text-right font-medium">{t('assets.analysis.targets.deviation')}</th>
                  <th scope="col" className="py-2 text-right font-medium">{t('assets.analysis.targets.inMoney')}</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map(row => (
                  <tr key={row.asset_class} className="border-b border-border/60 last:border-0">
                    <td className="py-1.5 text-foreground">
                      {t(`assets.classes.${row.asset_class}`)}
                      {row.out_of_plan && (
                        <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-amber-500/10 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-400">
                          <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                          {t('assets.analysis.targets.offBadge')}
                        </span>
                      )}
                    </td>
                    <td className="py-1.5 text-right tabular-nums text-foreground">{pct(row.current_pct, locale)}</td>
                    <td className="py-1.5 text-right tabular-nums text-muted-foreground">
                      {pct(row.target_pct != null ? Number(row.target_pct) : 0, locale)}
                    </td>
                    <td className={`py-1.5 text-right tabular-nums ${row.out_of_plan ? 'font-medium text-foreground' : 'text-muted-foreground'}`}>
                      {pp(row.deviation_pp, locale)}
                    </td>
                    <td className="py-1.5 text-right tabular-nums text-muted-foreground">
                      {Number(row.deviation_value) > 0 ? '+' : ''}
                      {money(row.deviation_value)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-muted-foreground">{t('assets.analysis.targets.factsOnly')}</p>
        </>
      )}
    </section>
  )
}
