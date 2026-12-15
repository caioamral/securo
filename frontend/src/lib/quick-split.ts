import type { TransactionSplitsInput } from '@/types'

/** One person picked for a split, with the percentage they owe (as typed). */
export interface QuickSplitRow {
  memberId: string
  percent: string
}

/** Percentages are kept in hundredths of a percent so sums stay exact. */
const toBasisPoints = (percent: string): number => {
  const n = Number(percent.replace(',', '.'))
  return Number.isFinite(n) && n > 0 ? Math.round(n * 100) : 0
}

export interface QuickSplitResult {
  /** True when the rows can be saved. */
  valid: boolean
  /** What stays with you, in percent (0 to 100). */
  selfPercent: number
  /** The payload for the transaction, or null when nothing is split. */
  value: TransactionSplitsInput | null
}

/**
 * Turns the people picked (each with the share they owe) into the split the
 * API takes. Your own share is whatever is left of 100%: it is sent as your
 * own member when it is above zero and left out otherwise, so "100% Ana"
 * sends only Ana.
 */
export function buildQuickSplit(
  rows: QuickSplitRow[],
  selfMemberId: string | null,
): QuickSplitResult {
  const parts = rows.map((r) => ({ id: r.memberId, bp: toBasisPoints(r.percent) }))
  if (parts.length === 0) return { valid: true, selfPercent: 100, value: null }

  const seen = new Set(parts.map((p) => p.id))
  const total = parts.reduce((sum, p) => sum + p.bp, 0)
  const valid =
    seen.size === parts.length &&
    parts.every((p) => p.bp > 0 && p.bp <= 10000) &&
    total <= 10000 &&
    (total === 10000 || selfMemberId !== null)
  const selfBp = Math.max(10000 - total, 0)
  if (!valid) return { valid: false, selfPercent: selfBp / 100, value: null }

  const splits = parts.map((p) => ({ group_member_id: p.id, share_pct: p.bp / 100 }))
  if (selfBp > 0 && selfMemberId) {
    splits.unshift({ group_member_id: selfMemberId, share_pct: selfBp / 100 })
  }
  return { valid: true, selfPercent: selfBp / 100, value: { share_type: 'percent', splits } }
}

/** The amount a percentage of a transaction comes to, in cents, rounded. */
export function shareOf(amount: number, percent: string): number {
  return Math.round(Math.abs(amount) * toBasisPoints(percent) / 100) / 100
}

/** Rebuilds the rows from a saved split, leaving out your own share. */
export function rowsFromSplit(
  value: TransactionSplitsInput | null,
  selfMemberId: string | null,
): QuickSplitRow[] {
  return (value?.splits ?? [])
    .filter((s) => s.group_member_id !== selfMemberId)
    .map((s) => ({ memberId: s.group_member_id, percent: String(Number(s.share_pct ?? 0)) }))
}

/**
 * What is still free to hand out, in percent (0 to 100), leaving out one
 * row (the one being edited) so its own value does not count against it.
 */
export function remainingPercent(rows: QuickSplitRow[], exceptMemberId?: string): number {
  const used = rows
    .filter((r) => r.memberId !== exceptMemberId)
    .reduce((sum, r) => sum + toBasisPoints(r.percent), 0)
  return Math.max(10000 - used, 0) / 100
}
