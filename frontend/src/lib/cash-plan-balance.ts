import type { CashPlan, CashPlanHistory } from '@/types'

export interface BalancePoint {
  date: string
  /** Up to today: what the accounts held. */
  actual: number | null
  /** From today on: the plan's projection. Today carries both, so the lines meet. */
  projected: number | null
}

/** `iso` moved by `n` days, as a date string (UTC, so no clock change shifts it). */
const addDays = (iso: string, n: number) => new Date(Date.parse(iso.slice(0, 10)) + n * 86_400_000).toISOString().slice(0, 10)

/** The money in the accounts day by day: the months already over (when asked
 *  for), this month, and the months ahead. Outside this month the balances come
 *  as one figure a day, in order, so their dates are counted from where each
 *  list starts (ADR 0218). */
export function balanceSeries(
  plan: Pick<CashPlan, 'today' | 'days' | 'balances_ahead'>,
  history?: Pick<CashPlanHistory, 'months' | 'balances'>,
): BalancePoint[] {
  const first = history?.months[0]?.month
  const before = first
    ? (history?.balances ?? []).map((v, i) => ({ date: addDays(first, i), actual: Number(v), projected: null }))
    : []
  const now = plan.days.map((d) => ({
    date: d.date,
    actual: d.actual ? Number(d.balance) : null,
    projected: !d.actual || d.date === plan.today ? Number(d.balance) : null,
  }))
  const last = plan.days.at(-1)?.date
  const ahead = last
    ? (plan.balances_ahead ?? []).map((v, i) => ({ date: addDays(last, i + 1), actual: null, projected: Number(v) }))
    : []
  return [...before, ...now, ...ahead]
}
