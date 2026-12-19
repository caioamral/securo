import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'

export type Order = 'default' | 'date' | 'value'

/** Two chips that order a list by date or by amount; pressing the one that is on goes back to the screen's own order. */
export function OrderToggle({
  value,
  onChange,
  dateLabel = 'common.orderDue',
  testId,
}: {
  value: Order
  onChange: (value: Order) => void
  dateLabel?: 'common.orderDue' | 'common.orderDate'
  testId?: string
}) {
  const { t } = useTranslation()
  return (
    <div role="group" aria-label={t('common.orderBy')} className="flex flex-wrap items-center gap-1.5" data-testid={testId}>
      <span className="text-xs text-muted-foreground">{t('common.orderBy')}</span>
      {([['date', dateLabel], ['value', 'common.orderValue']] as const).map(([key, label]) => (
        <button
          key={key}
          type="button"
          aria-pressed={value === key}
          onClick={() => onChange(value === key ? 'default' : key)}
          className={cn(
            'h-8 rounded-full border px-3 text-xs',
            value === key ? 'border-foreground bg-foreground font-semibold text-background' : 'border-border text-foreground hover:bg-muted',
          )}
        >
          {t(label)}
        </button>
      ))}
    </div>
  )
}
