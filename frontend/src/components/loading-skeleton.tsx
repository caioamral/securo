import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'

/**
 * A region that is still loading: announced once to screen readers and
 * drawn with placeholders in the shape of what will come. A list shows its
 * empty state only after its query answered, never while it is still on its
 * way, or a person who has data reads that they have none.
 */
export function LoadingRegion({
  children,
  className,
  testId,
}: {
  children: ReactNode
  className?: string
  /** Lets a test tell which screen's placeholder is on. */
  testId?: string
}) {
  const { t } = useTranslation()
  return (
    <div role="status" aria-busy="true" aria-live="polite" className={className} data-testid={testId}>
      <span className="sr-only">{t('common.loading')}</span>
      {children}
    </div>
  )
}

/** Rows of a list: an optional icon, two lines of text and an amount. */
export function SkeletonRows({
  rows = 4,
  icon = true,
  trailing = true,
  className,
  rowClassName = 'px-5 py-3',
  iconClassName = 'h-8 w-8 rounded-full',
}: {
  rows?: number
  icon?: boolean
  /** Size and shape of the icon, for lists whose icon is a square tile. */
  iconClassName?: string
  trailing?: boolean
  className?: string
  rowClassName?: string
}) {
  // Uneven widths, so the placeholder reads as text rather than as stripes.
  const widths = ['w-2/5', 'w-1/2', 'w-1/3', 'w-2/5', 'w-1/4', 'w-1/2']
  return (
    <div className={cn('divide-y divide-border', className)}>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className={cn('flex items-center gap-3', rowClassName)}>
          {icon && <Skeleton className={cn('shrink-0', iconClassName)} />}
          <div className="min-w-0 flex-1 space-y-2">
            <Skeleton className={cn('h-3.5', widths[i % widths.length])} />
            <Skeleton className="h-3 w-1/4" />
          </div>
          {trailing && <Skeleton className="h-3.5 w-16 shrink-0" />}
        </div>
      ))}
    </div>
  )
}

/** A table's header and rows, one bar per column. */
export function SkeletonTable({
  columns,
  rows = 5,
  className,
}: {
  /** One width class per column, e.g. `['w-1/3', 'w-20']`. */
  columns: string[]
  rows?: number
  className?: string
}) {
  return (
    <div className={cn('px-4 sm:px-5', className)}>
      <div className="flex items-center gap-4 border-b border-border py-3">
        {columns.map((w, i) => (
          <Skeleton key={i} className={cn('h-2.5', w)} />
        ))}
      </div>
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} className="flex items-center gap-4 border-b border-border py-3.5 last:border-0">
          {columns.map((w, i) => (
            <Skeleton key={i} className={cn(i === 0 ? 'h-3.5' : 'h-3', w)} />
          ))}
        </div>
      ))}
    </div>
  )
}

/** A report's shape: a row of figures, then a chart, rows, or both. */
export function SkeletonReport({
  figures = 3,
  chart = false,
  rows = 0,
  className,
}: {
  figures?: number
  chart?: boolean
  rows?: number
  className?: string
}) {
  return (
    <div className={cn('space-y-4', className)}>
      {figures > 0 && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {Array.from({ length: figures }, (_, i) => (
            <div
              key={i}
              className={cn('space-y-2 rounded-xl border border-border bg-card p-4', i === 2 && 'hidden sm:block')}
            >
              <Skeleton className="h-3 w-1/2" />
              <Skeleton className="h-6 w-3/4" />
            </div>
          ))}
        </div>
      )}
      {chart && (
        <div className="flex h-56 items-end gap-2 rounded-xl border border-border bg-card p-5">
          {[55, 70, 45, 80, 60, 90, 65, 75, 50, 85, 70, 60].map((h, i) => (
            <Skeleton key={i} className="flex-1 rounded-sm" style={{ height: `${h}%` }} />
          ))}
        </div>
      )}
      {rows > 0 && (
        <div className="divide-y divide-border rounded-xl border border-border bg-card">
          {Array.from({ length: rows }, (_, i) => (
            <div key={i} className="flex items-center gap-4 px-5 py-3">
              <Skeleton className={cn('h-3.5', ['w-1/4', 'w-1/5', 'w-1/3', 'w-1/4'][i % 4])} />
              <Skeleton className="h-2 flex-1 rounded-full" />
              <Skeleton className="h-3.5 w-20 shrink-0" />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
