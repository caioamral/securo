import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { categories as categoriesApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { invalidateCategoryQueries } from '@/lib/invalidate-queries'
import { SPENDING_TYPES, SPENDING_TYPE_KEY, takesSpendingType } from '@/lib/spending-types'
import { cn } from '@/lib/utils'
import { CategoryIcon } from '@/components/category-icon'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import type { Category, CategoryGroup, SpendingType } from '@/types'

type Choice = SpendingType | null

/** The scale's levels plus "not classified", as one row of buttons. */
export function SpendingTypeSegments({
  value,
  onChange,
  disabled,
  label,
}: {
  value: Choice
  onChange: (value: Choice) => void
  disabled?: boolean
  label: string
}) {
  const { t } = useTranslation()
  const choices: Choice[] = [...SPENDING_TYPES, null]
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1">
      {choices.map((choice) => {
        const selected = value === choice
        return (
          <button
            key={choice ?? 'none'}
            type="button"
            aria-pressed={selected}
            disabled={disabled}
            onClick={() => onChange(choice)}
            className={cn(
              'rounded-md border px-2 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-60',
              selected
                ? 'border-primary bg-primary text-primary-foreground'
                : 'border-muted-foreground/60 text-muted-foreground enabled:hover:bg-muted enabled:hover:text-foreground',
            )}
          >
            {choice ? t(`spendingType.${SPENDING_TYPE_KEY[choice]}`) : t('spendingType.none')}
          </button>
        )
      })}
    </div>
  )
}

/**
 * "Classify spending": every category whose spending counts as consumption,
 * by group, each with the scale's buttons. A click saves (ADR 0119).
 */
export function SpendingTypeClassifier({
  open,
  onOpenChange,
  groups,
  ungrouped,
  canWrite,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  groups: CategoryGroup[]
  ungrouped: Category[]
  canWrite: boolean
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  // What was clicked, shown at once while the save runs.
  const [chosen, setChosen] = useState<Record<string, Choice>>({})

  const save = useMutation({
    mutationFn: ({ id, spending_type }: { id: string; spending_type: Choice }) =>
      categoriesApi.update(id, { spending_type }),
    onSuccess: () => invalidateCategoryQueries(queryClient),
    onError: (err: unknown, variables) => {
      setChosen((prev) => {
        const next = { ...prev }
        delete next[variables.id]
        return next
      })
      toast.error(extractApiError(err, t('common.error')))
    },
  })

  const classifiable = (cats: Category[]) => cats.filter((c) => !c.is_hidden && takesSpendingType(c))
  const sections = [
    ...groups
      .filter((g) => !g.is_hidden)
      .map((g) => ({ id: g.id, name: g.name, categories: classifiable(g.categories) })),
    { id: 'none', name: t('groups.noGroup'), categories: classifiable(ungrouped) },
  ].filter((s) => s.categories.length > 0)

  const all = sections.flatMap((s) => s.categories)
  const valueOf = (c: Category): Choice => (c.id in chosen ? chosen[c.id] : (c.spending_type ?? null))
  const unclassified = all.filter((c) => valueOf(c) === null).length

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t('spendingType.classifyTitle')}</DialogTitle>
          <DialogDescription>{t('spendingType.classifyDescription')}</DialogDescription>
        </DialogHeader>
        <dl className="grid shrink-0 gap-x-4 gap-y-1 rounded-lg bg-muted/50 p-3 text-xs sm:grid-cols-2">
          {SPENDING_TYPES.map((type) => (
            <div key={type}>
              <dt className="inline font-semibold text-foreground">{t(`spendingType.${SPENDING_TYPE_KEY[type]}`)}: </dt>
              <dd className="inline text-muted-foreground">{t(`spendingType.${SPENDING_TYPE_KEY[type]}Hint`)}</dd>
            </div>
          ))}
        </dl>
        <p className="shrink-0 text-xs text-muted-foreground" aria-live="polite">
          {unclassified > 0
            ? t('spendingType.unclassifiedCount', { count: unclassified })
            : t('spendingType.allClassified')}
        </p>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pe-2">
          {sections.map((section) => (
            <section key={section.id}>
              <h3 className="mb-1 text-sm font-semibold text-foreground">{section.name}</h3>
              <ul className="divide-y divide-border">
                {section.categories.map((cat) => (
                  <li key={cat.id} className="flex flex-col gap-2 py-2 sm:flex-row sm:items-center sm:justify-between">
                    <span className="flex min-w-0 items-center gap-2">
                      <CategoryIcon icon={cat.icon} color={cat.color} size="sm" />
                      <span className="truncate text-sm">{cat.name}</span>
                    </span>
                    <SpendingTypeSegments
                      label={t('spendingType.forCategory', { name: cat.name })}
                      value={valueOf(cat)}
                      disabled={!canWrite}
                      onChange={(value) => {
                        if (value === valueOf(cat)) return
                        setChosen((prev) => ({ ...prev, [cat.id]: value }))
                        save.mutate({ id: cat.id, spending_type: value })
                      }}
                    />
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
        <p className="shrink-0 border-t pt-3 text-xs text-muted-foreground">{t('spendingType.notConsumptionNote')}</p>
      </DialogContent>
    </Dialog>
  )
}
