import type { NumberChange } from '@/types'

/** How much a figure moved, in percent of what it was; null when it was zero. */
export function percentMoved(change: Pick<NumberChange, 'before' | 'after'>): number | null {
  const before = Number(change.before)
  const after = Number(change.after)
  if (!Number.isFinite(before) || !Number.isFinite(after) || before === 0) return null
  return Math.round(((after - before) / Math.abs(before)) * 100)
}
