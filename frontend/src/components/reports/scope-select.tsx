import { useTranslation } from 'react-i18next'

import { cn } from '@/lib/utils'

/** Whose part a report reads (ADR 0178): the person's own, the whole rows, or
 *  what is someone else's. The same control and the same default, "mine", on
 *  every screen that has it. */
export type Scope = 'mine' | 'all' | 'others'

const SCOPES: Scope[] = ['mine', 'all', 'others']

export function ScopeSelect({ value, onChange }: { value: Scope; onChange: (scope: Scope) => void }) {
  const { t } = useTranslation()
  return (
    <div role="group" aria-label={t('reports.scope.label')} className="inline-flex rounded-lg bg-muted p-0.5 text-xs" data-testid="scope-select">
      {SCOPES.map((scope) => (
        <button
          key={scope}
          type="button"
          aria-pressed={value === scope}
          onClick={() => onChange(scope)}
          className={cn('rounded-md px-3 py-1.5', value === scope ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground')}
        >
          {t(`reports.scope.${scope}`)}
        </button>
      ))}
    </div>
  )
}
