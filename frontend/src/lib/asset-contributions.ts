import type { Asset } from '@/types'

/** Whether an asset takes payments linked to it (ADR 0090): one valued by
 *  hand or by what was paid in, never a market-priced, synced or ledger-kept
 *  holding. */
export function takesContributions(asset: Asset): boolean {
  return (
    asset.valuation_method !== 'market_price'
    && asset.source === 'manual'
    && !asset.connection_id
    && (asset.transaction_count ?? 0) === 0
  )
}
