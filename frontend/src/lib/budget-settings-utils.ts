import type { Budget, BudgetDirection } from '@/types'
import type { BudgetVsActual } from '@/types'
import { readAmountField } from '@/lib/amount-field'

type DecimalAmount = number | string
type BudgetVsActualApiRow = Omit<BudgetVsActual, 'budget_amount' | 'actual_amount' | 'projected_amount' | 'prev_month_amount' | 'projected_prev_month_amount' | 'percentage_used'> & {
  budget_amount: DecimalAmount | null
  actual_amount: DecimalAmount
  projected_amount: DecimalAmount
  prev_month_amount: DecimalAmount
  projected_prev_month_amount: DecimalAmount
  percentage_used: DecimalAmount | null
}

export function normalizeBudgetComparisonRows(rows: BudgetVsActualApiRow[]): BudgetVsActual[] {
  return rows.map((row) => ({
    ...row,
    budget_amount: row.budget_amount === null ? null : Number(row.budget_amount),
    actual_amount: Number(row.actual_amount),
    projected_amount: Number(row.projected_amount),
    prev_month_amount: Number(row.prev_month_amount),
    projected_prev_month_amount: Number(row.projected_prev_month_amount),
    percentage_used: row.percentage_used === null ? null : Number(row.percentage_used),
  }))
}

/** A budget's limit in the viewer's display currency (the API sends decimals as strings). */
export function budgetDisplayAmount(budget: Budget): number {
  return Number(budget.amount_primary ?? budget.amount)
}

/** The part of a budget paid on a card (ADR 0080), in the display currency like the limit. */
export function budgetDisplayCard(budget: Budget): number {
  const amount = Number(budget.amount)
  const card = Number(budget.card_amount ?? 0)
  if (!(amount > 0) || !(card > 0)) return 0
  return Math.round(card * (budgetDisplayAmount(budget) / amount) * 100) / 100
}

export type BudgetOperation =
  | { type: 'create'; data: { category_id: string; amount: number; card_amount?: number; month: string; is_recurring: boolean; direction?: BudgetDirection } }
  | { type: 'update'; id: string; data: { amount: number; card_amount?: number; effective_month?: string } }
  | { type: 'delete'; id: string }

/** Empty or zero removes a budget; invalid, negative, past-the-column values
 *  and more than two decimals are rejected. */
export function parseBudgetDraft(draft: string, locale = 'en-US'): number | null {
  const { value, error } = readAmountField(draft, locale, { allowNegative: false })
  return error === null ? value ?? 0 : null
}

function nextMonth(month: string): string {
  const [year, monthNumber] = month.split('-').map(Number)
  const next = new Date(year, monthNumber, 1)
  return `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-01`
}

/**
 * The API calls that give `categoryId` the budget `amount` in `month`
 * (`YYYY-MM-01`), repeating every month or only this month. `current` is the
 * budget that applies to that month today: a month-only budget or the
 * recurring budget it inherits.
 *
 * A recurring budget changed from this month on keeps earlier months as they
 * were (`effective_month`). Zero-valued rows are overrides/tombstones, so
 * clearing one deletes the override and restores whatever budget it replaced.
 */
export function planBudgetChange({
  categoryId,
  amount,
  cardAmount,
  recurring,
  current,
  series = current ? [current] : [],
  month,
  keepSeries = false,
  direction = 'auto',
}: {
  categoryId: string
  amount: number
  /** The side the budget plans, for a category with separate directions (ADR 0107). */
  direction?: BudgetDirection
  /** The part of `amount` paid on a card; left out, the stored part is kept. */
  cardAmount?: number
  recurring: boolean
  /** With `recurring` off: a one-off for this month that leaves the recurring series running after it. */
  keepSeries?: boolean
  current: Budget | undefined
  series?: Budget[]
  month: string
}): BudgetOperation[] {
  // What the editor shows, so an untouched limit plans no change.
  const currentAmount = current ? budgetDisplayAmount(current) : 0
  const cardUnchanged = cardAmount === undefined || (current ? budgetDisplayCard(current) : 0) === cardAmount
  if (amount > 0 && currentAmount === amount && current?.is_recurring === recurring && cardUnchanged) return []
  const planned = planLimitChange({ categoryId, amount, recurring, current, series, month, currentAmount, keepSeries })
  // A budget created for one side of a category names that side.
  const operations = direction === 'auto'
    ? planned
    : planned.map((operation) =>
      operation.type === 'create' ? ({ ...operation, data: { ...operation.data, direction } } as BudgetOperation) : operation,
    )
  if (cardAmount === undefined || amount === 0) return operations
  // The new limit carries its card part; the calls that end a series (zero) do not.
  return operations.map((operation) =>
    operation.type !== 'delete' && operation.data.amount === amount
      ? ({ ...operation, data: { ...operation.data, card_amount: cardAmount } } as BudgetOperation)
      : operation,
  )
}

function planLimitChange({
  categoryId,
  amount,
  recurring,
  current,
  series,
  month,
  currentAmount,
  keepSeries,
}: {
  categoryId: string
  amount: number
  recurring: boolean
  current: Budget | undefined
  series: Budget[]
  month: string
  currentAmount: number
  keepSeries: boolean
}): BudgetOperation[] {

  if (amount === 0) {
    // Clearing means no budget from the selected month onward. Keep a zero
    // row at the boundary to mask older recurring segments, and remove later
    // segments/overrides so they cannot revive the series.
    const operations: BudgetOperation[] = series
      .filter((budget) => budget.month > month && budget.id !== current?.id)
      .map((budget) => ({ type: 'delete', id: budget.id }))
    if (!current) return operations
    if (current.is_recurring) {
      operations.push({ type: 'update', id: current.id, data: { amount: 0, effective_month: month } })
    } else {
      // Deleting this override would reveal the older recurring amount.
      operations.push({ type: 'update', id: current.id, data: { amount: 0 } })
      const priorRecurring = series
        .filter((budget) => budget.is_recurring && budget.month <= month)
        .sort((left, right) => right.month.localeCompare(left.month))[0]
      if (priorRecurring) {
        // Stop the underlying series after this month as well; otherwise it
        // would reappear once the month-only zero override ends.
        operations.push({ type: 'update', id: priorRecurring.id, data: { amount: 0, effective_month: nextMonth(month) } })
      }
    }
    return operations
  }

  if (recurring) {
    if (current?.is_recurring) {
      return [{ type: 'update', id: current.id, data: { amount, effective_month: month } }]
    }
    return [
      ...(current ? [{ type: 'delete', id: current.id } as const] : []),
      { type: 'create', data: { category_id: categoryId, amount, month, is_recurring: true } },
    ]
  }

  if (current && !current.is_recurring) {
    return [{ type: 'update', id: current.id, data: { amount } }]
  }
  if (keepSeries && current?.is_recurring) {
    // An override beats the recurring row for this month alone.
    return [{ type: 'create', data: { category_id: categoryId, amount, month, is_recurring: false } }]
  }
  if (current?.is_recurring && currentAmount === amount) {
    // Keep this month's amount as a one-off, then stop the recurring series.
    return [
      { type: 'create', data: { category_id: categoryId, amount, month, is_recurring: false } },
      { type: 'update', id: current.id, data: { amount: 0, effective_month: nextMonth(month) } },
    ]
  }
  if (current?.is_recurring) {
    return [
      { type: 'create', data: { category_id: categoryId, amount, month, is_recurring: false } },
      { type: 'update', id: current.id, data: { amount: 0, effective_month: nextMonth(month) } },
    ]
  }
  return [{ type: 'create', data: { category_id: categoryId, amount, month, is_recurring: false } }]
}

export type MonthOnlyOperation =
  | Exclude<BudgetOperation, { type: 'delete' }>
  | { type: 'clear'; data: { category_id: string; month: string } }

/**
 * The calls that give `categoryId` a limit in `month` (`YYYY-MM-01`) and in no
 * other month, for the side-by-side editor. A recurring series is left running:
 * the month gets its own override, and clearing it stores a zero override.
 */
export function planMonthOnlyChange({
  categoryId,
  amount,
  cardAmount,
  current,
  month,
}: {
  categoryId: string
  amount: number
  cardAmount: number
  current: Budget | undefined
  month: string
}): MonthOnlyOperation[] {
  const currentAmount = current ? budgetDisplayAmount(current) : 0
  const currentCard = current && currentAmount > 0 ? budgetDisplayCard(current) : 0
  if (currentAmount === amount && currentCard === cardAmount) return []
  if (current && !current.is_recurring) {
    return [{ type: 'update', id: current.id, data: { amount, card_amount: cardAmount } }]
  }
  if (amount === 0) return [{ type: 'clear', data: { category_id: categoryId, month } }]
  return [{ type: 'create', data: { category_id: categoryId, amount, card_amount: cardAmount, month, is_recurring: false } }]
}
