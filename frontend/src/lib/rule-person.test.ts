import { describe, expect, it } from 'vitest'
import { personTarget, personValue } from '@/lib/rule-person'

describe('person action value', () => {
  it('reads a plain id as the whole row', () => {
    expect(personTarget('abc')).toEqual({ memberId: 'abc', percent: null })
  })
  it('reads a part of the row', () => {
    expect(personTarget({ member_id: 'abc', percent: 33.33 })).toEqual({ memberId: 'abc', percent: 33.33 })
  })
  it('stores a plain id for the whole row and an object for a part', () => {
    expect(personValue('abc', null)).toBe('abc')
    expect(personValue('abc', 100)).toBe('abc')
    expect(personValue('abc', 50)).toEqual({ member_id: 'abc', percent: 50 })
    expect(personValue('', 50)).toBe('')
  })
})
