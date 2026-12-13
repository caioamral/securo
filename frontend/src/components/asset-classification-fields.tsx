// Class, indexer and contracted rate in the asset form (ADR 0132). Left on
// "automatic", the holding reads as the bank's report, its type or its name
// say, shown next to the choice.
import { useTranslation } from 'react-i18next'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  ASSET_CLASSES,
  INDEXERS,
  INDEXER_LABELS,
  isFixedIncome,
  rateLabel,
  type ClassificationForm,
  type IndexerName,
} from '@/lib/asset-classes'
import type { AssetClassification } from '@/types'

const SELECT_CLASS =
  'bg-card border border-border focus:outline-none focus:ring-2 focus:ring-primary px-3 py-2 rounded-lg text-foreground text-sm w-full'

export function AssetClassificationFields({
  value,
  onChange,
  derived,
}: {
  value: ClassificationForm
  onChange: (next: ClassificationForm) => void
  /** What the holding reads as today, when editing one. */
  derived?: AssetClassification | null
}) {
  const { t, i18n } = useTranslation()
  const set = (patch: Partial<ClassificationForm>) => onChange({ ...value, ...patch })
  const derivedFromElsewhere = derived && derived.source !== 'manual' ? derived : null
  const effectiveClass = value.assetClass || derived?.asset_class || ''
  const showRates = !!value.indexer || isFixedIncome(effectiveClass)
  const derivedRate = derivedFromElsewhere ? rateLabel(derivedFromElsewhere, i18n.language) : null

  return (
    <div className="space-y-3 rounded-lg border border-border p-3">
      <div className="grid grid-cols-2 gap-4">
        <div className="space-y-2">
          <Label htmlFor="asset-class">{t('assets.classification.class')}</Label>
          <select
            id="asset-class"
            className={SELECT_CLASS}
            value={value.assetClass}
            onChange={e => set({ assetClass: e.target.value })}
          >
            <option value="">
              {derivedFromElsewhere
                ? t('assets.classification.automaticAs', { value: t(`assets.classes.${derivedFromElsewhere.asset_class}`) })
                : t('assets.classification.automatic')}
            </option>
            {ASSET_CLASSES.map(c => (
              <option key={c} value={c}>{t(`assets.classes.${c}`)}</option>
            ))}
          </select>
        </div>
        {showRates && (
          <div className="space-y-2">
            <Label htmlFor="asset-indexer">{t('assets.classification.indexer')}</Label>
            <select
              id="asset-indexer"
              className={SELECT_CLASS}
              value={value.indexer}
              onChange={e => set({ indexer: e.target.value })}
            >
              <option value="">
                {derivedRate
                  ? t('assets.classification.automaticAs', { value: derivedRate })
                  : t('assets.classification.automatic')}
              </option>
              {INDEXERS.map(i => (
                <option key={i} value={i}>{INDEXER_LABELS[i as IndexerName]}</option>
              ))}
            </select>
          </div>
        )}
      </div>
      {showRates && value.indexer && (
        <div className="grid grid-cols-2 gap-4">
          {value.indexer !== 'pre' && (
            <div className="space-y-2">
              <Label htmlFor="asset-indexer-pct">{t('assets.classification.indexerPct')}</Label>
              <Input
                id="asset-indexer-pct"
                type="number" step="0.01" min="0" max="1000" placeholder="100"
                value={value.indexerPct}
                onChange={e => set({ indexerPct: e.target.value })}
              />
            </div>
          )}
          <div className="space-y-2">
            <Label htmlFor="asset-fixed-rate">
              {value.indexer === 'pre' ? t('assets.classification.fixedRate') : t('assets.classification.spread')}
            </Label>
            <Input
              id="asset-fixed-rate"
              type="number" step="0.01" min="-100" max="1000"
              value={value.fixedRate}
              onChange={e => set({ fixedRate: e.target.value })}
            />
          </div>
        </div>
      )}
      <p className="text-[11px] text-muted-foreground">{t('assets.classification.hint')}</p>
    </div>
  )
}
