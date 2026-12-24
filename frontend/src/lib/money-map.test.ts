import { describe, expect, it } from 'vitest'

import { moneyMapFlows } from '@/lib/money-map'
import type { MoneyMapNode, MoneyMapResponse } from '@/types'

const labels = {
  person: (group: string, name: string | null) => `${group} ${name ?? 'no one'}`,
  contributions: 'Invested', withdrawals: 'Withdrawals', uncategorized: 'Uncategorized',
  reversed: (name: string) => `${name} (reversed)`, grouped: (key: string) => key.toUpperCase(),
}

const node = (group: MoneyMapNode['group'], key: string, amount: string, name: string | null = key): MoneyMapNode => ({
  group, key, amount, name, category_id: name ? key : null, icon: null, color: null, count: 1, categories: [],
})

const report = (nodes: MoneyMapNode[], totals: Partial<MoneyMapResponse> = {}): MoneyMapResponse => ({
  start: '2026-11-01', end: '2026-11-30', currency: 'BRL', scope: 'mine', paid_back: '0', advanced: '0', income: '0', expenses: '0', result: '0',
  contributions: '0', withdrawals: '0', moved_in: '0', moved_out: '0', surplus: '0', round_trips: '0',
  round_trip_count: 0, nodes, unconverted_currencies: [], ...totals,
})

describe('moneyMapFlows', () => {
  it('folds what was invested into one flow that opens the whole group', () => {
    const flows = moneyMapFlows(
      report([node('contributions', 'stocks', '300.00'), node('contributions', 'flat', '200.00')], {
        contributions: '500.00',
      }),
      labels,
    )

    expect(flows).toHaveLength(1)
    expect(flows[0]).toMatchObject({ group: 'investments', label: 'Invested', value: 500 })
    expect(flows[0].target).toMatchObject({ group: 'contributions' })
    expect(flows[0].target.key).toBeUndefined()
  })

  it('keeps money lent and paid back under its own name', () => {
    const flows = moneyMapFlows(report([node('moved_out', 'lent', '50.00'), node('moved_in', 'lent', '20.00')]), labels)

    expect(flows.map((f) => [f.group, f.label, f.value])).toEqual([
      ['investments', 'lent', 50], ['moved_in', 'lent', 20],
    ])
  })

  it('draws a category that got back more than it spent on the other side', () => {
    const [flow] = moneyMapFlows(report([node('expenses', 'clothes', '-200.00')]), labels)

    expect(flow).toMatchObject({ group: 'income', label: 'clothes (reversed)', value: 200 })
    expect(flow.target).toMatchObject({ group: 'expenses', key: 'clothes', reversed: true })
  })

  it('names what has no category and drops what came to zero', () => {
    const flows = moneyMapFlows(
      report([node('expenses', 'uncategorized', '10.00', null), node('expenses', 'even', '0.00')]), labels,
    )

    expect(flows.map((f) => [f.key, f.label])).toEqual([['uncategorized', 'Uncategorized']])
  })

  it('draws a nature as one flow with its categories inside, on its own side', () => {
    const inside = (key: string, amount: string) => ({
      key, amount, name: key, category_id: key, icon: null, color: null, count: 1,
    })
    const [flow] = moneyMapFlows(
      report([{ ...node('expenses', 'habit', '-20.00', null), categories: [inside('taxi', '10.00'), inside('food', '-30.00')] }]),
      labels,
    )

    expect(flow).toMatchObject({ group: 'income', label: 'HABIT (reversed)', value: 20 })
    expect(flow.target.inside).toMatchObject([
      { title: 'taxi', key: 'habit', category: 'taxi', amount: 10, reversed: true },
      { title: 'food', key: 'habit', category: 'food', amount: -30, reversed: true },
    ])
  })

  it('draws people on lanes of their own, on the other side when more came back than was paid', () => {
    const flows = moneyMapFlows(report([
      node('advanced', 'p1', '80.00'), node('advanced', 'p2', '-10.00'), node('paid_back', 'reimbursed', '30.00', null),
    ]), labels)
    expect(flows.map((flow) => [flow.group, flow.value, flow.target.title])).toEqual([
      ['people_out', 80, 'advanced p1'], ['people_in', 10, 'advanced p2'], ['people_in', 30, 'paid_back no one'],
    ])
  })
})
