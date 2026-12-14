import { describe, expect, it } from 'vitest'
import { ipcaCumulative } from './ipca-cumulative'
import type { MonthlyReturn } from '@/types'

const month = (m: string, ipca: number | null) => ({ month: m, ipca }) as unknown as MonthlyReturn

describe('ipcaCumulative', () => {
  it('joins the end of each month, compounding', () => {
    const items = [month('2026-01-01', 1), month('2026-02-01', 1)]
    const out = ipcaCumulative(items, '2026-01-01', ['2026-01-01', '2026-01-31', '2026-02-28'])
    expect(out[0]).toBe(0)
    expect(out[1]).toBeCloseTo(1, 5)
    expect(out[2]).toBeCloseTo(2.01, 5)
  })

  it('is a straight line between two month ends', () => {
    const out = ipcaCumulative([month('2026-01-01', 2)], '2026-01-01', ['2026-01-16'])
    expect(out[0]).toBeGreaterThan(0.9)
    expect(out[0]).toBeLessThan(1.1)
  })

  it('has no line before any month is published, nor after the last one', () => {
    expect(ipcaCumulative([month('2026-01-01', null)], '2026-01-01', ['2026-01-10'])).toEqual([null])
    expect(ipcaCumulative([month('2026-01-01', 1)], '2026-01-01', ['2026-03-01'])).toEqual([null])
  })
})
