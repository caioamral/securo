import type { MoneyMapGroup, MoneyMapNode, MoneyMapResponse, ReportCompositionItem } from '@/types'

/** Something of the map that opens into its transactions. */
export interface MapTarget {
  /** Null for what has no category. */
  title: string | null
  group: MoneyMapGroup
  /** Without it, the whole group. */
  key?: string
  /** One category of the node. */
  category?: string
  /** The categories of a spending type or nature: they are listed first. */
  inside?: MapTarget[]
  categoryId?: string | null
  amount: number
  /** The part of `amount` still to come. */
  forecast: number
  /** Drawn on the other side: more money went the opposite way. */
  reversed: boolean
}

export interface MapFlow extends ReportCompositionItem {
  target: MapTarget
}

/** The nodes that are people, not categories (ADR 0230). */
export const isPeople = (group: MoneyMapGroup) => group === 'paid_back' || group === 'advanced'

// Where a node with more money the opposite way is drawn.
const REVERSED_LANE: Partial<Record<MoneyMapGroup, string>> = {
  income: 'expenses',
  paid_back: 'people_out',
  advanced: 'people_in',
}

const LANE: Record<MoneyMapGroup, string> = {
  income: 'income',
  withdrawals: 'withdrawals',
  moved_in: 'moved_in',
  expenses: 'expenses',
  contributions: 'investments',
  moved_out: 'investments',
  paid_back: 'people_in',
  advanced: 'people_out',
}

interface Labels {
  contributions: string
  withdrawals: string
  /** The name of a category drawn on the other side. */
  reversed: (name: string) => string
  uncategorized: string
  /** The name of a person's node; null for a reimbursement, which names no one. */
  person: (group: MoneyMapGroup, name: string | null) => string
  /** The name of a spending type or nature. */
  grouped: (key: string) => string
}

function targetOf(node: MoneyMapNode, labels: Labels): MapTarget {
  const amount = Number(node.amount)
  const target = { group: node.group, key: node.key, amount, forecast: Number(node.forecast ?? 0), reversed: amount < 0 }
  if (isPeople(node.group)) return { ...target, title: labels.person(node.group, node.name) }
  if (!node.categories.length) return { ...target, title: node.name, categoryId: node.category_id }
  return {
    ...target,
    title: labels.grouped(node.key),
    // Seen from the node's side, so they add up to it.
    inside: node.categories.map((category) => ({
      ...target, title: category.name, category: category.key, amount: Number(category.amount),
      forecast: Number(category.forecast ?? 0),
    })),
  }
}

/** How much of a flow's width is forecast: a refund can leave it on the other
 *  side of zero, or past the whole. */
const forecastWidth = (target: MapTarget) =>
  Math.min(Math.max(target.reversed ? -target.forecast : target.forecast, 0), Math.abs(target.amount))

/** The map's nodes as the flows the diagram draws (ADR 0223): money invested
 *  is one flow, and so is money taken back; every other category is its own.
 *  A spending type or nature is one flow with its categories inside (ADR 0226).
 *  A flow has no negative width, so a category that got back more than it
 *  spent comes in on the other side. */
export function moneyMapFlows(report: MoneyMapResponse, labels: Labels): MapFlow[] {
  const flows: MapFlow[] = []
  for (const group of ['contributions', 'withdrawals'] as const) {
    const amount = Number(report[group])
    if (amount <= 0) continue
    const forecast = Number(report.forecast?.[group] ?? 0)
    const target = { title: labels[group], group, amount, forecast, reversed: false }
    flows.push({
      group: LANE[group],
      key: group,
      label: labels[group],
      value: amount,
      color: '',
      forecast: forecastWidth(target),
      target,
    })
  }
  for (const node of report.nodes) {
    if (node.group === 'contributions' || node.group === 'withdrawals') continue
    const target = targetOf(node, labels)
    if (!target.amount) continue
    const name = target.title ?? labels.uncategorized
    flows.push({
      group: target.reversed ? (REVERSED_LANE[node.group] ?? 'income') : LANE[node.group],
      key: target.reversed || isPeople(node.group) ? `${node.group}-${node.key}` : node.key,
      label: target.reversed ? labels.reversed(name) : name,
      value: Math.abs(target.amount),
      color: node.color ?? '',
      forecast: forecastWidth(target),
      target,
    })
  }
  return flows
}
