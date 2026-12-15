import { describe, expect, it } from 'vitest'
import { buildQuickSplit, remainingPercent, rowsFromSplit, shareOf } from './quick-split'

const ME = 'me'

describe('buildQuickSplit', () => {
  it('sends nothing when nobody is picked', () => {
    expect(buildQuickSplit([], ME)).toEqual({ valid: true, selfPercent: 100, value: null })
  })

  it('splits 50% with one person and keeps the other half for you', () => {
    const r = buildQuickSplit([{ memberId: 'ana', percent: '50' }], ME)
    expect(r.valid).toBe(true)
    expect(r.selfPercent).toBe(50)
    expect(r.value).toEqual({
      share_type: 'percent',
      splits: [
        { group_member_id: ME, share_pct: 50 },
        { group_member_id: 'ana', share_pct: 50 },
      ],
    })
  })

  it('leaves you out when the person owes all of it', () => {
    const r = buildQuickSplit([{ memberId: 'ana', percent: '100' }], ME)
    expect(r.valid).toBe(true)
    expect(r.selfPercent).toBe(0)
    expect(r.value?.splits).toEqual([{ group_member_id: 'ana', share_pct: 100 }])
  })

  it('takes any percentage, with a comma too', () => {
    const r = buildQuickSplit([{ memberId: 'ana', percent: '33,33' }], ME)
    expect(r.valid).toBe(true)
    expect(r.selfPercent).toBe(66.67)
  })

  it('splits among several people and gives you the rest', () => {
    const r = buildQuickSplit(
      [
        { memberId: 'ana', percent: '25' },
        { memberId: 'leon', percent: '25' },
      ],
      ME,
    )
    expect(r.selfPercent).toBe(50)
    expect(r.value?.splits.map((s) => s.share_pct)).toEqual([50, 25, 25])
  })

  it('keeps the shares exact to the cent of a percent', () => {
    const r = buildQuickSplit(
      [
        { memberId: 'a', percent: '33.33' },
        { memberId: 'b', percent: '33.33' },
        { memberId: 'c', percent: '33.34' },
      ],
      ME,
    )
    expect(r.valid).toBe(true)
    const sum = (r.value?.splits ?? []).reduce((s, x) => s + Math.round((x.share_pct ?? 0) * 100), 0)
    expect(sum).toBe(10000)
  })

  it('refuses more than 100%', () => {
    const r = buildQuickSplit(
      [
        { memberId: 'a', percent: '60' },
        { memberId: 'b', percent: '50' },
      ],
      ME,
    )
    expect(r.valid).toBe(false)
    expect(r.value).toBeNull()
  })

  it('refuses a blank, zero or negative percentage', () => {
    for (const percent of ['', '0', '-5', 'abc']) {
      expect(buildQuickSplit([{ memberId: 'a', percent }], ME).valid).toBe(false)
    }
  })

  it('refuses the same person twice', () => {
    const r = buildQuickSplit(
      [
        { memberId: 'a', percent: '20' },
        { memberId: 'a', percent: '20' },
      ],
      ME,
    )
    expect(r.valid).toBe(false)
  })

  it('needs your own member only when you keep a share', () => {
    expect(buildQuickSplit([{ memberId: 'a', percent: '50' }], null).valid).toBe(false)
    expect(buildQuickSplit([{ memberId: 'a', percent: '100' }], null).valid).toBe(true)
  })
})

describe('shareOf', () => {
  it('rounds to the cent', () => {
    expect(shareOf(100, '50')).toBe(50)
    expect(shareOf(10, '33.33')).toBe(3.33)
    expect(shareOf(-100, '25')).toBe(25)
    expect(shareOf(100, '')).toBe(0)
  })
})

describe('rowsFromSplit', () => {
  it('reopens a saved split without your own share', () => {
    const rows = rowsFromSplit(
      {
        share_type: 'percent',
        splits: [
          { group_member_id: ME, share_pct: 50 },
          { group_member_id: 'ana', share_pct: 50 },
        ],
      },
      ME,
    )
    expect(rows).toEqual([{ memberId: 'ana', percent: '50' }])
  })
})

describe('remainingPercent', () => {
  it('is 100 with nobody picked', () => {
    expect(remainingPercent([])).toBe(100)
  })

  it('subtracts what the others hold', () => {
    const rows = [
      { memberId: 'ana', percent: '50' },
      { memberId: 'bia', percent: '30' },
    ]
    expect(remainingPercent(rows)).toBe(20)
    expect(remainingPercent(rows, 'ana')).toBe(70)
  })

  it('never goes below zero', () => {
    expect(remainingPercent([{ memberId: 'ana', percent: '120' }])).toBe(0)
  })
})
