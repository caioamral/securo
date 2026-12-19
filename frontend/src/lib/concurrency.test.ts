import { describe, expect, it } from 'vitest'
import { mapWithLimit } from './concurrency'

describe('mapWithLimit', () => {
  it('never runs more than the limit at once and keeps the order of the items', async () => {
    let running = 0
    let peak = 0
    const out = await mapWithLimit([1, 2, 3, 4, 5, 6], 2, async (n) => {
      running += 1
      peak = Math.max(peak, running)
      await new Promise((resolve) => setTimeout(resolve, 5 * (7 - n)))
      running -= 1
      return n * 10
    })
    expect(out).toEqual([10, 20, 30, 40, 50, 60])
    expect(peak).toBe(2)
  })

  it('answers an empty list and rejects when one call fails', async () => {
    expect(await mapWithLimit([], 2, async () => 1)).toEqual([])
    await expect(mapWithLimit([1, 2, 3], 2, async (n) => { if (n === 2) throw new Error('boom'); return n })).rejects.toThrow('boom')
  })
})
