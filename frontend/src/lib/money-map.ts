import type { MoneyMapGroup, MoneyMapNode, MoneyMapResponse, ReportCompositionItem } from '@/types'

/** Something of the map that opens into its transactions. */
export interface MapTarget {
  /** Null for what has no category. */
  title: string | null
  group: MoneyMapGroup
  /** Without it, the whole group. */
  key?: string
  categoryId?: string | null
  amount: number
  /** Drawn on the other side: more money went the opposite way. */
  reversed: boolean
}

export interface MapFlow extends ReportCompositionItem {
  target: MapTarget
}

const LANE: Record<MoneyMapGroup, string> = {
  income: 'income',
  withdrawals: 'withdrawals',
  moved_in: 'moved_in',
  expenses: 'expenses',
  contributions: 'investments',
  moved_out: 'investments',
}

interface Labels {
  contributions: string
  withdrawals: string
  /** The name of a category drawn on the other side. */
  reversed: (name: string) => string
  uncategorized: string
}

const targetOf = (node: MoneyMapNode): MapTarget => ({
  title: node.name,
  group: node.group,
  key: node.key,
  categoryId: node.category_id,
  amount: Number(node.amount),
  reversed: Number(node.amount) < 0,
})

/** The map's nodes as the flows the diagram draws (ADR 0223): money invested
 *  is one flow, and so is money taken back; every other category is its own.
 *  A flow has no negative width, so a category that got back more than it
 *  spent comes in on the other side. */
export function moneyMapFlows(report: MoneyMapResponse, labels: Labels): MapFlow[] {
  const flows: MapFlow[] = []
  for (const group of ['contributions', 'withdrawals'] as const) {
    const amount = Number(report[group])
    if (amount <= 0) continue
    flows.push({
      group: LANE[group],
      key: group,
      label: labels[group],
      value: amount,
      color: '',
      target: { title: labels[group], group, amount, reversed: false },
    })
  }
  for (const node of report.nodes) {
    if (node.group === 'contributions' || node.group === 'withdrawals') continue
    const target = targetOf(node)
    if (!target.amount) continue
    const name = node.name ?? labels.uncategorized
    flows.push({
      group: target.reversed ? (node.group === 'income' ? 'expenses' : 'income') : LANE[node.group],
      key: target.reversed ? `${node.group}-${node.key}` : node.key,
      label: target.reversed ? labels.reversed(name) : name,
      value: Math.abs(target.amount),
      color: node.color ?? '',
      target,
    })
  }
  return flows
}
