// What a holding is (ADR 0132): the classes and indexers the backend knows,
// in `app/services/asset_classification.py`.
import type { AssetClassification } from '@/types'

export const ASSET_CLASSES = [
  'rf_pos', 'rf_pre', 'rf_inflation', 'stocks_br', 'reits_br', 'stocks_intl', 'funds',
  'pension', 'crypto', 'real_estate', 'in_payment', 'vehicle', 'other',
] as const
export type AssetClassName = (typeof ASSET_CLASSES)[number]

/** The classes a target allocation can name: the portfolio's, not property,
 * vehicles or what is still being paid off (ADR 0135). */
export const TARGET_CLASSES = ASSET_CLASSES.filter(
  c => c !== 'real_estate' && c !== 'in_payment' && c !== 'vehicle',
)

export const INDEXERS = ['cdi', 'selic', 'ipca', 'igpm', 'pre'] as const
export type IndexerName = (typeof INDEXERS)[number]

const FIXED_INCOME: ReadonlySet<string> = new Set(['rf_pos', 'rf_pre', 'rf_inflation'])

export function isFixedIncome(assetClass: string | null | undefined): boolean {
  return !!assetClass && FIXED_INCOME.has(assetClass)
}

export const INDEXER_LABELS: Record<IndexerName, string> = {
  cdi: 'CDI', selic: 'Selic', ipca: 'IPCA', igpm: 'IGP-M', pre: 'Pré',
}

function rateText(value: number, locale: string): string {
  return value.toLocaleString(locale, { maximumFractionDigits: 2 })
}

/** The contracted rate as people say it: "110% CDI", "IPCA + 6%", "Pré 12%". */
export function rateLabel(
  classification: Pick<AssetClassification, 'indexer' | 'indexer_pct' | 'fixed_rate'> | null | undefined,
  locale = 'pt-BR',
): string | null {
  if (!classification?.indexer) return null
  const indexer = classification.indexer as IndexerName
  const name = INDEXER_LABELS[indexer] ?? indexer.toUpperCase()
  const pct = classification.indexer_pct
  const spread = classification.fixed_rate
  if (indexer === 'pre') {
    return spread != null ? `${name} ${rateText(spread, locale)}%` : null
  }
  const head = pct != null && pct !== 100 ? `${rateText(pct, locale)}% ${name}` : name
  if (spread != null && spread !== 0) {
    return `${head} ${spread > 0 ? '+' : '−'} ${rateText(Math.abs(spread), locale)}%`
  }
  return pct != null ? `${rateText(pct, locale)}% ${name}` : name
}

// The asset form's fields, as text, and what the API takes from them.
export interface ClassificationForm {
  assetClass: string
  indexer: string
  indexerPct: string
  fixedRate: string
}

export const EMPTY_CLASSIFICATION_FORM: ClassificationForm = {
  assetClass: '', indexer: '', indexerPct: '', fixedRate: '',
}

export function classificationFormOf(asset: {
  asset_class?: string | null
  indexer?: string | null
  indexer_pct?: number | null
  fixed_rate?: number | null
}): ClassificationForm {
  return {
    assetClass: asset.asset_class ?? '',
    indexer: asset.indexer ?? '',
    indexerPct: asset.indexer_pct?.toString() ?? '',
    fixedRate: asset.fixed_rate?.toString() ?? '',
  }
}

/** The fields as the API takes them; an empty field goes back to being derived. */
export function classificationPayload(form: ClassificationForm) {
  const number = (value: string) => (value.trim() === '' ? null : parseFloat(value.replace(',', '.')))
  return {
    asset_class: form.assetClass || null,
    indexer: form.indexer || null,
    indexer_pct: !form.indexer || form.indexer === 'pre' ? null : number(form.indexerPct),
    fixed_rate: form.indexer ? number(form.fixedRate) : null,
  }
}
