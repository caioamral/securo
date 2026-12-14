import type { BenchmarkMatch } from '@/types'

/** The colors of the extra indices on the Analysis chart, in the order they were added. */
export const EXTRA_COLORS = ['#EC4899', '#0EA5E9', '#8B5CF6', '#14B8A6']

export const keyOf = (item: Pick<BenchmarkMatch, 'provider' | 'symbol'>) => `${item.provider}:${item.symbol}`
