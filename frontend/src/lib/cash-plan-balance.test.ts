import { describe, expect, it } from 'vitest'

import { balanceSeries } from '@/lib/cash-plan-balance'

const plan = {
  today: '2026-12-02',
  days: [
    { date: '2026-12-01', balance: '10.00', actual: true },
    { date: '2026-12-02', balance: '20.00', actual: true },
    { date: '2026-12-03', balance: '15.00', actual: false },
  ],
  balances_ahead: ['12.00', '-3.00'],
}

describe('balanceSeries', () => {
  it('counts the days ahead from the end of this month, and today joins the two lines', () => {
    expect(balanceSeries(plan)).toEqual([
      { date: '2026-12-01', actual: 10, projected: null },
      { date: '2026-12-02', actual: 20, projected: 20 },
      { date: '2026-12-03', actual: null, projected: 15 },
      { date: '2026-12-04', actual: null, projected: 12 },
      { date: '2026-12-05', actual: null, projected: -3 },
    ])
  })

  it('counts the days back from the first month of the history, across a month end', () => {
    const history = {
      months: [{ month: '2026-11-01' }],
      balances: Array.from({ length: 30 }, (_, i) => `${i}.00`),
    } as unknown as NonNullable<Parameters<typeof balanceSeries>[1]>

    const points = balanceSeries(plan, history)

    expect(points).toHaveLength(35)
    expect(points[0]).toEqual({ date: '2026-11-01', actual: 0, projected: null })
    expect(points[29]).toEqual({ date: '2026-11-30', actual: 29, projected: null })
    expect(points[30].date).toBe('2026-12-01')
  })

  it('is empty without the days of this month', () => {
    expect(balanceSeries({ today: '2026-12-02', days: [] })).toEqual([])
  })
})
