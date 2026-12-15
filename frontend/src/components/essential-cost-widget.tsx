import { useContext } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Failed, WidgetCard } from '@/components/dashboard-widgets'
import { Skeleton } from '@/components/ui/skeleton'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { useAfterPrimary } from '@/hooks/use-after-primary'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { recurring as recurringApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'

/** What essential living costs a month (fixed plus essential variable, ADR
 *  0119) and how many months of it the money in the accounts covers. It reads
 *  the Income × Consumption report, same query and cache. */
export function EssentialCostWidget() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const current = useContext(WorkspaceContext)?.current
  const afterSummary = useAfterPrimary(['dashboard', 'summary'])
  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ['income-consumption', current?.id, null],
    queryFn: () => recurringApi.incomeConsumption(),
    enabled: afterSummary,
  })
  const isLoading = isPending && !isError
  const st = data?.spending_types ?? null
  const money = (v: string | null) => mask(formatCurrency(Number(v ?? 0), data?.currency ?? 'BRL', locale))
  const typical = st ? (st.essential_average ?? st.essential) : null

  return (
    <WidgetCard
      title={t('widgets.essentialCost.title')}
      action={
        <Link to="/reports?tab=income_expenses" className="text-xs font-medium text-primary hover:underline">
          {t('widgets.essentialCost.open')}
        </Link>
      }
    >
      {isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : isError ? (
        <Failed onRetry={() => void refetch()} />
      ) : !st || Number(typical) <= 0 ? (
        <p className="text-sm text-muted-foreground">{t('widgets.essentialCost.empty')}</p>
      ) : (
        <div className="flex flex-1 flex-col justify-between gap-3" data-testid="essential-cost-widget">
          <div>
            <p className="text-2xl font-bold tabular-nums">{money(typical)}</p>
            <p className="mt-1 text-xs text-muted-foreground">
              {st.essential_average !== null
                ? t('widgets.essentialCost.average', { n: st.months })
                : t('widgets.essentialCost.thisMonth')}
            </p>
          </div>
          {st.emergency_months !== null && (
            <p className="text-sm" data-testid="essential-cost-emergency">
              {t('incomeConsumption.types.emergency', {
                months: Number(st.emergency_months).toLocaleString(locale, { maximumFractionDigits: 1 }),
              })}
            </p>
          )}
          {st.untyped_share !== null && Number(st.untyped_share) >= 0.1 && (
            <p className="text-xs text-muted-foreground">
              {t('widgets.essentialCost.untyped')}{' '}
              <Link to="/categories?classify=1" className="font-medium text-primary hover:underline">
                {t('spendingType.classifyButton')}
              </Link>
            </p>
          )}
        </div>
      )}
    </WidgetCard>
  )
}
