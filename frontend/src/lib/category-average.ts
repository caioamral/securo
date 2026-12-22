import type { CategoryAverage, SpendingByCategory } from '@/types'

/** A category is called unusual above this many times its average, and by at least this much more. */
export const UNUSUAL_RATIO = 2
export const UNUSUAL_FLOOR = 100
export const AVERAGE_ROWS = 6
export const NO_AVERAGE_ROWS = 3

export interface ComparedCategory {
  id: string
  name: string
  total: number
  average: number | null
  monthsWithSpend: number
  unusual: boolean
}

/**
 * The month's spending by category set against each category's average. With an
 * average: the unusual ones first (most money above it first), then the largest.
 * Without one: the largest. The uncategorized bucket has no usual amount and is left out.
 */
export function compareWithAverage(spending: SpendingByCategory[], averages: CategoryAverage[]) {
  const byId = new Map(averages.map((item) => [item.category_id, item]))
  const rows: ComparedCategory[] = spending
    .filter((item) => item.category_id !== null && item.total > 0)
    .map((item) => {
      const found = byId.get(item.category_id as string)
      const average = found?.average && found.average > 0 ? found.average : null
      return {
        id: item.category_id as string,
        name: item.category_name,
        total: item.total,
        average,
        monthsWithSpend: found?.months_with_spend ?? 0,
        unusual: average !== null && item.total > average * UNUSUAL_RATIO && item.total - average >= UNUSUAL_FLOOR,
      }
    })
  const above = (row: ComparedCategory) => (row.unusual ? row.total - (row.average as number) : 0)
  const withAverage = rows.filter((row) => row.average !== null).sort((a, b) => above(b) - above(a) || b.total - a.total)
  const without = rows.filter((row) => row.average === null).sort((a, b) => b.total - a.total)
  const compared = withAverage.slice(0, AVERAGE_ROWS)
  const fresh = without.slice(0, NO_AVERAGE_ROWS)
  return { compared, fresh, others: rows.length - compared.length - fresh.length }
}
