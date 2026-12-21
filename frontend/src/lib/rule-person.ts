import type { RuleAction } from '@/types'

/** The member and, for a part of the row, the percent a person action carries
 * (ADR 0182): the value is a member id, or `{ member_id, percent }`. */
export function personTarget(value: RuleAction['value']): { memberId: string; percent: number | null } {
  if (typeof value === 'string') return { memberId: value, percent: null }
  if (!value || !('member_id' in value)) return { memberId: '', percent: null }
  return { memberId: value.member_id ?? '', percent: value.percent ?? null }
}

/** The value to store for a member and an optional percent; a whole row stays
 * a plain id, as before. */
export function personValue(memberId: string, percent: number | null): RuleAction['value'] {
  return percent !== null && percent > 0 && percent < 100 && memberId
    ? { member_id: memberId, percent }
    : memberId
}
