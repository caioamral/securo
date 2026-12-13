import { describe, expect, it } from 'vitest'
import {
  EMPTY_CLASSIFICATION_FORM,
  classificationFormOf,
  classificationPayload,
  isFixedIncome,
  rateLabel,
} from './asset-classes'

describe('rateLabel', () => {
  const read = (indexer: string | null, indexer_pct: number | null, fixed_rate: number | null) =>
    rateLabel({ indexer, indexer_pct, fixed_rate }, 'pt-BR')

  it('says the rate the way a contract reads', () => {
    expect(read('cdi', 110, null)).toBe('110% CDI')
    expect(read('cdi', 100, null)).toBe('100% CDI')
    expect(read('ipca', 100, 6.5)).toBe('IPCA + 6,5%')
    expect(read('cdi', 100, -0.5)).toBe('CDI − 0,5%')
    expect(read('pre', null, 12.4)).toBe('Pré 12,4%')
    expect(read('selic', null, null)).toBe('Selic')
  })

  it('has nothing to say without an indexer or a fixed rate', () => {
    expect(read(null, 110, 6)).toBeNull()
    expect(read('pre', null, null)).toBeNull()
    expect(rateLabel(null)).toBeNull()
  })
})

describe('isFixedIncome', () => {
  it('knows the three fixed income classes', () => {
    expect(isFixedIncome('rf_pos')).toBe(true)
    expect(isFixedIncome('rf_inflation')).toBe(true)
    expect(isFixedIncome('stocks_br')).toBe(false)
    expect(isFixedIncome(null)).toBe(false)
  })
})

describe('classificationPayload', () => {
  it('sends empty fields as null so the holding is derived again', () => {
    expect(classificationPayload(EMPTY_CLASSIFICATION_FORM)).toEqual({
      asset_class: null, indexer: null, indexer_pct: null, fixed_rate: null,
    })
  })

  it('reads the rates, and drops them when no indexer is chosen', () => {
    expect(classificationPayload({ assetClass: '', indexer: 'ipca', indexerPct: '100', fixedRate: '6,5' }))
      .toEqual({ asset_class: null, indexer: 'ipca', indexer_pct: 100, fixed_rate: 6.5 })
    expect(classificationPayload({ assetClass: 'rf_pre', indexer: 'pre', indexerPct: '110', fixedRate: '12' }))
      .toEqual({ asset_class: 'rf_pre', indexer: 'pre', indexer_pct: null, fixed_rate: 12 })
    expect(classificationPayload({ assetClass: 'funds', indexer: '', indexerPct: '110', fixedRate: '2' }))
      .toEqual({ asset_class: 'funds', indexer: null, indexer_pct: null, fixed_rate: null })
  })

  it('fills the form from what was set', () => {
    expect(classificationFormOf({ asset_class: null, indexer: 'cdi', indexer_pct: 110, fixed_rate: null }))
      .toEqual({ assetClass: '', indexer: 'cdi', indexerPct: '110', fixedRate: '' })
  })
})
