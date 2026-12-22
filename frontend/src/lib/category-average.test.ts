import { describe, expect, it } from 'vitest'

import { compareWithAverage } from '@/lib/category-average'
import type { CategoryAverage, SpendingByCategory } from '@/types'

const spent = (id: string | null, total: number): SpendingByCategory =>
  ({ category_id: id, category_name: id ?? 'none', category_icon: 'tag', category_color: '#000', total, projected_total: total, percentage: 0 })
const usual = (id: string, average: number | null, months = 6): CategoryAverage => ({ category_id: id, average, months_with_spend: months })

describe('compareWithAverage', () => {
  it('calls a category unusual only above twice its average and by 100 or more', () => {
    const { compared } = compareWithAverage(
      [spent('double', 600), spent('over', 601), spent('small', 90), spent('floor', 140)],
      [usual('double', 300), usual('over', 300), usual('small', 20), usual('floor', 40)],
    )
    expect(Object.fromEntries(compared.map((row) => [row.id, row.unusual]))).toEqual({ double: false, over: true, small: false, floor: true })
  })

  it('lists the unusual ones first, then the largest', () => {
    const { compared } = compareWithAverage(
      [spent('rent', 8000), spent('trip', 1200), spent('car', 1700), spent('food', 1400)],
      [usual('rent', 8000), usual('trip', 300), usual('car', 500), usual('food', 1400)],
    )
    expect(compared.map((row) => row.id)).toEqual(['car', 'trip', 'rent', 'food'])
  })

  it('keeps those with no average apart and counts what is not listed', () => {
    const spending = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => spent(`a${n}`, n * 10))
    const { compared, fresh, others } = compareWithAverage(
      [...spending, spent('two', 500), spent('new', 900), spent(null, 9999), spent('refunded', 0)],
      [...spending.map((item) => usual(item.category_id as string, 50)), usual('two', null, 2)],
    )
    expect(compared).toHaveLength(6)
    expect(fresh.map((row) => [row.id, row.monthsWithSpend])).toEqual([['new', 0], ['two', 2]])
    expect(others).toBe(2)
  })
})
