// Relative, not aliased: this file is pulled into the node test project.
import type { Rule, RuleCondition, RuleConditionNode } from '../types'

/** Same as the rule engine: case and accents do not matter. */
const normalize = (text: string) => text.normalize('NFD').replace(/[̀-ͯ]/g, '').toUpperCase()

const leaves = (nodes: RuleConditionNode[]): RuleCondition[] =>
  nodes.flatMap((n) => ('conditions' in n ? n.conditions : [n]))

/**
 * Whether changing a transaction's category should offer a rule that keeps
 * doing it: only for a new, non-empty category that no active rule already
 * gives this description.
 */
export function shouldOfferRule(
  tx: { description: string; category_id: string | null },
  nextCategoryId: string | null | undefined,
  rules: Rule[],
): boolean {
  if (!nextCategoryId || nextCategoryId === tx.category_id || !tx.description.trim()) return false
  const description = normalize(tx.description)
  return !rules.some(
    (rule) =>
      rule.is_active &&
      rule.actions.some((a) => a.op === 'set_category' && a.value === nextCategoryId) &&
      leaves(rule.conditions).some(
        (c) => c.field === 'description' && c.op === 'contains' && description.includes(normalize(String(c.value))),
      ),
  )
}
