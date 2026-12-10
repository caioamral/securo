import { useContext, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { CalendarCheck } from 'lucide-react'

import { budgets as budgetsApi } from '@/lib/api'
import { monthLabel, shiftMonth } from '@/lib/month-utils'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { Button } from '@/components/ui/button'

function dismissKey(workspaceId: string | undefined, month: string) {
  return `securo:month-close-dismissed:${workspaceId ?? ''}:${month}`
}

function wasDismissed(key: string): boolean {
  try {
    return localStorage.getItem(key) === '1'
  } catch {
    return false
  }
}

/**
 * The month just over is waiting to be closed (ADR 0086): a link to the
 * closing steps. On the dashboard it can be put off for that month; on the
 * budgets page it stays until the month is closed.
 */
export function MonthCloseBanner({ dismissible = false }: { dismissible?: boolean }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  // The dashboard also renders outside a WorkspaceProvider: then there is
  // no role to go by, and the banner stays out.
  const workspace = useContext(WorkspaceContext)
  const enabled = !!workspace?.canWrite && workspace.hasModule('budgets')
  const { data } = useQuery({
    queryKey: ['budgets', 'close-pending'],
    queryFn: () => budgetsApi.closePending(),
    enabled,
  })
  const month = data?.month?.slice(0, 7) ?? null
  const [dismissed, setDismissed] = useState<string | null>(null)

  if (!enabled || !month) return null
  const key = dismissKey(workspace?.current?.id, month)
  if (dismissible && (dismissed === key || wasDismissed(key))) return null

  const name = monthLabel(month, locale)
  const next = monthLabel(shiftMonth(month, 1), locale)
  return (
    <div
      role="status"
      className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-primary/30 bg-primary/5 px-4 py-3"
    >
      <CalendarCheck size={18} className="shrink-0 text-primary" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-foreground">{t('monthClose.bannerTitle', { month: name.charAt(0).toUpperCase() + name.slice(1) })}</p>
        <p className="text-xs text-muted-foreground">{t('monthClose.bannerText', { next })}</p>
      </div>
      <div className="flex items-center gap-2">
        {dismissible && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              try {
                localStorage.setItem(key, '1')
              } catch {
                // private mode: hidden until the page reloads
              }
              setDismissed(key)
            }}
          >
            {t('monthClose.notNow')}
          </Button>
        )}
        <Button asChild size="sm">
          <Link to={`/budgets/close/${month}`}>{t('monthClose.bannerAction', { month: name })}</Link>
        </Button>
      </div>
    </div>
  )
}
