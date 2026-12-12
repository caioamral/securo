import type { Category, SpendingType } from '@/types'

/** The scale, from the most rigid to the freest (ADR 0119). */
export const SPENDING_TYPES: readonly SpendingType[] = [
  'fixed',
  'essential_variable',
  'reducible',
  'cuttable',
] as const

/** i18n keys, under `spendingType`. */
export const SPENDING_TYPE_KEY: Record<SpendingType, string> = {
  fixed: 'fixed',
  essential_variable: 'essentialVariable',
  reducible: 'reducible',
  cuttable: 'cuttable',
}

/**
 * Whether a category's spending can be classified: money under a transfer-like
 * or ignored category is not consumption, so it takes no type.
 */
export function takesSpendingType(category: Pick<Category, 'treat_as_transfer' | 'is_ignored'>): boolean {
  return !category.treat_as_transfer && !category.is_ignored
}
