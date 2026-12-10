import { describe, expect, it } from 'vitest'

import { planMonthOnlyChange } from './budget-settings-utils'
import type { Budget } from '@/types'

const budget = (fields: Partial<Budget>) =>
  ({ id: 'b1', category_id: 'c1', amount: 100, card_amount: 0, month: '2026-01-01', is_recurring: true, ...fields }) as Budget
const base = { categoryId: 'c1', month: '2026-12-01', cardAmount: 0 }

describe('planMonthOnlyChange', () => {
  it('overrides a recurring budget without touching the series', () => {
    expect(planMonthOnlyChange({ ...base, amount: 150, current: budget({}) })).toEqual([
      { type: 'create', data: { category_id: 'c1', amount: 150, card_amount: 0, month: '2026-12-01', is_recurring: false } },
    ])
  })

  it('updates the override the month already has', () => {
    expect(planMonthOnlyChange({ ...base, amount: 0, current: budget({ is_recurring: false }) })).toEqual([
      { type: 'update', id: 'b1', data: { amount: 0, card_amount: 0 } },
    ])
  })

  it('clears one month of a recurring budget', () => {
    expect(planMonthOnlyChange({ ...base, amount: 0, current: budget({}) })).toEqual([
      { type: 'clear', data: { category_id: 'c1', month: '2026-12-01' } },
    ])
  })

  it('plans nothing for an unchanged or still empty month', () => {
    expect(planMonthOnlyChange({ ...base, amount: 100, current: budget({}) })).toEqual([])
    expect(planMonthOnlyChange({ ...base, amount: 0, current: undefined })).toEqual([])
  })
})
