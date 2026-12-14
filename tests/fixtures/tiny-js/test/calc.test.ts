import { describe, expect, it } from 'vitest'
import { sum } from '../src/index.js'
import { parse } from '@tiny/calc/src/parse.ts'

describe('sum', () => {
  it('sums a list', () => {
    expect(sum('1,2,3')).toBe(6)
  })

  it('takes one number', () => {
    expect(sum('42')).toBe(42)
  })

  it.each([['1,x'], ['']])('throws on %s', (list) => {
    expect(() => parse(list)).toThrow(TypeError)
  })
})
