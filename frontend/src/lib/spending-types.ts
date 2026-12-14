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
 * ignored or third-party category is not consumption, so it takes no type.
 */
export function takesSpendingType(category: Pick<Category, 'treat_as_transfer' | 'is_ignored' | 'third_party'>): boolean {
  return !category.treat_as_transfer && !category.is_ignored && !category.third_party
}

/** The scale is ordered, rigid to free: one hue, darkest for fixed, mixed
 *  toward the card so it reads in light and dark; untyped in gray. */
export const SPENDING_TYPE_COLOR: Record<SpendingType | 'untyped', string> = {
  fixed: 'var(--chart-1)',
  essential_variable: 'color-mix(in srgb, var(--chart-1) 72%, var(--card))',
  reducible: 'color-mix(in srgb, var(--chart-1) 48%, var(--card))',
  cuttable: 'color-mix(in srgb, var(--chart-1) 28%, var(--card))',
  untyped: 'var(--chart-muted)',
}

/** The i18n key of a type's name, `untyped` included. */
export function spendingTypeLabelKey(type: SpendingType | 'untyped'): string {
  return type === 'untyped' ? 'spendingType.none' : `spendingType.${SPENDING_TYPE_KEY[type]}`
}
