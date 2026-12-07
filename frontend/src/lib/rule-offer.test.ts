import { describe, expect, it } from 'vitest'

import type { Rule } from '../types'
import { shouldOfferRule } from './rule-offer'

const rule = (value: string, category: string, extra: Partial<Rule> = {}): Rule => ({
  id: value, user_id: 'u', name: value, conditions_op: 'and', priority: 0, is_active: true,
  conditions: [{ field: 'description', op: 'contains', value }],
  actions: [{ op: 'set_category', value: category }],
  ...extra,
})
const tx = { description: 'SUPERMERCADO KOCH 12', category_id: 'old' }

describe('shouldOfferRule', () => {
  it('offers when the category changes and no rule covers it', () => {
    expect(shouldOfferRule(tx, 'market', [])).toBe(true)
  })

  it('does not offer for an unchanged or cleared category', () => {
    expect(shouldOfferRule(tx, 'old', [])).toBe(false)
    expect(shouldOfferRule(tx, null, [])).toBe(false)
    expect(shouldOfferRule(tx, '', [])).toBe(false)
  })

  it('does not offer when a rule already gives this description that category', () => {
    expect(shouldOfferRule(tx, 'market', [rule('koch', 'market')])).toBe(false)
    // Case and accents are ignored, as the rule engine does.
    expect(shouldOfferRule({ description: 'Padaria São João', category_id: null }, 'bakery', [rule('sao joao', 'bakery')])).toBe(false)
  })

  it('still offers when the matching rule sets another category or is off', () => {
    expect(shouldOfferRule(tx, 'market', [rule('koch', 'other')])).toBe(true)
    expect(shouldOfferRule(tx, 'market', [rule('koch', 'market', { is_active: false })])).toBe(true)
  })

  it('looks inside condition groups', () => {
    const grouped = rule('x', 'market', {
      conditions: [{ op: 'or', conditions: [{ field: 'description', op: 'contains', value: 'koch' }] }],
    })
    expect(shouldOfferRule(tx, 'market', [grouped])).toBe(false)
  })
})
