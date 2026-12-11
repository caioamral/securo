import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { PencilLine, SlidersHorizontal, Sparkles } from 'lucide-react'
import { Hint } from '@/components/ui/tooltip'
import { isSplitByCategory } from '@/lib/category-lines'
import { cn } from '@/lib/utils'
import type { Rule, Transaction } from '@/types'

type OriginSource = Pick<
  Transaction,
  'category' | 'category_source' | 'category_rule_id' | 'has_category_lines' | 'category_lines'
>

/**
 * Who filed the row's category (ADR 0100), shown under it in the list: the
 * rule, as a link that opens it for editing in the rules page, "Manual" or
 * "Agent". Nothing when the row has no category or its origin is unknown.
 *
 * `rules` names the rule; without it (still loading, or the rules module
 * off) the link reads "Rule" alone. `linkToRule` false shows the name with
 * no link, for a workspace without the rules page.
 */
export function CategoryOrigin({
  tx,
  rules,
  linkToRule = true,
  className,
}: {
  tx: OriginSource
  rules?: Rule[]
  linkToRule?: boolean
  className?: string
}) {
  const { t } = useTranslation()
  const categorized = tx.category != null || isSplitByCategory(tx)
  if (!categorized || !tx.category_source) return null

  const base = cn(
    'inline-flex max-w-full items-center gap-1 text-[11px] leading-tight text-muted-foreground',
    className,
  )

  if (tx.category_source === 'rule') {
    if (!tx.category_rule_id) {
      return (
        <span className={base}>
          <SlidersHorizontal className="h-3 w-3 shrink-0" aria-hidden />
          <span className="truncate italic">{t('transactions.categoryOrigin.ruleDeleted')}</span>
        </span>
      )
    }
    const rule = rules?.find((r) => r.id === tx.category_rule_id)
    const name = rule?.name ?? t('transactions.categoryOrigin.rule')
    if (!linkToRule) {
      return (
        <span className={base}>
          <SlidersHorizontal className="h-3 w-3 shrink-0" aria-hidden />
          <span className="truncate">{name}</span>
        </span>
      )
    }
    return (
      <Hint label={t('transactions.categoryOrigin.ruleHint', { name })}>
        <Link
          to={`/rules?rule=${encodeURIComponent(tx.category_rule_id)}`}
          onClick={(e) => e.stopPropagation()}
          aria-label={t('transactions.categoryOrigin.ruleHint', { name })}
          data-testid="category-origin-rule"
          className={cn(base, 'rounded-sm hover:text-primary hover:underline underline-offset-2')}
        >
          <SlidersHorizontal className="h-3 w-3 shrink-0" aria-hidden />
          <span className="truncate">{name}</span>
        </Link>
      </Hint>
    )
  }

  if (tx.category_source === 'manual') {
    return (
      <span className={base} data-testid="category-origin-manual">
        <PencilLine className="h-3 w-3 shrink-0" aria-hidden />
        <span className="truncate">{t('transactions.categoryOrigin.manual')}</span>
      </span>
    )
  }

  if (tx.category_source === 'agent') {
    return (
      <span className={base}>
        <Sparkles className="h-3 w-3 shrink-0" aria-hidden />
        <span className="truncate">{t('transactions.categoryOrigin.agent')}</span>
      </span>
    )
  }

  return null
}
