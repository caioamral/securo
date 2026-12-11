import { useTranslation } from 'react-i18next'
import { FlaskConical, RotateCcw } from 'lucide-react'
import { useAuth } from '@/contexts/auth-context'
import { Button } from '@/components/ui/button'

/**
 * Tells a visitor of the public demo (ADR 0101) what they are looking at:
 * fictional data, changes kept only for them, and a way to start over.
 */
export function DemoBanner() {
  const { t } = useTranslation()
  const { user, logout } = useAuth()
  if (!user?.is_demo) return null

  // A full load, not a route change: signing out sends the protected shell
  // to the sign-in page, and that redirect would win over a navigation.
  const restart = () => {
    logout()
    window.location.assign('/demo')
  }

  return (
    <div
      role="note"
      className="border-b border-amber-300/60 bg-amber-50 text-amber-950 dark:border-amber-500/30 dark:bg-amber-950/40 dark:text-amber-100"
    >
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2 text-sm lg:px-6">
        <FlaskConical size={16} className="shrink-0" aria-hidden="true" />
        <p className="min-w-0 flex-1">
          <span className="font-semibold">{t('demo.bannerTitle')}</span>{' '}
          {t('demo.bannerText')}
        </p>
        <Button size="sm" variant="outline" className="h-7 bg-transparent" onClick={restart}>
          <RotateCcw size={13} aria-hidden="true" />
          {t('demo.restart')}
        </Button>
      </div>
    </div>
  )
}
