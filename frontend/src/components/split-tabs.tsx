import { useTranslation } from 'react-i18next'
import { NavLink } from 'react-router-dom'

import { cn } from '@/lib/utils'

/** Splits are one page: with single people (`/people`) and in groups (`/groups`). */
export function SplitTabs() {
  const { t } = useTranslation()
  const tab = ({ isActive }: { isActive: boolean }) =>
    cn(
      'rounded-md px-3 py-1.5 text-xs font-medium transition-colors',
      isActive ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground',
    )
  return (
    <nav aria-label={t('nav.people')} className="mb-4 inline-flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-0.5">
      <NavLink to="/people" className={tab}>{t('splits.tabPeople')}</NavLink>
      <NavLink to="/groups" className={tab}>{t('splits.tabGroups')}</NavLink>
    </nav>
  )
}
